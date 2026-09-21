"""Checkpoint store (SQLite): one atomic row set per scenario run; resumable after any crash.

``run_key = f"{phase}:{round}:{scenario_id}"`` (phase ``train`` | ``eval``). A worker marks a run
``running`` and bumps ``attempts`` (committed) *before* starting it, then writes the scenario
record, every option and ``done`` in one transaction. A run found ``running`` again was
interrupted (native crash): it is retried once, then marked ``skipped_crash`` and logged.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MAX_ATTEMPTS = 2
SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_key TEXT PRIMARY KEY, phase TEXT NOT NULL, round INTEGER NOT NULL,
  scenario_id TEXT NOT NULL, prior_round INTEGER NOT NULL, status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0, error TEXT, seconds REAL, started TEXT, finished TEXT
);
CREATE TABLE IF NOT EXISTS scenario_runs (
  run_key TEXT PRIMARY KEY, record TEXT NOT NULL, timing TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS options (
  run_key TEXT NOT NULL, rank INTEGER NOT NULL, record TEXT NOT NULL,
  PRIMARY KEY (run_key, rank)
);
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def run_key(phase: str, round_: int, scenario_id: str) -> str:
    return f"{phase}:{round_}:{scenario_id}"


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path, timeout=60)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self.conn
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    def ensure(self, phase: str, round_: int, prior_round: int, ids: Iterable[str]) -> None:
        with self.tx() as c:
            for sid in ids:
                c.execute(
                    "INSERT OR IGNORE INTO runs(run_key, phase, round, scenario_id, prior_round, "
                    "status) VALUES (?, ?, ?, ?, ?, 'pending')",
                    (run_key(phase, round_, sid), phase, round_, sid, prior_round),
                )

    def status(self, key: str) -> tuple[str, int] | None:
        row = self.conn.execute(
            "SELECT status, attempts FROM runs WHERE run_key = ?", (key,)
        ).fetchone()
        return (str(row[0]), int(row[1])) if row else None

    def begin(self, key: str) -> bool:
        """Mark a run as started; ``False`` when it must be skipped (done or crashed twice)."""
        state = self.status(key)
        if state is None:
            raise KeyError(key)
        status, attempts = state
        if status in ("done", "failed", "skipped_crash"):
            return False
        if attempts >= MAX_ATTEMPTS:
            with self.tx() as c:
                c.execute(
                    "UPDATE runs SET status='skipped_crash', finished=?, error=? WHERE run_key=?",
                    (now(), f"crashed {attempts} times (native crash or kill); skipped", key),
                )
            return False
        with self.tx() as c:
            c.execute(
                "UPDATE runs SET status='running', attempts=attempts+1, started=? WHERE run_key=?",
                (now(), key),
            )
        return True

    def finish(
        self,
        key: str,
        record: dict[str, Any],
        options: list[dict[str, Any]],
        timing: dict[str, float],
    ) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM options WHERE run_key=?", (key,))
            c.execute(
                "INSERT OR REPLACE INTO scenario_runs(run_key, record, timing) VALUES (?, ?, ?)",
                (key, json.dumps(record, sort_keys=True), json.dumps(timing, sort_keys=True)),
            )
            c.executemany(
                "INSERT INTO options(run_key, rank, record) VALUES (?, ?, ?)",
                [(key, int(o["rank"]), json.dumps(o, sort_keys=True)) for o in options],
            )
            c.execute(
                "UPDATE runs SET status='done', seconds=?, finished=?, error=NULL WHERE run_key=?",
                (float(timing.get("total", 0.0)), now(), key),
            )

    def fail(self, key: str, error: str) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE runs SET status='failed', finished=?, error=? WHERE run_key=?",
                (now(), error[:2000], key),
            )

    def pending(self, phase: str, round_: int) -> list[str]:
        rows = self.conn.execute(
            "SELECT scenario_id FROM runs WHERE phase=? AND round=? AND status IN "
            "('pending', 'running') ORDER BY scenario_id",
            (phase, round_),
        ).fetchall()
        return [str(r[0]) for r in rows]

    def runs(self, phase: str | None = None) -> list[dict[str, Any]]:
        query = (
            "SELECT run_key, phase, round, scenario_id, prior_round, status, attempts, error, "
            "seconds FROM runs"
        )
        args: tuple[Any, ...] = ()
        if phase:
            query += " WHERE phase=?"
            args = (phase,)
        cols = ("run_key", "phase", "round", "scenario_id", "prior_round", "status", "attempts",
                "error", "seconds")
        rows = self.conn.execute(query + " ORDER BY run_key", args)
        return [dict(zip(cols, r, strict=True)) for r in rows]

    def results(
        self, phase: str, rounds: Iterable[int]
    ) -> list[tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]]:
        """(run, scenario record, options best-ranked first) for the finished runs."""
        wanted = sorted(set(rounds))
        if not wanted:
            return []
        marks = ",".join("?" for _ in wanted)
        rows = self.conn.execute(
            f"SELECT r.run_key, r.round, r.scenario_id, r.prior_round, s.record, s.timing "
            f"FROM runs r JOIN scenario_runs s ON s.run_key = r.run_key "
            f"WHERE r.phase=? AND r.status='done' AND r.round IN ({marks}) ORDER BY r.run_key",
            (phase, *wanted),
        ).fetchall()
        out = []
        for key, rnd, sid, prior_round, record, timing in rows:
            options = [
                json.loads(o[0])
                for o in self.conn.execute(
                    "SELECT record FROM options WHERE run_key=? ORDER BY rank", (key,)
                )
            ]
            run = {"run_key": key, "phase": phase, "round": rnd, "scenario_id": sid,
                   "prior_round": prior_round, "timing": json.loads(timing)}
            out.append((run, json.loads(record), options))
        return out


__all__ = ["MAX_ATTEMPTS", "Store", "run_key"]
