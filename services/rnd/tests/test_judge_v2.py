"""Judge v2 (W3): brief fidelity on the measured form, realism among real places, unchecked rules.

Real places are fixtures (``Place`` objects; tests never read the analysed library): an
"organic / medieval" brief that produces a grid must score low, a "towers" brief with no towers
must score low, unchecked rules cost a little and are reported, and judging is deterministic.
"""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
import pytest
from pingala_generator.scoring.reference import METRICS, Place
from pingala_kernel import generate
from pingala_kernel.typology import site_lonlat
from pingala_rnd import judge as J
from pingala_schema.factories import design_intent, site_context

ARCHETYPES = ("organic", "perimeter_grid", "dense_mixed", "garden_city")


@pytest.fixture(scope="module")
def site() -> dict[str, Any]:
    return site_context("GS-01")


@pytest.fixture(scope="module")
def places(site: dict[str, Any]) -> tuple[Place, ...]:
    """12 real places keyed like the realism samples (s0..s11); 6 near the site."""
    centre = site_lonlat(site)
    assert centre is not None
    out = []
    for i in range(12):
        local = i % 2 == 0
        values = {
            "fsi": 0.5 + 0.25 * i,
            "coverage": 0.2 + 0.04 * i,
            "intersection_density": 40.0 + 20 * i,
            "block_area_m2": 12_000.0 - 900 * i,
            "open_share": 0.02 + 0.02 * i,
            "orientation_entropy": 0.40 + 0.05 * i,
            "height_mean_m": 6.0 + 3 * i,
            "height_max_m": 12.0 + 8 * i,
            "height_std_m": 1.0 + 0.5 * i,
        }
        assert set(values) == set(METRICS)
        vals = {k: (v, 1.0) for k, v in values.items()}
        vals["pedestrian_share"] = (0.02 * i, 1.0)
        out.append(
            Place(
                key=f"s{i}",
                sample_id=f"S{i}",
                city="Testcity" if local else f"Elsewhere {i}",
                region="south_asia" if local else "europe",
                climate_zone="Aw" if local else "Cfb",
                centre=(centre[0] + 0.01 * i, centre[1]) if local else (10.0 + i, 50.0),
                values=vals,
            )
        )
    return tuple(out)


def scenario_judge(asks: dict[str, Any], reference: Any, places: Any) -> J.ScenarioJudge:
    return J.ScenarioJudge(
        asks=asks,
        typology=str(asks.get("typology")),
        archetype="organic",
        city="Testcity",
        site_ha=12.0,
        ring=None,
        ring_metrics={},
        stubs=[],
        reference=reference,
        places=places,
    )


@pytest.fixture(scope="module")
def pair(site: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The same intent with straight streets (a grid) and with winding streets."""
    out = {}
    for name, organicness in (("grid", 0.0), ("winding", 1.0)):
        intent = design_intent("GS-01", "confirmed")
        intent["network"]["organicness"]["value"] = organicness
        out[name] = generate(intent, site, 3)
    return out


FORM_VEC = list(np.full(22, 0.5))


def test_scenario_asks_become_measured_form_asks() -> None:
    organic = J.judge_asks({"typology": "medieval_organic", "cars": "none"})
    assert [a.topic for a in organic] == ["cars", "street_pattern", "grain"]
    assert organic[1].measure == "orientation_entropy" and organic[1].scope == "global"
    towers = J.judge_asks(
        {"typology": "towers", "height": {"kind": "storeys", "value": 30, "min": 20}}
    )
    assert [a.topic for a in towers] == ["height", "height_min", "typology"]
    grid = J.judge_asks({"typology": "medieval_organic", "also_grid": True})
    assert [a.kind for a in grid if a.topic == "street_pattern"] == ["low"]


def test_organic_brief_that_produces_a_grid_scores_low(
    pair: dict[str, dict[str, Any]], reference: Any, places: Any, site: dict[str, Any]
) -> None:
    judge = scenario_judge({"typology": "medieval_organic"}, reference, places)
    got = {name: judge.judge(v, FORM_VEC, {"items": []}, site) for name, v in pair.items()}
    pattern = {
        name: next(a for a in r["asks"] if a["topic"] == "street_pattern")
        for name, r in got.items()
    }
    assert pattern["grid"]["measured"] < 0.45  # a grid's orientation entropy (ln 4 / ln 36)
    assert pattern["grid"]["score"] < 0.2
    assert pattern["winding"]["score"] > pattern["grid"]["score"]
    assert got["grid"]["fidelity"] < got["winding"]["fidelity"]
    assert got["grid"]["ask_status"]["street_pattern"] == "silent"  # not reported: halved
    assert got["grid"]["fidelity_method"] == "measured-form-v2"
    assert got["grid"]["realism_typicality"] is not None
    assert set(got["grid"]["realism_parts"]) == set(J.REALISM_MEASURES)


def test_towers_brief_without_towers_scores_low(
    pair: dict[str, dict[str, Any]], reference: Any, places: Any, site: dict[str, Any]
) -> None:
    judge = scenario_judge(
        {"typology": "towers", "height": {"kind": "level", "value": "high"}}, reference, places
    )
    result = judge.judge(pair["grid"], FORM_VEC, {"items": []}, site)
    assert result["form"]["tower_share"] == 0.0
    assert result["ask_scores"]["typology"] == 0.0
    assert result["fidelity"] < 0.5
    with_towers = copy.deepcopy(pair["grid"])
    for b in with_towers["buildings"]:
        b["typology"] = "tower_in_park"
    better = judge.judge(with_towers, FORM_VEC, {"items": []}, site)
    assert better["ask_scores"]["typology"] == 1.0 and better["fidelity"] > result["fidelity"]


def test_unchecked_rules_cost_a_little_and_are_reported(
    pair: dict[str, dict[str, Any]], reference: Any, places: Any, site: dict[str, Any]
) -> None:
    judge = scenario_judge({"typology": "grid"}, reference, places)
    v = copy.deepcopy(pair["grid"])
    base = judge.judge(v, FORM_VEC, {"items": []}, site)
    v["constraint_report"]["unchecked"] = [{"rule_count": 5, "needs": ["x"]}]
    flagged = judge.judge(v, FORM_VEC, {"items": []}, site)
    assert flagged["unchecked"] == 5 and flagged["unchecked_penalty"] == 0.1
    assert flagged["passed"] is True  # never a violation
    J.finish([base], [FORM_VEC])
    J.finish([flagged], [FORM_VEC])
    assert flagged["total"] == pytest.approx(base["total"] * 0.9, abs=2e-3)
    assert flagged["gated_total"] > 0


def test_judge_v2_is_deterministic(
    pair: dict[str, dict[str, Any]], reference: Any, places: Any, site: dict[str, Any]
) -> None:
    judge = scenario_judge({"typology": "medieval_organic", "cars": "none"}, reference, places)
    a = judge.judge(pair["winding"], FORM_VEC, {"items": []}, site)
    b = judge.judge(copy.deepcopy(pair["winding"]), FORM_VEC, {"items": []}, site)
    assert a == b


def test_without_places_the_v1_fidelity_applies(
    pair: dict[str, dict[str, Any]], reference: Any, site: dict[str, Any]
) -> None:
    judge = scenario_judge({"typology": "medieval_organic"}, reference, None)
    result = judge.judge(pair["grid"], FORM_VEC, {"items": []}, site)
    assert result["fidelity_method"] == "delivered-v1" and "asks" not in result
