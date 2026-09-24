"""``pingala rnd lab ...``: the experiment record store, the sweep, the benchmark and the gate.

    pingala rnd lab migrate            # the 900 R&D runs, 7,200 memory rows, conformance runs
    pingala rnd lab compact            # JSONL shards -> Parquet parts + the SQLite index
    pingala rnd lab stats              # rows by source, status, kernel version, failure class
    pingala rnd lab schema             # where the Parquet lives and what its columns are

Default store: ``D:/pingala-data/experiments`` (outside the repository). The store is written by
appending JSONL, so a native crash costs at most the record in flight; ``compact`` is idempotent.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer

from pingala_rnd.lab import DEFAULT_EXPERIMENTS_ROOT

app = typer.Typer(
    help="Experiment records, the parameter sweep, the frozen benchmark and the regression gate.",
    no_args_is_help=True,
)

DEFAULT_ROOT = Path(DEFAULT_EXPERIMENTS_ROOT)
DEFAULT_RND = Path("D:/pingala-data/rnd/data-era-2026-09-22")
DEFAULT_CONFORMANCE = Path("D:/pingala-data/rnd/conformance-2026-09-22")

StoreOpt = Annotated[Path, typer.Option("--store", help="Experiment store root")]


def _store(root: Path) -> Any:
    from pingala_rnd.lab.records import ExperimentStore

    return ExperimentStore(root)


@app.command()
def migrate(
    store: StoreOpt = DEFAULT_ROOT,
    rnd: Annotated[Path, typer.Option(help="R&D workspace (runs.db, memory/, scenarios/)")]
    = DEFAULT_RND,
    conformance: Annotated[Path, typer.Option(help="Conformance workspace")] = DEFAULT_CONFORMANCE,
    labels: Annotated[str | None, typer.Option(help="Conformance run labels (comma separated)")]
    = None,
    runs: bool = True,
    memory: bool = True,
    conformance_runs: bool = True,
    compact: Annotated[bool, typer.Option(help="Compact to Parquet afterwards")] = True,
) -> None:
    """Migrate what already exists into the record store (sources are opened read-only)."""
    from pingala_rnd.lab.migrate import (
        migrate_conformance,
        migrate_design_memory,
        migrate_rnd_runs,
    )

    st = _store(store)
    out: dict[str, Any] = {}
    if runs:
        out["rnd_runs"] = migrate_rnd_runs(
            st, rnd / "runs.db", scenarios=rnd / "scenarios" / "scenarios.jsonl"
        )
        typer.echo(json.dumps(out["rnd_runs"]))
    if memory:
        out["design_memory"] = migrate_design_memory(st, rnd / "memory")
        typer.echo(json.dumps(out["design_memory"]))
    if conformance_runs:
        chosen = [x.strip() for x in labels.split(",")] if labels else None
        out["conformance"] = migrate_conformance(st, conformance, labels=chosen)
        typer.echo(json.dumps(out["conformance"]))
    if compact:
        out["compact"] = st.compact()
        typer.echo(json.dumps({"compacted_rows": out["compact"]["rows"],
                               "total": out["compact"]["total"]}))
    st.close()


@app.command()
def compact(
    store: StoreOpt = DEFAULT_ROOT,
    run_group: Annotated[str | None, typer.Option(help="Only this run group")] = None,
    force: Annotated[bool, typer.Option(help="Rewrite every shard")] = False,
) -> None:
    """Turn the JSONL shards into Parquet parts and index them in SQLite."""
    st = _store(store)
    result = st.compact(run_group, force=force)
    typer.echo(json.dumps({"shards": len(result["shards"]), "rows": result["rows"],
                           "total": result["total"]}, indent=1))
    st.close()


@app.command()
def stats(store: StoreOpt = DEFAULT_ROOT) -> None:
    """Rows by source, status, run group, kernel version and failure class."""
    st = _store(store)
    typer.echo(json.dumps(st.write_manifest(), indent=1))
    st.close()


@app.command("sweep-plan")
def sweep_plan(
    sweep_root: Annotated[Path, typer.Option(help="Sweep workspace (plan + checkpoints)")]
    = Path("D:/pingala-data/rnd/sweep-10k"),
    conformance: Annotated[Path, typer.Option(help="Conformance workspace (sites and briefs)")]
    = DEFAULT_CONFORMANCE,
    n_space: Annotated[int, typer.Option(help="Space-filling samples")] = 6000,
    bases: Annotated[int, typer.Option(help="Base designs to perturb")] = 125,
    deltas: Annotated[str, typer.Option(help="Perturbation sizes (fractions)")] = "0.05,0.10",
    method: Annotated[str, typer.Option(help="lhs | halton")] = "lhs",
    tiers: Annotated[str, typer.Option(
        help="Brief tiers the sweep draws sites from. site_only briefs leave every parameter "
             "free to move; a brief that states a number or a feel word makes that parameter "
             "the user's, and the sweep never moves a user parameter")] = "site_only,place",
    benchmark: Annotated[Path | None, typer.Option(
        help="Frozen benchmark JSON whose scenarios are excluded")] = None,
) -> None:
    """Write the deterministic sweep plan (a Latin hypercube plus one-factor perturbations)."""
    from pingala_rnd.conformance import build as cb
    from pingala_rnd.conformance.runner import Workspace
    from pingala_rnd.lab import sweep as sw
    from pingala_rnd.lab.sweeprun import SweepSpace

    ws = Workspace(conformance, conformance)
    scenarios = cb.load(ws.scenarios)
    wanted_tiers = {x.strip() for x in tiers.split(",") if x.strip()}
    pool = [s for s in scenarios if s["tier"] in wanted_tiers] if wanted_tiers else scenarios
    if len(pool) < 20:
        pool = scenarios
    exclude: list[str] = []
    if benchmark is not None and benchmark.is_file():
        frozen = json.loads(benchmark.read_text(encoding="utf-8"))
        exclude = [str(b["scenario_id"]) for b in frozen.get("briefs") or []]
    items = sw.plan(pool, n_space=n_space, bases=bases, method=method,
                    deltas=[float(x) for x in deltas.split(",") if x.strip()],
                    exclude=exclude)
    space = SweepSpace(sweep_root)
    digest = sw.save(items, space.plan)
    typer.echo(f"{len(items)} sweep items -> {space.plan} (sha256 {digest[:16]})")
    typer.echo(json.dumps({**sw.describe(items), "sha256": digest, "tiers": sorted(wanted_tiers),
                           "pool": len(pool)}, indent=1))


@app.command("sweep-run")
def sweep_run(
    sweep_root: Annotated[Path, typer.Option(help="Sweep workspace")]
    = Path("D:/pingala-data/rnd/sweep-10k"),
    store: StoreOpt = DEFAULT_ROOT,
    conformance: Annotated[Path, typer.Option(help="Conformance workspace")] = DEFAULT_CONFORMANCE,
    source: Annotated[Path, typer.Option(help="R&D inputs: areas/ and library/")] = DEFAULT_RND,
    run_group: Annotated[str, typer.Option(help="Record run group")] = "sweep-10k",
    workers: Annotated[int, typer.Option(help="Worker processes (1-6)")] = 3,
    batch: Annotated[int, typer.Option(help="Items per worker process")] = 40,
    timeout: Annotated[float, typer.Option(help="Seconds without progress before a restart")]
    = 600.0,
    limit: Annotated[int | None, typer.Option(help="At most N items (smoke run)")] = None,
    compact: Annotated[bool, typer.Option(help="Compact to Parquet at the end")] = True,
) -> None:
    """Run the sweep under the crash-proof supervisor; resumable, one process per batch."""
    from pingala_rnd.lab import sweep as sw
    from pingala_rnd.lab.supervisor import Supervisor, python_exe
    from pingala_rnd.lab.sweeprun import SweepSpace, shard_key

    space = SweepSpace(sweep_root)
    items = sw.load(space.plan)
    keys = {str(i["id"]): shard_key(i) for i in items}
    ids = [str(i["id"]) for i in items]
    if limit:
        # keep a base design together with its perturbations even in a smoke run
        chosen: list[str] = []
        for item_id in ids:
            if len(chosen) >= limit and keys[item_id] not in {keys[c] for c in chosen}:
                break
            chosen.append(item_id)
        ids = chosen
    space.ids_file.parent.mkdir(parents=True, exist_ok=True)
    space.ids_file.write_text(json.dumps(ids), encoding="utf-8")
    dataset_version = sw.stable_seed("dataset", source.name, conformance.name)

    def argv(shard: int, shards: int, size: int) -> list[str]:
        return [python_exe(), "-m", "pingala_rnd.lab.sweeprun", "worker",
                "--sweep-root", str(sweep_root), "--store", str(store),
                "--source", str(source), "--conformance", str(conformance),
                "--run-group", run_group, "--shard", str(shard), "--shards", str(shards),
                "--limit", str(size), "--ids-file", str(space.ids_file),
                "--dataset-version", f"sweep:{dataset_version:x}"]

    supervisor = Supervisor(
        state_dir=space.root, label=run_group, ids=ids, argv=argv,
        completed=space.completed, running_items=space.running_items,
        shard_key=lambda i: keys.get(i, i),
        workers=workers, batch=batch, timeout_s=timeout, log=typer.echo,
    )
    result = supervisor.run()
    typer.echo(json.dumps({k: v for k, v in result.items() if k != "crash_log"},
                          indent=1))
    if compact:
        from pingala_rnd.lab.records import ExperimentStore

        with ExperimentStore(store) as st:
            st.compact(run_group)
            typer.echo(json.dumps({"rows_in_store": st.count(),
                                   "sweep_rows": st.count(source="sweep"),
                                   "by_status": st.counts_by("status", source="sweep"),
                                   "by_failure": st.counts_by("failure_class", source="sweep")},
                                  indent=1))


@app.command()
def schema(store: StoreOpt = DEFAULT_ROOT) -> None:
    """Where the training Parquet is and what its columns mean (for the surrogate trainer)."""
    from pingala_rnd.lab.records import (
        COLUMNS,
        GEOMETRY_METRICS,
        PARAM_POINTERS,
        RECORD_VERSION,
        columns_digest,
    )

    st = _store(store)
    typer.echo(json.dumps({
        "record_version": RECORD_VERSION,
        "columns_digest": columns_digest(),
        "store": str(Path(store).as_posix()),
        "parquet_glob": str((Path(store) / "parquet" / "*" / "*.parquet").as_posix()),
        "sqlite": str((Path(store) / "experiments.db").as_posix()),
        "postgres_ddl": str((Path(store) / "schema" / "postgres.sql").as_posix()),
        "columns": len(COLUMNS),
        "parameter_columns": len(PARAM_POINTERS),
        "outcome_columns": list(GEOMETRY_METRICS),
        "rows": st.count(),
    }, indent=1))
    st.close()


__all__ = ["app"]
