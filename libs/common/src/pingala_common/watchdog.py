"""Keep the preview API alive: a supervisor for a server that can be killed by the machine.

The owner's machine faults at random (an access violation at a moving address). Design generation
already runs in a child process, so a fault there cannot reach the API
(``pingala_generator.isolate``). This supervisor covers the rest: if the API process itself dies,
it is started again, and the watchdog says plainly what happened and how long the server had been
up.

    uv run pingala watchdog            # the API on 127.0.0.1:8000, restarted whenever it dies
    uv run pingala watchdog --port 8100

What it does, in order:

1. starts ``pingala preview`` as a child process;
2. waits for ``/healthz`` to answer, then prints one line saying the server is ready;
3. watches: the child's exit code, and ``/healthz`` every few seconds;
4. if the child dies, or health fails ``--unhealthy-checks`` times in a row, the child is stopped
   and started again;
5. Ctrl-C stops the child and leaves.

Nothing is hidden: every restart is printed with its reason, the exit code and the running total.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

#: Windows ``STATUS_ACCESS_VIOLATION``: the fault this supervisor exists for.
ACCESS_VIOLATION = 0xC0000005


def exit_reason(code: int | None) -> str:
    """Plain words for how a process ended."""
    if code is None:
        return "still running"
    if code == 0:
        return "exited normally (code 0)"
    unsigned = code & 0xFFFFFFFF
    if unsigned == ACCESS_VIOLATION:
        return "stopped with an access violation (0xC0000005)"
    if code < 0:
        return f"killed by signal {-code}"
    return f"exited with code {code} (0x{unsigned:08X})"


def _now() -> str:
    return datetime.now(UTC).astimezone().strftime("%H:%M:%S")


def _duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f}s"
    minutes, rest = divmod(int(seconds), 60)
    if minutes < 60:
        return f"{minutes}m {rest}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m"


def health(url: str, timeout_s: float = 3.0) -> dict[str, Any] | None:
    """The server's health body, or ``None`` when it does not answer."""
    import json

    try:
        with urllib.request.urlopen(url, timeout=timeout_s) as response:
            if response.status != 200:
                return None
            body: Any = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None
    return body if isinstance(body, dict) else None


@dataclass
class Watchdog:
    """Starts the preview API and keeps it running."""

    host: str = "127.0.0.1"
    port: int = 8000
    #: Seconds between health checks.
    interval_s: float = 3.0
    #: Health checks in a row that may fail before the server is restarted.
    unhealthy_checks: int = 3
    #: Seconds to wait for a freshly started server to answer ``/healthz``.
    start_timeout_s: float = 240.0
    #: 0 = keep restarting for as long as the watchdog runs.
    max_restarts: int = 0
    #: Seconds to wait before starting again (doubles up to 30 s while restarts keep coming).
    backoff_s: float = 1.0
    #: Extra arguments for ``pingala preview``.
    extra_args: list[str] = field(default_factory=list)

    restarts: int = 0
    _child: subprocess.Popen[bytes] | None = None
    _stop: bool = False

    # -- process handling ---------------------------------------------------------------------

    @property
    def health_url(self) -> str:
        return f"http://{self.host}:{self.port}/healthz"

    def command(self) -> list[str]:
        return [
            sys.executable,
            "-m",
            "pingala_common.cli",
            "preview",
            "--host",
            self.host,
            "--port",
            str(self.port),
            *self.extra_args,
        ]

    def start(self) -> subprocess.Popen[bytes]:
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            # Own process group, so Ctrl-C in this console does not race us to the child.
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        self._child = subprocess.Popen(self.command(), **kwargs)
        return self._child

    def stop_child(self) -> None:
        child = self._child
        if child is None or child.poll() is not None:
            return
        child.terminate()
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover - only if the server is wedged
            child.kill()
            child.wait(timeout=5)

    # -- the loop -----------------------------------------------------------------------------

    def say(self, message: str) -> None:
        print(f"[{_now()}] watchdog: {message}", flush=True)

    def wait_until_ready(self) -> bool:
        deadline = time.monotonic() + self.start_timeout_s
        while time.monotonic() < deadline and not self._stop:
            child = self._child
            if child is not None and child.poll() is not None:
                self.say(f"the server {exit_reason(child.returncode)} before it was ready")
                return False
            if health(self.health_url) is not None:
                return True
            time.sleep(0.5)
        return False

    def run(self) -> int:
        """Run until Ctrl-C, or until the restart limit is reached. Returns an exit code."""
        self._install_signals()
        backoff = self.backoff_s
        while not self._stop:
            started_at = time.monotonic()
            self.say(f"starting the API on http://{self.host}:{self.port}")
            self.start()
            if self.wait_until_ready():
                body = health(self.health_url) or {}
                self.say(
                    f"the API is ready (schema {body.get('ups_version', '?')}, "
                    f"generation {(body.get('generation') or {}).get('isolation', '?')})"
                )
                backoff = self.backoff_s
                reason = self.watch()
            else:
                reason = "it never became healthy"
            if self._stop:
                break
            up_for = _duration(time.monotonic() - started_at)
            self.stop_child()
            self.restarts += 1
            if self.max_restarts and self.restarts > self.max_restarts:
                self.say(
                    f"{reason} after {up_for}. That is restart {self.restarts}, past the limit of "
                    f"{self.max_restarts}, so the watchdog is stopping. Look at the server's "
                    "output above."
                )
                return 1
            self.say(
                f"{reason} after {up_for}; starting it again "
                f"(restart {self.restarts}) in {backoff:.0f}s"
            )
            time.sleep(backoff)
            backoff = min(backoff * 2, 30.0)
        self.say("stopping the API")
        self.stop_child()
        return 0

    def watch(self) -> str:
        """Watch a healthy server. Returns why it needs restarting."""
        misses = 0
        while not self._stop:
            child = self._child
            if child is not None and child.poll() is not None:
                return f"the server {exit_reason(child.returncode)}"
            if health(self.health_url) is None:
                misses += 1
                if misses >= self.unhealthy_checks:
                    return (
                        f"the server stopped answering /healthz "
                        f"({misses} checks {self.interval_s:.0f}s apart)"
                    )
            elif misses:
                self.say(f"/healthz answered again after {misses} miss(es)")
                misses = 0
            time.sleep(self.interval_s)
        return "asked to stop"

    # -- signals ------------------------------------------------------------------------------

    def _install_signals(self) -> None:
        def handler(_signum: int, _frame: Any) -> None:
            self._stop = True

        for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            sig = getattr(signal, name, None)
            if sig is None:
                continue
            # not the main thread (a test, or an embedded run): nothing to install
            with contextlib.suppress(ValueError, OSError):
                signal.signal(sig, handler)


__all__ = ["ACCESS_VIOLATION", "Watchdog", "exit_reason", "health"]
