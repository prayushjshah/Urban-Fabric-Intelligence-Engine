"""Dump every option of a scenario's option study, so any ranking can be measured off-line.

One file per scenario, ``<root>/options/<label>/<id>.json.gz``, holding for each of the eight
options its objective scores, its weight units (how many the brief asked for), its compliance and
the delivered numbers the conformance checks read (:func:`~pingala_rnd.conformance.measure
.measure_variant`). The geometry is not kept: the ranking only ever reads these.

Resumable and sharded exactly like :mod:`pingala_rnd.conformance.runner` (a ``.running`` marker,
one rerun after a native crash, dead workers restarted), because this machine throws random access
violations.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import subprocess
import sys
import time
import traceback
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pingala_rnd.conformance.runner import (
    GENERATIONS,
    N_OPTIONS,
    RUNNER_VERSION,
    Workspace,
    _setup_env,
    shard_of,
)
from pingala_rnd.rank import RANK_VERSION

DUMP_VERSION = "rank-option-dump/1.0.0"


def options_dir(ws: Workspace, label: str) -> Path:
    return ws.root / "options" / label


def _option_row(candidate: Any, variant: dict[str, Any], intent: dict[str, Any], place: int
                ) -> dict[str, Any]:
    from pingala_rnd.conformance.measure import measure_variant

    ranking = ((variant.get("metrics") or {}).get("block_metrics") or {}).get("ranking") or {}
    weights = ranking.get("weights") or {}
    option = variant.get("option") or {}
    report = variant.get("constraint_report") or {}
    return {
        "variant_id": variant["id"],
        "place": place,  # position in the engine's gallery order (0 = shown first)
        "label": option.get("label"),
        "index": option.get("index"),
        "origin": option.get("origin"),
        "seed": str(candidate.seed),
        "passed": bool(report.get("passed")),
        "violations": len(report.get("violations") or []),
        "method": ranking.get("method"),
        "character_method": ranking.get("character_method"),
        "objectives": list(ranking.get("objectives") or []),
        "scores": {k: float(v) for k, v in (ranking.get("scores") or {}).items()},
        "overall": ranking.get("overall"),
        # the brief's asks, as units of weight: 0 where the brief was silent (source "default").
        # Independent of what the default unit is, so a dump made with fitted defaults is still
        # readable (the fit needs the asks, not the defaults).
        "ask_units": {
            k: 0.0 if w.get("source") == "default" else float(len(w.get("because") or []))
            for k, w in weights.items()
        },
        "weight_source": {k: w.get("source") for k, w in weights.items()},
        "units": {k: float(w.get("units") or 0.0) for k, w in weights.items()},
        "measured": measure_variant(variant, intent),
    }


def _study(intent: dict[str, Any], site: dict[str, Any], seed: int, n: int) -> dict[str, Any]:
    """One option study, with every option's ranking record (the search itself is weight-free)."""
    from pingala_generator.optimiser import Optimiser

    from pingala_rnd.conformance.measure import intent_facts

    ranked, variants = Optimiser(intent, site, n, int(seed), generations=GENERATIONS).run()
    rows = [
        _option_row(c, variants[c.variant_id or ""], intent, place)
        for place, c in enumerate(ranked)
    ]
    return {
        "intent": intent_facts(intent),
        "engine_top": rows[0]["variant_id"] if rows else None,
        "options": rows,
    }


def dump_scenario(scenario: dict[str, Any], area: Any, store: Any, edit_path: Any, *,
                  n_options: int = N_OPTIONS, with_edit: bool = False) -> dict[str, Any]:
    from pingala_rnd.conformance.measure import intent_facts, site_caps
    from pingala_rnd.conformance.runner import versions
    from pingala_rnd.pipeline import build_intent, build_site

    t0 = time.perf_counter()
    seconds: dict[str, float] = {}
    site = build_site(scenario, area)
    intent = build_intent(scenario, site, store)
    seconds["intent"] = round(time.perf_counter() - t0, 2)
    t = time.perf_counter()
    studies = {"original": _study(intent, site, scenario["seed"], n_options)}
    seconds["original"] = round(time.perf_counter() - t, 2)
    record: dict[str, Any] = {
        "id": scenario["id"],
        "status": "done",
        "split": scenario.get("split"),
        "tier": scenario.get("tier"),
        "mode": scenario.get("mode"),
        "edit_type": (scenario.get("edit") or {}).get("type"),
        "site_caps": site_caps(site),
        "n_options": n_options,
        "studies": studies,
    }
    if with_edit:
        t = time.perf_counter()
        edit = edit_path.apply(intent, site, scenario["edit"]["text"])
        part: dict[str, Any] = {k: v for k, v in edit.items() if k != "intent"}
        if edit["status"] in ("applied", "options_chosen"):
            child = edit["intent"]
            part.update(_study(child, site, scenario["seed"], n_options))
            part["intent"] = intent_facts(child)
        studies["edit"] = part
        seconds["edit"] = round(time.perf_counter() - t, 2)
    seconds["total"] = round(time.perf_counter() - t0, 2)
    record["seconds"] = seconds
    record["versions"] = {**versions(edit_path.reader_id), "rank": RANK_VERSION,
                          "dump": DUMP_VERSION, "runner": RUNNER_VERSION}
    return record


# ------------------------------------------------------------------------------ worker


def _write(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(record, fh, ensure_ascii=False, default=str, separators=(",", ":"))
    tmp.replace(path)


def read_dump(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return dict(json.load(fh))


def dumps(ws: Workspace, label: str, ids: Sequence[str] | None = None) -> dict[str, Path]:
    """The finished dumps of a label, by scenario id (in id order)."""
    out = options_dir(ws, label)
    wanted = set(ids) if ids is not None else None
    found = {}
    for path in sorted(out.glob("*.json.gz")):
        sid = path.name.split(".")[0]
        if wanted is None or sid in wanted:
            found[sid] = path
    return found


def pending(ws: Workspace, label: str, ids: Sequence[str]) -> list[str]:
    out = options_dir(ws, label)
    return [sid for sid in ids if not (out / f"{sid}.json.gz").is_file()]


def worker(ws: Workspace, label: str, ids: Sequence[str], shard: int, shards: int, *,
           n_options: int = N_OPTIONS, with_edit: bool = False, limit: int | None = None) -> int:
    import faulthandler

    from pingala_rnd.conformance.build import area_loader, load
    from pingala_rnd.conformance.runner import make_edit_path
    from pingala_rnd.library import open_store

    _setup_env(ws)
    ws.logs.mkdir(parents=True, exist_ok=True)
    faults = (ws.logs / "faults.log").open("a", encoding="utf-8")
    faulthandler.enable(file=faults)
    out = options_dir(ws, label)
    out.mkdir(parents=True, exist_ok=True)
    todo = [sid for sid in pending(ws, label, ids) if shard_of(sid, shards) == shard][:limit]
    if not todo:
        return 0
    by_id = {s["id"]: s for s in load(ws.scenarios)}
    store = open_store(ws.library)
    areas = area_loader(ws.areas)
    edit_path = make_edit_path("rules", ws, None, 0)
    for sid in todo:
        marker = out / f"{sid}.running"
        attempts = 1
        if marker.is_file():
            try:
                attempts = int(marker.read_text("utf-8").strip() or "1") + 1
            except ValueError:
                attempts = 2
            if attempts > 2:
                _write(out / f"{sid}.json.gz", {"id": sid, "status": "crashed",
                                                "error": "native crash twice (see faults.log)"})
                marker.unlink(missing_ok=True)
                _log(ws, f"{label}:{sid} crashed twice: skipped")
                continue
            _log(ws, f"{label}:{sid} rerun after a crash (attempt {attempts})")
        marker.write_text(str(attempts), encoding="utf-8")
        try:
            record = dump_scenario(by_id[sid], areas(by_id[sid]["area"]["key"]), store, edit_path,
                                   n_options=n_options, with_edit=with_edit)
        except Exception as exc:  # a Python error is deterministic: record it, move on
            record = {"id": sid, "status": "error", "error": f"{type(exc).__name__}: {exc}"[:500],
                      "trace": traceback.format_exc()[-1500:]}
            _log(ws, f"{label}:{sid} error {type(exc).__name__}: {str(exc)[:200]}")
        else:
            _log(ws, f"{label}:{sid} options {record['seconds']['total']:.1f}s")
        record["attempts"] = attempts
        _write(out / f"{sid}.json.gz", record)
        marker.unlink(missing_ok=True)
    return 0


def _log(ws: Workspace, text: str) -> None:
    ws.logs.mkdir(parents=True, exist_ok=True)
    with (ws.logs / "rank-dump.log").open("a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")


# ------------------------------------------------------------------------------ orchestrator


def run_label(ws: Workspace, label: str, ids: Sequence[str], *, workers: int = 3,
              n_options: int = N_OPTIONS, with_edit: bool = False, batch: int = 25,
              python: str | None = None, deadline_s: float | None = None,
              poll_s: float = 2.0) -> dict[str, int]:
    """Dump ``ids`` under ``label`` with one worker process per shard; restart dead workers.

    **No worker waits for another.** A conformance site can take 7 minutes where the median takes
    30 seconds, so a round that waits for every shard before starting the next one leaves most of
    the workers idle most of the time (measured while dumping this set: the first orchestrator did
    exactly that and lost about a third of its throughput). Each shard is restarted as soon as its
    own process ends, and the shards are disjoint, so there is nothing to synchronise.

    ``deadline_s`` stops launching new workers after that many seconds (the dump is resumable, so a
    run that stops early simply covers fewer scenarios and says so)."""
    options_dir(ws, label).mkdir(parents=True, exist_ok=True)
    ids_file = options_dir(ws, label) / "_ids.json"
    ids_file.write_text(json.dumps(list(ids)), encoding="utf-8")
    shards = max(1, min(8, workers))
    started = time.monotonic()
    launches, max_launches = 0, 3 * len(ids) + 5
    running: dict[int, subprocess.Popen[bytes]] = {}
    while launches < max_launches:
        over = deadline_s is not None and time.monotonic() - started > deadline_s
        left = pending(ws, label, ids)
        for shard, proc in list(running.items()):
            if proc.poll() is None:
                continue
            if proc.returncode != 0:
                _log(ws, f"worker exited {proc.returncode} ({label}, shard {shard}/{shards}); "
                         "restarting")
            del running[shard]
        if over and not running:
            _log(ws, f"{label}: deadline reached, stopping (resumable)")
            break
        for shard in sorted({shard_of(sid, shards) for sid in left}):
            if shard in running or over or launches >= max_launches:
                continue
            cmd = [python or sys.executable, "-m", "pingala_rnd.rank.dump", "worker",
                   "--root", str(ws.root), "--source", str(ws.source), "--label", label,
                   "--ids-file", str(ids_file), "--shard", str(shard), "--shards", str(shards),
                   "--options", str(n_options), "--limit", str(batch)]
            if with_edit:
                cmd.append("--with-edit")
            launches += 1
            running[shard] = subprocess.Popen(cmd, env=dict(os.environ))
        if not left and not running:
            break
        time.sleep(poll_s)  # also stops a worker that dies at once from spinning the loop
    counts: dict[str, int] = {}
    for path in dumps(ws, label, ids).values():
        status = str(read_dump(path).get("status"))
        counts[status] = counts.get(status, 0) + 1
    counts["pending"] = len(pending(ws, label, ids))
    return counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pingala_rnd.rank.dump")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("worker")
    w.add_argument("--root", type=Path, required=True)
    w.add_argument("--source", type=Path, required=True)
    w.add_argument("--label", required=True)
    w.add_argument("--ids-file", type=Path, required=True)
    w.add_argument("--shard", type=int, default=0)
    w.add_argument("--shards", type=int, default=1)
    w.add_argument("--options", type=int, default=N_OPTIONS)
    w.add_argument("--limit", type=int, default=None)
    w.add_argument("--with-edit", action="store_true")
    a = ap.parse_args(argv)
    ws = Workspace(a.root, a.source)
    ids = json.loads(a.ids_file.read_text("utf-8"))
    return worker(ws, a.label, ids, a.shard, a.shards, n_options=a.options,
                  with_edit=a.with_edit, limit=a.limit)


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["DUMP_VERSION", "dump_scenario", "dumps", "options_dir", "pending", "read_dump",
           "run_label", "worker"]
