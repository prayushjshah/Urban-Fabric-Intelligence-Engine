"""``pingala`` command line (T009).

Implemented: ``db migrate``, ``db check``, ``serve``, ``preview``, ``auth dev-token``,
``golden run`` (delegates to ``benchmarks.runner.golden``), ``ingest`` (OSM tile -> analysed
library sample), ``library list`` and ``library report``. Placeholders say plainly what is not
built yet and exit with code 2: ``seed``, ``analyses``, ``bench``.
Feature 002: ``data queue add|seed|list|pause``,
``data run --lane on_demand|background|all [--max-areas N]``, ``data status``.
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from pingala_common.config import MODULES, get_settings, reset_settings

app = typer.Typer(help="Pingala 1 developer and operations commands.", no_args_is_help=True)
db_app = typer.Typer(help="Database migrations.", no_args_is_help=True)
golden_app = typer.Typer(help="Golden-site regression suite.", no_args_is_help=True)
bench_app = typer.Typer(help="Gate benchmarks.", no_args_is_help=True)
auth_app = typer.Typer(help="Authentication helpers (development only).", no_args_is_help=True)
library_app = typer.Typer(help="The analysed city library (local).", no_args_is_help=True)
app.add_typer(db_app, name="db")
app.add_typer(golden_app, name="golden")
app.add_typer(bench_app, name="bench")
app.add_typer(auth_app, name="auth")
app.add_typer(library_app, name="library")

NOT_IMPLEMENTED_EXIT = 2


def _fail(message: str, code: int = 1) -> NoReturn:
    typer.secho(message, fg=typer.colors.RED, err=True)
    raise typer.Exit(code)


def _not_implemented(what: str, task: str) -> NoReturn:
    typer.secho(
        f"'{what}' is not implemented yet "
        f"(planned in {task}, specs/001-urban-fabric-engine/tasks.md).",
        fg=typer.colors.YELLOW,
        err=True,
    )
    raise typer.Exit(NOT_IMPLEMENTED_EXIT)


def _redact(url: str) -> str:
    try:
        from sqlalchemy.engine import make_url

        return make_url(url).render_as_string(hide_password=True)
    except Exception:
        return "<database url>"


# ---------------------------------------------------------------------------------------------
# db


@db_app.command("migrate")
def db_migrate(
    revision: Annotated[str, typer.Option(help="Target revision")] = "head",
    database_url: Annotated[str | None, typer.Option(help="Override DATABASE_URL")] = None,
) -> None:
    """Apply gateway database migrations (Alembic)."""
    url = database_url or get_settings().database_url
    try:
        from pingala_gateway.db.migrate import check_connection, upgrade
    except ImportError:
        _fail("The gateway package is not installed. Run `uv sync --all-packages` first.")
    reason = check_connection(url)
    if reason is not None:
        _fail(
            f"Can't reach the database at {_redact(url)}.\n"
            "Start it with `docker compose -f infra/dev/docker-compose.yml up -d`, or point "
            "DATABASE_URL at a reachable database (for local work without Docker: "
            "DATABASE_URL=sqlite+aiosqlite:///data/cache/pingala-dev.db).\n"
            f"Details: {reason}"
        )
    upgrade(url, revision)
    typer.secho(f"Database at {_redact(url)} is at revision '{revision}'.", fg=typer.colors.GREEN)


@db_app.command("check")
def db_check(database_url: Annotated[str | None, typer.Option()] = None) -> None:
    """Check that the database is reachable."""
    url = database_url or get_settings().database_url
    from pingala_gateway.db.migrate import check_connection

    reason = check_connection(url)
    if reason:
        _fail(f"Can't reach the database at {_redact(url)}: {reason}")
    typer.echo(f"Database at {_redact(url)} is reachable.")


# ---------------------------------------------------------------------------------------------
# serve


@app.command()
def serve(
    host: Annotated[str, typer.Option()] = "127.0.0.1",
    port: Annotated[int, typer.Option()] = 8000,
    reload: Annotated[bool, typer.Option(help="Reload on code changes")] = False,
) -> None:
    """Run the public API gateway (routes to module mocks listed in PINGALA_MOCKS)."""
    try:
        import uvicorn
    except ImportError:
        _fail("uvicorn is not installed. Run `uv sync --all-packages` first.")
    settings = get_settings()
    typer.echo(
        f"Gateway on http://{host}:{port}/v1  env={settings.pingala_env}  "
        f"mocks={settings.pingala_mocks}  dev_auth={settings.dev_auth_enabled}"
    )
    uvicorn.run("pingala_gateway.app:create_app", factory=True, host=host, port=port, reload=reload)


# ---------------------------------------------------------------------------------------------
# preview

#: Safe single-machine defaults for ``pingala preview``; anything already set in the environment
#: (or ``.env``) wins.
PREVIEW_DEFAULTS: dict[str, str] = {
    "PINGALA_ENV": "dev",
    "DEV_AUTH": "true",
    "DATABASE_URL": "sqlite+aiosqlite:///data/cache/preview.db",
    # Knowledge is real: the precedent library in LIBRARY_DIR (reloaded when it is rebuilt).
    "PINGALA_MOCKS": "ingest,fabric,perception",
    "KNOWLEDGE_URL": "inprocess",
    "INTENT_URL": "inprocess",
    "SITE_URL": "inprocess",
    "GENERATOR_URL": "inprocess",
    "DATAHUB_URL": "inprocess",
    "CORS_ORIGINS": ",".join(
        f"http://{host}:{port}"
        for port in (5391, 5173, 4391)
        for host in ("localhost", "127.0.0.1")
    ),
}

PLAIN_NAMES = {
    "ingest": "Public data download",
    "fabric": "Street-pattern analysis",
    "perception": "Street-view perception",
    "knowledge": "City library search (Explore cities)",
    "intent": "Brief reading and precedents",
    "site": "Site boundary and building rules (Mumbai DCPR 2034)",
    "generator": "Design generation (own geometry kernel)",
    "datahub": "Local city data on demand (OpenStreetMap, Overture; provisional until checked)",
}


def _env_file_value(key: str) -> str | None:
    """A value from ``.env`` in the working directory (pydantic reads it too; we must not override
    it with a preview default)."""
    path = Path(".env")
    if not path.is_file():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        name, sep, value = line.strip().partition("=")
        if sep and name.strip().upper() == key:
            return value.strip().strip("'\"")
    return None


def apply_preview_defaults() -> dict[str, str]:
    """Set preview defaults for unset variables; returns the ones applied."""
    applied: dict[str, str] = {}
    for key, value in PREVIEW_DEFAULTS.items():
        if os.environ.get(key) or _env_file_value(key):
            continue
        os.environ[key] = value
        applied[key] = value
    url = os.environ.get("DATABASE_URL", "")
    if url.startswith("sqlite:///"):  # the gateway needs the async SQLite driver
        os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///" + url.removeprefix("sqlite:///")
    reset_settings()
    return applied


def preview_banner(host: str, port: int) -> str:
    settings = get_settings()
    real, sample = [], []
    for module in MODULES:
        if settings.uses_mock(module):
            sample.append(PLAIN_NAMES[module])
        elif settings.module_url(module):
            where = "in this process" if settings.module_url(module) == "inprocess" else "remote"
            real.append(f"{PLAIN_NAMES[module]} ({where})")
        else:
            sample.append(f"{PLAIN_NAMES[module]} (not configured)")
    reader = (
        f"local model at {settings.local_llm_url}"
        if settings.local_llm_url
        else "rule-based (set LOCAL_LLM_URL to use a self-hosted model)"
    )
    lines = [
        "",
        "Pingala 1 preview",
        f"  API        http://{host}:{port}/v1   (health: http://{host}:{port}/healthz)",
        "  Web app    npm run -w apps/web dev:live   then open http://localhost:5391",
        f"  Database   {_redact(settings.database_url)}",
        "",
        "  Real engines:",
        *(f"    - {name}" for name in real),
        "  Sample data (not real yet):",
        *(f"    - {name}" for name in sample or ["none"]),
        f"  Brief reader: {reader}",
        "  Sign-in: development sign-in only (DEV_AUTH). Never expose this server publicly.",
        "  Try it with samples/mumbai-demo-site.geojson (a fictitious site).",
        "",
    ]
    return "\n".join(lines)


@app.command()
def preview(
    host: Annotated[str, typer.Option(help="Keep 127.0.0.1: dev sign-in is enabled")] = "127.0.0.1",
    port: Annotated[int, typer.Option()] = 8000,
) -> None:
    """Run the whole product locally on real engines (site, brief reading, generation) with SQLite
    and development sign-in. Run from the repository root."""
    try:
        import uvicorn
        from pingala_gateway.db.migrate import check_connection, upgrade
    except ImportError:
        _fail("The gateway package is not installed. Run `uv sync --all-packages` first.")
    apply_preview_defaults()
    settings = get_settings()
    if settings.is_production:
        _fail("`pingala preview` is for local use only. Unset PINGALA_ENV=production.")
    reason = check_connection(settings.database_url)
    if reason is not None:
        _fail(f"Can't open the preview database at {_redact(settings.database_url)}: {reason}")
    upgrade(settings.database_url)
    typer.secho(preview_banner(host, port), fg=typer.colors.GREEN)
    uvicorn.run("pingala_gateway.app:create_app", factory=True, host=host, port=port)


@app.command()
def watchdog(
    host: Annotated[str, typer.Option(help="Keep 127.0.0.1: dev sign-in is enabled")] = "127.0.0.1",
    port: Annotated[int, typer.Option()] = 8000,
    interval: Annotated[float, typer.Option(help="Seconds between health checks")] = 3.0,
    unhealthy_checks: Annotated[
        int, typer.Option(help="Health checks in a row that may fail before a restart")
    ] = 3,
    max_restarts: Annotated[
        int, typer.Option(help="Give up after this many restarts (0 = never give up)")
    ] = 0,
) -> None:
    """Run the preview API under a supervisor: if the server process dies, start it again.

    Use this instead of `pingala preview` wherever the machine (or the host) can kill the process:
    the API comes back by itself, the web app retries the request it was waiting on, and every
    restart is printed with its reason. Design generation is already isolated in its own child
    process, so a fault in the geometry kernel never reaches the server.
    """
    from pingala_common.watchdog import Watchdog

    dog = Watchdog(
        host=host,
        port=port,
        interval_s=interval,
        unhealthy_checks=unhealthy_checks,
        max_restarts=max_restarts,
    )
    raise typer.Exit(dog.run())


# ---------------------------------------------------------------------------------------------
# auth


@auth_app.command("dev-token")
def dev_token(
    email: Annotated[str, typer.Option()],
    org: Annotated[str, typer.Option()] = "Dev Studio",
    role: Annotated[str, typer.Option(help="owner | editor | viewer")] = "owner",
) -> None:
    """Print a signed development token (requires DEV_AUTH=true outside production)."""
    from pingala_gateway.auth.tokens import issue_dev_token

    from pingala_common.errors import PingalaError

    try:
        typer.echo(issue_dev_token(get_settings(), email=email, org=org, role=role))
    except PingalaError as exc:
        _fail(exc.message)


# ---------------------------------------------------------------------------------------------
# golden / bench / placeholders


@golden_app.command(
    "run", context_settings={"allow_extra_args": True, "ignore_unknown_options": True}
)
def golden_run(ctx: typer.Context) -> None:
    """Run the golden-site suite (extra arguments go to benchmarks/runner/golden.py)."""
    root = str(Path.cwd())
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        module = importlib.import_module("benchmarks.runner.golden")
    except ModuleNotFoundError:
        _not_implemented(
            "golden run (benchmarks/runner/golden.py not found; run from repo root)", "T051"
        )
    main = getattr(module, "main", None)
    if main is None:
        _not_implemented("golden run (benchmarks.runner.golden has no main())", "T051")
    raise typer.Exit(int(main(list(ctx.args)) or 0))


@bench_app.command("list")
def bench_list() -> None:
    """List gate benchmarks and whether a runner exists."""
    for name, task in (
        ("golden-sites", "T051"),
        ("briefs-300", "T052"),
        ("queries-200", "T052"),
        ("perception-500", "T052"),
        ("codepack-20", "T052"),
        ("hand-measured-20", "T052"),
    ):
        present = Path("benchmarks", name).is_dir()
        typer.echo(f"{name:18} data dir {'present' if present else 'missing'}  runner: {task}")


@bench_app.command("run")
def bench_run(name: Annotated[str, typer.Argument()]) -> None:
    """Run one gate benchmark."""
    if name == "golden-sites":
        typer.echo("Use `pingala golden run`.")
        raise typer.Exit(0)
    _not_implemented(f"bench run {name}", "T052 and the owning module's gate tasks")


@app.command()
def seed() -> None:
    """Load the seed precedent library and golden sites."""
    _not_implemented("seed", "T049")


@app.command()
def ingest(
    bbox: Annotated[str, typer.Option(help="min_lon,min_lat,max_lon,max_lat (WGS84 degrees)")],
    name: Annotated[
        str | None,
        typer.Option(
            help='Display name, e.g. "Pune — Kasba Peth" (default: curated name for --key)'
        ),
    ] = None,
    key: Annotated[
        str | None, typer.Option(help="Short tile key (default: from the name), e.g. pune-kasba")
    ] = None,
    tags: Annotated[
        str | None, typer.Option(help="Extra style tags, comma separated (e.g. grid,arcade)")
    ] = None,
    city: Annotated[str | None, typer.Option(help="City (if the key is not curated)")] = None,
    country: Annotated[str | None, typer.Option(help="ISO country code, e.g. IN")] = None,
    region: Annotated[str | None, typer.Option(help="Library region, e.g. south_asia")] = None,
    climate: Annotated[str | None, typer.Option(help="Köppen climate code, e.g. Aw")] = None,
    refresh: Annotated[bool, typer.Option(help="Download again even if cached")] = False,
    report: Annotated[bool, typer.Option(help="Regenerate the library report afterwards")] = True,
) -> None:
    """Download OpenStreetMap data for a small tile, measure it and add it to the library.

    Runs acquire -> normalise -> analyse -> index. Re-running the same key and bbox reuses the
    download cache and updates the same sample (no duplicates).
    """
    try:
        from pingala_ingest.adapters import Tile, slugify
        from pingala_ingest.pipeline import IngestRequest, run_ingest
        from pingala_ingest.report import write_report
    except ImportError:
        _fail("The ingest package is not installed. Run `uv sync --all-packages` first.")

    from pingala_common.errors import PingalaError

    settings = get_settings()
    try:
        if not key and not name:
            _fail("Give the tile a --key (for example pune-kasba) or a --name.")
        tile = Tile.parse(key or slugify(name or ""), bbox)
        request = IngestRequest(
            name=name or "",
            tile=tile,
            tags=[t.strip() for t in (tags or "").split(",") if t.strip()],
            city=city,
            country=country,
            region=region,
            climate_zone=climate,
            refresh=refresh,
        )
        typer.echo(f"{name or tile.key}  ({tile.key}, {tile.area_km2:.2f} km2)")
        result = run_ingest(
            request,
            settings,
            progress=lambda n, of, label: typer.echo(f"  [{n}/{of}] {label}"),
        )
    except PingalaError as exc:
        details = f"{chr(10)}Details: {exc.detail}" if exc.detail else ""
        _fail(exc.message + details)
    run = result.run
    counts, cov = run["counts"], run["coverage"]
    typer.secho(f"Added to the library as {result.sample['id']}", fg=typer.colors.GREEN)
    paths = counts["streets_all"] - counts["streets_analysis"]
    typer.echo(
        f"  streets {counts['streets_analysis']} (+{paths} paths)  "
        f"buildings {counts['buildings']}  blocks {counts['blocks_interior']} whole"
    )
    typer.echo(
        f"  heights tagged {cov['height_pct']:.0%}  widths measured "
        f"{cov['width_measured_length_pct']:.0%} of street length"
    )
    for h in run["headline_metrics"]:
        mark = "~" if h["estimated"] else " "
        typer.echo(f"  {mark} {h['label']:<28} {h['value']:>10.2f} {h['unit']}")
    typer.echo(
        f"  {run['requests_made']} download(s), {run['cache_hits']} from cache, "
        f"{run['timings_s']['total']:.1f} s; {len(result.sample['datasets'])} licence records "
        "(ODbL-1.0, © OpenStreetMap contributors)"
    )
    if report:
        out = Path(settings.reports_dir) / "library.html"
        path = write_report(Path(settings.library_dir), out)
        typer.echo(f"  Report: {path}")


@library_app.command("list")
def library_list() -> None:
    """Precedent library counts by origin and data status, then the analysed samples."""
    settings = get_settings()
    library_dir = Path(settings.library_dir)
    try:
        from pingala_datahub.precedents import library_summary
    except ImportError:
        _fail("The Data Hub is not installed. Run `uv sync --all-packages --all-extras` first.")
    summary = library_summary(library_dir)
    c = summary["counts"]
    typer.echo(f"Precedent library ({library_dir}): {c['searchable_total']} searchable samples")
    typer.echo(f"  Data Hub, verified (validated data)   {c['datahub_verified']:>4}")
    typer.echo(f"  Data Hub, provisional (preview only)  {c['datahub_provisional']:>4}")
    typer.echo(f"  Analysed OSM tiles (pingala ingest)   {c['analysed_osm_tiles']:>4}")
    typer.echo(
        f"  Seed, synthetic placeholders          {c['seed_synthetic']:>4}"
        f"  ({c['seed_superseded']} replaced by analysed samples)"
    )
    typer.echo(
        "  Form vectors of analysed samples are measured; every feel vector is still a "
        "synthetic-seed placeholder (M3 perception not run)."
    )
    for row in summary["samples"]:
        typer.echo(
            f"{row['key']:44} {row['sample_id']}  {row['origin']:8} {row['data_status']:11} "
            f"{row['name']}  (form: {row['form']}, feel: {row['feel']})"
        )


@library_app.command("build")
def library_build(
    include_provisional: Annotated[
        bool,
        typer.Option(
            "--include-provisional",
            help="Also index areas no validator has checked yet (internal preview; every such "
            "sample is labelled '(provisional data)').",
        ),
    ] = False,
    area: Annotated[
        str | None, typer.Option(help="One area: its id or part of its name, e.g. 'Jordaan'")
    ] = None,
    force: Annotated[bool, typer.Option(help="Rebuild even when nothing changed")] = False,
) -> None:
    """Turn Data Hub areas into analysed precedent samples (validated areas only by default).

    Reads the Data Hub database (DATA_ROOT / DATAHUB_DATABASE_URL) without changing it and writes
    samples to LIBRARY_DIR. Idempotent: unchanged areas are skipped."""
    import time

    try:
        from pingala_datahub.db import Database
        from pingala_datahub.precedents import sync_library
    except ImportError:
        _fail("The Data Hub is not installed. Run `uv sync --all-packages --all-extras` first.")
    settings = get_settings()
    db = Database(settings.datahub_db_url)
    library_dir = Path(settings.library_dir)
    typer.echo(
        f"Building precedents from {_redact(settings.datahub_db_url)} into {library_dir} "
        + ("(validated + PROVISIONAL preview)" if include_provisional else "(validated only)")
    )
    started = time.perf_counter()

    def show(o: object) -> None:
        r = o.to_json()  # type: ignore[attr-defined]
        status = r["data_status"] or "-"
        typer.echo(
            f"  {r['action']:>9}  {status:<11} {r['seconds']:>6.1f} s  {r['name']}"
            + (f"  ({r['message']})" if r["action"] in ("skipped", "failed") else "")
        )

    try:
        with db.session() as s:
            outcomes = sync_library(
                s,
                library_dir=library_dir,
                storage_root=Path(settings.data_root),
                include_provisional=include_provisional,
                area=area,
                force=force,
                progress=show,
            )
    finally:
        db.engine.dispose()
    if area and not outcomes:
        _fail(f"No background area matches {area!r}.")
    tally: dict[str, int] = {}
    for o in outcomes:
        tally[o.action] = tally.get(o.action, 0) + 1
    summary = ", ".join(f"{k} {v}" for k, v in sorted(tally.items())) or "nothing to do"
    typer.secho(
        f"{summary} in {time.perf_counter() - started:.1f} s. "
        "Restart services that search precedents to load the new library.",
        fg=typer.colors.RED if tally.get("failed") else typer.colors.GREEN,
    )


@library_app.command("reindex")
def library_reindex(
    force: Annotated[bool, typer.Option(help="Re-analyse every sample")] = False,
) -> None:
    """Re-run the analyses on stored layers when the analysis registry moved on (no network)."""
    try:
        from pingala_ingest.pipeline import reindex_library
    except ImportError:
        _fail("The ingest package is not installed. Run `uv sync --all-packages` first.")
    keys = reindex_library(get_settings(), force=force)
    typer.echo(f"Re-indexed {len(keys)} sample(s)" + (f": {', '.join(keys)}" if keys else "."))


@library_app.command("report")
def library_report(
    out: Annotated[Path | None, typer.Option(help="Output HTML file")] = None,
) -> None:
    """Write a self-contained HTML report of the analysed library (data/reports/library.html)."""
    try:
        from pingala_ingest.report import write_report
    except ImportError:
        _fail("The ingest package is not installed. Run `uv sync --all-packages` first.")
    settings = get_settings()
    path = write_report(
        Path(settings.library_dir), out or Path(settings.reports_dir) / "library.html"
    )
    typer.secho(f"Report written to {path}", fg=typer.colors.GREEN)


@app.command()
def analyses() -> None:
    """List or back-fill analyses."""
    _not_implemented("analyses", "T045 and M2 back-fill tasks")


# ---------------------------------------------------------------------------------------------
# data (feature 002, T053): the Data Hub background queue from the command line

data_app = typer.Typer(
    help="Local city data: background queue and collection runs.", no_args_is_help=True
)
data_queue_app = typer.Typer(help="The background collection queue.", no_args_is_help=True)
data_app.add_typer(data_queue_app, name="queue")
app.add_typer(data_app, name="data")


def _hub() -> object:
    """The Data Hub state (database, queue, worker) for this environment's settings."""
    try:
        from pingala_datahub.app import create_app
    except ImportError:
        _fail("The Data Hub is not installed. Run `uv sync --all-packages --all-extras` first.")
    return create_app(get_settings()).state.datahub


def _org(org: str | None) -> str:
    return org or get_settings().datahub_background_org


@data_queue_app.command("add")
def data_queue_add(
    name: Annotated[str, typer.Option(help='Area name, e.g. "Mumbai - Dadar (G/North ward)"')],
    bbox: Annotated[
        str | None, typer.Option(help="min_lon,min_lat,max_lon,max_lat (WGS84 degrees)")
    ] = None,
    cells: Annotated[str | None, typer.Option(help="Grid cell keys, comma separated")] = None,
    priority: Annotated[int, typer.Option(help="Higher runs first")] = 0,
    region: Annotated[str, typer.Option(help="Quota region, e.g. south_asia")] = "unassigned",
    tags: Annotated[str | None, typer.Option(help="Comma separated tags")] = None,
    org: Annotated[str | None, typer.Option(help="Owning organisation (validators)")] = None,
) -> None:
    """Queue an area for background collection (idempotent: the same cells give the same area)."""
    from pingala_datahub.app import parse_bbox
    from pingala_datahub.cells import Cell, cells_for_bbox

    from pingala_common.errors import PingalaError

    try:
        if cells:
            keys = sorted({Cell.from_key(k.strip()).key for k in cells.split(",") if k.strip()})
            box = None
        elif bbox:
            box = parse_bbox(bbox)
            keys = [c.key for c in cells_for_bbox(*box)]
        else:
            _fail("Give the area as --bbox or --cells.")
    except (PingalaError, ValueError) as exc:
        _fail(getattr(exc, "message", str(exc)))
    hub = _hub()
    request, created = hub.queue.submit(  # type: ignore[attr-defined]
        cells=keys,
        lane="background",
        org_id=_org(org),
        name=name,
        priority=priority,
        meta={
            "bbox": list(box) if box else None,
            "region": region,
            "tags": [t.strip() for t in (tags or "").split(",") if t.strip()],
        },
    )
    verb = "Queued" if created else "Already queued"
    typer.secho(f"{verb}: {name} ({len(keys)} cells) area {request.area_id}", fg=typer.colors.GREEN)


@data_queue_app.command("seed")
def data_queue_seed(
    limit: Annotated[int | None, typer.Option(help="Only the first N priority areas")] = None,
    file: Annotated[Path | None, typer.Option(help="Priority file (YAML)")] = None,
    org: Annotated[str | None, typer.Option(help="Owning organisation (validators)")] = None,
) -> None:
    """Queue the priority areas (services/datahub/queue/priority-areas.yaml)."""
    from pingala_datahub.worker import PRIORITY_FILE, load_priority_file, seed_queue

    hub = _hub()
    priority = load_priority_file(file or PRIORITY_FILE)
    for row in seed_queue(hub.queue, _org(org), priority, limit=limit):  # type: ignore[attr-defined]
        mark = "+" if row["created"] else "="
        typer.echo(f"  {mark} {row['name']}  area {row['area_id']}")


@data_queue_app.command("list")
def data_queue_list(
    lane: Annotated[str | None, typer.Option(help="on_demand | background")] = None,
    org: Annotated[str | None, typer.Option(help="Organisation (default: all)")] = None,
) -> None:
    """Queue entries with progress and failures, then regional quota coverage."""
    from pingala_datahub.app import latest_requests, queue_item_view
    from pingala_datahub.models import Area
    from pingala_datahub.worker import is_lane_paused, region_coverage
    from sqlalchemy import select

    hub = _hub()
    with hub.db.session() as s:  # type: ignore[attr-defined]
        query = select(Area).order_by(Area.priority.desc(), Area.created_at)
        if lane:
            query = query.where(Area.origin == lane)
        if org:
            query = query.where(Area.org_id == org)
        areas = list(s.execute(query).scalars())
        requests = latest_requests(s, [a.id for a in areas])
        if not areas:
            typer.echo("The queue is empty. Add areas with `pingala data queue add` or `seed`.")
        for area in areas:
            item = queue_item_view(area, requests.get(area.id))
            progress = item["progress"]
            typer.echo(
                f"{item['status']:>11}  {progress['done']:>2}/{progress['of']:<2} "
                f"p{item['priority']:<4} {item['lane']:<10} {item['region'] or '-':<14} "
                f"{item['name']}"
            )
            for failure in item["failures"]:
                typer.echo(
                    f"             ! {failure['layer']}/{failure['source_id']}: "
                    f"{failure['message']}"
                )
        paused = is_lane_paused(s, "background")
        typer.echo(f"Background lane: {'paused' if paused else 'running when started'}")
        for row in region_coverage(s, org, hub.quotas):  # type: ignore[attr-defined]
            typer.echo(
                f"  {row['region']:<15} collected {row['collected']:>3}/{row['areas']:<3} "
                f"share {row['collected_share']:.0%} (quota {row['quota_share']:.0%})"
            )


@data_queue_app.command("pause")
def data_queue_pause(
    area: Annotated[
        str | None, typer.Option(help="Pause one area (default: the whole lane)")
    ] = None,
    lane: Annotated[str, typer.Option(help="Lane to pause")] = "background",
    resume: Annotated[bool, typer.Option("--resume", help="Resume instead of pausing")] = False,
    reason: Annotated[str, typer.Option(help="Why (audited)")] = "",
) -> None:
    """Pause (or --resume) the background lane or a single area. Paused work is kept."""
    from pingala_datahub import audit
    from pingala_datahub.models import Area
    from pingala_datahub.worker import set_lane_paused

    hub = _hub()
    with hub.db.session() as s:  # type: ignore[attr-defined]
        if area:
            row = s.get(Area, area)
            if row is None:
                _fail(f"No queue area {area}.")
            before = bool((row.meta or {}).get("paused"))
            row.meta = {**(row.meta or {}), "paused": not resume}
            audit.record(
                s,
                actor_id="cli",
                org_id=row.org_id,
                action="setting_change",
                entity="queue",
                entity_id=row.id,
                before={"paused": before},
                after={"paused": not resume},
                reason=reason or None,
            )
            typer.echo(f"{'Resumed' if resume else 'Paused'} {row.name}.")
        else:
            set_lane_paused(s, lane, not resume, actor_id="cli", reason=reason)
            typer.echo(f"{'Resumed' if resume else 'Paused'} the {lane} lane.")


@data_app.command("run")
def data_run(
    lane: Annotated[str, typer.Option(help="on_demand | background | all")] = "all",
    max_areas: Annotated[
        int | None, typer.Option("--max-areas", help="Stop after N areas finish")
    ] = None,
    forever: Annotated[bool, typer.Option(help="Keep polling for new work")] = False,
) -> None:
    """Collect queued areas now (on-demand work always first; background yields to it)."""
    import logging

    from pingala_datahub.worker import Worker

    if lane not in ("on_demand", "background", "all"):
        _fail("Choose --lane on_demand, background or all.")
    logging.basicConfig(level=logging.WARNING)
    hub = _hub()
    lanes = ["on_demand", "background"] if lane == "all" else [lane]
    worker: Worker = hub.queue.worker  # type: ignore[attr-defined]

    def show(record: object) -> None:
        r = record.to_json()  # type: ignore[attr-defined]
        typer.echo(f"  {r['status']:>9}  {r['seconds']:>7.1f} s  {r['lane']:<10} {r['name']}")

    records = worker.run(lanes, max_areas=max_areas, idle_exit=not forever, on_record=show)
    finished = [r for r in records if r.status not in ("preempted", "deferred")]
    total = sum(r.seconds for r in finished)
    typer.secho(f"{len(finished)} area(s) collected in {total:.1f} s", fg=typer.colors.GREEN)


@data_app.command("status")
def data_status(
    org: Annotated[str | None, typer.Option(help="Organisation (default: all)")] = None,
) -> None:
    """Queue counts per lane and status, areas waiting for review, library versions."""
    from pingala_datahub.models import Area, AreaVersion, CollectionRequest, LibraryVersion
    from pingala_datahub.worker import is_lane_paused
    from sqlalchemy import func, select

    hub = _hub()
    with hub.db.session() as s:  # type: ignore[attr-defined]
        query = (
            select(CollectionRequest.lane, CollectionRequest.status, func.count())
            .join(Area, Area.id == CollectionRequest.area_id)
            .group_by(CollectionRequest.lane, CollectionRequest.status)
        )
        if org:
            query = query.where(Area.org_id == org)
        rows = s.execute(query).all()
        for name in ("on_demand", "background"):
            counts = {status: n for lane_name, status, n in rows if lane_name == name}
            paused = " (paused)" if is_lane_paused(s, name) else ""
            summary = ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "empty"
            typer.echo(f"{name}{paused}: {summary}")
        review = select(func.count(AreaVersion.id)).where(
            AreaVersion.status.in_(("open", "awaiting_reviews"))
        )
        typer.echo(f"Areas waiting for review: {s.execute(review).scalar_one()}")
        typer.echo(
            f"Library versions: {s.execute(select(func.count(LibraryVersion.id))).scalar_one()}"
        )


# ---------------------------------------------------------------------------------------------
# methods: the computational urban-design methods catalogue (libs/methods)

methods_app = typer.Typer(
    help="Catalogue of city-building methods (network, plots, use, massing, open space).",
    no_args_is_help=True,
)
app.add_typer(methods_app, name="methods")


def _methods() -> object:
    try:
        import pingala_methods
    except ImportError:
        _fail("The methods catalogue is not installed. Run `uv sync --all-packages` first.")
    return pingala_methods


@methods_app.command("query")
def methods_query(
    context: Annotated[
        str, typer.Option(help='Design context, e.g. "organic, waterfront, 12 ha"')
    ] = "",
    stage: Annotated[
        str | None,
        typer.Option(
            help="network | blocks | plots | use_density | massing | "
            "open_space | evaluation | optimisation"
        ),
    ] = None,
    k: Annotated[int, typer.Option(help="Maximum number of methods")] = 5,
    budget: Annotated[int, typer.Option(help="Token budget for the cards")] = 400,
    full: Annotated[bool, typer.Option(help="Also print the full records as JSON")] = False,
) -> None:
    """Best-matching methods for a stage and context, as compact prompt cards."""
    import json

    run = _methods().query  # type: ignore[attr-defined]
    try:
        result = run(stage=stage, context=context, k=k, budget_tokens=budget, full=full)
    except ValueError as exc:
        _fail(str(exc))
    ctx = result.context
    typer.echo(
        f"# stage={result.stage or 'all'} tags={','.join(sorted(ctx.tags)) or '-'} "
        f"site_ha={ctx.site_ha if ctx.site_ha is not None else '-'} "
        f"cards={len(result.cards)} tokens~{result.tokens}"
    )
    typer.echo(result.text or "(no method fits the budget)")
    if full:
        for rec in result.records:
            typer.echo(json.dumps(rec, ensure_ascii=False))


@methods_app.command("stats")
def methods_stats() -> None:
    """Record counts by stage, family and source, and dataset validation."""
    pm = _methods()
    problems = pm.validate()  # type: ignore[attr-defined]
    for group, counts in pm.stats().items():  # type: ignore[attr-defined]
        typer.echo(f"{group}: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    if problems:
        _fail("Invalid records:\n" + "\n".join(problems))
    typer.echo("Dataset valid.")


# ---------------------------------------------------------------------------------------------
# rnd: the internal R&D loop (optional package ``pingala_rnd``; its commands import lazily)


def _rnd_app() -> typer.Typer:
    try:
        from pingala_rnd.cli import app as rnd
    except ImportError:
        rnd = typer.Typer(help="Internal R&D loop (package pingala-rnd not installed).")

        @rnd.callback(invoke_without_command=True)
        def _missing() -> None:
            _fail("The R&D package is not installed. Run `uv sync --all-packages` first.")

    return rnd


app.add_typer(_rnd_app(), name="rnd")


# ---------------------------------------------------------------------------------------------
# edits: the anonymised chat-edit feedback pool (constitution VIII 2.1.2)

edits_app = typer.Typer(
    help="Chat-edit feedback pool (anonymised, all organisations that did not opt out).",
    no_args_is_help=True,
)
app.add_typer(edits_app, name="edits")


@edits_app.command("export")
def edits_export(
    out: Annotated[Path, typer.Option(help="Output folder (edits.jsonl + README.md)")],
    since: Annotated[
        str | None, typer.Option(help="Only records made on or after this date (YYYY-MM-DD)")
    ] = None,
    database_url: Annotated[str | None, typer.Option(help="Override DATABASE_URL")] = None,
) -> None:
    """Write the pool as anonymised JSONL for fine-tuning and preference learning: hashed
    references only, no text from restricted projects."""
    import asyncio
    from datetime import UTC, datetime

    from pingala_gateway.db.session import Database
    from pingala_gateway.edit_feedback import export_pool

    start = None
    if since:
        try:
            start = datetime.fromisoformat(since).replace(tzinfo=UTC)
        except ValueError:
            _fail(f"'{since}' is not a date. Use YYYY-MM-DD.")

    async def run() -> int:
        db = Database(database_url or get_settings().database_url)
        try:
            async with db.session() as session:
                return await export_pool(session, out, start)
        finally:
            await db.dispose()

    count = asyncio.run(run())
    typer.secho(f"Wrote {count} record(s) to {out / 'edits.jsonl'}.", fg=typer.colors.GREEN)


@edits_app.command("stats")
def edits_stats(
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON")] = False,
    database_url: Annotated[str | None, typer.Option(help="Override DATABASE_URL")] = None,
) -> None:
    """Counts, option pick rates per ambiguity class and undo rate by reader."""
    import asyncio
    import json

    from pingala_gateway.db.session import Database
    from pingala_gateway.edit_feedback import pool_stats

    async def run() -> dict[str, object]:
        db = Database(database_url or get_settings().database_url)
        try:
            async with db.session() as session:
                return await pool_stats(session)
        finally:
            await db.dispose()

    stats = asyncio.run(run())
    if as_json:
        typer.echo(json.dumps(stats, indent=2))
        return
    typer.echo(
        f"Edit feedback pool: {stats['records']} record(s) from {stats['organisations']} "
        f"organisation(s), {stats['projects']} project(s); {stats['restricted']} without text "
        "(restricted)."
    )

    def pct(value: object) -> str:
        return "-" if value is None else f"{float(value) * 100:.0f}%"  # type: ignore[arg-type]

    typer.echo("By ambiguity class: edits, asked with options, picked an option, own words")
    for name, c in stats["classes"].items():  # type: ignore[attr-defined]
        picks = ", ".join(f"{k}: {v}" for k, v in c["picks"].items()) or "-"
        typer.echo(
            f"  {name:12} {c['edits']:>5} {c['asked']:>5}  pick {pct(c['pick_rate']):>4}  "
            f"own words {pct(c['own_words_rate']):>4}  ({picks})"
        )
    typer.echo("By reader: edits, kept, undone, undo rate, thumbs up/down")
    for name, r in stats["readers"].items():  # type: ignore[attr-defined]
        typer.echo(
            f"  {name:28} {r['edits']:>5} {r['kept']:>5} {r['undone']:>5}  "
            f"undo {pct(r['undo_rate']):>4}  {r['thumbs_up']}/{r['thumbs_down']}"
        )


# ---------------------------------------------------------------------------------------------
# typology: the urban block typology dataset (optional package ``pingala_typology``)


def _typology_app() -> typer.Typer:
    try:
        from pingala_typology.cli import app as typology
    except ImportError:
        typology = typer.Typer(help="Urban block typology dataset (package not installed).")

        @typology.callback(invoke_without_command=True)
        def _missing() -> None:
            _fail("The typology package is not installed. Run `uv sync --all-packages` first.")

    return typology


app.add_typer(_typology_app(), name="typology")


# ---------------------------------------------------------------------------------------------
# surrogate: the learned evaluation layer (optional package ``pingala_surrogate``)


def _surrogate_app() -> typer.Typer:
    try:
        from pingala_surrogate.cli import app as surrogate
    except ImportError:
        surrogate = typer.Typer(help="Learned evaluation layer (package not installed).")

        @surrogate.callback(invoke_without_command=True)
        def _missing() -> None:
            _fail("The surrogate package is not installed. Run `uv sync --all-packages` first.")

    return surrogate


app.add_typer(_surrogate_app(), name="surrogate")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
