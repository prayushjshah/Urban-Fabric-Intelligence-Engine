"""T046: designer notices (FR-025, spec US3).

A project's site sits along "Width Lane". Validator A corrects the lane's width; after validator B
confirms, the project gets exactly one ``verified_with_changes`` notice listing the road width and
the new DCPR FSI limit; data-status shows it once until it is marked seen; a flag on a later round
yields ``returned_to_review``; ``refresh-local-data`` re-works the limits on current data. The
library version the project was built on stays readable (existing designs keep their data).
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from pingala_common.config import Settings
from pingala_datahub.models import DataNotice
from pingala_datahub.testing import collect, review_and_approve, service_headers, validator_headers
from shapely.geometry import shape
from sqlalchemy import select

pytestmark = pytest.mark.asyncio

PROJECT = "01J9PR0JECTN0T1CES00000001"
SITE = "01J9S1TE000000000000000001"


async def _lane(client: httpx.AsyncClient, cells: list[str]) -> dict[str, Any]:
    for key in cells:
        resolved = (await client.get(f"/cells/{key}/resolved", params={"layers": "streets"})).json()
        for feature in resolved["layers"]["streets"]["features"]:
            if feature["properties"].get("name") == "Width Lane":
                return dict(feature)
    raise AssertionError("fixture lane not found")


async def test_verified_with_changes_notice_lists_road_width_and_fsi(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    app, client = hub
    collected = await collect(client, project_id=PROJECT)
    lane = await _lane(client, collected["cells"])
    old_width = float(lane["properties"]["width_m"])
    point = shape(lane["geometry"]).interpolate(0.5, normalized=True)
    # a small site just north of the lane's middle
    site_bbox = [point.x - 0.0002, point.y + 0.00005, point.x + 0.0002, point.y + 0.0004]
    usage = await client.post(
        "/usage",
        json={
            "project_id": PROJECT,
            "site_id": SITE,
            "bbox": site_bbox,
            "code_pack": "dcpr",
            "inputs": {
                "area_type": "island_city",
                "zone": "residential",
                "road_width_m": old_width,
                "plot_area_m2": 1200,
            },
        },
    )
    assert usage.status_code == 200, usage.text

    async def correct_lane(layer: str, avid: str, headers: dict[str, str]) -> None:
        if layer != "streets":
            return
        page = (
            await client.get(f"/review/areas/{avid}/layers/streets/items", headers=headers)
        ).json()
        ref = lane["properties"]["external_ref"]
        target = next(i for i in page["items"] if i["external_ref"] == ref)
        fixed = await client.post(
            f"/review/areas/{avid}/actions",
            json={
                "layer": "streets",
                "item_ids": [target["id"]],
                "action": "correct",
                "after": {"width_m": 18},
                "reason": "Measured on site",
            },
            headers=headers,
        )
        assert fixed.status_code == 200, fixed.text

    avid = await review_and_approve(client, settings, "a", before_complete=correct_lane)
    before = (
        await client.get(f"/projects/{PROJECT}/data-status", headers=service_headers(settings))
    ).json()
    assert before["notices"] == [] and before["status"] == "provisional"

    merged = await review_and_approve(client, settings, "b", avid=avid)
    assert merged["merged"] is True

    status = (
        await client.get(f"/projects/{PROJECT}/data-status", headers=service_headers(settings))
    ).json()
    assert status["status"] == "verified"
    assert [layer["layer"] for layer in status["layers"]][:3] == [
        "streets",
        "buildings",
        "land_use",
    ]
    assert len(status["notices"]) == 1
    notice = status["notices"][0]
    assert notice["kind"] == "verified_with_changes" and notice["site_id"] == SITE
    change = notice["changes"][0]
    assert change["what"] == "Road width along the site (Width Lane)"
    assert change["old"] == f"{old_width:g} m" and change["new"] == "18 m"
    assert change["affects"].startswith("Permissible FSI rises from")

    with app.state.datahub.db.session() as s:
        rows = list(s.execute(select(DataNotice).where(DataNotice.project_id == PROJECT)).scalars())
        assert len(rows) == 1  # one notice per event, never repeated

    seen = await client.post(
        f"/projects/{PROJECT}/notices/{notice['id']}/seen", headers=service_headers(settings)
    )
    assert seen.status_code == 200 and seen.json()["seen_at"]
    later = (
        await client.get(f"/projects/{PROJECT}/data-status", headers=service_headers(settings))
    ).json()
    assert later["notices"] == []

    refreshed = await client.post(
        f"/sites/{SITE}/refresh-local-data", headers=service_headers(settings)
    )
    assert refreshed.status_code == 200, refreshed.text
    body = refreshed.json()
    assert body["site_id"] == SITE and body["status"] == "verified"
    assert "18 m" in body["summary"] and "Nothing regenerates" in body["summary"]
    assert body["conflicts"] == []  # a wider road only relaxes the FSI limit

    elsewhere = await client.post(
        f"/sites/{SITE}/refresh-local-data", headers=validator_headers(settings, "x") | {}
    )
    assert elsewhere.status_code == 200  # same organisation


async def test_returned_to_review_notice(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    _, client = hub
    await collect(client, project_id=PROJECT)
    avid = await review_and_approve(client, settings, "a")
    flagged = await review_and_approve(
        client, settings, "b", avid=avid, outcome="flagged", notes="Buildings missing in block 3"
    )
    assert flagged["status"] == "returned" and flagged["area_version_id"] != avid
    status = (
        await client.get(f"/projects/{PROJECT}/data-status", headers=service_headers(settings))
    ).json()
    assert status["status"] == "returned_to_review"
    assert [n["kind"] for n in status["notices"]] == ["returned_to_review"]
    queue = (await client.get("/review/queue", headers=validator_headers(settings, "c"))).json()
    row = queue["areas"][0]
    assert row["area_version_id"] == flagged["area_version_id"] and row["status"] == "returned"
