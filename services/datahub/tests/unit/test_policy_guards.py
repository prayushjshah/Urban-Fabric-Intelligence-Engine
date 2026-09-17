"""T013: responsible-data guards (Constitution VIII, research D10, quickstart V8)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest
from pingala_common.config import Settings
from pingala_common.errors import PingalaError
from pingala_datahub import app as app_module
from pingala_datahub.db import Database
from pingala_datahub.models import AuditEntry, SourceDataset
from pingala_datahub.registry import (
    REGISTER_PATH,
    SourceRegister,
    check_stage_allowed,
    default_register,
    set_source_status,
)
from pingala_datahub.testing import GRID_BBOX, service_headers, user_headers
from sqlalchemy import select

DOCS_REGISTER = REGISTER_PATH.parents[2] / "docs" / "data-sources.md"
DEFAULTS = {"required_reviews": 2, "context_band_m": 300.0}


def _register(tmp_path: Path, body: str) -> SourceRegister:
    path = tmp_path / "sources.yaml"
    path.write_text(body, encoding="utf-8")
    return SourceRegister.load(path)


def test_every_register_entry_has_a_complete_licence_record() -> None:
    register = default_register()
    assert {"osm_overpass", "overture_buildings"} <= set(register.entries)
    for entry in register.entries.values():
        assert entry.licence and entry.terms_url.startswith("http") and entry.attribution
        assert entry.access_mode in ("official_api", "bulk_download")


def test_register_mirrors_docs_register_rows() -> None:
    """Each machine entry names row(s) of the human register in docs/data-sources.md."""
    import yaml

    docs = DOCS_REGISTER.read_text(encoding="utf-8")
    rows = yaml.safe_load(REGISTER_PATH.read_text(encoding="utf-8"))["sources"]
    for source_id, row in rows.items():
        names = [n.strip() for n in str(row.get("register_row", "")).split(";") if n.strip()]
        assert names, f"{source_id} has no register_row"
        for name in names:
            assert f"| {name}" in docs, f"{source_id}: no row starting '{name}' in data-sources.md"


def _stage_classes() -> list[type]:
    import importlib
    import pkgutil

    import pingala_datahub.stages as stages_pkg
    from pingala_datahub.stages.base import Stage

    found: list[type] = []
    for info in pkgutil.iter_modules(stages_pkg.__path__):
        module = importlib.import_module(f"pingala_datahub.stages.{info.name}")
        for obj in vars(module).values():
            if (
                isinstance(obj, type)
                and issubclass(obj, Stage)
                and obj.__module__ == module.__name__
                and isinstance(getattr(obj, "source_id", None), str)
                and isinstance(getattr(obj, "licence", None), str)
                and isinstance(getattr(obj, "layer", None), str)
            ):
                found.append(obj)
    return found


def test_every_stage_has_a_matching_register_entry() -> None:
    """A stage's source_id, layer and licence text must match its register entry, otherwise the
    queue skips it (and nothing it returns would be stored)."""
    register = default_register()
    classes = _stage_classes()
    assert {c.source_id for c in classes} >= {"osm_overpass", "overture_buildings"}
    for cls in classes:
        entry = register.get(cls.source_id)
        assert entry is not None, f"{cls.__name__}: no register entry for {cls.source_id}"
        assert cls.layer in entry.layers, f"{cls.__name__}: layer {cls.layer} not registered"
        assert cls.licence == entry.licence, f"{cls.__name__}: licence differs from register"
        assert cls.access_mode == entry.access_mode, cls.__name__


def test_sources_without_an_open_licence_are_paused() -> None:
    register = default_register()
    for source_id in ("climate_onebuilding", "open_meteo_archive", "maharashtra_igr", "dp_maps"):
        entry = register.get(source_id)
        assert entry is not None and entry.status == "paused" and entry.pause_reason
        decision = check_stage_allowed(register, source_id, licence=entry.licence)
        assert not decision.allowed and "paused" in decision.reason


def test_incomplete_entries_are_not_registered(tmp_path: Path) -> None:
    register = _register(
        tmp_path,
        "sources:\n  scraped_portal:\n    layers: [land_rates]\n    access_mode: official_api\n"
        "    licence: ''\n    terms_url: https://example.test\n    attribution: x\n",
    )
    assert register.get("scraped_portal") is None
    decision = check_stage_allowed(register, "scraped_portal")
    assert not decision.allowed and "licence register" in decision.reason


def test_source_without_register_entry_cannot_be_enabled(database: Database) -> None:
    with database.session() as s, pytest.raises(PingalaError) as exc:
        set_source_status(
            s,
            default_register(),
            org_id="org",
            source_id="commercial_listings",
            status="enabled",
            actor_id="admin",
            reason=None,
            defaults=DEFAULTS,
        )
    assert exc.value.code == "CONFLICT" and "licence register" in exc.value.message


def test_register_paused_source_cannot_be_enabled_by_an_org(database: Database) -> None:
    with database.session() as s, pytest.raises(PingalaError, match="paused"):
        set_source_status(
            s,
            default_register(),
            org_id="org",
            source_id="maharashtra_igr",
            status="enabled",
            actor_id="admin",
            reason=None,
            defaults=DEFAULTS,
        )


def test_pausing_is_audited_and_needs_a_reason(database: Database) -> None:
    register = default_register()
    with database.session() as s, pytest.raises(PingalaError, match="why"):
        set_source_status(
            s, register, org_id="org", source_id="overture_buildings", status="paused",
            actor_id="admin", reason="", defaults=DEFAULTS,
        )
    with database.session() as s:
        out = set_source_status(
            s, register, org_id="org", source_id="overture_buildings", status="paused",
            actor_id="admin", reason="Terms changed; review pending", defaults=DEFAULTS,
        )
        assert out["status"] == "paused"
    with database.session() as s:
        entry = s.execute(select(AuditEntry)).scalars().one()
        assert entry.action == "source_pause" and entry.reason == "Terms changed; review pending"
        assert entry.before == {"status": "enabled"} and entry.after == {"status": "paused"}


def test_paused_and_mismatched_sources_are_skipped_with_reason() -> None:
    register = default_register()
    paused = check_stage_allowed(register, "osm_overpass", org_switches={"osm_overpass": "paused"})
    assert not paused.allowed and "paused" in paused.reason
    wrong = check_stage_allowed(register, "osm_overpass", licence="CC-BY-NC-4.0")
    assert not wrong.allowed and "licence" in wrong.reason
    assert check_stage_allowed(register, "osm_overpass", licence="ODbL-1.0").allowed


@pytest.mark.asyncio
async def test_paused_source_is_skipped_during_collection(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    app, client = hub
    admin = user_headers(settings, ("data_admin",))
    response = await client.patch(
        "/sources/overture_buildings",
        json={"status": "paused", "reason": "Terms review"},
        headers=admin,
    )
    assert response.status_code == 200, response.text
    started = (await client.post("/collections", json={"bbox": list(GRID_BBOX)})).json()
    await app.state.datahub.queue.wait_idle(30)
    done = (await client.get(f"/collections/{started['collection_id']}")).json()
    overture = next(s for s in done["stages"] if s["source_id"] == "overture_buildings")
    assert overture["status"] == "skipped" and "paused" in overture["message"]
    with app.state.datahub.db.session() as s:
        sources = set(s.execute(select(SourceDataset.source_id)).scalars())
    assert "overture_buildings" not in sources and "osm_overpass" in sources


@pytest.mark.asyncio
async def test_non_admins_cannot_switch_sources(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    _, client = hub
    for headers in (user_headers(settings, ("validator",)), service_headers(settings)):
        response = await client.patch(
            "/sources/osm_overpass", json={"status": "paused", "reason": "x"}, headers=headers
        )
        assert response.status_code == 404


def test_no_route_returns_bulk_library_layers(settings: Settings, stages: Any) -> None:
    """Only the internal per-cell resolved route returns layer data, and only to services."""
    app = app_module.create_app(settings, stages=stages)
    layer_words = ("export", "download", "dump", "bulk", "layers", "library", "resolved", "tiles")
    exposing = sorted(
        {
            route.path  # type: ignore[attr-defined]
            for route in app.routes
            if any(w in getattr(route, "path", "") for w in layer_words)
        }
    )
    # Review routes serve one area under review to its organisation's validators (paged items and
    # map GeoJSON); library routes move pointers or list version ids. None returns bulk layers.
    assert exposing == [
        "/cells/{key}/resolved",
        "/library/cells/{cell_key}/rollback",
        "/library/cells/{cell_key}/versions",
        "/review/areas/{area_version_id}/layers/{layer}/complete",
        "/review/areas/{area_version_id}/layers/{layer}/geojson",
        "/review/areas/{area_version_id}/layers/{layer}/items",
    ]

    async def call(headers: dict[str, str]) -> int:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://x") as client:
            response = await client.get("/cells/g5:3703:14761/resolved", headers=headers)
            return response.status_code

    for capabilities in ((), ("validator",), ("data_admin", "senior_validator")):
        assert asyncio.run(call(user_headers(settings, capabilities))) == 404

    async def call_review(path: str, headers: dict[str, str]) -> int:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://x") as client:
            return (await client.get(path, headers=headers)).status_code

    for path in (
        "/review/areas/01J0000000000000000000000Z/layers/streets/items",
        "/review/areas/01J0000000000000000000000Z/layers/streets/geojson",
        "/library/cells/g5:3703:14761/versions",
    ):
        for capabilities in ((), ("data_admin",)):
            assert asyncio.run(call_review(path, user_headers(settings, capabilities))) == 404
