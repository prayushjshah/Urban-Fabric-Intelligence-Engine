"""Build the surrogate training corpus with the kernel: one shard per scenario, resumable.

The corpus is the laboratory notebook of the learned evaluation layer. For each conformance
scenario it builds the site and the intent exactly as the product does
(:mod:`pingala_rnd.pipeline`), then runs the kernel once per planned sample
(:mod:`pingala_surrogate.sampler`) and writes one Parquet shard
(:mod:`pingala_surrogate.corpus`).

Why this shape:

* **One process per scenario.** The workstation throws native access violations at random (GDAL and
  GEOS in one interpreter). A dead process costs one scenario; the orchestrator restarts it and the
  shard is rewritten from scratch.
* **A shard on disk means done.** Resuming is "skip the scenarios that already have a shard".
* **Site and intent are built once per scenario** (about 10 s) and the kernel then runs ~30 times
  on them (0.4-4 s each), so the setup cost is amortised.
* **Nothing is thrown away.** A sample whose kernel run raises is written with ``status`` set to
  ``kernel_error`` and the message: a crash on a parameter set is exactly what the failure
  predictor needs to learn.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import traceback
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CORPUS_LABEL = "kernel-0.9.0"
DEFAULT_ROOT = Path("D:/pingala-data/surrogates/corpus")


@dataclass(frozen=True)
class PlanOptions:
    n_gene: int = 10
    n_wide: int = 12
    n_perturb: int | None = 8
    master_seed: int = 0x5A19


def _setup_env(source: Path) -> None:
    os.environ.setdefault("LIBRARY_DIR", str(source / "library"))
    os.environ.setdefault("PINGALA_DESIGN_MEMORY", "off")
    os.environ.setdefault("PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED", "true")


def shard_path(root: Path, label: str, scenario_id: str) -> Path:
    return root / label / f"{scenario_id}.parquet"


# ------------------------------------------------------------------------------- one scenario


def build_shard(
    scenario: Mapping[str, Any],
    *,
    source: Path,
    root: Path,
    label: str = CORPUS_LABEL,
    options: PlanOptions | None = None,
) -> dict[str, Any]:
    """Run one scenario's whole sample plan and write its shard. Returns a small summary."""
    from pingala_generator.optimiser import active_genes, apply_genome
    from pingala_kernel import KERNEL_VERSION, generate
    from pingala_surrogate import corpus, features, sampler, targets

    from pingala_rnd.areas import load_area
    from pingala_rnd.library import open_store
    from pingala_rnd.pipeline import build_intent, build_site

    options = options or PlanOptions()
    sid = str(scenario["id"])
    started = time.perf_counter()
    area = load_area(source / "areas" / f"{scenario['area']['key']}.json")
    site = build_site(scenario, area)
    store = open_store(source / "library")
    intent = build_intent(scenario, site, store)
    mode = str(intent.get("mode") or "explore")
    site_half = features.site_features(site, mode=mode)
    gene_names = [g.name for g in active_genes(intent)]
    plan = sampler.plan(
        sid,
        gene_names,
        master_seed=options.master_seed,
        n_gene=options.n_gene,
        n_wide=options.n_wide,
        n_perturb=options.n_perturb,
    )
    split = str(scenario.get("split") or "train")
    rows: list[dict[str, Any]] = []
    errors = 0
    for sample in plan:
        child = _apply(intent, sample, apply_genome)
        row_features = features.feature_row(child, site, site_cache=site_half)
        t0 = time.perf_counter()
        try:
            variant = generate(child, site, sample.seed)
        except Exception as exc:  # a parameter set the kernel cannot build is data, not a stop
            errors += 1
            rows.append(
                corpus.row(
                    scenario_id=sid,
                    site_id=str(site["id"]),
                    split=split,
                    sample_kind=sample.family,
                    sample_index=sample.index,
                    seed=sample.seed,
                    label=label,
                    kernel_version=KERNEL_VERSION,
                    features=row_features,
                    status="kernel_error",
                    error=f"{type(exc).__name__}: {exc}"[:400],
                    wall_time_s=round(time.perf_counter() - t0, 4),
                )
            )
            continue
        rows.append(
            corpus.row(
                scenario_id=sid,
                site_id=str(site["id"]),
                split=split,
                sample_kind=sample.family,
                sample_index=sample.index,
                seed=sample.seed,
                label=label,
                kernel_version=KERNEL_VERSION,
                features=row_features,
                targets=targets.measure(variant),
                failures=targets.failures(variant, child),
                content_hash=str(variant.get("content_hash") or ""),
                fsi_goal=targets.fsi_goal(variant, child),
                wall_time_s=round(time.perf_counter() - t0, 4),
            )
        )
    path = shard_path(root, label, sid)
    corpus.write_shard(rows, path)
    return {
        "scenario_id": sid,
        "rows": len(rows),
        "kernel_errors": errors,
        "seconds": round(time.perf_counter() - started, 2),
        "shard": str(path),
    }


def _apply(intent: Mapping[str, Any], sample: Any, apply_genome: Any) -> dict[str, Any]:
    from pingala_surrogate import sampler

    if sample.family == "briefed":
        return dict(intent)
    if sample.family == "gene_lhs":
        child, _ = apply_genome(dict(intent), dict(sample.settings))
        return child
    if sample.family == "wide_sobol":
        return sampler.apply_knobs(dict(intent), sample.settings)
    return sampler.apply_perturbation(dict(intent), sample.settings)


# ------------------------------------------------------------------------------------- worker


def worker(argv: Sequence[str] | None = None) -> int:
    """``python -m pingala_rnd.surrogate --ids A,B,C``: build those scenarios' shards."""
    parser = argparse.ArgumentParser(description="Surrogate corpus worker (one process).")
    parser.add_argument("--scenarios", required=True, type=Path)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--label", default=CORPUS_LABEL)
    parser.add_argument("--ids", required=True)
    parser.add_argument("--n-gene", type=int, default=10)
    parser.add_argument("--n-wide", type=int, default=12)
    parser.add_argument("--n-perturb", type=int, default=8)
    args = parser.parse_args(list(argv) if argv is not None else None)
    _setup_env(args.source)
    from pingala_rnd.conformance import build as cb

    wanted = [x for x in args.ids.split(",") if x]
    scenarios = {s["id"]: s for s in cb.load(args.scenarios)}
    options = PlanOptions(
        n_gene=args.n_gene,
        n_wide=args.n_wide,
        n_perturb=None if args.n_perturb < 0 else args.n_perturb,
    )
    for sid in wanted:
        path = shard_path(args.root, args.label, sid)
        if path.exists():
            print(json.dumps({"scenario_id": sid, "skipped": "shard exists"}), flush=True)
            continue
        try:
            summary = build_shard(
                scenarios[sid], source=args.source, root=args.root,
                label=args.label, options=options,
            )
        except Exception:
            print(
                json.dumps({"scenario_id": sid, "failed": traceback.format_exc()[-600:]}),
                flush=True,
            )
            continue
        print(json.dumps(summary), flush=True)
    return 0


# ------------------------------------------------------------------------------- orchestrator


def run_corpus(
    scenarios_path: Path,
    source: Path,
    root: Path,
    ids: Sequence[str],
    *,
    label: str = CORPUS_LABEL,
    workers: int = 3,
    batch: int = 4,
    passes: int = 6,
    options: PlanOptions | None = None,
    log: Any = print,
) -> dict[str, int]:
    """Build shards for ``ids`` in ``workers`` processes, ``batch`` scenarios per process.

    The machine throws native access violations at random — about one per hundred kernel runs —
    so a worker dying is normal, not exceptional. Each finished scenario has already been written,
    so a death costs at most the scenario in progress; the run then sweeps again (``passes``) for
    whatever is still missing. Returns counts of shards present, built and missing.
    """
    options = options or PlanOptions()
    built = 0
    for attempt in range(1, passes + 1):
        todo = [sid for sid in ids if not shard_path(root, label, sid).exists()]
        if not todo:
            break
        log(f"pass {attempt}: {len(ids) - len(todo)} shards present, {len(todo)} to run")
        built += _one_pass(
            scenarios_path, source, root, todo, label, workers, batch, options, log
        )
    present = sum(1 for sid in ids if shard_path(root, label, sid).exists())
    return {"scenarios": len(ids), "built": built, "present": present,
            "missing": len(ids) - present}


def _one_pass(
    scenarios_path: Path,
    source: Path,
    root: Path,
    todo: Sequence[str],
    label: str,
    workers: int,
    batch: int,
    options: PlanOptions,
    log: Any,
) -> int:
    """One sweep over the scenarios still missing a shard. A crashed worker loses only the
    scenario it was in the middle of; the next pass picks that one up."""
    batches = [list(todo[i : i + batch]) for i in range(0, len(todo), batch)]
    running: list[tuple[subprocess.Popen[str], list[str]]] = []
    built = 0
    while batches or running:
        while batches and len(running) < max(1, workers):
            chunk = batches.pop(0)
            proc = subprocess.Popen(
                [
                    sys.executable, "-m", "pingala_rnd.surrogate",
                    "--scenarios", str(scenarios_path), "--source", str(source),
                    "--root", str(root), "--label", label, "--ids", ",".join(chunk),
                    "--n-gene", str(options.n_gene), "--n-wide", str(options.n_wide),
                    "--n-perturb", str(-1 if options.n_perturb is None else options.n_perturb),
                ],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                encoding="utf-8", errors="replace",
            )
            running.append((proc, chunk))
        time.sleep(0.5)
        for entry in list(running):
            proc, chunk = entry
            if proc.poll() is None:
                continue
            running.remove(entry)
            out = (proc.stdout.read() if proc.stdout else "") or ""
            for line in out.splitlines():
                if line.strip().startswith("{"):
                    log(line.strip())
            done = sum(1 for sid in chunk if shard_path(root, label, sid).exists())
            built += done
            if proc.returncode != 0:
                log(
                    f"worker exit {proc.returncode} on {','.join(chunk)} "
                    f"({done}/{len(chunk)} done)"
                )
    return built


if __name__ == "__main__":
    raise SystemExit(worker())

__all__ = [
    "CORPUS_LABEL",
    "DEFAULT_ROOT",
    "PlanOptions",
    "build_shard",
    "run_corpus",
    "shard_path",
    "worker",
]
