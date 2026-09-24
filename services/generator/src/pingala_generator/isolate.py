"""Isolated kernel runs: a native crash cannot take the API down.

The geometry kernel is pure Python over native libraries (GEOS through Shapely). On some machines
a native fault (on Windows an access violation, ``0xC0000005``) kills the whole process. When the
kernel runs inside the API process, one bad run takes the server, every other project's in-flight
work and the designer's screen with it.

So each kernel run happens in a **long-lived child process**:

- the child imports the kernel once and then answers one request at a time, so the cost of a
  process is paid on the first design, not on every design;
- stage progress comes back over a queue, so the job still reports "Shaping buildings";
- if the child dies, the parent notices (the queue goes quiet and the process is gone), throws the
  child away, starts a fresh one and **runs the same seed again**;
- if the same seed dies a second time, the run fails with a message that says so. Nothing hangs,
  and nothing is invented: an options study keeps the options that did finish and says how many
  stopped.

Determinism is unchanged: the child runs the same pure function with the same seed.
``PYTHONHASHSEED`` is pinned for the child so its string hashing is the same in every run.

``GENERATION_ISOLATION=inprocess`` runs the kernel in the calling thread instead (the old
behaviour), for environments where a child process cannot be started.
"""

from __future__ import annotations

import atexit
import logging
import multiprocessing
import os
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pingala_common.config import get_settings
from pingala_common.errors import PingalaError

log = logging.getLogger("pingala.generator.isolate")

#: Message kinds on the result queue.
STAGE, DONE, FAILED = "stage", "done", "failed"
#: Request kinds on the request queue.
GENERATE, REALISE = "generate", "realise"

#: How often the parent looks up from the result queue to check the child is still alive.
_POLL_S = 0.5

#: Windows ``STATUS_ACCESS_VIOLATION``. The owner's machine faults here at moving addresses.
_ACCESS_VIOLATION = 0xC0000005

CRASH_LABEL = "This site hit an error; trying the same seed again"

NOTHING_TO_SHOW = (
    "This site hit an error while we were building it. We ran the same seed again and it stopped "
    "again, so there is no design to show for it. Your brief, site and settings are safe."
)


def _exit_reason(code: int | None) -> str:
    """A short, honest description of how a child process ended."""
    if code is None:
        return "the worker process is still running"
    unsigned = code & 0xFFFFFFFF
    if unsigned == _ACCESS_VIOLATION:
        return "the worker process stopped with an access violation (0xC0000005)"
    if code < 0:
        return f"the worker process was killed by signal {-code}"
    return f"the worker process exited with code {code} (0x{unsigned:08X})"


class KernelStopped(RuntimeError):
    """The isolated kernel process died during a run."""

    def __init__(self, exitcode: int | None, *, attempts: int = 1) -> None:
        self.exitcode = exitcode
        self.attempts = attempts
        super().__init__(f"{_exit_reason(exitcode)} after {attempts} attempt(s)")


# ---------------------------------------------------------------------------------------------
# The child process


#: Fault injection, for proving the recovery path on a machine that is not currently faulting.
#: ``PINGALA_KERNEL_FAULT=crash`` makes every isolated run die the way a native fault dies;
#: ``crash_once`` dies until ``PINGALA_KERNEL_FAULT_MARKER`` exists (so the retry succeeds);
#: ``hang`` never answers. Never set in production: :func:`_fault` ignores it there.
FAULT_ENV = "PINGALA_KERNEL_FAULT"
MARKER_ENV = "PINGALA_KERNEL_FAULT_MARKER"
#: What the child exits with for an injected crash: the Windows access-violation status as a signed
#: 32-bit value (``os._exit`` takes a C ``int``), so the parent's reporting path is exercised
#: exactly as the real fault exercises it.
FAULT_EXIT_CODE = _ACCESS_VIOLATION - (1 << 32)


def _fault() -> str:
    if os.environ.get("PINGALA_ENV", "").lower() == "production":
        return ""
    return os.environ.get(FAULT_ENV, "").strip().lower()


def _maybe_fault() -> None:  # pragma: no cover - child process
    """Die or hang on purpose, when asked to (see :data:`FAULT_ENV`)."""
    import time

    fault = _fault()
    if not fault:
        return
    if fault == "hang":
        while True:
            time.sleep(0.2)
    if fault == "crash_once":
        marker = os.environ.get(MARKER_ENV)
        if marker and os.path.exists(marker):
            return
        if marker:
            with open(marker, "w", encoding="utf-8") as handle:
                handle.write("crashed once\n")
    if fault in ("crash", "crash_once"):
        os._exit(FAULT_EXIT_CODE)


def _worker_main(requests: Any, results: Any) -> None:  # pragma: no cover - child process
    """Answer kernel requests until the parent says stop (``None``)."""
    from pingala_kernel import generate

    from pingala_generator import optimiser

    while True:
        request = requests.get()
        if request is None:
            return
        _maybe_fault()
        token, kind, args, kwargs = request

        def on_stage(number: int, label: str, _token: str = token) -> None:
            results.put((_token, STAGE, number, label))

        try:
            if kind == GENERATE:
                payload = generate(*args, on_stage, **kwargs)
            else:
                payload = optimiser.realise(*args, on_stage=on_stage, **kwargs)
        except PingalaError as exc:
            results.put((token, FAILED, exc.code, (exc.message, exc.detail)))
        except BaseException as exc:
            results.put((token, FAILED, None, (f"{type(exc).__name__}: {exc}", None)))
        else:
            results.put((token, DONE, payload, None))


# ---------------------------------------------------------------------------------------------
# The parent side


@dataclass
class _Worker:
    """One child process and its queues."""

    process: Any
    requests: Any
    results: Any
    runs: int = 0

    @property
    def alive(self) -> bool:
        return bool(self.process.is_alive())

    def stop(self) -> None:
        try:
            if self.process.is_alive():
                self.requests.put(None)
                self.process.join(timeout=2.0)
        except Exception:
            pass
        if self.process.is_alive():  # pragma: no cover - only if the child is wedged
            self.process.terminate()

    def call(
        self,
        kind: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        on_stage: Callable[[int, str], None] | None,
        timeout_s: float,
    ) -> Any:
        """Run one request in this child. Raises :class:`KernelStopped` if the child dies."""
        token = f"r{self.runs}"
        self.runs += 1
        self.requests.put((token, kind, args, kwargs))
        waited = 0.0
        while True:
            try:
                message = self.results.get(timeout=_POLL_S)
            except queue.Empty:
                if not self.alive:
                    raise KernelStopped(self.process.exitcode) from None
                waited += _POLL_S
                if waited >= timeout_s:
                    raise PingalaError(
                        "TIMEOUT",
                        "This design is taking much longer than it should. We stopped it rather "
                        "than leave you waiting. Try again, or try a smaller site.",
                        detail=f"no kernel progress for {timeout_s:.0f}s",
                    ) from None
                continue
            waited = 0.0
            got_token, what, first, second = message
            if got_token != token:  # a late message from a request we gave up on
                continue
            if what == STAGE:
                if on_stage is not None:
                    on_stage(first, second)
                continue
            if what == DONE:
                return first
            message_text, detail = second
            if first is not None:
                raise PingalaError(first, message_text, detail=detail)
            raise PingalaError(
                "GENERATION_FAILED",
                "This design stopped partway through. Your brief and settings are safe — "
                "try again.",
                detail=message_text,
            )


@dataclass
class _Stats:
    runs: int = 0
    spawned: int = 0
    crashes: int = 0
    retries: int = 0
    last_crash: str | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def as_dict(self) -> dict[str, Any]:
        with self.lock:
            return {
                "runs": self.runs,
                "workers_started": self.spawned,
                "worker_crashes": self.crashes,
                "retries_after_crash": self.retries,
                "last_crash": self.last_crash,
            }


_STATS = _Stats()


class KernelPool:
    """A small pool of long-lived kernel child processes.

    A worker is handed out to one caller at a time. A worker that dies is thrown away, never
    reused, and replaced on the next call.
    """

    def __init__(self, size: int) -> None:
        self.size = max(1, size)
        self._idle: list[_Worker] = []
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(self.size)

    # -- worker lifecycle ---------------------------------------------------------------------

    def _spawn(self) -> _Worker:
        ctx = multiprocessing.get_context("spawn")
        # The child inherits this environment; a fixed hash seed keeps its string hashing, and so
        # any dict or set ordering the kernel touches, identical from run to run.
        os.environ.setdefault("PYTHONHASHSEED", "0")
        requests: Any = ctx.Queue()
        results: Any = ctx.Queue()
        process = ctx.Process(
            target=_worker_main, args=(requests, results), name="pingala-kernel", daemon=True
        )
        process.start()
        with _STATS.lock:
            _STATS.spawned += 1
        log.info("kernel worker %s started", process.pid)
        return _Worker(process=process, requests=requests, results=results)

    def _take(self) -> _Worker:
        while True:
            with self._lock:
                worker = self._idle.pop() if self._idle else None
            if worker is None:
                return self._spawn()
            if worker.alive:
                return worker
            worker.stop()  # died while idle: throw it away and look again

    def _give_back(self, worker: _Worker) -> None:
        with self._lock:
            self._idle.append(worker)

    def shutdown(self) -> None:
        with self._lock:
            workers, self._idle = self._idle, []
        for worker in workers:
            worker.stop()

    def status(self) -> dict[str, Any]:
        with self._lock:
            idle = sum(1 for w in self._idle if w.alive)
        return {"size": self.size, "idle_workers": idle, **_STATS.as_dict()}

    # -- running ------------------------------------------------------------------------------

    def call(
        self,
        kind: str,
        *args: Any,
        on_stage: Callable[[int, str], None] | None = None,
        timeout_s: float | None = None,
        **kwargs: Any,
    ) -> Any:
        """Run one kernel request in a child process, once more on the same seed if it dies."""
        limit = timeout_s if timeout_s is not None else get_settings().generation_timeout_s
        crash: KernelStopped | None = None
        for attempt in (1, 2):
            self._slots.acquire()
            try:
                worker = self._take()
                try:
                    result = worker.call(kind, args, kwargs, on_stage, limit)
                except KernelStopped as stopped:
                    worker.stop()
                    with _STATS.lock:
                        _STATS.crashes += 1
                        _STATS.last_crash = _exit_reason(stopped.exitcode)
                    log.warning(
                        "kernel worker died (%s); attempt %d of 2 on the same seed",
                        _exit_reason(stopped.exitcode),
                        attempt,
                    )
                    crash = stopped
                else:
                    self._give_back(worker)
                    with _STATS.lock:
                        _STATS.runs += 1
                    return result
            finally:
                self._slots.release()
            if attempt == 1:
                with _STATS.lock:
                    _STATS.retries += 1
                if on_stage is not None:
                    on_stage(0, CRASH_LABEL)
        assert crash is not None
        raise PingalaError(
            "GENERATION_FAILED",
            NOTHING_TO_SHOW,
            detail=f"{_exit_reason(crash.exitcode)}; the same seed was run twice",
        )


_POOL: KernelPool | None = None
_POOL_LOCK = threading.Lock()


def pool() -> KernelPool:
    """The process-wide kernel pool, started on first use."""
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            _POOL = KernelPool(get_settings().generation_workers)
        return _POOL


def isolated() -> bool:
    """Whether kernel runs happen in a child process (``GENERATION_ISOLATION``)."""
    return get_settings().generation_isolation == "subprocess"


def status() -> dict[str, Any]:
    """What the health endpoint reports about design generation."""
    body: dict[str, Any] = {"isolation": get_settings().generation_isolation}
    if _fault():
        body["fault_injection"] = _fault()
    with _POOL_LOCK:
        started = _POOL
    body.update(started.status() if started is not None else {"size": 0, "idle_workers": 0})
    if started is None:
        body.update(_STATS.as_dict())
    return body


def reset_pool() -> None:
    """Stop the pool and forget it (tests, and a settings change)."""
    global _POOL
    with _POOL_LOCK:
        started, _POOL = _POOL, None
    if started is not None:
        started.shutdown()


@atexit.register
def _shutdown() -> None:  # pragma: no cover - interpreter shutdown
    reset_pool()


# ---------------------------------------------------------------------------------------------
# What the service calls


def generate_isolated(
    intent: dict[str, Any],
    site: dict[str, Any],
    seed: int,
    on_stage: Callable[[int, str], None] | None = None,
    options: Any = None,
) -> dict[str, Any]:
    """:func:`pingala_kernel.generate`, run where a crash cannot take the API with it."""
    if not isolated():
        from pingala_kernel import generate

        return generate(intent, site, seed, on_stage, options)
    kwargs = {"options": options} if options is not None else {}
    result: dict[str, Any] = pool().call(GENERATE, intent, site, seed, on_stage=on_stage, **kwargs)
    return result


def realise_isolated(
    intent: dict[str, Any],
    site: dict[str, Any],
    seed: int,
    genome: dict[str, float],
    on_stage: Callable[[int, str], None] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """:func:`pingala_generator.optimiser.realise` (generate **and** score one option), isolated."""
    if not isolated():
        from pingala_generator.optimiser import realise

        return realise(intent, site, seed, genome, on_stage=on_stage, **kwargs)
    result: dict[str, Any] = pool().call(
        REALISE, intent, site, seed, genome, on_stage=on_stage, **kwargs
    )
    return result


__all__ = [
    "CRASH_LABEL",
    "NOTHING_TO_SHOW",
    "KernelPool",
    "KernelStopped",
    "generate_isolated",
    "isolated",
    "pool",
    "realise_isolated",
    "reset_pool",
    "status",
]
