"""Kernel 0.8.0: volume conservation, the data-backed height policy and the three previews."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from pingala_kernel import STAGES, generate, heightpolicy, volume
from pingala_kernel.core import FLOOR_HEIGHT_M, make_ctx
from pingala_kernel.validation import spacing_pairs
from pingala_schema import iter_errors
from shapely.geometry import box, mapping, shape

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def mumbai_site() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_site.json").read_text(encoding="utf-8"))


@pytest.fixture
def mumbai_intent() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_intent.json").read_text(encoding="utf-8"))


class _B:
    def __init__(self, b: dict[str, Any]) -> None:
        self.id, self.parcel_id = b["id"], b["parcel_id"]
        self.footprint, self.height = shape(b["footprint"]), float(b["height_m"])


def _bua(buildings: list[dict[str, Any]], podiums: set[str] = frozenset()) -> float:  # type: ignore[assignment]
    return sum(
        shape(b["footprint"]).area * b["floors"]
        for b in buildings
        if b.get("structure") != "podium" and b["id"] not in podiums
    )


def _massing_ctx(intent: dict[str, Any], site: dict[str, Any], seed: int = 42) -> Any:
    ctx = make_ctx(intent, site, seed)
    for _, _, run in STAGES[:4]:
        run(ctx)
    return ctx


# ------------------------------------------------------------------------------ the invariant


@pytest.mark.parametrize("which", ["generic", "dcpr"])
def test_plate_times_floors_is_the_allocation_per_plot(
    which: str, intent: dict, site: dict, mumbai_intent: dict, mumbai_site: dict
) -> None:
    it, st = (intent, site) if which == "generic" else (mumbai_intent, mumbai_site)
    ctx = _massing_ctx(it, st)
    vol = ctx.state["volume"]
    main = [b for b in ctx.state["buildings"] if b.structure == "building" and b.counts_in_fsi]
    built = sum(b.gross_area for b in main)
    # the report is the geometry
    assert vol["built_m2"] == pytest.approx(built, abs=1.0)
    assert vol["max_plot_deviation"] <= volume.TOL
    # the goal is placed, or what is missing is reported with the caps that bind
    assert built + vol["shortfall_m2"] == pytest.approx(vol["goal_m2"], rel=volume.TOL)
    if vol["shortfall_m2"] > 0:
        assert sum(vol["plots_at_cap"].values()) > 0
    # the goal never exceeds the FSI cap
    assert built <= min(ctx.limits.fsi_max, 1e9) * ctx.site_area * (1 + 1e-6)


def test_previews_hold_the_same_built_up_area(mumbai_intent: dict, mumbai_site: dict) -> None:
    v = generate(mumbai_intent, mumbai_site, seed=1)
    assert [e for e in iter_errors("DesignVariant", v)] == []
    pv = v["previews"]
    designed = _bua(v["buildings"])
    assert pv["as_designed"]["built_area_m2"] == pytest.approx(designed, abs=1.0)
    for mode in ("max_height", "max_footprint"):
        got = _bua(pv[mode]["buildings"])
        assert got == pytest.approx(designed, rel=volume.TOL), mode
        assert pv[mode]["metrics"]["built_area_m2"] == pytest.approx(got, abs=1.0)
        pairs, _ = spacing_pairs([_B(b) for b in pv[mode]["buildings"]])
        assert pairs == [] and pv[mode]["metrics"]["spacing_violations"] == 0
        assert {b["id"] for b in pv[mode]["buildings"]} <= {b["id"] for b in v["buildings"]}
    hi = pv["max_height"]["metrics"]
    lo = pv["max_footprint"]["metrics"]
    ad = pv["as_designed"]
    assert hi["floors_max"] >= ad["floors_max"] >= lo["floors_min"]
    assert lo["coverage"] >= hi["coverage"] - 1e-9


def test_previews_are_deterministic(intent: dict, site: dict) -> None:
    a = generate(intent, site, seed=7)
    b = generate(intent, site, seed=7)
    assert a["previews"] == b["previews"] and a["content_hash"] == b["content_hash"]


def test_no_floors_are_removed_for_spacing(mumbai_intent: dict, mumbai_site: dict) -> None:
    """0.7.0 lowered the taller building of a pair too close; 0.8.0 reshapes and keeps the
    floor area (none lost unless the height caps bind)."""
    v = generate(mumbai_intent, mumbai_site, seed=42)
    vol = v["metrics"]["block_metrics"]["volume"]
    assert v["metrics"]["buildable"]["spacing_violations"] == 0
    assert vol["lost_to_spacing_m2"] <= 0.01 * vol["goal_m2"]


def test_lower_height_cap_grows_plates_not_shortfall(intent: dict, site: dict) -> None:
    """A lower height (a user cap) keeps the floor area where the plots have room: plates
    grow or the area moves to other plots."""
    base = generate(intent, site, seed=3)
    low = copy.deepcopy(site)
    cap = max(b["height_m"] for b in base["buildings"]) - 2 * FLOOR_HEIGHT_M
    for hc in low["hard_constraints"]:
        if hc["kind"] == "height_max":
            hc["value"] = cap
    v = generate(intent, low, seed=3)
    assert max(b["height_m"] for b in v["buildings"]) <= cap + 1e-6
    vb, vl = base["metrics"]["block_metrics"]["volume"], v["metrics"]["block_metrics"]["volume"]
    if vl["shortfall_m2"] > vb["shortfall_m2"] + 1.0:
        assert sum(vl["plots_at_cap"].values()) > 0  # only because caps bind
    cov = [x["metrics"]["block_metrics"]["ground_coverage"] for x in (base, v)]
    assert cov[1] >= cov[0] - 0.01


# ------------------------------------------------------------------------------ height policy


def test_snapshot_has_provenance() -> None:
    s = heightpolicy.snapshot()
    assert s["dataset"] == "pingala-height-context"
    srcs = {x["source_id"] for x in s["sources"] if x["layer"] == "heights"}
    assert {"nyc_building_footprints", "nl_3dbag"} <= srcs
    assert all(x["licence"] and x["collected_at"] for x in s["sources"])
    assert s["place_index"] and s["places"]


def _with_water(site: dict[str, Any], width: float = 30.0) -> dict[str, Any]:
    s = copy.deepcopy(site)
    minx, miny, maxx, maxy = shape(s["boundary"]).bounds
    strip = box(minx - 60, miny - width - 5, maxx + 60, miny - 5)
    s["context"]["features"] = [
        *(s["context"].get("features") or []),
        {"kind": "water", "geometry": mapping(strip), "source": "test"},
    ]
    return s


def test_water_profile_is_the_measured_one(intent: dict, site: dict) -> None:
    ctx = _massing_ctx(intent, _with_water(site))
    pol = ctx.state["height_policy"]
    g = pol.gradients["water"]
    spec = heightpolicy.snapshot()["features"]["water"]
    group = spec["groups"][g.group]
    assert g.ratios[0] == pytest.approx(group["ratio"][0])
    assert g.n_places == group["n_places"] >= heightpolicy.MIN_PLACES[g.level]
    near = [pp for pp in pol.plots.values() if pp.distances.get("water", 1e9) < 12.5]
    assert near
    for pp in pol.plots.values():  # the factor is the product of the measured profiles
        expected = 1.0
        for a in pol.applied():
            expected *= a.factor(pp.distances[a.kind])
        assert pp.factor == pytest.approx(expected, rel=1e-3)
    assert all(abs(pp.distances["water"]) < 12.5 for pp in near)
    summary = heightpolicy.summary(ctx, pol)
    assert any(x["kind"] == "water" for x in summary["gradients"])
    assert summary["terrain"].startswith("Terrain not considered")


def test_no_feature_no_gradient(intent: dict, site: dict) -> None:
    it = copy.deepcopy(intent)
    it["attractors"] = []
    ctx = _massing_ctx(it, site)
    pol = ctx.state["height_policy"]
    assert pol.applied() == []
    assert all(pp.factor == 1.0 for pp in pol.plots.values())
    head, why = heightpolicy.statement(ctx, pol)
    assert "even" in head and "Terrain not considered" in why


def test_explicit_brief_height_is_not_capped_by_suggestions(intent: dict, site: dict) -> None:
    it = copy.deepcopy(intent)
    node = it["massing"]["height_max"]
    node["provenance"] = {"source": "user", "user_ref": {"user_id": "01J00000000000000000000000"}}
    ctx = _massing_ctx(it, _with_water(site))
    pol = ctx.state["height_policy"]
    assert pol.explicit
    assert all(pp.cap_m == float("inf") for pp in pol.plots.values())
    assert pol.envelope_cap(next(iter(pol.plots)), box(0, 0, 1, 1), 3.0) == float("inf")
    _, why = heightpolicy.statement(ctx, pol)
    assert "brief sets the maximum height" in why


def test_user_hw_ratio_is_the_envelope(intent: dict, site: dict) -> None:
    it = copy.deepcopy(intent)
    it["street_edge"]["hw_ratio"] = {
        "value": 0.5,
        "unit": "ratio",
        "provenance": {"source": "user", "user_ref": {"user_id": "01J00000000000000000000000"}},
    }
    ctx = _massing_ctx(it, site)
    pol = ctx.state["height_policy"]
    envs = [e for pp in pol.plots.values() for _, _, e, _ in pp.envelopes]
    assert envs and all(e.ratio == 0.5 and e.source == "user" for e in envs)
    # every building keeps the envelope, or is no taller than its typology's least floors
    for b in ctx.state["buildings"]:
        if b.structure != "building":
            continue
        plan = ctx.state["plan_of"][b.id]
        cap = pol.envelope_cap(b.parcel_id, b.footprint, float(plan.front))
        assert b.floors * FLOOR_HEIGHT_M <= max(cap, plan.min_floors * FLOOR_HEIGHT_M) + 1e-6


def test_towers_without_measured_ratios_have_no_envelope() -> None:
    assert "tower_in_park" in heightpolicy.LARGE_LOTS
    place = heightpolicy.Place(None, "south_asia", None)
    assert heightpolicy._street_group("tower_in_park", place, "local", generic=False) is None
    assert heightpolicy._street_group("terrace_row", place, "local", generic=True) is not None
