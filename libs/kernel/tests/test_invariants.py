"""T058 — stage invariants: valid schema and geometry, constraints honoured, locks kept."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from pingala_kernel import generate
from pingala_schema import factories as f
from pingala_schema import invariants as inv
from pingala_schema import iter_errors
from shapely.geometry import shape


def _errors(variant: dict[str, Any]) -> list[str]:
    return [f"{list(e.absolute_path)}: {e.message}" for e in iter_errors("DesignVariant", variant)]


@pytest.mark.parametrize("seed", [1, 42, 999])
def test_variant_is_schema_valid_and_passes_ups_invariants(
    intent: dict, site: dict, seed: int
) -> None:
    variant = generate(intent, site, seed=seed)
    assert _errors(variant) == []
    inv.check_all(variant, site, intent)


def test_irregular_site(intent: dict, irregular_site: dict) -> None:
    variant = generate(intent, irregular_site, seed=3)
    assert _errors(variant) == []
    inv.check_variant_geometry(variant, irregular_site)
    assert variant["buildings"], "irregular site should still receive buildings"


def test_produces_a_real_district(intent: dict, site: dict) -> None:
    v = generate(intent, site, seed=42)
    classes = {e["class"] for e in v["network"]["edges"]}
    assert {"collector", "local"} <= classes
    assert len(v["blocks"]) >= 4
    assert len(v["parcels"]) >= len(v["blocks"])
    assert len(v["buildings"]) >= 20
    assert v["open_spaces"], "plaza attractor should create open space"
    assert v["metrics"]["fsi_achieved"] > 0
    assert v["rules"] and all(r["provenance"] for r in v["rules"])
    # every building references at least one rule that exists
    rule_ids = {r["id"] for r in v["rules"]}
    assert all(set(b["rule_refs"]) <= rule_ids for b in v["buildings"])


def test_buildings_do_not_overlap_streets_or_each_other(intent: dict, site: dict) -> None:
    v = generate(intent, site, seed=11)
    roads = [
        shape(e["geometry"]).buffer(e["row_width_m"] / 2 - 0.05) for e in v["network"]["edges"]
    ]
    feet = [shape(b["footprint"]) for b in v["buildings"]]
    for i, a in enumerate(feet):
        assert not any(a.intersects(r) for r in roads), v["buildings"][i]["id"]
        for b in feet[i + 1 :]:
            assert a.intersection(b).area < 0.01


def test_hard_constraints_are_never_exceeded(intent: dict, site: dict) -> None:
    tight = copy.deepcopy(site)
    for hc in tight["hard_constraints"]:
        if hc["kind"] == "fsi_max":
            hc["value"] = 0.8
        if hc["kind"] == "height_max":
            hc["value"] = 15.0
    v = generate(intent, tight, seed=42)
    assert v["metrics"]["fsi_achieved"] <= 0.8 + 1e-6
    assert max(b["height_m"] for b in v["buildings"]) <= 15.0 + 1e-6
    assert v["constraint_report"]["passed"] is True


def test_min_road_width_constraint_widens_lanes(intent: dict, site: dict) -> None:
    s = copy.deepcopy(site)
    s["hard_constraints"].append(
        {
            "id": f.fid("hc:roadmin"),
            "kind": "road_width_min",
            "value": 6.0,
            "unit": "m",
            "applies_to": {"scope": "site"},
            "provenance": f.prov_code("udcpr", "Reg. 3.3.1"),
        }
    )
    v = generate(intent, s, seed=42)
    assert min(e["row_width_m"] for e in v["network"]["edges"]) >= 6.0


def test_locked_road_is_kept_verbatim(intent: dict, site: dict) -> None:
    base = generate(intent, site, seed=42)
    road = next(e for e in base["network"]["edges"] if e["class"] == "collector")
    locked_intent = copy.deepcopy(intent)
    locked_intent["locks"] = [
        {
            "id": f.fid("lock:road"),
            "kind": "road",
            "geometry": road["geometry"],
            "values": {"class": road["class"], "row_width_m": road["row_width_m"]},
            "created_by": f.fid("user:designer"),
        }
    ]
    for seed in (1, 2, 3):
        v = generate(locked_intent, site, seed=seed)
        kept = [e for e in v["network"]["edges"] if e["locked"]]
        assert len(kept) == 1
        assert kept[0]["geometry"] == road["geometry"]
        assert kept[0]["row_width_m"] == road["row_width_m"]


def test_locked_attractor_position_is_kept(intent: dict, site: dict) -> None:
    x0, y0 = f.ORIGIN
    pos = {"type": "Point", "coordinates": [x0 + 300.0, y0 + 220.0]}
    locked = copy.deepcopy(intent)
    locked["attractors"][0].update({"location_rule": "explicit", "position": pos, "locked": True})
    v = generate(locked, site, seed=9)
    assert v["attractors"][0]["position"] == pos
    assert v["attractors"][0]["locked"] is True


def test_heights_follow_the_measured_square_profile(intent: dict, site: dict) -> None:
    """Kernel 0.8.0 (#16): the attractor Gaussian is gone; near a square (the plaza attractor)
    the suggested heights follow the profile measured on official heights, not a preset."""
    from pingala_kernel import STAGES, heightpolicy
    from pingala_kernel.core import make_ctx

    ctx = make_ctx(intent, site, 42)
    for _, _, run in STAGES[:4]:
        run(ctx)
    pol = ctx.state["height_policy"]
    g = pol.gradients["square"]
    assert g.n_places >= heightpolicy.MIN_PLACES[g.level]
    a = ctx.state["attractors"][0].position
    near = [pp.factor for pid, pp in pol.plots.items() if pp.distances.get("square", 1e9) < 12]
    far = max(pol.plots.values(), key=lambda pp: pp.distances.get("square", 0.0))
    assert a is not None and near
    assert all(abs(x - g.factor(0.0)) < 0.05 for x in near)
    assert far.factor == pytest.approx(g.factor(far.distances["square"]), rel=1e-3)
    assert g.factor(200.0) == 1.0  # from the reference band on: no effect
    v = generate(intent, site, seed=42)
    rule = next(r for r in v["rules"] if r["id"] == "R-MAS-HEIGHT-POLICY")
    assert rule["provenance"]["source"] == "data"
    assert rule["provenance"]["data_ref"]["datasets"][0]["kind"] == "height_context"


@pytest.mark.parametrize("seed", [122801817285787, 37484092515629, 44675826447161])
def test_regression_topology_exceptions_on_real_site(seed: int) -> None:
    """These seeds raised GEOS TopologyException on the Mumbai demo site before robust overlays."""
    import json
    from pathlib import Path

    here = Path(__file__).parent / "fixtures"
    site = json.loads((here / "mumbai_demo_site.json").read_text(encoding="utf-8"))
    intent = json.loads((here / "mumbai_demo_intent.json").read_text(encoding="utf-8"))
    variant = generate(intent, site, seed=seed)
    assert _errors(variant) == []
    inv.check_variant_geometry(variant, site)
    assert variant["constraint_report"]["passed"] is True


def test_overlay_survives_mixed_dimension_repair(monkeypatch: pytest.MonkeyPatch) -> None:
    """A repaired input that keeps a dangling line ("Overlay input is mixed-dimension", R&D
    scenarios S0033 / S0195 in stage 4 ``_trim_rear``) falls back to its areal parts."""
    import shapely
    from pingala_kernel import core
    from shapely.geometry import GeometryCollection, LineString, box

    mixed = GeometryCollection([box(0, 0, 10, 10), LineString([(10, 5), (20, 5)])])
    with pytest.raises(shapely.errors.GEOSException):  # the precision overlay refuses it
        shapely.intersection(mixed, box(5, 0, 15, 10), grid_size=core.PRECISION_M)
    real = shapely.intersection

    def first_try_fails(a, b, **kw):
        if "grid_size" not in kw:
            raise shapely.errors.GEOSException("TopologyException: side location conflict")
        return real(a, b, **kw)

    monkeypatch.setattr(core.shapely, "intersection", first_try_fails)
    out = core.overlay("intersection", mixed, box(5, 0, 15, 10))
    assert out.area == pytest.approx(50.0)
