"""Constraint merge + envelope (T107) and jurisdiction suggestions (T109)."""

from __future__ import annotations

from typing import Any

import pytest
from pingala_common.errors import PingalaError
from pingala_schema import iter_errors
from pingala_schema.factories import fid, site_context
from pingala_site import constraints, jurisdiction
from pingala_site.catalogue import GENERIC_ID, available, require_pack
from shapely.geometry import Polygon, box, shape


def code(kind: str, value: float, unit: str = "ratio", rid: str = "C") -> dict[str, Any]:
    return {
        "id": fid(f"code:{kind}:{rid}"),
        "kind": kind,
        "value": value,
        "unit": unit,
        "applies_to": {"scope": "site"},
        "provenance": {"source": "code", "code_ref": {"pack": "dcpr", "clause": "Reg. X"}},
    }


USER = "01ARZ3NDEKTSV4RRFFQ69G5FAV"


def test_user_stricter_fsi_wins_and_records_code_id() -> None:
    user = constraints.user_constraints("S", {"fsi_max": 2.0}, USER)
    merged = constraints.merge([code("fsi_max", 2.4), *user])
    assert len(merged) == 1
    winner = merged[0]
    assert winner["value"] == 2.0 and winner["provenance"]["source"] == "user"
    assert winner["provenance"]["user_ref"]["user_id"] == USER
    assert winner["strictest_of"] == [code("fsi_max", 2.4)["id"]]


def test_code_stricter_setback_wins_over_user() -> None:
    user = constraints.user_constraints("S", {"setback_front_m": 3.0}, USER)
    merged = constraints.merge([code("setback_front", 4.5, "m"), *user])
    assert merged[0]["value"] == 4.5 and merged[0]["provenance"]["source"] == "code"
    assert merged[0]["strictest_of"] == [user[0]["id"]]


def test_equal_values_keep_code_and_unrelated_kinds_are_untouched() -> None:
    user = constraints.user_constraints("S", {"height_max_m": 70, "parking_min_per_100m2": 1}, USER)
    use = {**code("use_restriction", 1, "none", "U"), "applies_to": {"scope": "use", "use": "x"}}
    merged = constraints.merge([code("height_max", 70.0, "m"), use, *user])
    by_kind = {c["kind"]: c for c in merged}
    assert by_kind["height_max"]["provenance"]["source"] == "code"
    assert "strictest_of" not in by_kind["parking_min"]
    assert by_kind["use_restriction"] == use
    for constraint in merged:
        assert not list(iter_errors("SiteContext", _site_with([constraint])))


def _site_with(hard: list[dict[str, Any]]) -> dict[str, Any]:
    site = site_context("GS-01", status="constrained")
    site["hard_constraints"] = hard
    return site


def test_envelope_insets_by_largest_setback_and_caps_height() -> None:
    boundary = box(0, 0, 300, 200)
    hard = [
        code("setback_front", 6, "m"),
        code("setback_side", 4.5, "m"),
        code("height_max", 45, "m"),
    ]
    envelope = constraints.buildable_envelope(boundary, hard)
    footprint = shape(envelope["footprint"])
    assert footprint.geom_type == "MultiPolygon"
    assert footprint.area == pytest.approx(288 * 188)
    assert envelope["height_cap_m"] == 45


def test_envelope_default_height_and_impossible_setback() -> None:
    envelope = constraints.buildable_envelope(box(0, 0, 300, 200), [])
    assert envelope["height_cap_m"] == constraints.DEFAULT_HEIGHT_CAP_M
    with pytest.raises(PingalaError) as err:
        constraints.buildable_envelope(box(0, 0, 300, 200), [code("setback_side", 150, "m")])
    assert err.value.code == "CONSTRAINT_VIOLATION" and "150 m setback" in err.value.message


def test_inputs_merge_explicit_over_site_derived() -> None:
    inputs, derived = constraints.resolve_inputs(
        explicit={"road_width_m": 12, "area_type": "suburbs"},
        zone="residential",
        area_ha=6.0,
        widest_road_m=18.0,
    )
    assert inputs == {
        "road_width_m": 12,
        "area_type": "suburbs",
        "zone": "residential",
        "plot_area_m2": 60_000.0,
    }
    assert set(derived) == {"plot_area_m2"}


def test_catalogue_always_has_generic_and_dcpr() -> None:
    packs = {p["id"]: p for p in available()}
    assert GENERIC_ID in packs and "dcpr" in packs
    assert packs[GENERIC_ID]["label"] == "No local code applied"
    dcpr_inputs = {i["name"]: i for i in packs["dcpr"]["inputs"]}
    assert "island_city" in dcpr_inputs["area_type"]["enum"]
    assert dcpr_inputs["road_width_m"]["derived_from_site"]
    with pytest.raises(PingalaError) as err:
        require_pack("nyc-zoning")
    assert "nyc-zoning" in err.value.message and "generic" in err.value.message


@pytest.mark.parametrize(
    ("lon", "lat", "pack", "area_type"),
    [
        (72.8258, 18.9220, "dcpr", "island_city"),  # Colaba / Fort
        (72.8347, 19.0176, "dcpr", "island_city"),  # Dadar
        (72.8479, 19.1136, "dcpr", "suburbs"),  # Andheri
        (72.8997, 19.0522, "dcpr", "suburbs"),  # Chembur
        (72.9300, 19.0000, "dcpr", "suburbs"),  # Trombay (east of Island City)
        (72.8567, 19.2307, "dcpr", "suburbs"),  # Borivali
        (72.9981, 19.0771, "udcpr", None),  # Vashi, Navi Mumbai
        (73.8567, 18.5204, "udcpr", None),  # Pune
        (79.0882, 21.1458, "udcpr", None),  # Nagpur
        (72.5714, 23.0225, "gdcr", None),  # Ahmedabad
        (72.8311, 21.1702, "gdcr", None),  # Surat
        (77.5946, 12.9716, "generic", None),  # Bengaluru
    ],
)
def test_jurisdiction_suggestions(lon: float, lat: float, pack: str, area_type: str | None) -> None:
    suggestion = jurisdiction.suggest(lon, lat)
    assert suggestion.code_pack == pack and suggestion.area_type == area_type
    assert suggestion.reason


@pytest.mark.parametrize(
    ("lon", "lat", "pack", "planned"),
    [
        (72.8479, 19.1136, "dcpr", None),  # Andheri, Mumbai
        (72.8258, 18.9220, "dcpr", None),  # Colaba
        (72.5714, 23.0225, "none", "gdcr"),  # Ahmedabad: GDCR planned
        (73.8567, 18.5204, "none", "udcpr"),  # Pune: UDCPR planned
        (72.9981, 19.0771, "none", "udcpr"),  # Vashi, Navi Mumbai (outside Greater Mumbai)
        (-0.1276, 51.5072, "none", None),  # London
        (77.5946, 12.9716, "none", None),  # Bengaluru
    ],
)
def test_statutory_coverage_resolution(
    lon: float, lat: float, pack: str, planned: str | None
) -> None:
    resolved = jurisdiction.resolve(lon, lat)
    assert resolved.code_pack == pack
    assert resolved.covered is (pack != "none")
    body = resolved.to_api()
    assert (body["planned"] or {}).get("code_pack") == planned
    if pack == "none":
        assert body["message"] == jurisdiction.NOT_COVERED_MESSAGE
        assert "DCPR" not in body["message"]
    else:
        assert "DCPR 2034" in body["message"]


def test_coverage_never_claims_a_pack_without_rules() -> None:
    # The catalogue decides: a registry "available" pack without rule files is not covered.
    resolved = jurisdiction.resolve(72.8479, 19.1136, available={"generic"})
    assert resolved.code_pack == "none" and resolved.planned is not None
    # And a pack that gains rules becomes available with no registry edit.
    assert jurisdiction.resolve(72.5714, 23.0225, available={"gdcr"}).code_pack == "gdcr"
    statuses = {c.code_pack: c.status for c in jurisdiction.COVERAGE}
    assert statuses == {"dcpr": "available", "udcpr": "planned", "gdcr": "planned"}


def test_outlines_are_valid_polygons() -> None:
    for ring in (jurisdiction.GREATER_MUMBAI, jurisdiction.GUJARAT, jurisdiction.MAHARASHTRA):
        assert Polygon(ring).is_valid
