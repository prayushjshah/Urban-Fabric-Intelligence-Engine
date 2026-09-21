"""``pingala typology ...``: build, inspect and query the urban block typology dataset.

    pingala typology build [--area X ...] [--all] [--include-provisional] [--db PATH] [--force]
                           [--opengen/--no-opengen] [--out DIR]
    pingala typology profiles [--typology T] [--group all|climate|region] [--json]
    pingala typology query --context "hot humid, dense, residential" --k 3 [--budget 200]
    pingala typology render [--block ID ...]            # PNG sheets to docs/research/typology
    pingala typology export-kernel [--dest PATH]        # profile snapshot the kernel designs with
    pingala typology export-height-context --db COPY [--typology-dir DIR] [--out PATH]
                                                        # height vs features, street H/W

The Data Hub database is always opened read-only. Provisional areas are used with
``--include-provisional`` or in the R&D working mode
(``PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED``); records keep their true status.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, NoReturn

import typer

app = typer.Typer(
    help="Urban block typology dataset (plots, setbacks, gaps, coverage, block typologies).",
    no_args_is_help=True,
)


def _fail(message: str) -> NoReturn:
    typer.secho(message, fg=typer.colors.RED, err=True)
    raise typer.Exit(1)


def _settings() -> object | None:
    try:
        from pingala_common.config import get_settings

        return get_settings()
    except Exception:
        return None


def _root(out: Path | None) -> Path:
    from pingala_typology.store import default_root

    return out or default_root()


@app.command("build")
def build_cmd(
    area: Annotated[
        list[str] | None,
        typer.Option("--area", help="Area id, key or exact name (repeatable)"),
    ] = None,
    all_areas: Annotated[bool, typer.Option("--all", help="Every collected area")] = False,
    include_provisional: Annotated[
        bool, typer.Option("--include-provisional", help="Also use areas not yet validated")
    ] = False,
    db: Annotated[str | None, typer.Option(help="Data Hub database (opened read-only)")] = None,
    out: Annotated[Path | None, typer.Option(help="Dataset directory")] = None,
    force: Annotated[bool, typer.Option(help="Rebuild even when unchanged")] = False,
    opengen: Annotated[
        bool, typer.Option("--opengen/--no-opengen", help="Also (re)measure OpenGen v2 cities")
    ] = True,
    opengen_root: Annotated[Path | None, typer.Option(help="Urban OpenGen checkout")] = None,
    cept: Annotated[Path | None, typer.Option(help="CEPT case-study JSONL")] = None,
) -> None:
    """Extract blocks and plots from Data Hub areas (incremental) and rebuild the profiles."""
    import logging

    from pingala_typology.build import DEFAULT_OPENGEN_ROOT, AreaOutcome, build

    if not area and not all_areas:
        _fail("Choose --area X (repeatable) or --all.")
    logging.basicConfig(level=logging.WARNING)
    settings = _settings()
    database = db or (getattr(settings, "datahub_db_url", None) if settings else None)
    if not database:
        _fail("No Data Hub database: pass --db PATH.")
    storage_root = Path(getattr(settings, "data_root", "data")) if settings else Path("data")
    rnd = bool(getattr(settings, "pingala_rnd_treat_provisional_as_validated", False))
    provisional = include_provisional or rnd
    og_root = (opengen_root or DEFAULT_OPENGEN_ROOT) if opengen else None
    if og_root is not None and not og_root.exists():
        typer.echo(f"OpenGen data not found at {og_root}; skipping it.")
        og_root = None

    def show(a: AreaOutcome) -> None:
        note = f"  ({a.message})" if a.message else ""
        typer.echo(
            f"  {a.action:>9} {a.seconds:6.1f} s  {a.blocks:4d} blocks {a.plots:5d} plots"
            f"  {a.name}{note}"
        )

    root = _root(out)
    typer.echo(
        f"Typology dataset: {root}  (provisional areas {'used' if provisional else 'skipped'})"
    )
    report = build(
        root,
        database=database,
        storage_root=storage_root,
        area_ids=None if all_areas else area,
        include_provisional=provisional,
        force=force,
        opengen_root=og_root,
        cept_path=cept,
        progress=show,
    )
    typer.echo(f"Areas: {report.counts()}")
    if report.opengen:
        typer.echo("OpenGen: " + ", ".join(f"{k} {v}" for k, v in sorted(report.opengen.items())))
    typer.echo(
        f"{report.blocks} blocks, {report.plots} plots, {report.opengen_blocks} OpenGen blocks, "
        f"{report.cept_records} CEPT records, {report.profiles} profiles  timings {report.seconds}"
    )
    for p in report.cept_problems[:10]:
        typer.echo(f"  CEPT skipped: {p}")


@app.command("profiles")
def profiles_cmd(
    typology: Annotated[str | None, typer.Option(help="Only this typology")] = None,
    group: Annotated[str | None, typer.Option(help="all | climate | region")] = None,
    out: Annotated[Path | None, typer.Option(help="Dataset directory")] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Full JSON records")] = False,
) -> None:
    """List typology profiles (cards, or full JSON)."""
    from pingala_typology.query import load_profiles

    path = _root(out) / "profiles.jsonl"
    if not path.exists():
        _fail(f"No profiles at {path}; run `pingala typology build --all` first.")
    rows = load_profiles(path)
    rows = [
        p
        for p in rows
        if (typology is None or p["typology"] == typology)
        and (group is None or p["group"]["kind"] == group)
    ]
    for p in rows:
        typer.echo(json.dumps(p, ensure_ascii=False) if as_json else f"{p['id']}: {p['card']}")
    typer.echo(f"# {len(rows)} profiles")


@app.command("query")
def query_cmd(
    context: Annotated[str, typer.Option(help='Design context, e.g. "hot humid, dense"')] = "",
    k: Annotated[int, typer.Option(help="Maximum number of profiles")] = 3,
    budget: Annotated[int, typer.Option(help="Token budget for the cards")] = 200,
    out: Annotated[Path | None, typer.Option(help="Dataset directory")] = None,
    full: Annotated[bool, typer.Option(help="Also print the full profiles as JSON")] = False,
) -> None:
    """Best-matching typology profiles for a context, as compact prompt cards."""
    from pingala_typology.query import load_profiles, query

    path = _root(out) / "profiles.jsonl"
    if not path.exists():
        _fail(f"No profiles at {path}; run `pingala typology build --all` first.")
    result = query(load_profiles(path), context, k=k, budget_tokens=budget)
    c = result.context

    def show(values: frozenset[str]) -> str:
        return ",".join(sorted(values)) or "-"

    typer.echo(
        f"# climates={show(c.climates)} regions={show(c.regions)} "
        f"typologies={show(c.typologies)} tags={show(c.tags)} "
        f"cards={len(result.cards)} tokens~{result.tokens}"
    )
    typer.echo(result.text or "(no profile fits the budget)")
    if full:
        for h in result.hits:
            typer.echo(json.dumps(h.profile, ensure_ascii=False))


@app.command("render")
def render_cmd(
    block: Annotated[
        list[str] | None, typer.Option("--block", help="Block id (repeatable)")
    ] = None,
    out: Annotated[Path | None, typer.Option(help="Dataset directory")] = None,
    dest: Annotated[Path, typer.Option(help="PNG directory")] = Path("docs/research/typology"),
) -> None:
    """Draw blocks with plots, buildings and setbacks (small PNGs)."""
    from pingala_typology.render import render_blocks

    written = render_blocks(_root(out), block or [], dest)
    for p in written:
        typer.echo(str(p))


KERNEL_SNAPSHOT = Path("libs/kernel/src/pingala_kernel/data/typology_profiles.json")


@app.command("export-kernel")
def export_kernel_cmd(
    out: Annotated[Path | None, typer.Option(help="Dataset directory")] = None,
    dest: Annotated[Path, typer.Option(help="Snapshot JSON to write")] = KERNEL_SNAPSHOT,
) -> None:
    """Write the compact profile snapshot the geometry kernel designs with (commit it)."""
    from pingala_typology.profiles import kernel_snapshot, snapshot_json
    from pingala_typology.query import load_profiles

    root = _root(out)
    path = root / "profiles.jsonl"
    if not path.exists():
        _fail(f"No profiles at {path}; run `pingala typology build --all` first.")
    manifest_path = root / "manifest.json"
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    )
    snap = kernel_snapshot(load_profiles(path), manifest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(snapshot_json(snap), encoding="utf-8", newline="\n")
    typer.echo(f"{dest}: {sum(len(g) for g in snap['profiles'].values())} profiles")


HEIGHT_CONTEXT_SNAPSHOT = Path("libs/kernel/src/pingala_kernel/data/height_context.json")


@app.command("export-height-context")
def export_height_context_cmd(
    db: Annotated[str, typer.Option(help="Data Hub database COPY (opened read-only)")],
    typology_dir: Annotated[
        Path | None, typer.Option(help="Typology dataset directory (blocks.parquet)")
    ] = Path("D:/pingala-data/typology"),
    out: Annotated[Path, typer.Option(help="Snapshot JSON to write")] = HEIGHT_CONTEXT_SNAPSHOT,
    measured_only: Annotated[
        bool, typer.Option(help="Drop official interpolated heights (IGN BD TOPO estimates)")
    ] = False,
) -> None:
    """Height vs distance to water/parks/squares/transit and street H/W, from official heights."""
    import time

    from pingala_typology.height_context import PlaceResult, extract, snapshot_json

    def show(name: str, res: PlaceResult | None) -> None:
        if res is None:
            typer.echo(f"  skipped  {name}")
        else:
            typer.echo(f"  {res.measured:6d} buildings {len(res.street):6d} H/W  {name}")

    t0 = time.perf_counter()
    try:
        snap = extract(
            db,
            typology_dir if typology_dir is not None and typology_dir.exists() else None,
            measured_only=measured_only,
            progress=show,
        )
    except (ValueError, FileNotFoundError) as exc:
        _fail(str(exc))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(snapshot_json(snap), encoding="utf-8", newline="\n")
    typer.echo(
        f"{out}: {len(snap['places'])} places, {out.stat().st_size / 1024:.0f} KB, "
        f"{time.perf_counter() - t0:.0f} s"
    )
