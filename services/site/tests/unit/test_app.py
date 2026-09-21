"""Real site service end to end (T066, T106-T109): upload → confirm → constraints → code-check."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import ezdxf
import pytest
from pingala_common.testing.contract import ContractClient
from pingala_schema.factories import fid
from shapely.geometry import shape

pytestmark = pytest.mark.asyncio

Rect = Callable[..., dict[str, Any]]
MUMBAI = (274_000.0, 2_116_000.0)  # Andheri, UTM 43N


async def test_dcpr_suburbs_residential_on_18m_road(
    client: ContractClient, make_rect: Rect, confirm: Any
) -> None:
    site = await confirm(client, make_rect(300, 200, *MUMBAI))
    response = await client.request(
        "POST",
        f"/sites/{site['id']}/constraints",
        json={
            "code_pack": "dcpr",
            "zone": "residential",
            "inputs": {"area_type": "suburbs", "road_width_m": 18},
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    fsi = next(c for c in body["hard_constraints"] if c["kind"] == "fsi_max")
    assert fsi["value"] == 2.4
    assert fsi["provenance"]["code_ref"] == {
        "pack": "dcpr",
        "clause": "Reg. 30(A), Table 12, column 7",
        "rule_id": "dcpr.30.table12.permissible_fsi",
    }
    assert fsi["review_status"] == "needs_expert_review"
    assert (
        body["code_pack"]["id"] == "dcpr" and body["code_pack"]["inputs"]["plot_area_m2"] == 60_000
    )
    assert "X-Pingala-Missing-Inputs" in response.headers
    check = await client.call("GET", f"/sites/{site['id']}/code-check", expect=200)
    assert check["applied"] and check["pack"] == "dcpr"
    assert "area_type" not in {m["name"] for m in check["missing_inputs"]}
    assert check["derived_inputs"]["plot_area_m2"] == "Measured from the confirmed site boundary."
    assert set(check["derived_inputs"]) == {"plot_area_m2", "plot_width_m", "plot_depth_m"}
    assert {u["waiting_for"] for u in check["unchecked_limits"]} <= {"site", "design"}


async def test_code_check_reports_missing_area_type(
    client: ContractClient, make_rect: Rect, confirm: Any
) -> None:
    site = await confirm(client, make_rect(300, 200, *MUMBAI))
    response = await client.request(
        "POST",
        f"/sites/{site['id']}/constraints",
        json={"code_pack": "dcpr", "zone": "residential", "inputs": {"road_width_m": 18}},
    )
    assert response.status_code == 200
    assert "area_type" in response.headers["X-Pingala-Missing-Inputs"].split(",")
    assert not any(c["kind"] == "fsi_max" for c in response.json()["hard_constraints"])
    check = await client.call("GET", f"/sites/{site['id']}/code-check", expect=200)
    missing = {m["name"]: m for m in check["missing_inputs"]}
    assert "dcpr.30.table12.permissible_fsi" in missing["area_type"]["rule_ids"]
    assert missing["area_type"]["labels"]["island_city"] == "Island City"
    assert not check["complete"]


async def test_road_width_comes_from_widest_adjacent_road(
    client: ContractClient, make_rect: Rect
) -> None:
    site = await client.call(
        "POST",
        "/sites",
        expect=201,
        ups="SiteContext",
        json={
            "geometry": make_rect(300, 200, *MUMBAI),
            "adjacent_roads": [
                {"side": "south", "width_m": 12},
                {"side": "east", "width_m": 27, "name": "S V Road"},
            ],
        },
    )
    roads = site["context"]["adjacent_roads"]
    assert [r["class"] for r in roads] == ["collector", "arterial"]
    assert len(site["context"]["access_points"]) == 2
    east_gate = shape(site["context"]["access_points"][1])
    assert east_gate.x == pytest.approx(MUMBAI[0] + 300)
    await client.call("POST", f"/sites/{site['id']}/confirm", expect=200)
    body = await client.call(
        "POST",
        f"/sites/{site['id']}/constraints",
        expect=200,
        ups="SiteContext",
        json={"code_pack": "dcpr", "zone": "residential", "inputs": {"area_type": "suburbs"}},
    )
    assert body["code_pack"]["inputs"]["road_width_m"] == 27
    fsi = next(c for c in body["hard_constraints"] if c["kind"] == "fsi_max")
    assert fsi["value"] == 2.5  # suburbs, road >= 27 m


async def test_generic_pack_applies_only_user_limits(
    client: ContractClient, make_rect: Rect, confirm: Any
) -> None:
    site = await confirm(client, make_rect(300, 200))
    body = await client.call(
        "POST",
        f"/sites/{site['id']}/constraints",
        expect=200,
        ups="SiteContext",
        json={
            "code_pack": "generic",
            "user_limits": {"fsi_max": 1.8, "setback_side_m": 6, "height_max_m": 40},
        },
    )
    assert {c["provenance"]["source"] for c in body["hard_constraints"]} == {"user"}
    assert body["buildable_envelope"]["height_cap_m"] == 40
    assert shape(body["buildable_envelope"]["footprint"]).area == pytest.approx(288 * 188)
    check = await client.call("GET", f"/sites/{site['id']}/code-check", expect=200)
    assert check["notice"].startswith("No local code applied")


async def test_design_dependent_rules_and_envelope_cap_get_real_ids(
    client: ContractClient, make_rect: Rect, confirm: Any
) -> None:
    """RFC-0006 decision 2: every limit the kernel can report exists as a hard constraint."""
    site = await confirm(client, make_rect(300, 200, *MUMBAI))
    body = await client.call(
        "POST",
        f"/sites/{site['id']}/constraints",
        expect=200,
        ups="SiteContext",
        json={
            "code_pack": "dcpr",
            "zone": "residential",
            "inputs": {"area_type": "suburbs", "road_width_m": 18},
            "user_limits": {"setback_side_m": 1.0},
        },
    )
    design = {
        c["provenance"]["code_ref"]["rule_id"]: c
        for c in body["hard_constraints"]
        if c.get("depends_on_design")
    }
    side = design["dcpr.41.2.table_a.side_open_space"]
    assert side["id"] == fid(f"hc:{site['id']}:dcpr:dcpr.41.2.table_a.side_open_space")
    assert (side["kind"], side["value"], side["review_status"]) == (
        "setback_side",
        3.6,  # Table A's least demanding case: H/5, at least 3.6 m
        "needs_expert_review",
    )
    assert "dcpr.37.31.podium_max_height" in design and "dcpr.19.table6.min_road_width" in design
    # Design-dependent rules are never merged with, nor replace, the designer's own limits...
    user_side = [c for c in body["hard_constraints"] if c["provenance"]["source"] == "user"]
    assert [c["value"] for c in user_side] == [1.0] and "strictest_of" not in user_side[0]
    # ...and never shape the envelope: the podium's 32 m is not a site-wide height cap.
    assert body["buildable_envelope"]["height_cap_m"] == 300.0
    assert shape(body["buildable_envelope"]["footprint"]).area == pytest.approx(298 * 198)
    (cap,) = [
        c
        for c in body["hard_constraints"]
        if c["kind"] == "height_max" and not c.get("depends_on_design")
    ]
    assert cap["id"] == fid(f"hc:{site['id']}:height_max:envelope")
    assert (cap["value"], cap["provenance"]["source"]) == (300.0, "default")


async def test_unavailable_and_bad_inputs_are_plain_errors(
    client: ContractClient, make_rect: Rect, confirm: Any
) -> None:
    site = await confirm(client, make_rect(300, 200))
    problem = await client.problem(
        "POST",
        f"/sites/{site['id']}/constraints",
        expect=422,
        code="VALIDATION_FAILED",
        json={"code_pack": "gdcr"} if "gdcr" not in _pack_ids() else {"code_pack": "xyz"},
    )
    assert "generic" in problem["message"]
    problem = await client.problem(
        "POST",
        f"/sites/{site['id']}/constraints",
        expect=422,
        code="VALIDATION_FAILED",
        json={"code_pack": "dcpr", "inputs": {"area_type": "downtown"}},
    )
    assert "Island City (island_city)" in problem["message"]
    await client.problem(
        "POST",
        f"/sites/{site['id']}/constraints",
        expect=409,
        code="CONSTRAINT_VIOLATION",
        json={"code_pack": "generic", "user_limits": {"setback_front_m": 120}},
    )


def _pack_ids() -> set[str]:
    from pingala_site.catalogue import available

    return {p["id"] for p in available()}


async def test_suggestions_for_mumbai_and_unknown_location(
    client: ContractClient, make_rect: Rect, lonlat: Callable[..., dict[str, Any]]
) -> None:
    site = await client.call(
        "POST", "/sites", expect=201, json={"geometry": lonlat(make_rect(300, 200, *MUMBAI))}
    )
    assert site["crs"] == "EPSG:32643"
    suggestion = await client.call("GET", f"/sites/{site['id']}/suggestions", expect=200)
    assert suggestion["code_pack"]["id"] == "dcpr" and suggestion["code_pack"]["available"]
    assert suggestion["inputs"]["area_type"]["value"] == "suburbs"
    assert suggestion["location"]["basis"] == "geographic" and not suggestion["needs_map_pin"]
    check = await client.call("GET", f"/sites/{site['id']}/code-check", expect=200)
    assert check["pack"] == "dcpr" and not check["applied"]

    local = await client.call(
        "POST", "/sites", expect=201, json={"geometry": make_rect(300, 200, 0, 0)}
    )
    suggestion = await client.call("GET", f"/sites/{local['id']}/suggestions", expect=200)
    assert suggestion["needs_map_pin"] and suggestion["location"] is None
    assert "pin" in suggestion["message"]


def _drawn(lon: float, lat: float, w_m: float = 300, h_m: float = 200) -> dict[str, Any]:
    """A WGS84 rectangle as the map site picker sends it (``w_m`` x ``h_m`` metres)."""
    import math

    dlon = w_m / (111_320 * math.cos(math.radians(lat)))
    dlat = h_m / 110_574
    ring = [
        [lon, lat],
        [lon + dlon, lat],
        [lon + dlon, lat + dlat],
        [lon, lat + dlat],
        [lon, lat],
    ]
    return {"type": "Polygon", "coordinates": [ring]}


@pytest.mark.parametrize(
    ("lon", "lat", "pack", "planned"),
    [
        (72.8479, 19.1136, "dcpr", None),  # Andheri, Mumbai
        (72.5714, 23.0225, "none", "gdcr"),  # Ahmedabad
        (-0.1276, 51.5072, "none", None),  # London
    ],
)
async def test_drawn_site_resolves_statutory_coverage(
    client: ContractClient, lon: float, lat: float, pack: str, planned: str | None
) -> None:
    site = await client.call(
        "POST", "/sites", expect=201, ups="SiteContext", json={"geometry": _drawn(lon, lat)}
    )
    assert site["area_ha"] == pytest.approx(6.0, rel=0.01)
    suggestion = await client.call("GET", f"/sites/{site['id']}/suggestions", expect=200)
    resolved = suggestion["jurisdiction"]
    assert resolved["code_pack"] == pack
    assert (resolved["planned"] or {}).get("code_pack") == planned
    if pack == "none":
        # Generic limits, and nothing claims local rules were checked.
        assert suggestion["code_pack"] == {
            "id": "generic",
            "title": suggestion["code_pack"]["title"],
            "available": True,
            "reason": resolved["message"],
        }
        assert suggestion["inputs"] == {}
        assert "aren't in Pingala yet" in suggestion["message"]
        assert "DCPR" not in json.dumps(suggestion)
        check = await client.call("GET", f"/sites/{site['id']}/code-check", expect=200)
        assert check["pack"] == "generic"
    else:
        assert suggestion["code_pack"]["id"] == "dcpr" and resolved["covered"]


async def test_confirm_with_map_pin_and_units(client: ContractClient, make_rect: Rect) -> None:
    local = await client.call(
        "POST", "/sites", expect=201, json={"geometry": make_rect(300, 200, 0, 0)}
    )
    pinned = await client.call(
        "POST",
        f"/sites/{local['id']}/confirm",
        expect=200,
        ups="SiteContext",
        json={"adjustments": {"map_pin": {"lon": 72.8258, "lat": 18.922, "rotation_deg": 15}}},
    )
    assert (
        pinned["status"] == "confirmed" and pinned["repairs"][-1]["type"] == "georeferenced_by_user"
    )
    assert pinned["area_ha"] == pytest.approx(6.0, abs=0.001)
    suggestion = await client.call("GET", f"/sites/{local['id']}/suggestions", expect=200)
    assert suggestion["inputs"]["area_type"]["value"] == "island_city"
    assert suggestion["location"]["basis"] == "user_pin"

    rescaled = await client.call(
        "POST",
        f"/sites/{local['id']}/confirm",
        expect=200,
        ups="SiteContext",
        json={"adjustments": {"units": "ft"}},
    )
    assert rescaled["area_ha"] == pytest.approx(6.0 * 0.3048**2, abs=0.001)


async def test_dxf_upload_in_millimetres(client: ContractClient, tmp_path: Path) -> None:
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = 4
    doc.layers.add("PLOT")
    doc.modelspace().add_lwpolyline(
        [(0, 0), (300_000, 0), (300_000, 200_000), (0, 200_000), (0, 400)],
        dxfattribs={"layer": "PLOT"},
    )
    path = tmp_path / "site.dxf"
    doc.saveas(path)
    site = await client.call(
        "POST",
        "/sites",
        expect=201,
        ups="SiteContext",
        files={"file": ("site.dxf", path.read_bytes(), "application/dxf")},
    )
    assert site["source_file"]["format"] == "dxf" and site["area_ha"] == pytest.approx(6.0)
    assert [r["type"] for r in site["repairs"]] == ["unit_converted", "closed_ring"]
    assert "0.40 m gap" in site["repairs"][1]["description"]


async def test_garbage_uploads_are_problems_not_crashes(client: ContractClient) -> None:
    rng = __import__("random").Random(7)
    for suffix in (".dxf", ".dwg", ".3dm", ".kml", ".geojson", ".bin", ""):
        for size in (1, 64, 4096):
            data = bytes(rng.randrange(256) for _ in range(size)) or b"x"
            response = await client.request(
                "POST",
                "/sites",
                files={"file": (f"junk{suffix}", data, "application/octet-stream")},
            )
            assert response.status_code == 422, (suffix, size, response.text)
            assert response.json()["code"] == "BOUNDARY_UNREADABLE"


async def test_oversized_upload_is_refused(
    client: ContractClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(os.environ, "MAX_UPLOAD_BYTES", "100")
    problem = await client.problem(
        "POST",
        "/sites",
        expect=422,
        code="BOUNDARY_UNREADABLE",
        files={"file": ("site.geojson", json.dumps({"a": "b" * 200}).encode(), "application/json")},
    )
    assert "larger than" in problem["message"]


async def test_codepacks_lists_dcpr_inputs_and_generic(client: ContractClient) -> None:
    packs = {p["id"]: p for p in await client.call("GET", "/codepacks", expect=200)}
    assert packs["generic"]["label"] == "No local code applied"
    assert "area_type" in packs["dcpr"]["required_inputs"]
    assert packs["dcpr"]["jurisdiction"].startswith("Greater Mumbai")
