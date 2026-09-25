"""A crash-proof supervisor for long batch runs on a workstation that dies at random.

The machine throws native access violations (hardware; ``docs/ml/consultant/handover-2026-09-23.md``
records the same fact, and GDAL/GEOS make it worse in one process). So no run may depend on a
process staying alive, and no crash may be silent.

What the supervisor does:

- **Shards** the work by a stable hash of the item id, and runs one worker process per shard, each
  process handling a batch of items and then exiting (so leaked native memory is returned).
- **Watches** every shard. A shard that exits non-zero, that exits with a Windows native status
  (``0xC0000005`` access violation, stack overflow, heap corruption) or that makes no progress for
  ``timeout_s`` is killed and restarted from its checkpoint. The checkpoint is the work already on
  disk: a completed item leaves a file behind, so a restart never repeats it.
- **Logs every crash** with the item it was on (from the ``.running`` markers the worker leaves),
  the exit code, and whether it was an exit or a timeout, into ``_supervisor.json`` and
  ``logs/supervisor.log``. :func:`crash_stats` turns that into crashes per 1,000 runs for the
  report.
- **Resumes** after a reboot: the resume file plus the completed items on disk are the whole state.
- Prints one progress line a human can read: done, rate, ETA, crashes.

The supervisor knows nothing about scenarios: it is given the item ids, a way to build a worker
command line, and a way to ask which items are done.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

#: The most worker processes a run may use. The box has 20 logical cores; the cap
#: leaves room for the other tracks and keeps a crash from taking the machine down
#: with it (owner direction 2026-09-25: cap 12, conformance runs at 8).
MAX_WORKERS = 12
DEFAULT_WORKERS = 3
#: No output from a shard for this long means it is wedged or its kernel run is pathological.
DEFAULT_TIMEOUT_S = 600.0
POLL_S = 2.0

#: Windows native failure statuses worth naming in the report.
NATIVE_STATUS: dict[int, str] = {
    0xC0000005: "access_violation",
    0xC000001D: "illegal_instruction",
    0xC00000FD: "stack_overflow",
    0xC0000374: "heap_corruption",
    0xC0000409: "stack_buffer_overrun",
    0xC0000094: "integer_divide_by_zero",
}


def now_utc() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def shard_of(item_id: str, shards: int) -> int:
    return zlib.crc32(item_id.encode("utf-8")) % max(1, shards)


def native_name(code: int | None) -> str | None:
    """The name of a Windows native failure status, from a ``returncode`` of either sign."""
    if code is None or code == 0:
        return None
    unsigned = code & 0xFFFFFFFF
    return NATIVE_STATUS.get(unsigned)


def human_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h{minutes:02d}m"
    if minutes:
        return f"{minutes}m{secs:02d}s"
    return f"{secs}s"


@dataclass
class Crash:
    utc: str
    shard: int
    kind: str  # "exit" | "timeout"
    exit_code: int | None
    native: str | None
    items: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"utc": self.utc, "shard": self.shard, "kind": self.kind,
                "exit_code": self.exit_code, "native": self.native, "items": list(self.items)}


@dataclass
class Supervisor:
    """Runs ``ids`` to completion, restarting dead shards.

    ``argv`` builds one worker command line: ``argv(shard, shards, batch)``. ``completed`` returns
    the ids already finished (read from disk, so a reboot loses nothing). ``running_items`` returns
    the ids a shard was working on when it died, used to attribute a crash.
    """

    state_dir: Path
    label: str
    ids: Sequence[str]
    argv: Callable[[int, int, int], list[str]]
    completed: Callable[[], set[str]]
    running_items: Callable[[int, int], list[str]] = lambda shard, shards: []
    #: The key an item is sharded by. Items that must run in one process (a base design and its
    #: perturbations) share a key, so the parent's record exists before its children run.
    shard_key: Callable[[str], str] = str
    workers: int = DEFAULT_WORKERS
    batch: int = 25
    timeout_s: float = DEFAULT_TIMEOUT_S
    log: Callable[[str], None] | None = None
    #: Stop after this many worker launches (tests only; a real run launches as many as it needs).
    max_rounds: int | None = None
    #: A shard that exits this many times in a row without anything finishing is failing on the
    #: work, not on the machine, and is not launched again.
    BARREN_LIMIT: int = 3

    def __post_init__(self) -> None:
        self.workers = max(1, min(MAX_WORKERS, int(self.workers)))
        self.state_dir = Path(self.state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.crashes: list[Crash] = []
        self.rounds = 0
        self.started = time.monotonic()
        self.started_done = 0
        self.started_utc = now_utc()
        self._load_resume()

    # ------------------------------------------------------------------ state

    @property
    def resume_path(self) -> Path:
        return self.state_dir / "_supervisor.json"

    def _load_resume(self) -> None:
        if not self.resume_path.is_file():
            return
        try:
            state = json.loads(self.resume_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        self.started_utc = str(state.get("started_utc") or self.started_utc)
        self.rounds = int(state.get("rounds") or 0)
        log = state.get("crash_log")
        if not isinstance(log, list):  # a resume file written before crash_log existed
            legacy = state.get("crashes")
            log = legacy if isinstance(legacy, list) else []
        for item in log:
            if not isinstance(item, dict):
                continue
            self.crashes.append(Crash(
                utc=str(item.get("utc") or ""), shard=int(item.get("shard") or 0),
                kind=str(item.get("kind") or "exit"), exit_code=item.get("exit_code"),
                native=item.get("native"), items=list(item.get("items") or []),
            ))

    def save_resume(self, done: int) -> dict[str, Any]:
        state = {
            "label": self.label,
            "started_utc": self.started_utc,
            "updated_utc": now_utc(),
            "total": len(self.ids),
            "done": done,
            "rounds": self.rounds,
            "workers": self.workers,
            "batch": self.batch,
            "timeout_s": self.timeout_s,
            # the log is its own key: crash_stats owns "crashes" as the count, and writing the list
            # under the same name would leave the resume file unable to restore the log
            "done_this_pass": max(0, done - self.started_done),
            "crash_log": [c.to_json() for c in self.crashes],
            **crash_stats(self.crashes, max(0, done - self.started_done) or done),
        }
        tmp = self.resume_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1) + "\n", encoding="utf-8")
        tmp.replace(self.resume_path)
        return state

    def _done(self) -> int:
        return len(self.completed() & set(self.ids))

    def _say(self, text: str) -> None:
        if self.log:
            self.log(text)

    # ------------------------------------------------------------------ the loop

    def run(self) -> dict[str, Any]:
        """Keep ``workers`` shards busy until every id is done.

        A shard's process is relaunched **as soon as it exits** — normally, because it finished its
        batch, or because it died — so a crash costs that shard the work in flight and nothing more.
        Restarting only between rounds would leave the other shards running while a dead one idled,
        which on a machine that throws access violations means losing most of the throughput.
        """
        wanted = list(self.ids)
        shards = self.workers
        self.started = time.monotonic()
        # a resumed run starts with work already done; the rate and the ETA must come from what
        # *this* supervisor finishes, or a resume reports an ETA of seconds
        self.started_done = self._done()
        total = len(wanted)
        live: dict[int, subprocess.Popen[bytes]] = {}
        # a shard that exits without finishing anything, repeatedly, is failing on the work itself
        # rather than on the machine; stop feeding it rather than spinning
        barren: dict[int, int] = {}
        last_done = self._done()
        last_progress = time.monotonic()
        while True:
            pending = self._pending(wanted, shards)
            capped = self.max_rounds is not None and self.rounds >= self.max_rounds
            for shard in sorted(pending):
                if shard in live or barren.get(shard, 0) >= self.BARREN_LIMIT or capped:
                    continue
                if len(live) >= shards:
                    break
                live[shard] = subprocess.Popen(self.argv(shard, shards, self.batch))
                self.rounds += 1
            if not live:
                if pending and not capped and all(
                    barren.get(s, 0) >= self.BARREN_LIMIT for s in pending
                ):
                    self._say(f"{self.label}: every remaining shard fails without finishing "
                              f"anything; stopping with {len(pending)} shard(s) unfinished")
                break
            time.sleep(POLL_S)
            done = self._done()
            if done != last_done:
                last_done, last_progress = done, time.monotonic()
                self._progress(done, total)
                barren.clear()
            for shard in list(live):
                code = live[shard].poll()
                if code is None:
                    continue
                del live[shard]
                barren[shard] = barren.get(shard, 0) + 1
                if code != 0:
                    self._record_crash(shard, shards, "exit", code)
            if live and time.monotonic() - last_progress > self.timeout_s:
                for shard, proc in list(live.items()):
                    self._record_crash(shard, shards, "timeout", None)
                    _kill(proc)
                    del live[shard]
                    barren[shard] = barren.get(shard, 0) + 1
                last_progress = time.monotonic()
        done = self._done()
        self._progress(done, total, end=True)
        self.save_resume(done)
        mine = max(0, done - self.started_done)
        return {"label": self.label, "total": total, "done": done, "done_this_pass": mine,
                "rounds": self.rounds, "crash_log": [c.to_json() for c in self.crashes],
                **crash_stats(self.crashes, mine or done)}

    def _pending(self, wanted: Sequence[str], shards: int) -> set[int]:
        """The shards that still have work left."""
        done = self.completed()
        return {shard_of(self.shard_key(i), shards) for i in wanted if i not in done}

    def _record_crash(self, shard: int, shards: int, kind: str, code: int | None) -> None:
        items = []
        try:
            items = list(self.running_items(shard, shards))
        except Exception:  # attribution is best effort; the crash is recorded either way
            items = []
        crash = Crash(utc=now_utc(), shard=shard, kind=kind, exit_code=code,
                      native=native_name(code), items=items)
        self.crashes.append(crash)
        detail = crash.native or (f"exit {code}" if kind == "exit" else f"no output for "
                                                                       f"{self.timeout_s:.0f}s")
        self._say(f"{self.label}: shard {shard}/{shards} {kind} ({detail}); "
                  f"items {', '.join(items) or 'unknown'}; restarting from the checkpoint")
        # persist at once: a crash that takes the supervisor with it must still be in the record
        self.save_resume(self._done())

    def _progress(self, done: int, total: int, *, end: bool = False) -> None:
        elapsed = time.monotonic() - self.started
        mine = max(0, done - self.started_done)  # what this supervisor finished
        rate = mine / elapsed if elapsed > 0 and mine else 0.0
        left = (total - done) / rate if rate > 0 else 0.0
        per = 1 / rate if rate > 0 else 0.0
        crashes = len(self.crashes)
        # crashes per 1,000 of *this* supervisor's runs: the earlier passes had their own rate
        per_k = f"{1000 * crashes / mine:.1f}/1k" if mine else "-"
        resumed = f" (+{mine} here)" if self.started_done else ""
        line = (f"[{self.label}] {done}/{total} ({100 * done / max(1, total):.1f}%){resumed} | "
                f"{self.workers} workers | {per:.1f}s/run | ETA {human_time(left)} | "
                f"crashes {crashes} ({per_k})")
        self._say(line)
        if end:
            self._say(f"[{self.label}] finished {done}/{total} ({mine} in this pass) in "
                      f"{human_time(elapsed)}")


def _kill(proc: subprocess.Popen[bytes]) -> None:
    try:
        proc.kill()  # Windows: TerminateProcess; POSIX: SIGKILL
        proc.wait(timeout=30)
    except Exception:
        pass


def crash_stats(crashes: Sequence[Crash], done: int) -> dict[str, Any]:
    """Crashes per 1,000 finished runs, and the breakdown the report prints.

    ``done`` is the work the crashes are attributable to — for a resumed run, what that pass
    finished, not what was already on disk when it started."""
    from collections import Counter

    kinds = Counter(c.kind for c in crashes)
    natives = Counter(c.native or "unnamed" for c in crashes)
    items: list[str] = []
    for c in crashes:
        items.extend(c.items)
    return {
        "crashes": len(crashes),
        "crashes_per_1000_runs": round(1000 * len(crashes) / done, 2) if done else None,
        "crash_kinds": dict(kinds),
        "crash_natives": dict(natives),
        "crashed_items": sorted(set(items)),
        "repeat_crashed_items": sorted(
            {i for i in items if items.count(i) > 1}
        ),
    }


def python_exe() -> str:
    return sys.executable


__all__ = [
    "DEFAULT_TIMEOUT_S",
    "DEFAULT_WORKERS",
    "MAX_WORKERS",
    "NATIVE_STATUS",
    "Crash",
    "Supervisor",
    "crash_stats",
    "human_time",
    "native_name",
    "python_exe",
    "shard_of",
]
