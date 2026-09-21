"""T204/T205 — per-building code checks and code-aware massing (Constitution V).

The Mumbai demo site carries the DCPR 2034 pack (suburbs, residential zone), so every generated
building is checked against Reg. 41 Table A side/rear open spaces, Table 18A front set-backs and
Reg. 19 road width, and massing must honour those limits geometrically.
"""

from __future__ import annotations

import copy
import json
import time
from pathlib import Path
from typing import Any

import pytest
from pingala_kernel import KernelOptions, codecheck, generate
from pingala_kernel.core import FLOOR_HEIGHT_M, make_ctx
from pingala_kernel.evaluate import constraint_report, metrics
from pingala_kernel.stages import s1_network, s3_parcels, s4_massing
from pingala_schema import factories as f
from pingala_schema import iter_errors
from shapely.geometry import LineString, box, shape

FIXTURES = Path(__file__).parent / "fixtures"
SIDE_RULE = "dcpr.41.2.table_a.side_open_space"
REAR_RULE = "dcpr.41.2.table_a.rear_open_space"
ROAD_RULE = "dcpr.19.table6.min_road_width"


@pytest.fixture
def mumbai_site() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_site.json").read_text(encoding="utf-8"))


@pytest.fixture
def mumbai_intent() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_intent.json").read_text(encoding="utf-8"))


def _cid(site: dict[str, Any], rule_id: str) -> str:
    return f.fid(f"hc:{site['id']}:dcpr:{rule_id}")


def _single_plot_ctx(site: dict[str, Any], intent: dict[str, Any], width: float) -> Any:
    """A hand-built district: one 9 m local street and one ``width`` x 20 m plot behind it."""
    ctx = make_ctx(intent, site, seed=1)
    x0, y0 = 272700.0, 2115400.0
    street = LineString([(x0 - 50, y0 - 4.5), (x0 + 80, y0 - 4.5)])
    ctx.state["edges"] = [s1_network.Edge(street, "local", 9.0, 4.5, False, False, "R-NET-local")]
    ctx.state["edges"][0].id = "e-local-000"
    ctx.state["road_union"] = street.buffer(4.5)
    ctx.state["parcels"] = [
        s3_parcels.Parcel("p-0000", "b-000", box(x0, y0, x0 + width, y0 + 20), width, 20)
    ]
    return ctx


# ------------------------------------------------------------------------------ T205 unit


def test_generic_or_unknown_packs_skip_code_checks(intent: dict, site: dict) -> None:
    ctx = make_ctx(intent, site, seed=1)  # GS-01 declares udcpr, which has no rule files yet
    assert codecheck.for_ctx(ctx) is None
    generic = copy.deepcopy(site)
    generic["code_pack"] = {"id": "generic", "version": "1"}
    assert codecheck.for_ctx(make_ctx(intent, generic, seed=1)) is None


def test_tall_building_on_narrow_plot_violates_side_open_space_then_massing_fixes_it(
    mumbai_site: dict, mumbai_intent: dict
) -> None:
    ctx = _single_plot_ctx(mumbai_site, mumbai_intent, width=24.0)
    code = codecheck.for_ctx(ctx)
    assert code is not None
    parcel = ctx.state["parcels"][0]
    x0, y0 = parcel.geom.bounds[:2]
    # Naive party-wall footprint: full plot width, 4.5 m front set-back, 25.6 m (8 floors) tall.
    naive = box(x0 + 0.05, y0 + 4.5, x0 + 23.95, y0 + 18.0)
    tower = s4_massing.Building("bl-0000", parcel.id, naive, 8, "residential", "local")
    ctx.state["buildings"] = [tower]

    found = {v["constraint_id"]: v for v in code.violations()}
    side = found[_cid(mumbai_site, SIDE_RULE)]
    assert side["element_ids"] == ["bl-0000"]
    assert side["limit"] == pytest.approx(8 * FLOOR_HEIGHT_M / 5)  # Table A small plot: H/5
    assert side["actual"] < 0.1
    assert "Reg. 41(2)(i)(a)" in side["message"]
    rear = found[_cid(mumbai_site, REAR_RULE)]  # 2 m behind the footprint is less than H/5
    assert (rear["actual"], rear["limit"]) == (2.0, pytest.approx(5.12))
    report = constraint_report(ctx, metrics_stub(ctx))
    assert report["passed"] is False

    # T204: code-aware massing insets the footprint from side and rear boundaries instead.
    plan = s4_massing.PlotPlan.create(ctx, code, parcel, s4_massing.Params.from_ctx(ctx))
    assert plan is not None
    floors, footprint = plan.best(8)
    tower.floors, tower.footprint = floors, footprint
    assert code.violations() == []
    assert floors * footprint.area > 0.2 * parcel.geom.area


def metrics_stub(ctx: Any) -> dict[str, Any]:
    ctx.state.setdefault("blocks", [])
    ctx.state.setdefault("open_space_ratio", 1.0)
    ctx.state.setdefault("parking", {"basement": 10_000})
    ctx.state.setdefault("nmt_length_m", 0.0)
    return metrics(ctx)


def test_plot_too_narrow_for_any_open_space_gets_no_building(
    mumbai_site: dict, mumbai_intent: dict
) -> None:
    ctx = _single_plot_ctx(mumbai_site, mumbai_intent, width=8.0)
    code = codecheck.for_ctx(ctx)
    params = s4_massing.Params.from_ctx(ctx)
    plan = s4_massing.PlotPlan.create(ctx, code, ctx.state["parcels"][0], params)
    assert plan is None or plan.best(8) is None  # 8 m - 2 x 3.6 m leaves no usable floor plate


def test_street_narrower_than_reg19_is_reported(mumbai_site: dict, mumbai_intent: dict) -> None:
    ctx = _single_plot_ctx(mumbai_site, mumbai_intent, width=30.0)
    x0, y0 = ctx.state["parcels"][0].geom.bounds[:2]
    lane = LineString([(x0 - 50, y0 - 2.0), (x0 + 80, y0 - 2.0)])  # a 4 m lane along the front
    ctx.state["edges"] = [s1_network.Edge(lane, "lane", 4.0, 2.0, False, False, "R-NET-lane")]
    code = codecheck.for_ctx(ctx)
    parcel = ctx.state["parcels"][0]
    fp = box(x0 + 5, y0 + 5, x0 + 25, y0 + 15)
    ctx.state["buildings"] = [
        s4_massing.Building("bl-0000", parcel.id, fp, 3, "residential", "lane")
    ]
    road = {v["constraint_id"]: v for v in code.violations()}[_cid(mumbai_site, ROAD_RULE)]
    assert (road["actual"], road["limit"]) == (4.0, 6.0)
    assert "Reg. 19" in road["message"] and road["element_ids"] == ["bl-0000"]


# ------------------------------------------------------------------------------ T204 kernel


def _streets(variant: dict[str, Any], site: dict[str, Any]) -> list[tuple[Any, float]]:
    inner = [(shape(e["geometry"]), e["row_width_m"]) for e in variant["network"]["edges"]]
    outer = [(shape(r["geometry"]), r["width_m"]) for r in site["context"]["adjacent_roads"]]
    return inner + outer


def _plot_access(variant: dict[str, Any], site: dict[str, Any]) -> dict[str, float]:
    """Widest street each plot abuts (within 1.5 m of its corridor), recomputed independently."""
    streets = _streets(variant, site)
    out = {}
    for p in variant["parcels"]:
        g = shape(p["geometry"])
        out[p["id"]] = max(
            (w for line, w in streets if g.distance(line) - w / 2 < 1.5), default=0.0
        )
    return out


def test_reg19_caps_height_by_abutting_road_width(mumbai_site: dict, mumbai_intent: dict) -> None:
    """Deep 30 x 45 m plots on 9 m streets, towers wanted up to 150 m: Table No 6 allows a
    high-rise building up to 70 m on a 9 m street, so floors are capped there (21 x 3.2 m)."""
    site = copy.deepcopy(mumbai_site)
    site["hard_constraints"] = [h for h in site["hard_constraints"] if h["kind"] != "fsi_max"]
    intent = copy.deepcopy(mumbai_intent)
    m, blocks, net = intent["massing"], intent["blocks"], intent["network"]
    m["height_min"]["value"], m["height_max"]["value"], m["height_mean"]["value"] = (
        60.0,
        150.0,
        110.0,
    )
    m["fsi_target"]["value"], m["building_depth"]["value"] = 20.0, 30.0
    m["ground_coverage"]["value"] = 0.8
    blocks["parcel_frontage"]["value"], blocks["parcel_depth"]["value"] = 30.0, 45.0
    blocks["size_min"]["value"], blocks["size_max"]["value"] = 6000.0, 12000.0
    blocks["courtyard_presence"]["value"] = 0.0
    net["intersection_spacing"]["value"], net["block_perimeter_max"]["value"] = 120.0, 600.0
    for cls in net["row_width_by_level"]:
        net["row_width_by_level"][cls]["value"] = 9.0
    # Kernel 0.6.0 sizes streets for the tallest building the intent allows (the governing
    # height, RFC-0013), so the 9 m streets are widened and the towers get their height:
    now = generate(intent, site, seed=42)
    need = codecheck.for_ctx(make_ctx(intent, site, 42))
    assert need is not None
    width = need.min_access_width(150.0)
    assert width is not None
    cars = [e for e in now["network"]["edges"] if e["class"] != "pedestrian"]
    assert min(e["row_width_m"] for e in cars) >= width.value - 1e-6
    # kernel 0.8.0: the design keeps the most floor area; the plates shrink with height under
    # Table A, so that (not Reg. 19 on the widened streets) is what stops the towers rising
    at_cap = now["metrics"]["block_metrics"]["volume"]["plots_at_cap"]
    assert at_cap and "code" not in at_cap and "code_height_limit" not in at_cap
    assert now["constraint_report"]["passed"] is True, now["constraint_report"]
    # With typologies off (kernel 0.5.0 behaviour) streets follow the lowest height, so Reg. 19
    # caps the towers on the 9 m streets:
    v = generate(intent, site, seed=42, options=KernelOptions(typology=False))
    assert [e for e in iter_errors("DesignVariant", v)] == []
    access = _plot_access(v, site)
    assert v["buildings"]
    for b in v["buildings"]:
        if access[b["parcel_id"]] < 12.0:
            assert b["height_m"] <= 70.0 + 1e-6, b
    assert max(b["height_m"] for b in v["buildings"]) == pytest.approx(21 * FLOOR_HEIGHT_M)
    height_rule = next(r for r in v["rules"] if r["id"] == "R-MAS-HEIGHT")
    assert "Reg. 19" in height_rule["rationale"]
    assert height_rule["provenance"]["source"] == "code"
    # DCPR is met; the 70 m towers stand closer than the global spacing floor (0.3 x height),
    # which typologies off do not repair: flagged, never silent
    sources = {x.get("source") for x in v["constraint_report"]["violations"]}
    assert "code" not in sources and sources <= {"default"}


@pytest.mark.parametrize("seed", [1, 42, 122801817285787])
def test_mumbai_demo_variant_passes_dcpr_and_report_is_honest(
    mumbai_site: dict, mumbai_intent: dict, seed: int
) -> None:
    v = generate(mumbai_intent, mumbai_site, seed=seed)
    assert v["constraint_report"] == {"passed": True, "violations": []}
    # Honest: independently measured, every building clears H/5 (min 3.6 m) from non-street edges
    # of its plot and every plot has a street of at least 6 m.
    access = _plot_access(v, mumbai_site)
    parcels = {p["id"]: shape(p["geometry"]) for p in v["parcels"]}
    streets = [line.buffer(w / 2 + 1.5) for line, w in _streets(v, mumbai_site)]
    for b in v["buildings"]:
        assert access[b["parcel_id"]] >= 6.0
        plot = parcels[b["parcel_id"]]
        other = plot.exterior
        for zone in streets:
            other = other.difference(zone)
        rect = plot.minimum_rotated_rectangle.exterior.coords
        sides = sorted(LineString(rect[i : i + 2]).length for i in (0, 1))
        large = plot.area > 1000 and sides[0] >= 20
        need = max(3.6 if b["use"] == "residential" else 4.5, b["height_m"] / (4 if large else 5))
        if not other.is_empty:
            assert shape(b["footprint"]).distance(other) >= need - 0.01, b["id"]
    assert any(r["id"] == "R-MAS-OPEN-SPACES" for r in v["rules"])
    code_rules = [r for r in v["rules"] if r["provenance"]["source"] == "code"]
    assert {r["provenance"]["code_ref"]["pack"] for r in code_rules} == {"dcpr"}


def test_broken_building_is_reported_with_its_id(mumbai_site: dict, mumbai_intent: dict) -> None:
    from pingala_kernel import STAGES

    ctx = make_ctx(mumbai_intent, mumbai_site, seed=42)
    for _, _, run in STAGES:
        run(ctx)
    victim = ctx.state["buildings"][0]
    victim.footprint = shape(
        next(p for p in ctx.state["parcels"] if p.id == victim.parcel_id).geom.buffer(-0.05)
    )
    victim.floors = 9
    report = constraint_report(ctx, metrics(ctx))
    assert report["passed"] is False
    ids = {
        v["constraint_id"] for v in report["violations"] if victim.id in v.get("element_ids", [])
    }
    assert _cid(mumbai_site, SIDE_RULE) in ids or _cid(mumbai_site, REAR_RULE) in ids


def test_code_mode_is_deterministic_and_fast(mumbai_site: dict, mumbai_intent: dict) -> None:
    generate(mumbai_intent, mumbai_site, seed=3)  # warm caches
    start = time.perf_counter()
    a = generate(mumbai_intent, mumbai_site, seed=7)
    elapsed = time.perf_counter() - start
    b = generate(copy.deepcopy(mumbai_intent), copy.deepcopy(mumbai_site), seed=7)
    assert a["content_hash"] == b["content_hash"]
    assert elapsed < 5.0


# ------------------------------------------------------------------------------ FSI yield


def test_yield_rises_towards_target_without_breaking_character(intent: dict, site: dict) -> None:
    v = generate(intent, site, seed=42)
    m = intent["massing"]
    heights = [b["height_m"] for b in v["buildings"]]
    assert v["metrics"]["fsi_achieved"] >= 1.3
    assert max(heights) <= m["height_max"]["value"] + 1e-6
    mean = sum(heights) / len(heights)
    assert mean <= m["height_mean"]["value"] + m["height_variance"]["value"] + FLOOR_HEIGHT_M / 2


def test_yield_never_exceeds_fsi_limit(mumbai_site: dict, mumbai_intent: dict) -> None:
    v = generate(mumbai_intent, mumbai_site, seed=42)
    assert v["metrics"]["fsi_achieved"] <= 2.4 + 1e-6
    # Honest DCPR yield: Table A open spaces and 4.5 m front set-backs cost floor area; plot
    # amalgamation recovers much of it (0.73 before, see docs/dcpr-yield.md and test_yield.py).
    # Kernel 0.6.0 (RFC-0013): detached buildings also keep gaps >= 0.5 x height (hot-humid),
    # wider than Table A above ~15 m, so the floor is 1.1 (1.17-1.18 measured; was 1.2).
    assert v["metrics"]["fsi_achieved"] >= 1.1
