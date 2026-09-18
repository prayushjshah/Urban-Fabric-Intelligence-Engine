"""RFC-0006 violation labels and RFC-0007 massing switches, as written by the kernel.

Every violation says what rule it breaks (``kind``), how (``outcome``), in which unit, where the
limit comes from (``source``), which clause (``code_ref``) and whether a planner has verified the
rule (``review_status``). The massing switches ``plot_amalgamation`` / ``podium`` come from the
intent and are recorded in ``version_stamp.kernel_options``.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from pingala_kernel import KernelOptions, codecheck, generate
from pingala_kernel.core import Limits, make_ctx
from pingala_kernel.stages import s1_network, s3_parcels, s4_massing
from pingala_schema import factories as f
from pingala_schema import iter_errors
from pingala_schema.invariants import check_violation_sources
from shapely.geometry import LineString, box

FIXTURES = Path(__file__).parent / "fixtures"
ROAD_RULE = "dcpr.19.table6.min_road_width"
SIDE_RULE = "dcpr.41.2.table_a.side_open_space"


@pytest.fixture
def mumbai_site() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_site.json").read_text(encoding="utf-8"))


@pytest.fixture
def mumbai_intent() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_intent.json").read_text(encoding="utf-8"))


def _plot_ctx(site: dict[str, Any], intent: dict[str, Any], width: float, depth: float) -> Any:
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


def _hc(kind: str, value: float, source: str, **extra: Any) -> dict[str, Any]:
    prov: dict[str, Any] = {"source": source}
    if source == "code":
        prov["code_ref"] = {"pack": "udcpr", "clause": "Table 6-G", "rule_id": "udcpr.test.limit"}
    elif source == "user":
        prov["user_ref"] = {"user_id": f.fid("user:test")}
    return {
        "id": f.fid(f"hc:test:{kind}:{source}:{value}"),
        "kind": kind,
        "value": value,
        "unit": {"fsi_max": "ratio", "open_space_min": "share"}.get(kind, "m"),
        "applies_to": {"scope": "site"},
        "provenance": prov,
        **extra,
    }


# ------------------------------------------------------------------------------ code checks


def test_code_violation_cites_rule_clause_and_review_status(
    mumbai_site: dict, mumbai_intent: dict
) -> None:
    ctx = _plot_ctx(mumbai_site, mumbai_intent, 30.0, 20.0)
    x0, y0 = ctx.state["parcels"][0].geom.bounds[:2]
    lane = LineString([(x0 - 50, y0 - 2.0), (x0 + 80, y0 - 2.0)])  # a 4 m lane
    ctx.state["edges"] = [s1_network.Edge(lane, "lane", 4.0, 2.0, False, False, "R-NET-lane")]
    fp = box(x0 + 5, y0 + 5, x0 + 25, y0 + 15)
    ctx.state["buildings"] = [
        s4_massing.Building("bl-0000", "p-0000", fp, 3, "residential", "lane")
    ]
    code = codecheck.for_ctx(ctx)
    assert code is not None
    road = next(v for v in code.violations() if v.get("code_ref", {}).get("rule_id") == ROAD_RULE)
    assert road["constraint_id"] == f.fid(f"hc:{mumbai_site['id']}:dcpr:{ROAD_RULE}")
    assert (road["kind"], road["outcome"], road["unit"], road["source"]) == (
        "road_width_min",
        "below_min",
        "m",
        "code",
    )
    assert road["code_ref"]["pack"] == "dcpr" and "Reg. 19" in road["code_ref"]["clause"]
    assert road["review_status"] == "needs_expert_review"


def test_podium_violations_have_outcomes_and_skip_kinds_ups_lacks(
    mumbai_site: dict, mumbai_intent: dict
) -> None:
    ctx = _plot_ctx(mumbai_site, mumbai_intent, 30.0, 32.0)  # 960 sq m: too small for a podium
    x0, y0 = ctx.state["parcels"][0].geom.bounds[:2]
    podium = s4_massing.Building(
        "bl-0000-podium",
        "p-0000",
        box(x0 + 5, y0 + 6, x0 + 25, y0 + 26),
        11,  # 35.2 m, above the 32 m podium limit
        "parking",
        "local",
        structure="podium",
        code_use="residential",
    )
    ctx.state["buildings"] = [podium]
    code = codecheck.for_ctx(ctx)
    assert code is not None
    found = {v["code_ref"]["rule_id"]: v for v in code.violations()}
    height = found["dcpr.37.31.podium_max_height"]
    assert (height["kind"], height["outcome"], height["unit"]) == ("height_max", "above_max", "m")
    area = found["dcpr.37.31.podium_min_plot_area"]
    # plot_area_min (unit m2) has no UPS ConstraintKind / ConstraintUnit yet: left unlabelled
    assert "kind" not in area and "unit" not in area
    assert (area["outcome"], area["source"]) == ("below_min", "code")


def test_rule_without_a_case_is_no_matching_case(mumbai_site: dict, mumbai_intent: dict) -> None:
    """Table A has no value for a small plot above 70 m: the building can't be approved."""
    ctx = _plot_ctx(mumbai_site, mumbai_intent, 24.0, 20.0)
    x0, y0 = ctx.state["parcels"][0].geom.bounds[:2]
    tower = s4_massing.Building(
        "bl-0000", "p-0000", box(x0 + 8, y0 + 6, x0 + 16, y0 + 14), 25, "residential", "local"
    )
    ctx.state["buildings"] = [tower]
    code = codecheck.for_ctx(ctx)
    assert code is not None
    side = next(v for v in code.violations() if v["code_ref"]["rule_id"] == SIDE_RULE)
    assert (side["kind"], side["outcome"], side["unit"]) == (
        "setback_side",
        "no_matching_case",
        "m",
    )
    assert side["actual"] == pytest.approx(80.0) and side["limit"] <= 70.0


def test_broken_generated_variant_passes_violation_invariants(
    mumbai_site: dict, mumbai_intent: dict
) -> None:
    from pingala_kernel import STAGES
    from pingala_kernel.evaluate import constraint_report, metrics

    ctx = make_ctx(mumbai_intent, mumbai_site, seed=42)
    for _, _, run in STAGES:
        run(ctx)
    victim = ctx.state["buildings"][0]
    parcel = next(p for p in ctx.state["parcels"] if p.id == victim.parcel_id)
    victim.footprint = parcel.geom.buffer(-0.05)
    victim.floors = 9
    report = constraint_report(ctx, metrics(ctx))
    assert report["violations"]
    assert all(v["source"] == "code" and "outcome" in v for v in report["violations"])
    check_violation_sources({"constraint_report": report}, mumbai_site)


# ------------------------------------------------------------------------------ site-wide limits


@pytest.mark.parametrize("source", ["code", "user"])
def test_site_limit_violation_names_its_source(intent: dict, site: dict, source: str) -> None:
    site = copy.deepcopy(site)
    # the kernel never exceeds FSI, so ask for more open space than a district can give
    site["hard_constraints"] = [_hc("open_space_min", 0.95, source, review_status="extracted")]
    v = generate(intent, site, seed=1)
    (space,) = [
        x for x in v["constraint_report"]["violations"] if x.get("kind") == "open_space_min"
    ]
    assert space["constraint_id"] == site["hard_constraints"][0]["id"]
    assert (space["outcome"], space["unit"], space["source"]) == ("below_min", "share", source)
    if source == "code":
        assert space["code_ref"] == {
            "pack": "udcpr",
            "clause": "Table 6-G",
            "rule_id": "udcpr.test.limit",
        }
        assert space["review_status"] == "extracted"
    else:
        assert "code_ref" not in space and "review_status" not in space
    assert list(iter_errors("DesignVariant", v)) == []
    check_violation_sources(v, site)


def test_envelope_height_cap_cites_its_own_constraint(intent: dict, site: dict) -> None:
    site = copy.deepcopy(site)
    site["buildable_envelope"]["height_cap_m"] = 6.0
    cap = _hc("height_max", 6.0, "default")
    site["hard_constraints"] = [cap]
    v = generate(intent, site, seed=1)
    height = [x for x in v["constraint_report"]["violations"] if x.get("kind") == "height_max"]
    assert all(b["height_m"] <= 6.0 + 1e-6 for b in v["buildings"])  # the cap is honoured
    assert Limits.from_site(site).ids["height_max_m"] == cap["id"]
    assert height == []  # and nothing breaks it
    # Without a matching constraint the cap is still applied, labelled as a site limit.
    site["hard_constraints"] = []
    lim = Limits.from_site(site)
    assert lim.height_max_m == 6.0 and "height_max_m" not in lim.ids


def test_limits_keep_rear_and_side_apart_and_skip_design_dependent_rules(site: dict) -> None:
    site = copy.deepcopy(site)
    site["hard_constraints"] = [
        _hc("setback_side", 3.0, "user"),
        _hc("setback_rear", 6.0, "user"),
        _hc("setback_side", 9.0, "code", depends_on_design=True),
    ]
    lim = Limits.from_site(site)
    assert (lim.setback_side_m, lim.setback_rear_m) == (3.0, 6.0)
    assert lim.ids["setback_rear_m"] == site["hard_constraints"][1]["id"]


# ------------------------------------------------------------------------------ RFC-0007


def _switch(value: str) -> dict[str, Any]:
    return {"value": value, "provenance": {"source": "default"}}


def test_massing_switches_come_from_the_intent(mumbai_site: dict, mumbai_intent: dict) -> None:
    default = generate(mumbai_intent, mumbai_site, seed=42)
    assert default["version_stamp"]["kernel_options"] == {"amalgamate": True, "podium": True}
    off_intent = copy.deepcopy(mumbai_intent)
    off_intent["massing"]["plot_amalgamation"] = _switch("off")
    off_intent["massing"]["podium"] = _switch("off")
    off = generate(off_intent, mumbai_site, seed=42)
    assert off["version_stamp"]["kernel_options"] == {"amalgamate": False, "podium": False}
    legacy = generate(
        mumbai_intent, mumbai_site, seed=42, options=KernelOptions(amalgamate=False, podium=False)
    )
    assert off["content_hash"] == legacy["content_hash"] != default["content_hash"]
    assert KernelOptions.from_intent(off_intent) == KernelOptions(False, False)
    auto = copy.deepcopy(mumbai_intent)
    auto["massing"]["plot_amalgamation"] = _switch("auto")
    assert KernelOptions.from_intent(auto) == KernelOptions()


def test_tower_and_podium_are_written_with_base_and_structure() -> None:
    fp = box(0, 0, 10, 10)
    tower = s4_massing.Building("bl-1", "p-1", fp, 5, "residential", "local", base_m=3.2)
    ring = box(-5, -5, 15, 15).difference(fp)
    podium = s4_massing.Building(
        "bl-1-podium", "p-1", ring, 1, "parking", "local", structure="podium"
    )
    plain = s4_massing.Building("bl-2", "p-2", fp, 4, "residential", "local")
    t, p, b = tower.to_json(), podium.to_json(), plain.to_json()
    assert (t["base_m"], t["height_m"], t["floors"]) == (3.2, 19.2, 5)
    assert "structure" not in t and p["structure"] == "podium" and "base_m" not in p
    assert "base_m" not in b and "structure" not in b  # defaults are left out (hash unchanged)


def test_metrics_report_fsi_exempt_area(mumbai_site: dict, mumbai_intent: dict) -> None:
    v = generate(mumbai_intent, mumbai_site, seed=1)
    parking = v["metrics"]["built_area_by_use"].get("parking", 0.0)
    assert v["metrics"]["fsi_exempt_area_m2"] == parking
