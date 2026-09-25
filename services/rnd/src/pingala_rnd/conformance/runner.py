"""Scenario + edit through the software, sharded worker processes, resumable, crash retry once.

For each scenario (as the product does it, in process):

1. site: :func:`pingala_rnd.pipeline.build_site` (the site service's preparation and code pack);
2. intent: :func:`pingala_rnd.pipeline.build_intent` (rule brief reader, the data-driven builder
   with the R&D library, the brief text and the site; the scenario's mode; limits and conflicts);
3. options: the seeded NSGA-II (``pingala_generator.optimiser.Optimiser``, 8 options, 1
   improvement round, as ``pingala rnd run``); the **top** option (what the product shows first)
   and the **as briefed** option (the intent unchanged) are measured;
4. edit: the product's chat-edit route (:class:`.editpath.EditPath`; rules fallback, or the Claude
   Code CLI reader with ``--edit-reader claude``), then the options again on the edited intent
   (same seed).

Results: ``<root>/runs/<label>/<id>.json`` (one file per scenario; present = done). A worker
writes ``<id>.running`` first; a worker that finds one left behind by a crash reruns that scenario
once (logged) and marks it ``crashed`` after a second crash. The orchestrator
(:func:`run_label`) runs ``workers`` (1-3) disjoint shards and restarts dead workers.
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
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pingala_rnd.conformance import CONFORMANCE_VERSION

N_OPTIONS = 8
GENERATIONS = 1
RUNNER_VERSION = "conformance-runner/1.0.0"


@dataclass(frozen=True)
class Workspace:
    """``root``: the conformance directory (scenarios, runs, oracle, reports, logs); ``source``:
    the R&D inputs (area bundles and the R&D library built from the read-only Data Hub copy)."""

    root: Path
    source: Path

    @property
    def scenarios(self) -> Path:
        return self.root / "scenarios" / "conformance-scenarios.json"

    @property
    def areas(self) -> Path:
        return self.source / "areas"

    @property
    def library(self) -> Path:
        return self.source / "library"

    def runs(self, label: str) -> Path:
        return self.root / "runs" / label

    def variants(self, label: str) -> Path:
        return self.root / "variants" / label

    @property
    def oracle(self) -> Path:
        return self.root / "oracle"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def reports(self) -> Path:
        return self.root / "reports"


def shard_of(sid: str, shards: int) -> int:
    return zlib.crc32(sid.encode("utf-8")) % max(1, shards)


def _log(ws: Workspace, text: str) -> None:
    ws.logs.mkdir(parents=True, exist_ok=True)
    with (ws.logs / "runner.log").open("a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")


def _setup_env(ws: Workspace) -> None:
    os.environ.setdefault("LIBRARY_DIR", str(ws.library))
    os.environ.setdefault("PINGALA_DESIGN_MEMORY", "off")
    os.environ.setdefault("PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED", "true")


# ------------------------------------------------------------------------------ one scenario


def _surrogate_bundle() -> tuple[Any, Any] | None:
    """The surrogate bundle and failure predictor at ``PINGALA_SURROGATES``, or ``None``.

    Off unless the environment names a bundle, so every existing conformance label keeps measuring
    the same engine. A bundle trained on another kernel returns ``None`` here as well, because
    ``Bundle.usable`` refuses it — a stale surrogate must not quietly change what the harness
    measures.
    """
    root = os.environ.get("PINGALA_SURROGATES")
    if not root:
        return None
    try:
        import joblib
        from pingala_surrogate.bundle import Bundle

        directory = Path(root)
        bundle = Bundle.load(directory)
        if not bundle.usable():
            return None
        predictor = None
        if (directory / "failure.joblib").exists():
            predictor = joblib.load(directory / "failure.joblib")
            if predictor is not None and not predictor.usable():
                predictor = None
        return bundle, predictor
    except Exception:  # a missing or unreadable bundle means "no surrogates", never a crash
        return None


def options(intent: dict[str, Any], site: dict[str, Any], seed: int, n: int = N_OPTIONS
            ) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """(top option, as-briefed option) of the product's options study.

    With ``PINGALA_SURROGATES`` set to a usable bundle the study runs through the search stack
    (:class:`pingala_generator.search.SearchStack`) instead of NSGA-II alone, so the harness
    measures the learned layer end to end on the same scenarios, seeds and checks.
    """
    loaded = _surrogate_bundle()
    if loaded is None:
        from pingala_generator.optimiser import Optimiser

        ranked, variants = Optimiser(intent, site, n, int(seed), generations=GENERATIONS).run()
    else:
        ranked, variants = _stack_options(intent, site, int(seed), n, loaded)
    top = variants[ranked[0].variant_id or ""]
    briefed = next((v for v in variants.values()
                    if (v.get("option") or {}).get("label") == "As briefed"), None)
    return top, briefed


def _stack_options(
    intent: dict[str, Any], site: dict[str, Any], seed: int, n: int, loaded: tuple[Any, Any]
) -> tuple[list[Any], dict[str, Any]]:
    """The options study through the search stack, at the product's budget."""
    from pingala_generator.optimiser import realise
    from pingala_generator.scoring import objectives, score_option
    from pingala_generator.scoring.objectives import breathability, context_fit
    from pingala_generator.search import Budget, SearchStack

    bundle, predictor = loaded

    def build(candidate: Any) -> dict[str, Any]:
        return realise(
            intent, site, candidate.seed, candidate.genome, label=candidate.label,
            index=candidate.index, base_seed=seed, origin=candidate.origin,
        )

    def score(candidate: Any, variant: dict[str, Any]) -> None:
        score_option(variant, intent, site)
        candidate.scored = {
            "scores": variant["scores"],
            "open_space_score": variant["scores"].get("open_space"),
            "passed": variant["constraint_report"]["passed"],
            "violations": len(variant["constraint_report"]["violations"]),
            "context_fit": context_fit(variant),
            "breathability": breathability(variant),
            "ranking": (variant["metrics"].get("block_metrics") or {}).get("ranking"),
        }
        candidate.objectives = objectives(candidate.scored)

    stack = SearchStack(
        intent=intent, site=site, base_seed=seed, budget=Budget.product(finalists=n),
        bundle=bundle, predictor=predictor, study="conformance",
    )
    result = stack.run(build, score)
    return result.finalists, result.variants


def run_scenario(scenario: dict[str, Any], area: Any, store: Any, edit_path: Any, *,
                 n_options: int = N_OPTIONS, keep: Path | None = None) -> dict[str, Any]:
    from pingala_rnd.conformance.measure import intent_facts, measure_variant, site_caps
    from pingala_rnd.pipeline import build_intent, build_site

    t0 = time.perf_counter()
    seconds: dict[str, float] = {}
    site = build_site(scenario, area)
    intent = build_intent(scenario, site, store)
    seconds["intent"] = round(time.perf_counter() - t0, 2)
    t = time.perf_counter()
    top, briefed = options(intent, site, scenario["seed"], n_options)
    seconds["original"] = round(time.perf_counter() - t, 2)
    record: dict[str, Any] = {
        "id": scenario["id"],
        "status": "done",
        "site_caps": site_caps(site),
        "original": {
            "intent": intent_facts(intent),
            "top": measure_variant(top, intent),
            "briefed": measure_variant(briefed, intent) if briefed else None,
        },
    }
    if keep is not None:
        _keep(keep / f"{scenario['id']}-original.json.gz", top)
    t = time.perf_counter()
    edit = edit_path.apply(intent, site, scenario["edit"]["text"])
    part: dict[str, Any] = {k: v for k, v in edit.items() if k != "intent"}
    if edit["status"] in ("applied", "options_chosen"):
        child = edit["intent"]
        etop, ebriefed = options(child, site, scenario["seed"], n_options)
        part.update(intent=intent_facts(child), top=measure_variant(etop, child),
                    briefed=measure_variant(ebriefed, child) if ebriefed else None)
        if keep is not None:
            _keep(keep / f"{scenario['id']}-edit.json.gz", etop)
    seconds["edit"] = round(time.perf_counter() - t, 2)
    seconds["total"] = round(time.perf_counter() - t0, 2)
    record["edit"] = part
    record["seconds"] = seconds
    record["versions"] = versions(edit_path.reader_id)
    return record


def _keep(path: Path, variant: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(variant, fh, separators=(",", ":"))


def versions(edit_reader: str) -> dict[str, str]:
    from pingala_kernel import KERNEL_VERSION
    from pingala_schema import UPS_VERSION

    from pingala_rnd.conformance.checks import CHECKS_VERSION
    from pingala_rnd.pipeline import PIPELINE_VERSION

    return {"conformance": CONFORMANCE_VERSION, "runner": RUNNER_VERSION,
            "checks": CHECKS_VERSION, "pipeline": PIPELINE_VERSION, "kernel": KERNEL_VERSION,
            "schema": UPS_VERSION, "brief_reader": "rules:brief-reader-v1",
            "edit_reader": edit_reader}


# ------------------------------------------------------------------------------ edit readers


def make_edit_path(kind: str, ws: Workspace, env_file: Path | None, max_calls: int) -> Any:
    from pingala_rnd.conformance.editpath import EditPath

    if kind == "rules":
        return EditPath()
    from pingala_rnd.conformance.oracle import Ledger, claude_model

    model = claude_model(env_file, cache_dir=ws.oracle / "edit-reader-cache")
    ledger = Ledger(ws.oracle / "calls.jsonl", max_calls)

    async def reader(prompt: Any, *, cache: bool = True) -> Any:
        if not model._edit_cache_path(prompt).is_file():
            if not ledger.allow():
                model.last_fallback_reason = "quota"
                return None
            got = await model.read_edit(prompt, cache=cache)
            ledger.record("edit-reader", ok=got is not None,
                          reason=model.last_fallback_reason)
            return got
        return await model.read_edit(prompt, cache=cache)

    return EditPath(reader, model.model_id)


# ------------------------------------------------------------------------------ worker


def pending(ws: Workspace, label: str, ids: Sequence[str]) -> list[str]:
    out = ws.runs(label)
    return [sid for sid in ids if not (out / f"{sid}.json").is_file()]


def worker(ws: Workspace, label: str, ids: Sequence[str], shard: int, shards: int, *,
           edit_reader: str = "rules", env_file: Path | None = None, max_calls: int = 120,
           n_options: int = N_OPTIONS, keep_variants: bool = True, limit: int | None = None
           ) -> int:
    import faulthandler

    from pingala_rnd.conformance.build import area_loader, load
    from pingala_rnd.library import open_store

    _setup_env(ws)
    ws.logs.mkdir(parents=True, exist_ok=True)
    faults = (ws.logs / "faults.log").open("a", encoding="utf-8")
    faulthandler.enable(file=faults)
    out = ws.runs(label)
    out.mkdir(parents=True, exist_ok=True)
    todo = [sid for sid in pending(ws, label, ids) if shard_of(sid, shards) == shard][:limit]
    if not todo:
        return 0
    by_id = {s["id"]: s for s in load(ws.scenarios)}
    store = open_store(ws.library)
    areas = area_loader(ws.areas)
    edit_path = make_edit_path(edit_reader, ws, env_file, max_calls)
    keep = ws.variants(label) if keep_variants else None
    for sid in todo:
        marker = out / f"{sid}.running"
        attempts = 1
        if marker.is_file():
            try:
                attempts = int(marker.read_text("utf-8").strip() or "1") + 1
            except ValueError:
                attempts = 2
            if attempts > 2:
                _write(out / f"{sid}.json", {"id": sid, "status": "crashed",
                                             "error": "native crash twice (see faults.log)"})
                marker.unlink(missing_ok=True)
                _log(ws, f"{label}:{sid} crashed twice: skipped")
                continue
            _log(ws, f"{label}:{sid} rerun after a crash (attempt {attempts})")
        marker.write_text(str(attempts), encoding="utf-8")
        scenario = by_id[sid]
        try:
            record = run_scenario(scenario, areas(scenario["area"]["key"]), store, edit_path,
                                  n_options=n_options, keep=keep)
        except Exception as exc:  # a Python error is deterministic: record it, move on
            record = {"id": sid, "status": "error",
                      "error": f"{type(exc).__name__}: {exc}"[:500],
                      "trace": traceback.format_exc()[-1500:]}
            _log(ws, f"{label}:{sid} error {type(exc).__name__}: {str(exc)[:200]}")
        else:
            _log(ws, f"{label}:{sid} done {record['seconds']['total']:.1f}s "
                     f"edit {record['edit'].get('status')}")
        record["attempts"] = attempts
        _write(out / f"{sid}.json", record)
        marker.unlink(missing_ok=True)
    return 0


def _write(path: Path, record: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, default=str), encoding="utf-8")
    tmp.replace(path)


# ------------------------------------------------------------------------------ orchestrator


def run_label(ws: Workspace, label: str, ids: Sequence[str], *, workers: int = 3,
              edit_reader: str = "rules", env_file: Path | None = None, max_calls: int = 120,
              n_options: int = N_OPTIONS, keep_variants: bool = True, batch: int = 25,
              python: str | None = None) -> dict[str, int]:
    """Run ``ids`` under ``label`` with ``workers`` shard processes; restart dead workers."""
    ws.runs(label).mkdir(parents=True, exist_ok=True)
    ids_file = ws.runs(label) / "_ids.json"
    ids_file.write_text(json.dumps(list(ids)), encoding="utf-8")
    shards = max(1, min(3, workers))
    launches, max_launches = 0, 3 * len(ids) + 5
    while launches < max_launches:
        left = pending(ws, label, ids)
        if not left:
            break
        launches += 1
        procs = []
        for shard in sorted({shard_of(sid, shards) for sid in left}):
            cmd = [python or sys.executable, "-m", "pingala_rnd.conformance.runner", "worker",
                   "--root", str(ws.root), "--source", str(ws.source), "--label", label,
                   "--ids-file", str(ids_file), "--shard", str(shard), "--shards", str(shards),
                   "--edit-reader", edit_reader, "--max-calls", str(max_calls),
                   "--options", str(n_options), "--limit", str(batch)]
            if env_file is not None:
                cmd += ["--env-file", str(env_file)]
            if not keep_variants:
                cmd.append("--no-keep")
            procs.append((shard, subprocess.Popen(cmd)))
        for shard, proc in procs:
            code = proc.wait()
            if code != 0:
                _log(ws, f"worker exited {code} ({label}, shard {shard}/{shards}); restarting")
    counts: dict[str, int] = {}
    for sid in ids:
        path = ws.runs(label) / f"{sid}.json"
        status = json.loads(path.read_text("utf-8")).get("status") if path.is_file() else "pending"
        counts[status] = counts.get(status, 0) + 1
    return counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pingala_rnd.conformance.runner")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("worker")
    w.add_argument("--root", type=Path, required=True)
    w.add_argument("--source", type=Path, required=True)
    w.add_argument("--label", required=True)
    w.add_argument("--ids-file", type=Path, required=True)
    w.add_argument("--shard", type=int, default=0)
    w.add_argument("--shards", type=int, default=1)
    w.add_argument("--edit-reader", choices=("rules", "claude"), default="rules")
    w.add_argument("--env-file", type=Path, default=None)
    w.add_argument("--max-calls", type=int, default=120)
    w.add_argument("--options", type=int, default=N_OPTIONS)
    w.add_argument("--limit", type=int, default=None)
    w.add_argument("--no-keep", action="store_true")
    a = ap.parse_args(argv)
    ws = Workspace(a.root, a.source)
    ids = json.loads(a.ids_file.read_text("utf-8"))
    return worker(ws, a.label, ids, a.shard, a.shards, edit_reader=a.edit_reader,
                  env_file=a.env_file, max_calls=a.max_calls, n_options=a.options,
                  keep_variants=not a.no_keep, limit=a.limit)


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["N_OPTIONS", "Workspace", "options", "run_label", "run_scenario", "worker"]
