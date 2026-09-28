"""``pingala rnd ...``: the internal R&D loop from the command line (imports stay lazy).

    pingala rnd prepare            # DB copy (read-only) -> R&D library + area bundles
    pingala rnd scenarios --n 500  # generate the scenarios (deterministic)
    pingala rnd run                # eval 0, then 4 x (train r, eval r); resumable
    pingala rnd memory             # vector dataset + index (D:/pingala-data/rnd/memory)
    pingala rnd report             # held-out scores per round, learned changes, worst cases
    pingala rnd query S0042 --k 5  # best past designs for a scenario's brief + site
    pingala rnd compare --baseline <archived runs.db>   # before/after of the held-out rounds
    pingala rnd status
    pingala rnd conformance build|oracle|run|compare|iterate   # docs/rnd/conformance-spec.md
    pingala rnd distil corpus|teach|train-reader|train-expect|fit|report   # distillation
    pingala rnd lab migrate|compact|stats|schema|sweep|benchmark  # the experiment laboratory
    pingala rnd gate --old <label> --new <label>                # the regression gate
    pingala rnd surrogate-corpus   # kernel runs -> the surrogate training corpus (resumable)
    pingala rnd surrogate-search   # held-out scenarios, plain search vs the surrogate stack
    pingala rnd rank dump|pairs|fit|report   # fit the option ranking (docs/research/ranking/)

Working mode: set ``PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED=true`` to use provisional Data Hub
areas as if validated (owner direction 2026-09-21). Review records are never changed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer

app = typer.Typer(help="Internal R&D: scenarios, judge, reinforcement, design memory.",
                  no_args_is_help=True)


def _conformance() -> typer.Typer:
    from pingala_rnd.conformance.cli import app as conformance_app

    return conformance_app


def _lab() -> typer.Typer:
    from pingala_rnd.lab.cli import app as lab_app

    return lab_app


app.add_typer(_conformance(), name="conformance",
              help="Conformance harness: 500 scenarios, checks, edits, Claude oracle, report.")
app.add_typer(_lab(), name="lab",
              help="Experiment records, the parameter sweep, the frozen benchmark, the gate.")


def _distil() -> typer.Typer:
    from pingala_rnd.distil.cli import app as distil_app

    return distil_app


app.add_typer(_distil(), name="distil",
              help="Distillation: teacher labels at scale, student models, parameter fitting.")


def _rank() -> typer.Typer:
    from pingala_rnd.rank.cli import app as rank_app

    return rank_app


app.add_typer(_rank(), name="rank",
              help="Option ranking: preference pairs from the teacher, fitted weights, report.")


def _workspace(root: Path | None, source: Path | None = None) -> Any:
    from pingala_common.config import get_settings

    from pingala_rnd.runner import Workspace

    return Workspace(root or get_settings().rnd_root, source)


RootOpt = Annotated[Path | None, typer.Option(help="R&D directory (default <data_root>/rnd)")]


@app.command()
def prepare(
    root: RootOpt = None,
    live_db: Annotated[Path | None, typer.Option(help="Live Data Hub SQLite (read-only)")] = None,
    refresh: Annotated[bool, typer.Option(help="Take a fresh copy of the database")] = False,
) -> None:
    """Copy the Data Hub database (read-only), build the R&D library and the area bundles."""
    from pingala_common.config import get_settings

    from pingala_rnd.areas import build_bundles, snapshot_database
    from pingala_rnd.library import build_library

    settings = get_settings()
    ws = _workspace(root)
    treat = settings.pingala_rnd_treat_provisional_as_validated
    if not treat:
        typer.secho(
            "PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED is off: only validated areas are used.",
            fg=typer.colors.YELLOW,
        )
    live = live_db or settings.data_root / "datahub.db"
    if refresh or not ws.database.is_file():
        snapshot_database(live, ws.database)
        typer.echo(f"Copied {live} -> {ws.database} (read-only source)")
    url = f"sqlite:///{ws.database.as_posix()}"
    outcomes = build_library(url, ws.library, settings.data_root,
                             treat_provisional_as_validated=treat)
    built = sum(1 for o in outcomes if o.action in ("built", "unchanged"))
    typer.echo(f"Library: {built} samples in {ws.library}")
    paths = build_bundles(url, ws.areas, settings.data_root, treat_provisional_as_validated=treat)
    typer.echo(f"Area bundles: {len(paths)} in {ws.areas}")
    if not paths:
        raise typer.Exit(2)


@app.command()
def scenarios(
    root: RootOpt = None,
    n: Annotated[int, typer.Option(help="Number of scenarios")] = 500,
    seed: Annotated[int | None, typer.Option(help="Master seed")] = None,
) -> None:
    """Generate the development scenarios (deterministic by master seed)."""
    from collections import Counter

    from pingala_rnd import scenarios as sc
    from pingala_rnd.areas import area_paths, load_area

    ws = _workspace(root)
    areas = [load_area(p) for p in area_paths(ws.areas)]
    items = sc.generate(areas, n, master_seed=seed or sc.MASTER_SEED)
    sc.save(items, ws.scenarios)
    typer.echo(f"{len(items)} scenarios -> {ws.scenarios}")
    typer.echo(f"  splits: {dict(Counter((s['split'], s['round']) for s in items))}")
    typer.echo(f"  cities: {len({s['city'] for s in items})}, code: "
               f"{dict(Counter(s['code']['pack'] for s in items))}, languages: "
               f"{dict(Counter(s['brief']['language'] for s in items))}")


@app.command()
def run(
    root: RootOpt = None,
    rounds: Annotated[int, typer.Option(help="Training rounds")] = 4,
    batch: Annotated[int, typer.Option(help="Scenarios per worker process")] = 25,
    only: Annotated[int | None, typer.Option(help="At most N scenarios per phase (smoke)")] = None,
    source: Annotated[Path | None, typer.Option(help="Inputs directory if not the root")] = None,
    workers: Annotated[int, typer.Option(help="Concurrent worker processes (1-3)")] = 1,
) -> None:
    """Run the schedule (eval 0, then train r / eval r); resumes from the checkpoint store."""
    from pingala_rnd.runner import run_all

    run_all(_workspace(root, source), rounds=rounds, batch=batch, only=only,
            workers=max(1, min(3, workers)))


@app.command()
def memory(root: RootOpt = None) -> None:
    """Write the vector dataset (parquet) and its cosine index."""
    from pingala_rnd import dataset
    from pingala_rnd import scenarios as sc
    from pingala_rnd.store import Store

    ws = _workspace(root)
    store = Store(ws.store)
    rows = dataset.option_rows(store, {s["id"]: s for s in sc.load(ws.scenarios)})
    store.close()
    meta = dataset.write(rows, ws.memory)
    typer.echo(f"{meta['rows']} option rows, {meta['training_scenarios']} training scenarios "
               f"-> {ws.memory}")


@app.command()
def report(
    root: RootOpt = None,
    examples: Annotated[Path | None, typer.Option(help="Write example PNGs here")] = None,
    source: Annotated[Path | None, typer.Option(help="Inputs directory if not the root")] = None,
) -> None:
    """Held-out scores per round, learned changes, worst cases (JSON + example renders)."""
    from pingala_rnd.report import build_report

    ws = _workspace(root, source)
    out = build_report(ws, examples_dir=examples)
    typer.echo(json.dumps(out["summary"], indent=2))


@app.command()
def compare(
    baseline: Annotated[Path, typer.Option(help="Archived checkpoint store (read-only)")],
    root: RootOpt = None,
    out: Annotated[Path | None, typer.Option(help="Write the comparison JSON here")] = None,
) -> None:
    """Before/after of the held-out rounds against an archived store (both opened read-only)."""
    from pingala_rnd.compare import compare as run_compare

    ws = _workspace(root)
    result = run_compare(baseline, ws.store, ws.scenarios)
    text = json.dumps(result, indent=2)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    typer.echo(text)


@app.command()
def query(
    scenario_id: Annotated[str, typer.Argument(help="Scenario whose brief + site to query")],
    root: RootOpt = None,
    k: Annotated[int, typer.Option(help="Past designs to return")] = 5,
) -> None:
    """The k best past designs (and their parameters) for a scenario's brief + site."""
    from pingala_rnd import scenarios as sc
    from pingala_rnd.areas import load_area
    from pingala_rnd.library import open_store
    from pingala_rnd.memory import DesignMemory, brief_vector, context_vector
    from pingala_rnd.pipeline import build_intent, build_site

    ws = _workspace(root)
    scenario = next(s for s in sc.load(ws.scenarios) if s["id"] == scenario_id)
    site = build_site(scenario, load_area(ws.areas / f"{scenario['area']['key']}.json"))
    intent = build_intent(scenario, site, open_store(ws.library))
    mem = DesignMemory.load(ws.memory)
    signals = intent["brief_reading"]["signals"]
    for hit in mem.best(brief_vector(signals), context_vector(site), k=k):
        typer.echo(json.dumps({"scenario": hit.scenario_id, "similarity": round(hit.similarity, 3),
                               "gated_total": hit.option["gated_total"],
                               "params": hit.option["params"]}))


@app.command()
def gate(
    old: Annotated[str, typer.Option(help="The run group of the old engine")],
    new: Annotated[str, typer.Option(help="The run group of the new engine")],
    store: Annotated[Path, typer.Option(help="Experiment store root")]
    = Path("D:/pingala-data/experiments"),
    conformance: Annotated[Path, typer.Option(help="Conformance workspace")]
    = Path("D:/pingala-data/rnd/conformance-10k"),
    benchmark: Annotated[Path | None, typer.Option(
        help="Frozen benchmark (default: <conformance>/benchmark/frozen-benchmark.json)")] = None,
    report_old: Annotated[Path | None, typer.Option(
        help="report.json of the old run, for the hard-check fidelity row")] = None,
    report_new: Annotated[Path | None, typer.Option(help="report.json of the new run")] = None,
    determinism_of: Annotated[str | None, typer.Option(
        help="A second run group of the NEW engine, to measure determinism against")] = None,
    fuzz_failures: Annotated[int | None, typer.Option(
        help="Property failures from the fuzz harness (omitted = not measured, never a pass)")]
    = None,
    out: Annotated[Path | None, typer.Option(help="Write the gate result JSON here")] = None,
    markdown: Annotated[Path | None, typer.Option(help="Also write the gate table as markdown")]
    = None,
) -> None:
    """Old versus new on the frozen benchmark, with the consultants' gate table.

    Exits non-zero when a row rejects the build. A wall-time rise is flagged, not rejected."""
    from pingala_rnd.conformance import build as cb
    from pingala_rnd.conformance.runner import Workspace
    from pingala_rnd.lab import benchmark as bm
    from pingala_rnd.lab import gate as gt
    from pingala_rnd.lab.records import ExperimentStore

    path = benchmark or conformance / "benchmark" / "frozen-benchmark.json"
    frozen = bm.load(path)
    ids = bm.brief_ids(frozen)
    ws = Workspace(conformance, conformance)
    scenarios = {s["id"]: s for s in cb.load(ws.scenarios) if s["id"] in set(ids)}
    with ExperimentStore(store) as st:
        before = gt.measure(st, old, scenario_ids=ids, scenarios=scenarios)
        after = gt.measure(st, new, scenario_ids=ids, scenarios=scenarios)
        determinism, differing = (gt.determinism_rate(st, new, determinism_of, ids)
                                  if determinism_of else (None, []))
    result = gt.evaluate(
        before, after,
        fidelity_old=gt.fidelity_from_report(_read_json(report_old)),
        fidelity_new=gt.fidelity_from_report(_read_json(report_new)),
        determinism=determinism, determinism_differing=differing, fuzz_failures=fuzz_failures,
    )
    result["benchmark"] = {"path": str(path.as_posix()), "hash": frozen["hash"],
                           "briefs": len(ids)}
    if out is not None:
        gt.save(result, out)
        typer.echo(f"gate -> {out}")
    if markdown is not None:
        markdown.parent.mkdir(parents=True, exist_ok=True)
        markdown.write_text(gt.markdown(result), encoding="utf-8", newline="\n")
        typer.echo(f"markdown -> {markdown}")
    typer.echo(gt.markdown(result))
    if result["decision"] == gt.REJECT:
        raise typer.Exit(1)


def _read_json(path: Path | None) -> dict[str, Any] | None:
    if path is None or not path.is_file():
        return None
    return dict(json.loads(path.read_text(encoding="utf-8")))


@app.command()
def status(root: RootOpt = None) -> None:
    """Run counts per phase, round and status."""
    from collections import Counter

    from pingala_rnd.store import Store

    ws = _workspace(root)
    store = Store(ws.store)
    counts = Counter((r["phase"], r["round"], r["status"]) for r in store.runs())
    store.close()
    for (phase, rnd, st), c in sorted(counts.items()):
        typer.echo(f"{phase:5} round {rnd}: {st:14} {c}")


__all__ = ["app"]


@app.command("surrogate-corpus")
def surrogate_corpus(
    root: Annotated[Path, typer.Option(help="Conformance directory (the scenario set)")] = Path(
        "D:/pingala-data/rnd/conformance-2026-09-22"
    ),
    source: Annotated[Path, typer.Option(help="R&D inputs: areas/ and library/")] = Path(
        "D:/pingala-data/rnd/data-era-2026-09-22"
    ),
    out: Annotated[Path, typer.Option(help="Corpus root (shards under <out>/<label>)")] = Path(
        "D:/pingala-data/surrogates/corpus"
    ),
    label: Annotated[str, typer.Option(help="Corpus label; use the kernel version")] = "",
    split: Annotated[str | None, typer.Option(help="train | heldout | all (default)")] = None,
    limit: Annotated[int | None, typer.Option(help="At most N scenarios")] = None,
    workers: Annotated[int, typer.Option(help="Worker processes (1-3)")] = 3,
    batch: Annotated[int, typer.Option(help="Scenarios per worker process")] = 3,
    passes: Annotated[int, typer.Option(help="Sweeps for the shards a crash cost")] = 8,
    n_gene: Annotated[int, typer.Option(help="Hypercube samples over the genes")] = 12,
    n_wide: Annotated[int, typer.Option(help="Sobol samples over the wider knob set")] = 16,
    n_perturb: Annotated[int, typer.Option(help="+/-5% and +/-10% perturbations (-1 = all)")] = 24,
) -> None:
    """Build the surrogate training corpus with the kernel: one shard per scenario, resumable."""
    from pingala_rnd.conformance import build as cb
    from pingala_rnd.surrogate import CORPUS_LABEL, PlanOptions, _setup_env, run_corpus

    _setup_env(source)
    path = root / "scenarios" / "conformance-scenarios.json"
    scenarios = cb.load(path)
    chosen = [s for s in scenarios if split in (None, "all") or s.get("split") == split]
    ids = [s["id"] for s in chosen][: limit or None]
    counts = run_corpus(
        path,
        source,
        out,
        ids,
        label=label or CORPUS_LABEL,
        workers=workers,
        batch=batch,
        passes=passes,
        options=PlanOptions(
            n_gene=n_gene, n_wide=n_wide, n_perturb=None if n_perturb < 0 else n_perturb
        ),
        log=typer.echo,
    )
    typer.echo(json.dumps(counts, indent=1))


@app.command("surrogate-search")
def surrogate_search(
    root: Annotated[Path, typer.Option(help="Conformance directory (the scenario set)")] = Path(
        "D:/pingala-data/rnd/conformance-2026-09-22"
    ),
    source: Annotated[Path, typer.Option(help="R&D inputs: areas/ and library/")] = Path(
        "D:/pingala-data/rnd/data-era-2026-09-22"
    ),
    bundle: Annotated[Path | None, typer.Option(help="Surrogate bundle directory")] = Path(
        "D:/pingala-data/surrogates/bundles/current"
    ),
    out: Annotated[Path, typer.Option(help="Where the records and summary go")] = Path(
        "D:/pingala-data/surrogates/search"
    ),
    split: Annotated[str, typer.Option(help="heldout (default) | train | all")] = "heldout",
    limit: Annotated[int, typer.Option(help="Scenarios to search")] = 12,
    candidates: Annotated[int, typer.Option(help="Candidates the stack proposes")] = 20_000,
    kernel_budget: Annotated[int, typer.Option(help="Kernel runs each arm may spend")] = 24,
    finalists: Annotated[int, typer.Option(help="Designs each arm returns")] = 8,
) -> None:
    """Search held-out scenarios twice, plain and through the stack, at equal kernel budget."""
    from pingala_rnd.conformance import build as cb
    from pingala_rnd.surrogate import _setup_env
    from pingala_rnd.surrogate_search import run

    _setup_env(source)
    scenarios = cb.load(root / "scenarios" / "conformance-scenarios.json")
    chosen = [s for s in scenarios if split == "all" or s.get("split") == split][:limit]
    summary = run(
        chosen,
        source=source,
        bundle_dir=bundle,
        out_dir=out,
        candidates=candidates,
        kernel_budget=kernel_budget,
        finalists=finalists,
        log=typer.echo,
    )
    typer.echo(json.dumps(summary, indent=1))
