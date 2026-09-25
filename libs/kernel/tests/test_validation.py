"""The validation pass after massing (kernel 0.6.0): spacing floor, workable streets, heights,
user set-backs and code rules a missing site input keeps from running — never silent."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from pingala_kernel import KernelOptions, generate, validation
from pingala_kernel.core import FLOOR_HEIGHT_M
from pingala_schema import iter_errors
from shapely.geometry import shape

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def mumbai_site() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_site.json").read_text(encoding="utf-8"))


@pytest.fixture
def mumbai_intent() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_intent.json").read_text(encoding="utf-8"))


def _pairs_too_close(v: dict[str, Any]) -> list[tuple[str, str, float, float]]:
    """Independent re-measurement of the spacing floor on the variant JSON."""
    by: dict[str, list[dict[str, Any]]] = {}
    for b in v["buildings"]:
        by.setdefault(b["parcel_id"], []).append(b)
    grounds = [
        (pid, [shape(b["footprint"]) for b in bs], max(b["height_m"] for b in bs))
        for pid, bs in sorted(by.items())
    ]
    out = []
    for i, (pa, fa, ha) in enumerate(grounds):
        for pb, fb, hb in grounds[i + 1 :]:
            d = min(x.distance(y) for x in fa for y in fb)
            need = validation.required_gap(ha, hb)
            if d > 60:
                continue
            if d <= validation.ATTACHED_M:
                continue  # a party wall: allowed at any height (owner, 2026-09-22)
            if d < need - 0.02:
                out.append((pa, pb, d, need))
    return out


def test_spacing_rule() -> None:
    assert validation.required_gap(6.4, 9.6) == 3.0
    assert validation.required_gap(3.2, 15.0) == pytest.approx(3.75)
    assert validation.required_gap(16.0, 3.2) == 6.0
    assert validation.required_gap(60.0, 10.0) == pytest.approx(18.0)
    # above 24 m two buildings stand at least 12 m apart (owner, 2026-09-22)
    assert validation.required_gap(24.0, 10.0) == pytest.approx(7.2)
    assert validation.required_gap(25.6, 25.6) == 12.0
    assert validation.required_gap(38.4, 3.2) == 12.0


@pytest.mark.parametrize("pref", ["auto", "tower_in_park", "terrace_row", "detached_pavilion"])
def test_generic_site_meets_the_spacing_floor(intent: dict, site: dict, pref: str) -> None:
    it = copy.deepcopy(intent)
    it["massing"]["height_max"]["value"] = 60.0
    it["blocks"]["typology"] = {"value": pref, "provenance": {"source": "default"}}
    v = generate(it, site, seed=42)
    assert not list(iter_errors("DesignVariant", v))
    assert _pairs_too_close(v) == []
    assert v["metrics"]["buildable"]["spacing_violations"] == 0
    assert all(b["height_m"] > 0 and b["floors"] >= 1 for b in v["buildings"])


def test_typologies_off_flag_what_they_do_not_repair(intent: dict, site: dict) -> None:
    """Kernel 0.5.0 massing (typologies off) is reproduced but its close pairs are hard warnings."""
    it = copy.deepcopy(intent)
    it["massing"]["height_max"]["value"] = 60.0
    it["massing"]["height_mean"]["value"] = 40.0
    v = generate(it, site, seed=42, options=KernelOptions(typology=False))
    close = _pairs_too_close(v)
    assert close  # plots filled edge to edge
    spacing = [x for x in v["constraint_report"]["violations"] if x["source"] == "default"]
    assert spacing and v["constraint_report"]["passed"] is False
    assert spacing[0]["kind"] == "setback_side" and "spacing floor" in spacing[0]["message"]
    # the kernel must never report fewer close pairs than an independent measurement finds. It may
    # report more: it counts pairs of *buildings* while ``_pairs_too_close`` collapses a parcel's
    # buildings into one ground, so two buildings on one parcel facing one neighbour are two
    # findings there and one here (RFC-0021 layouts put more than one building on some parcels).
    assert v["metrics"]["buildable"]["spacing_violations"] >= len(close)


def test_streets_are_workable(intent: dict, site: dict) -> None:
    it = copy.deepcopy(intent)
    for cls in it["network"]["row_width_by_level"]:
        it["network"]["row_width_by_level"][cls]["value"] = 4.0  # too narrow for any class
    v = generate(it, site, seed=3)
    for e in v["network"]["edges"]:
        need_c, need_f = validation.street_minimums(e["class"], e.get("one_way", False))
        if e["class"] == "pedestrian":
            assert e["row_width_m"] >= need_f - 1e-6
        else:
            assert e["carriageway_m"] >= need_c - 1e-6 and e["footpath_m"] >= need_f - 1e-6
        assert shape(e["geometry"]).length >= validation.MIN_STREET_LENGTH_M - 1e-6 or e["locked"]
    assert v["metrics"]["buildable"]["street_issues"] == 0


def test_every_building_has_a_height(mumbai_intent: dict, mumbai_site: dict) -> None:
    v = generate(mumbai_intent, mumbai_site, seed=1)
    for b in v["buildings"]:
        assert b["floors"] >= 1
        assert b["height_m"] == pytest.approx(b.get("base_m", 0.0) + b["floors"] * FLOOR_HEIGHT_M)
    assert v["metrics"]["buildable"]["heights_estimated"] == 0


def test_user_setbacks_are_checked_without_a_code(intent: dict, site: dict) -> None:
    s = copy.deepcopy(site)
    hc = copy.deepcopy(next(h for h in s["hard_constraints"] if h["kind"] == "fsi_max"))
    hc.update(id="01H00000000000000000000REA", kind="setback_rear", value=6.0, unit="m")
    hc["provenance"] = {"source": "user", "user_ref": {"user_id": "01H0000000000000000000USER"}}
    s["hard_constraints"].append(hc)
    off = generate(intent, s, seed=42, options=KernelOptions(typology=False))
    rear = [x for x in off["constraint_report"]["violations"] if x.get("kind") == "setback_rear"]
    assert rear and rear[0]["source"] == "user" and rear[0]["limit"] == 6.0
    on = generate(intent, s, seed=42)
    assert not [x for x in on["constraint_report"]["violations"] if x.get("kind") == "setback_rear"]


def test_missing_code_inputs_are_reported(mumbai_intent: dict, mumbai_site: dict) -> None:
    s = copy.deepcopy(mumbai_site)
    s["code_pack"]["inputs"].pop("zone", None)
    s["code_pack"].pop("zone", None)
    v = generate(mumbai_intent, s, seed=1)
    report = v["constraint_report"]
    # RFC-0015: an unchecked rule is reported as not checked, never counted as broken
    unchecked = report.get("unchecked") or []
    assert unchecked and "zone" in unchecked[0]["message"] and unchecked[0]["needs"] == ["zone"]
    assert unchecked[0]["code_ref"]["pack"] == "dcpr"
    assert not any("could not be checked" in x["message"] for x in report["violations"])
    assert report["passed"] is (not report["violations"])
    # the buildings still keep the global spacing floor
    assert _pairs_too_close(v) == []


def test_height_rule_says_what_the_field_does(intent: dict, site: dict) -> None:
    """Kernel 0.8.0: the statement names the measured context the heights follow, and says
    heights are even when no measured context step applies (no attractor, no water, parks)."""
    it = copy.deepcopy(intent)
    v = generate(it, site, seed=1)
    rule = next(r for r in v["rules"] if r["id"] == "R-MAS-HEIGHT")
    assert "measured places" in rule["statement"] and "squares" in rule["statement"]
    flat = copy.deepcopy(intent)
    flat["attractors"] = []
    v = generate(flat, site, seed=1)
    rule = next(r for r in v["rules"] if r["id"] == "R-MAS-HEIGHT")
    assert "square" not in rule["statement"] and "even" in rule["statement"]


def test_pedestrian_streets_are_not_plot_access(mumbai_intent: dict, mumbai_site: dict) -> None:
    from pingala_kernel import codecheck
    from pingala_kernel.core import make_ctx
    from pingala_kernel.stages import s1_network

    ctx = make_ctx(mumbai_intent, mumbai_site, 1)
    s1_network.run(ctx)
    for s, e in zip(codecheck.plot_index(ctx).streets(), ctx.state["edges"], strict=False):
        assert s.access == (e.cls != "pedestrian")


def test_small_tower_lots_fall_back_not_empty(intent: dict, site: dict) -> None:
    it = copy.deepcopy(intent)
    m = it["massing"]
    m["height_max"]["value"], m["height_mean"]["value"] = 90.0, 70.0
    it["blocks"]["typology"] = {"value": "tower_in_park", "provenance": {"source": "default"}}
    v = generate(it, site, seed=11)
    bm = v["metrics"]["buildable"]
    typs = {b.get("typology") for b in v["buildings"]}
    assert "tower_in_park" in typs
    assert bm["plots_fallback"] > 0 or bm["plots_open"] == 0
    rule = next(r for r in v["rules"] if r["id"] == "R-MAS-BUILDABLE")
    if bm["plots_fallback"]:
        assert "fallback" in rule["statement"]
