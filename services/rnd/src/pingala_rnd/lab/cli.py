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
