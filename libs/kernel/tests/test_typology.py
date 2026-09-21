"""Plot vs buildable area by block typology (kernel 0.6.0, RFC-0013)."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest
from pingala_kernel import STAGES, KernelOptions, generate
from pingala_kernel import typology as typ
from pingala_kernel.core import FLOOR_HEIGHT_M, Ctx, make_ctx
from pingala_kernel.stages import s4_massing
from pingala_schema import iter_errors
from shapely.geometry import shape

FIXTURES = Path(__file__).parent / "fixtures"
TOL = 0.05


@pytest.fixture
def mumbai_site() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_site.json").read_text(encoding="utf-8"))


@pytest.fixture
def mumbai_intent() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_intent.json").read_text(encoding="utf-8"))


def prefer(intent: dict[str, Any], value: str) -> dict[str, Any]:
    out = copy.deepcopy(intent)
    out["blocks"]["typology"] = {"value": value, "provenance": {"source": "default"}}
    return out


def massing_ctx(intent: dict[str, Any], site: dict[str, Any], seed: int = 42) -> Ctx:
    ctx = make_ctx(intent, site, seed)
    for _, _, run in STAGES[:4]:
        run(ctx)
    return ctx


def with_brief(intent: dict[str, Any], **signals: Any) -> dict[str, Any]:
    out = copy.deepcopy(intent)
    out["brief_reading"] = {
        "brief_id": out["brief_id"],
        "signals": signals,
        "reader": "rules:brief-reader-v1",
    }
    return out


# ------------------------------------------------------------------------------ profiles, climate


def test_snapshot_carries_provenance_and_every_typology() -> None:
    s = typ.snapshot()
    assert s["built_at"] and s["extraction_version"] and s["licence_refs"]
    assert "osm_overpass" in s["licence_refs"]
    for t in typ.TYPOLOGIES:
        p = typ.profile(t, "hot_humid")
        q = p.get("coverage")
        assert q is not None and q[0] <= q[1] <= q[2], t


def test_climate_from_the_site_crs(mumbai_site: dict) -> None:
    lon, lat = typ.site_lonlat(mumbai_site) or (0.0, 0.0)
    assert 72.7 < lon < 73.0 and 19.0 < lat < 19.2  # Andheri West
    c = typ.site_climate(mumbai_site)
    assert (c.group, c.city) == ("hot_humid", "Mumbai")
    odd = {**mumbai_site, "crs": "EPSG:3857"}
    assert typ.site_climate(odd).group == "unknown"


def test_keyword_table_agrees_with_the_dataset_classifier() -> None:
    classify = pytest.importorskip("pingala_typology.classify")
    for t, words in classify.TYPOLOGY_WORDS.items():
        if t == "mixed":
            continue
        for w in words:
            if w == "estate":  # too common in briefs ("real estate"); "housing estate" is kept
                continue
            owners = {k for k, ws in typ.WORDS.items() if w in ws}
            assert owners == {t}, (w, owners)


# ------------------------------------------------------------------------------ selection


def test_selection_is_deterministic_and_explained(intent: dict, site: dict) -> None:
    a = massing_ctx(intent, site).state["typology"]
    b = massing_ctx(copy.deepcopy(intent), copy.deepcopy(site)).state["typology"]
    assert a.blocks == b.blocks and a.scores == b.scores
    assert a.blocks and all(x.reason for x in a.blocks.values())
    assert a.district in typ.TYPOLOGIES and a.evidence[a.district]


def test_brief_words_choose_the_typology(intent: dict, site: dict) -> None:
    it = with_brief(intent, style_keywords=["courtyard houses", "haveli"], courtyards=True)
    it["summary"] = "Low courtyard houses around shaded chowks."
    m = it["massing"]  # low-rise, as courtyard houses are (a 15 m mean height would argue against)
    m["height_max"]["value"], m["height_mean"]["value"] = 12.8, 9.6
    sel = massing_ctx(it, site).state["typology"]
    assert sel.district == "courtyard_house"
    assert any("courtyard" in e for e in sel.evidence["courtyard_house"])


def test_tall_typologies_need_the_height(intent: dict, site: dict) -> None:
    it = copy.deepcopy(intent)
    it["massing"]["height_max"]["value"] = 18.0
    it = with_brief(it, style_keywords=["towers"], height="high")
    sel = massing_ctx(it, site).state["typology"]
    assert "tower_in_park" in sel.excluded and "18 m" in sel.excluded["tower_in_park"]
    assert sel.district != "tower_in_park"
    assert all(a.typology != "tower_in_park" for a in sel.blocks.values())


def test_intent_preference_and_mix(intent: dict, site: dict) -> None:
    sel = massing_ctx(prefer(intent, "terrace_row"), site).state["typology"]
    assert {a.typology for a in sel.blocks.values()} == {"terrace_row"}
    assert {a.source for a in sel.blocks.values()} == {"intent"}
    mixed = copy.deepcopy(intent)
    mixed["blocks"]["typology_mix"] = {
        "weights": [
            {"typology": "detached_pavilion", "weight": 0.5},
            {"typology": "courtyard_house", "weight": 0.5},
        ],
        "provenance": {"source": "default"},
    }
    assert not list(iter_errors("DesignIntent", mixed))
    sel = massing_ctx(mixed, site).state["typology"]
    areas = {b: 1.0 for b in sel.blocks}
    shares = sel.mix(areas)
    assert set(shares) == {"detached_pavilion", "courtyard_house"}


def test_small_blocks_fall_back_with_a_reason(intent: dict, site: dict) -> None:
    sel = massing_ctx(prefer(intent, "tower_in_park"), site).state["typology"]
    fallback = [a for a in sel.blocks.values() if a.source == "fallback"]
    for a in fallback:
        assert a.typology != "tower_in_park" and "at least" in a.reason


def test_code_rules_out_party_walls(mumbai_intent: dict, mumbai_site: dict) -> None:
    ctx = massing_ctx(mumbai_intent, mumbai_site)
    notes = ctx.state["typology"].code
    assert set(notes) >= {"terrace_row", "closed_perimeter_block", "courtyard_house"}
    assert all("DCPR" in n and "side open space" in n for n in notes.values())
    assert "detached_pavilion" not in notes


# ------------------------------------------------------------------------------ design values


def test_design_values_vary_by_seed_within_the_iqr(intent: dict, site: dict) -> None:
    fronts, sides, covers = set(), set(), set()
    for seed in (1, 2, 3, 4):
        ctx = make_ctx(intent, site, seed)
        d = typ.design_for(ctx, "detached_pavilion", 0, "hot_humid")
        q = typ.profile("detached_pavilion", "hot_humid").get("setback_side_m")
        assert q is not None and max(q[0], 1.5) - 1e-9 <= d.side_m <= max(q[2], 1.5) + 1e-9
        fronts.add(round(d.front_m, 3))
        sides.add(round(d.side_m, 3))
        covers.add(round(d.coverage, 3))
        cq = typ.profile("detached_pavilion", "hot_humid").get("coverage")
        assert cq is not None and cq[0] - 1e-9 <= d.coverage <= cq[2] + 1e-9
        again = typ.design_for(make_ctx(intent, site, seed), "detached_pavilion", 0, "hot_humid")
        assert again == d
    assert len(covers) > 1 or len(sides) > 1 or len(fronts) > 1


def test_locked_intent_values_are_kept(intent: dict, site: dict) -> None:
    it = copy.deepcopy(intent)
    it["massing"]["ground_coverage"]["value"] = 0.9
    it["massing"]["ground_coverage"]["locked"] = True
    d = typ.design_for(make_ctx(it, site, 1), "tower_in_park", 0, "hot_humid")
    assert d.coverage == pytest.approx(0.9)


# ------------------------------------------------------------------------------ buildable area


def _plans(ctx: Ctx) -> list[tuple[Any, Any]]:
    plan_of = ctx.state["plan_of"]
    return [(b, plan_of[b.id]) for b in ctx.state["buildings"] if b.structure == "building"]


def test_detached_buildings_keep_every_setback(intent: dict, site: dict) -> None:
    ctx = massing_ctx(prefer(intent, "detached_pavilion"), site)
    checked = corners = 0
    for b, plan in _plans(ctx):
        spaces = plan.open_spaces(b.floors)
        assert spaces is not None
        side_free, _, rear, _, street_side, _ = spaces
        geo = plan.geo
        assert side_free >= plan.design.gap_to_height * b.height / 2 - 1e-9
        if not geo.side_lines.is_empty:
            assert b.footprint.distance(geo.side_lines) >= side_free - TOL, b.id
        if not geo.rear_lines.is_empty:
            assert b.footprint.distance(geo.rear_lines) >= rear - TOL, b.id
        if geo.corner:  # a corner plot keeps its street-side set-back from the other street
            corners += 1
            assert b.footprint.distance(geo.other_corridors) >= street_side - TOL, b.id
        if not geo.corridors.is_empty:
            assert b.footprint.distance(geo.corridors) >= plan.front - TOL, b.id
        checked += 1
    assert checked > 20 and corners > 0


def test_rows_share_party_walls_and_keep_rear_yards(intent: dict, site: dict) -> None:
    ctx = massing_ctx(prefer(intent, "terrace_row"), site)
    touching = 0
    buildings = [b for b, _ in _plans(ctx)]
    for i, a in enumerate(buildings):
        touching += any(a.footprint.distance(o.footprint) < 0.2 for o in buildings[i + 1 :])
    assert touching >= len(buildings) // 3
    for b, plan in _plans(ctx):
        _, _, rear_lines = plan._side_lines()
        if not rear_lines.is_empty:
            assert b.footprint.distance(rear_lines) >= plan.design.rear_at(b.height) - TOL


def test_courtyard_houses_have_a_chowk(intent: dict, site: dict) -> None:
    v = generate(prefer(intent, "courtyard_house"), site, seed=42)
    assert not list(iter_errors("DesignVariant", v))
    courts = [b for b in v["buildings"] if len(b["footprint"]["coordinates"]) > 1]
    assert len(courts) >= len(v["buildings"]) // 2
    for b in courts:
        hole = shape({"type": "Polygon", "coordinates": [b["footprint"]["coordinates"][1]]})
        side = math.sqrt(hole.area)
        assert typ.COURT_SIDE_M[0] - 0.01 <= side <= typ.COURT_SIDE_M[1] + 0.01
        assert b["typology"] == "courtyard_house"
    # kernel 0.8.0: the character height (4 floors) is what the design suggests; buildings rise
    # above it only to hold the built-up area, and say so
    vol = v["metrics"]["block_metrics"]["volume"]
    above = [b for b in v["buildings"] if b["floors"] > 4]
    assert len(above) == vol["above_character_height"]
    if above:
        assert vol["above_character_typologies"] == ["courtyard_house"]
        rule = next(r for r in v["rules"] if r["id"] == "R-MAS-VOLUME")
        assert "character height" in rule["statement"]
    bm = v["metrics"]["buildable"]
    assert bm["courtyard_share"] > 0 and bm["light_well_needed"] >= len(courts)


def test_towers_stand_apart_by_height(intent: dict, site: dict) -> None:
    it = copy.deepcopy(intent)
    m = it["massing"]
    m["height_max"]["value"], m["height_mean"]["value"], m["fsi_target"]["value"] = 60.0, 45.0, 2.5
    v = generate(prefer(it, "tower_in_park"), site, seed=7)
    bm = v["metrics"]["buildable"]
    towers = [b for b in v["buildings"] if b.get("typology") == "tower_in_park"]
    assert towers and min(b["floors"] for b in towers) >= 8
    # each tower keeps k x its own height / 2 on its side; a taller neighbour makes the pair a
    # little short of k x the taller height (reported: ok share), never below the global floor
    assert bm["gap_to_height_median"] >= 0.45 and bm["spacing_violations"] == 0
    assert bm["coverage"] <= 0.45
    rule = next(r for r in v["rules"] if r["id"] == "R-MAS-LIGHT")
    assert "x their height" in rule["statement"]


def test_generic_limits_are_minimums(intent: dict, site: dict) -> None:
    s = copy.deepcopy(site)
    hc = copy.deepcopy(next(h for h in s["hard_constraints"] if h["kind"] == "fsi_max"))
    hc.update(id="01H0000000000000000000SIDE", kind="setback_side", value=5.0, unit="m")
    s["hard_constraints"].append(hc)
    ctx = massing_ctx(prefer(intent, "terrace_row"), s)
    for b, plan in _plans(ctx):
        free, party, _ = plan._side_lines()
        for lines in (free, party):
            if not lines.is_empty:
                assert b.footprint.distance(lines) >= 5.0 - TOL, b.id


def test_dcpr_open_spaces_win_in_comply_mode(mumbai_intent: dict, mumbai_site: dict) -> None:
    """Rows want party walls; DCPR Table A asks for side open spaces: the code wins."""
    v = generate(prefer(mumbai_intent, "terrace_row"), mumbai_site, seed=42)
    assert v["constraint_report"] == {"passed": True, "violations": []}
    bm = v["metrics"]["buildable"]
    assert bm["attached_share"] == 0.0 and bm["setback_side_m"] >= 3.6 - TOL
    rule = next(r for r in v["rules"] if r["id"] == "R-MAS-BUILDABLE")
    assert "code" in rule["rationale"] and rule["provenance"]["source"] == "code"


def test_fsi_shortfall_is_reported(intent: dict, site: dict) -> None:
    it = copy.deepcopy(intent)
    it["massing"]["fsi_target"]["value"] = 4.0
    v = generate(prefer(it, "courtyard_house"), site, seed=3)
    short = v["metrics"]["block_metrics"]["fsi_shortfall"]
    # kernel 0.8.0: the shortfall names the height caps that bind, with how many plots
    assert "height caps bind" in short["text"]
    assert any(label in short["text"] for label in s4_massing.CAP_LABELS.values())
    assert short["achieved_fsi"] == v["metrics"]["fsi_achieved"]
    at_cap = v["metrics"]["block_metrics"]["volume"]["plots_at_cap"]
    assert sum(at_cap.values()) > 0


def test_tall_typologies_take_the_floor_area(intent: dict, site: dict) -> None:
    """Kernel 0.8.0: the built-up area is conserved; towers rise until the target is held or
    their height caps bind (reported)."""
    it = copy.deepcopy(intent)
    m = it["massing"]
    m["height_max"]["value"], m["height_mean"]["value"] = 80.0, 30.0
    m["height_variance"]["value"], m["fsi_target"]["value"] = 2.0, 2.0
    ctx = massing_ctx(prefer(it, "tower_in_park"), site)
    vol = ctx.state["volume"]
    assert vol["built_m2"] >= 0.99 * vol["goal_m2"] or sum(vol["plots_at_cap"].values()) > 0
    heights = [b.height for b in ctx.state["buildings"] if b.structure == "building"]
    assert max(heights) <= 80.0 + 1e-6
    assert max(heights) > 30.0  # above the mean: the volume, not the mean height, sets them


# ------------------------------------------------------------------------------ metrics, off switch


def test_off_keeps_plots_as_buildings_and_metrics_compare(intent: dict, site: dict) -> None:
    off = generate(prefer(intent, "off"), site, seed=42)
    same = generate(intent, site, seed=42, options=KernelOptions(typology=False))
    assert off["buildings"] == same["buildings"]
    assert off["version_stamp"]["kernel_options"]["typology"] is False
    assert all("typology" not in b for b in off["buildings"] + off["blocks"])
    assert "R-BLK-TYPOLOGY" not in {r["id"] for r in off["rules"]}
    on = generate(intent, site, seed=42)
    for v in (off, on):
        bm = v["metrics"]["buildable"]
        assert 0 <= bm["breathability"] <= 1
        assert v["scores"]["breathability"] == bm["breathability"]
    breath = [v["metrics"]["buildable"]["breathability"] for v in (off, on)]
    assert breath[1] > breath[0]
    assert "kernel_options" in on["version_stamp"]
    assert "typology" not in on["version_stamp"]["kernel_options"]


def test_typology_designs_are_byte_identical_per_seed(intent: dict, site: dict) -> None:
    for pref in ("courtyard_house", "tower_in_park", "semi_detached"):
        a = generate(prefer(intent, pref), site, seed=5)
        b = generate(copy.deepcopy(prefer(intent, pref)), copy.deepcopy(site), seed=5)
        assert a["content_hash"] == b["content_hash"], pref


def test_semi_detached_pairs(intent: dict, site: dict) -> None:
    v = generate(prefer(intent, "semi_detached"), site, seed=42)
    bm = v["metrics"]["buildable"]
    assert 0.3 <= bm["attached_share"] <= 1.0
    assert bm["gap_median_m"] < 1.0 or bm["gap_p10_m"] < 0.2


def test_floors_follow_the_typology_character(intent: dict, site: dict) -> None:
    """Kernel 0.8.0: the character height (semi-detached: 4 floors) is the suggested height;
    with a target the character holds, no building rises above it."""
    it = copy.deepcopy(intent)
    it["massing"]["fsi_target"]["value"] = 0.3
    v = generate(prefer(it, "semi_detached"), site, seed=1)
    assert max(b["floors"] for b in v["buildings"]) <= typ.SPECS["semi_detached"].floors_max
    assert max(b["height_m"] for b in v["buildings"]) <= 4 * FLOOR_HEIGHT_M + 1e-6
    assert v["metrics"]["block_metrics"]["volume"]["above_character_height"] == 0
