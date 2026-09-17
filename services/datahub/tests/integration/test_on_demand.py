"""T015: on-demand flow with recorded OSM + Overture fixtures.

bbox -> cells -> fast stages -> provisional -> resolved layers, with licence records, quality flags,
Overture deduplication against OSM and plain stage labels.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from pingala_datahub.models import AreaVersion, AuditEntry, QualityFlag, SourceDataset
from pingala_datahub.registry import default_register
from pingala_datahub.testing import GRID_BBOX, user_headers
from sqlalchemy import select

pytestmark = pytest.mark.asyncio


async def _wait(client: httpx.AsyncClient, collection_id: str) -> dict[str, Any]:
    for _ in range(600):
        body: dict[str, Any] = (await client.get(f"/collections/{collection_id}")).json()
        if body["status"] not in ("queued", "running"):
            return body
        await asyncio.sleep(0.02)
    raise AssertionError("collection did not finish")


async def test_on_demand_collection_end_to_end(hub: tuple[Any, httpx.AsyncClient]) -> None:
    app, client = hub
    bbox = ",".join(map(str, GRID_BBOX))

    before = (await client.get("/coverage", params={"bbox": bbox})).json()
    assert before["status"] == "none" and before["label"] == "No local data yet"
    assert set(before["missing_layers"]) >= {"streets", "buildings", "land_use"}

    accepted = await client.post(
        "/collections", json={"bbox": list(GRID_BBOX), "context_band_m": 0}
    )
    assert accepted.status_code == 202, accepted.text
    started = accepted.json()
    assert started["lane"] == "on_demand" and started["cells"]
    labels = [s["label"] for s in started["stages"]]
    assert labels[:2] == ["Getting streets", "Getting buildings"]

    done = await _wait(client, started["collection_id"])
    assert done["status"] == "complete"  # every stage ran; absent layers are listed as missing
    by_layer = {(s["layer"], s["source_id"]): s for s in done["stages"]}
    assert by_layer[("streets", "osm_overpass")]["status_label"] == "Streets ready"
    assert all(s["status"] == "done" for s in done["stages"])
    assert "transit" in done["missing_layers"]
    assert done["label"].startswith("Provisional local data")

    after = (await client.get("/coverage", params={"bbox": bbox})).json()
    assert after["status"] == "provisional" and after["core_ready"]
    assert after["label"] == "Provisional local data"

    cell_key = started["cells"][0]
    resolved = (await client.get(f"/cells/{cell_key}/resolved")).json()
    assert resolved["status"] == "provisional"
    assert resolved["version_id"] == f"provisional:{started['collection_id']}"
    streets = resolved["layers"]["streets"]["features"]
    assert any(f["properties"].get("name") == "Width Lane" for f in streets)
    assert all(f["geometry"]["type"] == "LineString" for f in streets)
    assert all(-180 <= f["geometry"]["coordinates"][0][0] <= 180 for f in streets)
    for source in resolved["sources"]:
        assert source["licence"] and source["terms_url"] and source["attribution"]

    # Overture: duplicate by OSM record and by IoU removed; partial overlap kept and flagged.
    buildings = resolved["layers"]["buildings"]["features"]
    refs = {f["properties"]["external_ref"] for f in buildings}
    assert "overture:08b-dup-osm-115" not in refs
    assert "overture:08b-dup-iou-117" not in refs
    all_refs: set[str] = set()
    for key in started["cells"]:
        params = {"layers": "buildings"}
        cell = (await client.get(f"/cells/{key}/resolved", params=params)).json()
        features = cell["layers"]["buildings"]["features"]
        all_refs |= {f["properties"]["external_ref"] for f in features}
    assert {"overture:08b-partial-116", "overture:08b-new-measured"} <= all_refs

    state = app.state.datahub
    register = default_register()
    with state.db.session() as s:
        datasets = list(s.execute(select(SourceDataset)).scalars())
        assert datasets
        for ds in datasets:  # FR-002: complete licence record matching the register
            entry = register.require(ds.source_id)
            assert ds.licence == entry.licence and ds.terms_url
            assert ds.checksum.startswith("sha256:")
        overture = [d for d in datasets if d.source_id == "overture_buildings" and not d.missing]
        assert sum(d.detail.get("duplicates_removed", 0) for d in overture) >= 2
        kinds = {f.kind for f in s.execute(select(QualityFlag)).scalars()}
        assert {"estimated", "conflict", "outlier"} <= kinds
        flag = s.execute(select(QualityFlag).where(QualityFlag.kind == "outlier")).scalars().first()
        assert flag is not None and "implausible" in flag.message and flag.evidence
        versions = list(s.execute(select(AreaVersion)).scalars())
        assert len(versions) == 1 and versions[0].status == "open"
        assert versions[0].required_reviews == 2 and versions[0].max_reviewers == 5
        assert s.execute(select(AuditEntry).where(AuditEntry.action == "collect")).first()


async def test_resolved_layers_are_internal_only(
    hub: tuple[Any, httpx.AsyncClient], settings: Any
) -> None:
    _, client = hub
    response = await client.get(
        "/cells/g5:3703:14761/resolved", headers=user_headers(settings, ("validator",))
    )
    assert response.status_code == 404
    assert "streets" not in response.text


async def test_unsigned_requests_are_refused(hub: tuple[Any, httpx.AsyncClient]) -> None:
    app, _ = hub
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://x") as anon:
        response = await anon.get("/coverage", params={"bbox": "73.8,18.5,73.81,18.51"})
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


async def test_resubmitting_while_running_returns_same_request(
    hub: tuple[Any, httpx.AsyncClient],
) -> None:
    _, client = hub
    body = {"bbox": list(GRID_BBOX), "context_band_m": 0}
    first = (await client.post("/collections", json=body)).json()
    second = (await client.post("/collections", json=body)).json()
    if second["created"]:  # the first one had already finished: then it's a new, cheap request
        assert second["collection_id"] != first["collection_id"]
    else:
        assert second["collection_id"] == first["collection_id"]
    assert second["area_id"] == first["area_id"]
