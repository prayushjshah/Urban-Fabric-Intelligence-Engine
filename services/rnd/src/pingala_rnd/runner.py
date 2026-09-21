"""Resumable batch runner: one worker process at a time, each scenario atomic.

The schedule (``pingala rnd run``)::

    eval  round 0   held-out set, no priors                  (baseline)
    train round r   100 new training scenarios, priors from rounds < r
    eval  round r   held-out set again, priors from rounds <= r      (r = 1..4)

The orchestrator (:func:`run_phase`) starts ``python -m pingala_rnd.runner worker ...`` and waits;
when the worker dies (native crash) it starts a new one, which resumes from the checkpoint store.
A scenario that was running during two crashes is skipped and logged (``skipped_crash``).
With ``workers > 1`` a phase's scenarios are split into disjoint shards (:func:`shard_of`), one
worker process per shard at a time (keep it at 2-3 on unstable hardware).
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
import time
import traceback
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pingala_rnd.store import Store, run_key

log = logging.getLogger("pingala_rnd.runner")
ROUNDS = 4


@dataclass(frozen=True)
class Workspace:
    """R&D directory: inputs (DB copy, area bundles, library) under ``source`` (default ``root``);
    scenarios, checkpoints, memory, logs and reports under ``root``."""

    root: Path
    source: Path | None = None

    @property
    def inputs(self) -> Path:
        return self.source or self.root

    @property
    def database(self) -> Path:
        return self.inputs / "datahub-ro-copy.db"

    @property
    def areas(self) -> Path:
        return self.inputs / "areas"

    @property
    def library(self) -> Path:
        return self.inputs / "library"

    @property
    def scenarios(self) -> Path:
        return self.root / "scenarios" / "scenarios.jsonl"

    @property
    def store(self) -> Path:
        return self.root / "runs.db"

    @property
    def memory(self) -> Path:
        return self.root / "memory"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def reports(self) -> Path:
        return self.root / "reports"


def schedule(rounds: int = ROUNDS) -> list[tuple[str, int, int]]:
    """``(phase, round, prior_round)`` in order."""
    steps = [("eval", 0, 0)]
    for r in range(1, rounds + 1):
        steps += [("train", r, r - 1), ("eval", r, r)]
    return steps


def phase_ids(scenarios: list[dict[str, Any]], phase: str, round_: int) -> list[str]:
    if phase == "eval":
        return sorted(s["id"] for s in scenarios if s["split"] == "eval")
    return sorted(s["id"] for s in scenarios if s["split"] == "train" and s["round"] == round_)


def shard_of(scenario_id: str, shards: int) -> int:
    """Stable shard of a scenario (disjoint across the concurrent workers of one phase)."""
    return zlib.crc32(scenario_id.encode("utf-8")) % max(1, shards)


# ------------------------------------------------------------------------------ worker


def worker(
    ws: Workspace,
    phase: str,
    round_: int,
    prior_round: int,
    limit: int | None,
    shard: int = 0,
    shards: int = 1,
) -> int:
    import faulthandler

    from pingala_rnd import scenarios as sc
    from pingala_rnd.areas import load_area
    from pingala_rnd.library import open_store, realism_reference
    from pingala_rnd.pipeline import run_scenario
    from pingala_rnd.reinforce import fit

    ws.logs.mkdir(parents=True, exist_ok=True)
    faults = (ws.logs / "faults.log").open("a", encoding="utf-8")
    faulthandler.enable(file=faults)  # native crashes leave a Python stack here
    store = Store(ws.store)
    todo = [sid for sid in store.pending(phase, round_) if shard_of(sid, shards) == shard]
    if limit is not None:
        todo = todo[:limit]
    if not todo:
        return 0
    by_id = {s["id"]: s for s in sc.load(ws.scenarios)}
    knowledge = open_store(ws.library)
    reference = realism_reference(ws.library)
    model = fit(store, prior_round)
    areas: dict[str, Any] = {}
    log_path = ws.logs / "runner.log"
    ws.logs.mkdir(parents=True, exist_ok=True)
    for sid in todo:
        key = run_key(phase, round_, sid)
        if not store.begin(key):
            status = store.status(key)
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%H:%M:%S')} {key} not run: {status}\n")
            continue
        scenario = by_id[sid]
        try:
            area_key = scenario["area"]["key"]
            if area_key not in areas:
                areas[area_key] = load_area(ws.areas / f"{area_key}.json")
            run, _ = run_scenario(scenario, areas[area_key], knowledge, reference, model=model)
        except Exception as exc:  # a Python error is deterministic: record it, move on
            store.fail(key, f"{type(exc).__name__}: {exc}\n{traceback.format_exc()[-1500:]}")
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%H:%M:%S')} {key} failed: {type(exc).__name__}: {exc}\n")
            continue
        run.scenario_record["phase"], run.scenario_record["round"] = phase, round_
        run.scenario_record["prior_round"] = prior_round
        store.finish(key, run.scenario_record, run.options, run.seconds)
        best = max(o["judge"]["gated_total"] for o in run.options) if run.options else 0.0
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%H:%M:%S')} {key} done {run.seconds['total']:.1f}s "
                     f"best {best:.3f}\n")
    store.close()
    return 0


# ------------------------------------------------------------------------------ orchestrator


def run_phase(
    ws: Workspace,
    phase: str,
    round_: int,
    prior_round: int,
    ids: list[str],
    *,
    batch: int = 25,
    python: str | None = None,
    workers: int = 1,
) -> dict[str, int]:
    store = Store(ws.store)
    store.ensure(phase, round_, prior_round, ids)
    store.close()
    launches = 0
    max_launches = 3 * len(ids) + 5
    while launches < max_launches:
        store = Store(ws.store)
        remaining = store.pending(phase, round_)
        store.close()
        if not remaining:
            break
        launches += 1
        shards = max(1, workers)
        procs = []
        for shard in sorted({shard_of(sid, shards) for sid in remaining}):
            cmd = [
                python or sys.executable, "-m", "pingala_rnd.runner", "worker",
                "--root", str(ws.root), "--source", str(ws.inputs),
                "--phase", phase, "--round", str(round_),
                "--prior-round", str(prior_round), "--limit", str(batch),
                "--shard", str(shard), "--shards", str(shards),
            ]
            procs.append((shard, subprocess.Popen(cmd)))
        for shard, proc in procs:
            code = proc.wait()
            if code != 0:
                with (ws.logs / "runner.log").open("a", encoding="utf-8") as fh:
                    fh.write(f"{time.strftime('%H:%M:%S')} worker exited {code} "
                             f"({phase} round {round_}, shard {shard}/{shards}); restarting\n")
    store = Store(ws.store)
    counts: dict[str, int] = {}
    for r in store.runs(phase):
        if r["round"] == round_:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
    store.close()
    return counts


def run_all(
    ws: Workspace,
    rounds: int = ROUNDS,
    batch: int = 25,
    only: int | None = None,
    workers: int = 1,
) -> list[dict[str, Any]]:
    from pingala_rnd import scenarios as sc

    scenarios = sc.load(ws.scenarios)
    ws.logs.mkdir(parents=True, exist_ok=True)
    out = []
    for phase, round_, prior_round in schedule(rounds):
        ids = phase_ids(scenarios, phase, round_)[:only]
        t0 = time.perf_counter()
        counts = run_phase(ws, phase, round_, prior_round, ids, batch=batch, workers=workers)
        step = {"phase": phase, "round": round_, "prior_round": prior_round,
                "seconds": round(time.perf_counter() - t0, 1), "counts": counts}
        out.append(step)
        with (ws.logs / "schedule.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(step) + "\n")
        print(json.dumps(step), flush=True)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pingala_rnd.runner")
    sub = parser.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("worker")
    w.add_argument("--root", type=Path, required=True)
    w.add_argument("--source", type=Path, default=None)
    w.add_argument("--phase", choices=("train", "eval"), required=True)
    w.add_argument("--round", type=int, required=True)
    w.add_argument("--prior-round", type=int, required=True)
    w.add_argument("--limit", type=int, default=None)
    w.add_argument("--shard", type=int, default=0)
    w.add_argument("--shards", type=int, default=1)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    ws = Workspace(args.root, args.source)
    return worker(
        ws, args.phase, args.round, args.prior_round, args.limit, args.shard, args.shards
    )


if __name__ == "__main__":
    raise SystemExit(main())
