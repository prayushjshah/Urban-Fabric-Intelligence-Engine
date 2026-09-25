"""DCPR yield: plot amalgamation and tower on podium (kernel options), measured honestly.

Baseline (kernel 0.1.0, every small plot massed on its own): FSI 0.73-0.92 on the Mumbai demo.
With amalgamation the same sites and seeds reach FSI 1.20-1.49, still with no DCPR violations and
within the character's mean-height allowance. See docs/dcpr-yield.md for the full table.

Kernel 0.6.0 (RFC-0013) gives each block a typology: on the Mumbai demo DCPR rules out party
walls, so blocks are detached buildings whose gaps grow with height (>= 0.5 x height in the
hot-humid climate, wider than Table A above ~15 m). FSI falls to about 1.17 in exchange for
light and air (floor area meeting the gap-to-height ratio: 8% -> 98%); the floor is now 1.1.
``OFF`` switches typologies off too, so it still reproduces kernel 0.1.0.
"""

from __future__ import annotations

import copy
import json
from itertools import combinations
from pathlib import Path
from typing import Any

import pytest
from pingala_kernel import STAGES, KernelOptions, codecheck, generate
from pingala_kernel.core import FLOOR_HEIGHT_M, make_ctx
from pingala_kernel.evaluate import metrics
from pingala_kernel.stages import s1_network, s3_parcels, s4_massing
from pingala_schema import factories as f
from shapely.geometry import LineString, box, shape

FIXTURES = Path(__file__).parent / "fixtures"
SEEDS = [1, 42, 122801817285787]
#: locked minimum achieved FSI on the Mumbai demo with the default options (was 0.73 before;
#: 1.2 until kernel 0.5.0, see the module doc)
MIN_DEMO_FSI = 1.1
OFF = KernelOptions(amalgamate=False, podium=False, typology=False)


@pytest.fixture
def mumbai_site() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_site.json").read_text(encoding="utf-8"))


@pytest.fixture
def mumbai_intent() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_intent.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------------------ amalgamation


@pytest.mark.parametrize("seed", SEEDS)
def test_amalgamation_raises_compliant_yield(
    mumbai_site: dict, mumbai_intent: dict, seed: int
) -> None:
    before = generate(mumbai_intent, mumbai_site, seed=seed, options=OFF)
    after = generate(mumbai_intent, mumbai_site, seed=seed)
    assert after["constraint_report"] == {"passed": True, "violations": []}
    assert after["metrics"]["fsi_achieved"] >= MIN_DEMO_FSI
    # 1.4x until kernel 0.5.0; the typology's light-and-air gaps cost some (1.38x on seed 1228...)
    assert after["metrics"]["fsi_achieved"] >= 1.3 * before["metrics"]["fsi_achieved"]
    assert after["metrics"]["fsi_achieved"] <= 2.4 + 1e-6  # Reg. 30 Table 12 permissible FSI
    # Heights within the intent; kernel 0.8.0 conserves the built-up area instead of keeping
    # a mean-height allowance, so what falls short of the target is due to the height caps
    m = mumbai_intent["massing"]
    heights = [b["height_m"] for b in after["buildings"]]
    assert max(heights) <= m["height_max"]["value"] + FLOOR_HEIGHT_M + 1e-6
    vol = after["metrics"]["block_metrics"]["volume"]
    assert vol["max_plot_deviation"] <= 0.01
    if vol["shortfall_m2"] > 0:
        assert sum(vol["plots_at_cap"].values()) > 0


def test_options_off_keeps_the_previous_layout(mumbai_site: dict, mumbai_intent: dict) -> None:
    """Kernel 0.1.0 made FSI 0.828 / 0.73 / 0.853 on these seeds; switched off, it still does.

    RFC-0021 moved them to 0.791 / 0.802 / 0.879: stage 1 now picks pedestrian streets by *length*
    rather than by rounded count, and a four-level hierarchy takes its lanes from the streets that
    were **not** picked instead of turning every other pedestrian street into a lane. The network
    the intent asks for is delivered, so the street classes on these seeds differ and the layout
    with them. What this test guards is unchanged: the same seed reproduces the same design."""
    got = [
        generate(mumbai_intent, mumbai_site, seed=s, options=OFF)["metrics"]["fsi_achieved"]
        for s in SEEDS
    ]
    assert got == [0.791, 0.802, 0.879]
    again = [
        generate(mumbai_intent, mumbai_site, seed=s, options=OFF)["metrics"]["fsi_achieved"]
        for s in SEEDS
    ]
    assert again == got


def test_amalgamated_plots_are_valid_development_plots(
    mumbai_site: dict, mumbai_intent: dict
) -> None:
    ctx = make_ctx(mumbai_intent, mumbai_site, seed=42)
    for _, _, run in STAGES[:4]:
        run(ctx)
    decisions = ctx.state["amalgamation"]
    assert {d.kind for d in decisions} >= {"through", "deepened"}
    assert all(d.after_m2 >= d.before_m2 for d in decisions)
    code = codecheck.for_ctx(ctx)
    assert code is not None
    minimum = code.min_plot()
    assert (minimum.area_m2, minimum.dimension_m) == (125.0, 9.0)  # DCPR Reg. 26, Table No 10
    parcels = ctx.state["parcels"]
    assert len({p.id for p in parcels}) == len(parcels)
    for p in parcels:
        if p.row.endswith((":t", ":0d", ":1d")):
            assert p.geom.area >= minimum.area_m2
            assert codecheck.plot_dimensions(p.geom)[0] >= minimum.dimension_m
    for a, b in combinations(parcels, 2):
        assert a.geom.intersection(b.geom).area < 0.01, (a.id, b.id)
    blocks = [shape(b.to_json()["geometry"]) for b in ctx.state["blocks"]]
    for p in parcels:
        assert any(blk.buffer(0.01).contains(p.geom) for blk in blocks), p.id


def test_amalgamation_is_deterministic(mumbai_site: dict, mumbai_intent: dict) -> None:
    a = generate(mumbai_intent, mumbai_site, seed=11)
    b = generate(copy.deepcopy(mumbai_intent), copy.deepcopy(mumbai_site), seed=11)
    assert a["content_hash"] == b["content_hash"]
    assert (
        a["content_hash"] != generate(mumbai_intent, mumbai_site, 11, options=OFF)["content_hash"]
    )


# ------------------------------------------------------------------------------ tower on podium


def _deep_plot_ctx(site: dict, intent: dict, width: float, depth: float) -> Any:
    """One ``width`` x ``depth`` plot behind a 9 m local street."""
    intent = copy.deepcopy(intent)
    m = intent["massing"]
    m["building_depth"]["value"], m["ground_coverage"]["value"] = 40.0, 0.9
    ctx = make_ctx(intent, site, seed=1)
    x0, y0 = 272700.0, 2115400.0
    street = LineString([(x0 - 50, y0 - 4.5), (x0 + 80, y0 - 4.5)])
    edge = s1_network.Edge(street, "local", 9.0, 4.5, False, False, "R-NET-local", "e-local-000")
    ctx.state.update(
        edges=[edge],
        road_union=street.buffer(4.5),
        parcels=[
            s3_parcels.Parcel("p-0000", "b-000", box(x0, y0, x0 + width, y0 + depth), width, depth)
        ],
    )
    return ctx


def test_podium_goes_under_a_tower_only_where_dcpr_permits_and_fsi_is_kept(
    mumbai_site: dict, mumbai_intent: dict
) -> None:
    ctx = _deep_plot_ctx(mumbai_site, mumbai_intent, 40.0, 45.0)  # 1800 sq m: podium permitted
    code = codecheck.for_ctx(ctx)
    assert code is not None
    p = s4_massing.Params.from_ctx(ctx)
    parcel = ctx.state["parcels"][0]
    plan = s4_massing.PlotPlan.create(ctx, code, parcel, p)
    assert plan is not None
    floors = 5
    # A tower drawn with the side/rear margins of a 22.4 m building also clears them at 19.2 m.
    footprint = plan.footprint(floors + 2)
    assert footprint is not None
    tower = s4_massing.Building("bl-0000", parcel.id, footprint, floors, "residential", "local")
    ctx.state["buildings"] = [tower]
    fsi_area = tower.gross_area

    podiums = s4_massing.add_podiums(ctx, code, [tower], {tower.id: plan}, p)

    assert len(podiums) == 1
    podium = podiums[0]
    assert (tower.floors, tower.base_m) == (floors, FLOOR_HEIGHT_M)
    assert tower.height == pytest.approx(6 * FLOOR_HEIGHT_M)
    assert tower.gross_area == fsi_area  # FSI floor area unchanged
    assert (podium.use, podium.structure, podium.floors) == ("parking", "podium", 1)
    assert podium.footprint.area >= s4_massing.MIN_PODIUM_PARKING_M2
    assert podium.footprint.intersection(tower.footprint).area < 0.01  # a ring around the tower
    ctx.state["buildings"] = [tower, podium]
    assert code.violations() == []  # Table A at 19.2 m for the tower, 3.2 m for the podium
    ctx.state.update(blocks=[], open_space_ratio=1.0, parking={"basement": 0}, nmt_length_m=0.0)
    m = metrics(ctx)
    assert m["built_area_m2"] == round(fsi_area, 1)  # Reg. 31(1)(iii): parking floors not in FSI
    assert m["built_area_by_use"]["parking"] == round(podium.gross_area, 1)


def test_no_podium_on_a_plot_below_1000_sq_m(mumbai_site: dict, mumbai_intent: dict) -> None:
    ctx = _deep_plot_ctx(mumbai_site, mumbai_intent, 30.0, 32.0)  # 960 sq m
    code = codecheck.for_ctx(ctx)
    assert code is not None
    p = s4_massing.Params.from_ctx(ctx)
    parcel = ctx.state["parcels"][0]
    plan = s4_massing.PlotPlan.create(ctx, code, parcel, p)
    assert plan is not None
    footprint = plan.footprint(6)
    assert footprint is not None
    tower = s4_massing.Building("bl-0000", parcel.id, footprint, 4, "residential", "local")
    assert s4_massing.add_podiums(ctx, code, [tower], {tower.id: plan}, p) == []
    assert tower.base_m == 0.0


def test_podium_rules_are_checked_and_reported(mumbai_site: dict, mumbai_intent: dict) -> None:
    ctx = _deep_plot_ctx(mumbai_site, mumbai_intent, 30.0, 32.0)  # 960 sq m, too small
    code = codecheck.for_ctx(ctx)
    assert code is not None
    parcel = ctx.state["parcels"][0]
    x0, y0 = parcel.geom.bounds[:2]
    podium = s4_massing.Building(
        "bl-0000-podium",
        parcel.id,
        box(x0 + 5, y0 + 6, x0 + 25, y0 + 26),
        11,  # 35.2 m: above the 32 m podium limit
        "parking",
        "local",
        structure="podium",
        code_use="residential",
    )
    ctx.state["buildings"] = [podium]
    found = {v["constraint_id"]: v for v in code.violations()}
    height = found[f.fid(f"hc:{mumbai_site['id']}:dcpr:dcpr.37.31.podium_max_height")]
    area = found[f.fid(f"hc:{mumbai_site['id']}:dcpr:dcpr.37.31.podium_min_plot_area")]
    assert (height["actual"], height["limit"]) == (35.2, 32.0)
    assert (area["actual"], area["limit"]) == (960.0, 1000.0)
    assert "Reg. 37(31)" in height["message"] and "Reg. 37(31)" in area["message"]


def test_demo_has_no_podiums_because_they_would_cost_fsi(
    mumbai_site: dict, mumbai_intent: dict
) -> None:
    """Honest outcome on the demo: DCPR counts the podium in building height (Reg. 2(73)), so a
    podium widens the tower's Table A margins, and parking floors earn no FSI (Reg. 31(1)(iii)).
    No podium can keep the tower's floor area, so none is chosen and no rule claims one."""
    v = generate(mumbai_intent, mumbai_site, seed=42)
    assert not [b for b in v["buildings"] if b["use"] == "parking"]
    assert "R-MAS-PODIUM" not in {r["id"] for r in v["rules"]}
