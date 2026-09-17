"""``pingala`` command line (T009).

Implemented: ``db migrate``, ``db check``, ``serve``, ``preview``, ``auth dev-token``,
``golden run`` (delegates to ``benchmarks.runner.golden``), ``ingest`` (OSM tile -> analysed
library sample), ``library list`` and ``library report``. Placeholders say plainly what is not
built yet and exit with code 2: ``seed``, ``analyses``, ``bench``.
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
    "PINGALA_MOCKS": "ingest,fabric,perception,knowledge",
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
    """List analysed samples in the local library."""
    settings = get_settings()
    index_path = Path(settings.library_dir) / "index.json"
    if not index_path.is_file():
        typer.echo("The library is empty. Add a tile with `pingala ingest`.")
        return
    import json

    index = json.loads(index_path.read_text(encoding="utf-8"))
    for key, meta in sorted(index.get("samples", {}).items()):
        feel = meta["feel_provenance"]
        typer.echo(f"{key:24} {meta['sample_id']}  {meta['name']}  (form: analysed, feel: {feel})")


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


def main() -> None:
    app()


if __name__ == "__main__":
    main()
