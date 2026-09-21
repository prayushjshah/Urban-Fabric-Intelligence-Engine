"""W2b (data-driven plan): uses per building, parks by walking catchment, courts instead of bare
ground, water kept out of the blocks, parking in the podiums actually built, FSI recovered within
DCPR by courtyard blocks and data-backed character heights. Committed Mumbai demo fixtures only.
"""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path
from typing import Any

import pytest
from pingala_kernel import generate
from pingala_kernel import typology as typ
from pingala_kernel.core import KernelOptions, make_ctx
from pingala_kernel.stages import s8_parking
from pingala_schema import iter_errors
from shapely.geometry import Polygon, shape
from shapely.ops import unary_union

# the W2a briefs and Mumbai fixtures (tests run in importlib mode: load the module by path)
_spec = importlib.util.spec_from_file_location(
    "w2a_briefs", Path(__file__).with_name("test_w2a.py")
)
assert _spec is not None and _spec.loader is not None
_w2a = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_w2a)
courtyard, medieval = _w2a.courtyard, _w2a.medieval
mumbai_intent, mumbai_site = _w2a.mumbai_intent, _w2a.mumbai_site

USER = {"source": "user", "user_ref": {"user_id": "u"}, "note": "The brief."}


def _share(value: float, note: str = "measured", n: int = 120) -> dict[str, Any]:
    return {
        "value": value,
        "unit": "share",
        "provenance": {
            "source": "data",
            "note": note,
            "data_ref": {
                "level": "global",
                "statistic": "share",
                "n": n,
                "datasets": [{"kind": "use_stats", "id": "use_stats:global"}],
            },
        },
        "locked": False,
    }


def with_uses(
    intent: dict[str, Any],
    commercial: float = 0.1,
    civic: float = 0.0,
    active: float = 0.4,
    corner: float | None = 0.6,
) -> dict[str, Any]:
    it = copy.deepcopy(intent)
    it["uses"] = {
        "shares": {
            "residential": _share(1 - commercial - civic),
            "commercial": _share(commercial),
            "civic": _share(civic),
        },
        "active_frontage": {
            "arterial": _share(0.7),
            "collector": _share(0.5),
            "local": _share(0.3),
            "lane": _share(0.1),
            "pedestrian": _share(0.4),
        },
    }
    if corner is not None:
        it["uses"]["corner_active"] = _share(corner)
    it["street_edge"]["active_frontage_share"] = _share(active)
    return it


def _valid(v: dict[str, Any]) -> None:
    assert [e.message for e in iter_errors("DesignVariant", v)] == []


# ------------------------------------------------------------------------------ uses


def test_uses_follow_the_intent_shares_and_frontage(
    mumbai_intent: dict, mumbai_site: dict
) -> None:
    v = generate(with_uses(medieval(mumbai_intent), commercial=0.1), mumbai_site, seed=1)
    _valid(v)
    uses = v["metrics"]["block_metrics"]["uses"]
    shares = uses["floor_area_share"]
    assert shares.get("mixed", 0) > 0 and shares.get("commercial", 0) > 0
    assert shares["residential"] > 0.2
    assert uses["targets"]["active_ground_floors"] == 0.4
    rule = next(r for r in v["rules"] if r["id"] == "R-USE-ALLOC")
    assert "70% on arterials (n=120)" in rule["rationale"]
    assert rule["provenance"]["source"] == "data"
    assert v["constraint_report"]["passed"]


def test_without_uses_the_old_street_rule_stays(mumbai_intent: dict, mumbai_site: dict) -> None:
    it = medieval(mumbai_intent)
    it.pop("uses", None)
    v = generate(it, mumbai_site, seed=1)
    assert {b["use"] for b in v["buildings"]} <= {"residential", "mixed", "parking"}
    assert "uses" not in v["metrics"]["block_metrics"]
    assert not any(r["id"] == "R-USE-ALLOC" for r in v["rules"])


def test_every_corner_active_when_the_brief_asks(mumbai_intent: dict, mumbai_site: dict) -> None:
    it = with_uses(medieval(mumbai_intent), commercial=0.0, active=1.0, corner=1.0)
    v = generate(it, mumbai_site, seed=1)
    fronting = [b for b in v["buildings"] if b.get("structure") != "podium"]
    assert fronting and all(b["use"] in ("mixed", "commercial") for b in fronting)


def test_civic_is_reported_not_forced_under_dcpr(mumbai_intent: dict, mumbai_site: dict) -> None:
    v = generate(with_uses(medieval(mumbai_intent), civic=0.2), mumbai_site, seed=1)
    uses = v["metrics"]["block_metrics"]["uses"]
    assert "civic" not in uses["floor_area_share"]  # DCPR Table A: no row for civic <= 32 m
    assert "not placed" in (uses["civic_note"] or "")
    assert v["metrics"]["buildable"]["plots_open"] <= 2  # civic plots were not emptied


# ------------------------------------------------------------------------------ open space


def test_parks_serve_every_home_and_no_block_land_is_bare(
    mumbai_intent: dict, mumbai_site: dict
) -> None:
    for it in (courtyard(mumbai_intent), medieval(mumbai_intent)):
        v = generate(it, mumbai_site, seed=7)
        _valid(v)
        os_ = v["metrics"]["block_metrics"]["open_space"]
        assert os_["homes_within_catchment"] == 1.0
        assert os_["public_share"] >= 0.25 - 1e-6  # DCPR Reg. 27 LOS
        blocks = unary_union([shape(b["geometry"]) for b in v["blocks"]])
        covered = unary_union(
            [shape(p["geometry"]) for p in v["parcels"]]
            + [shape(s["geometry"]) for s in v["open_spaces"]]
        )
        bare = blocks.difference(covered.buffer(0.05))
        assert bare.area < 0.005 * blocks.area, bare.area


def test_a_tight_catchment_adds_parks(mumbai_intent: dict, mumbai_site: dict) -> None:
    def parks(reach: float) -> tuple[int, float]:
        it = medieval(mumbai_intent)
        it["open_space"]["ratio"]["value"] = 0.05
        it["open_space"]["catchment_m"] = {
            "value": reach, "unit": "m", "provenance": USER, "locked": False,
        }
        ctx = make_ctx(it, mumbai_site, 1)
        from pingala_kernel.stages import s1_network, s2_attractors, s3_parcels

        for run in (s1_network.run, s2_attractors.run, s3_parcels.run):
            run(ctx)
        plan = ctx.state["open_space_plan"]
        assert plan["catchment_m"] == reach
        return plan["catchment_parks"], plan["planned_served_share"]

    near, served_near = parks(60.0)
    far, served_far = parks(400.0)
    assert near > far and served_far == 1.0 and served_near > 0.5


def test_water_is_kept_out_of_the_blocks(mumbai_intent: dict, mumbai_site: dict) -> None:
    site = copy.deepcopy(mumbai_site)
    b = shape(site["boundary"])
    c = b.centroid
    pond = Polygon(
        [(c.x - 40, c.y - 30), (c.x + 40, c.y - 30), (c.x + 40, c.y + 30), (c.x - 40, c.y + 30)]
    )
    site["context"]["features"] = [
        {
            "kind": "water",
            "geometry": {"type": "Polygon", "coordinates": [list(pond.exterior.coords)]},
            "source": "test",
        }
    ]
    v = generate(courtyard(mumbai_intent), site, seed=1)
    _valid(v)
    water = [s for s in v["open_spaces"] if s["kind"] == "water"]
    assert water
    for blk in v["blocks"]:
        assert shape(blk["geometry"]).intersection(pond).area < 1.0
    note = v["metrics"]["block_metrics"]["open_space"]["water"]
    assert note["features"] == 1 and note["removed_m2"] > 1000
    assert "Flood and drainage not considered" in note["note"]
    rule = next(r for r in v["rules"] if r["id"] == "R-OS-WATER")
    assert rule["applies_to"] == [s["id"] for s in water]


def test_no_hydrology_data_is_said_not_hidden(mumbai_intent: dict, mumbai_site: dict) -> None:
    v = generate(courtyard(mumbai_intent), mumbai_site, seed=1)
    note = v["metrics"]["block_metrics"]["open_space"]["water"]
    assert note["data"] is False and note["note"].startswith("Water not considered: no")


# ------------------------------------------------------------------------------ parking


def test_parking_follows_the_podiums_built(mumbai_intent: dict, mumbai_site: dict) -> None:
    v = generate(mumbai_intent, mumbai_site, seed=1)
    d = v["metrics"]["block_metrics"]["parking"]
    podium_m2 = sum(
        shape(b["footprint"]).area * b["floors"]
        for b in v["buildings"]
        if b.get("structure") == "podium"
    )
    assert d["podium_floor_area_m2"] == pytest.approx(podium_m2, abs=1.0)
    assert d["podium"] == min(int(podium_m2 // s8_parking.SPACE_M2), d["required"] - d["on_street"])
    assert d["on_street"] + d["podium"] + d["basement"] == d["required"]
    assert v["metrics"]["parking_provided"] == d["required"]


def test_car_free_brief_parks_nothing_on_the_street(
    mumbai_intent: dict, mumbai_site: dict
) -> None:
    it = courtyard(mumbai_intent)
    it["mobility"]["car_access_level"]["value"] = "none"
    it["mobility"]["parking"]["ratio_per_100m2"]["value"] = 1.0
    v = generate(it, mumbai_site, seed=1)
    d = v["metrics"]["block_metrics"]["parking"]
    assert d["car_free"] and d["on_street"] == 0 and d["required"] > 0
    assert d["podium"] + d["basement"] == d["required"]
    rule = next(r for r in v["rules"] if r["id"] == "R-MOB-PARKING")
    assert "none on the street" in rule["statement"] and "keeps cars out" in rule["rationale"]


# ------------------------------------------------------------------------------ FSI within the code


def test_courtyard_blocks_recover_fsi_within_dcpr(mumbai_intent: dict, mumbai_site: dict) -> None:
    it = courtyard(mumbai_intent)
    rows = generate(it, mumbai_site, seed=1, options=KernelOptions(amalgamate=False))
    blocks = generate(it, mumbai_site, seed=1)
    _valid(blocks)
    assert blocks["constraint_report"]["passed"]
    got = blocks["metrics"]["block_metrics"]["courtyard_blocks"]
    assert got["blocks"] >= 3
    assert got["floor_area_courtyard_blocks_m2"] > got["floor_area_rows_m2"]
    assert blocks["metrics"]["fsi_achieved"] > 1.5 * rows["metrics"]["fsi_achieved"]
    assert all(b["floors"] <= 3 for b in blocks["buildings"])  # the brief's 3 floors hold
    courts = [s for s in blocks["open_spaces"] if s["id"].startswith("os-court-")]
    assert courts
    light = blocks["metrics"]["buildable"]
    assert light["light_well_missing"] <= 0.1 * light["light_well_needed"]


def test_character_height_follows_measured_heights(mumbai_intent: dict) -> None:
    it = medieval(mumbai_intent)  # 21.2 m mean, 28% measured
    ctx = make_ctx(it, {"boundary": {"type": "Polygon", "coordinates": [
        [[0, 0], [100, 0], [100, 100], [0, 100], [0, 0]]]}, "id": "s"}, 1)
    prof = typ.profile("informal_organic", "hot_humid")
    floors, basis = typ.character_floors(ctx, typ.SPECS["informal_organic"], prof)
    assert floors == 6 and "measured mean height" in basis
    modelled = copy.deepcopy(it)
    modelled["massing"]["height_mean"]["provenance"]["data_ref"]["measured_share"] = 0.1
    ctx = make_ctx(modelled, ctx.site, 1)
    assert typ.character_floors(ctx, typ.SPECS["informal_organic"], prof)[0] == 4


def test_the_fsi_gap_is_explained_with_numbers(mumbai_intent: dict, mumbai_site: dict) -> None:
    v = generate(medieval(mumbai_intent), mumbai_site, seed=1)
    gap = v["metrics"]["block_metrics"]["fsi_shortfall"]
    assert gap["achieved_fsi"] < gap["goal_fsi"]
    for key in ("streets_share", "public_open_share", "plot_coverage", "floors_needed"):
        assert key in gap
    assert "floors to reach" in gap["text"] and "Streets take" in gap["text"]
