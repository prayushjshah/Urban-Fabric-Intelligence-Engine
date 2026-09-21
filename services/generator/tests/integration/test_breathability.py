"""RFC-0013: breathability (light and air between buildings) as a scoring objective."""

from __future__ import annotations

import copy

import pytest
from pingala_generator.scoring import BREATH_WEIGHT, objectives, score_option
from pingala_generator.scoring.objectives import breathability
from pingala_kernel import generate
from pingala_schema.factories import design_intent, site_context


def test_breathability_is_an_objective_and_a_share_of_overall() -> None:
    intent, site = design_intent("GS-01", "confirmed"), site_context("GS-01")
    variant = generate(intent, site, seed=5)
    value = breathability(variant)
    assert value is not None and value == variant["metrics"]["buildable"]["breathability"]
    scored = score_option(variant, intent, site)
    assert scored["breathability"] == value and scored["scores"]["breathability"] == value
    objs = objectives(scored)
    assert len(objs) == 5 and objs[-1] == value
    without = copy.deepcopy(variant)
    del without["metrics"]["buildable"]
    base = score_option(without, intent, site)
    assert base["breathability"] is None and len(objectives(base)) == 4
    expected = (1 - BREATH_WEIGHT) * base["scores"]["overall"] + BREATH_WEIGHT * value
    assert scored["scores"]["overall"] == pytest.approx(expected, abs=2e-3)


def test_better_light_and_air_scores_higher() -> None:
    intent, site = design_intent("GS-01", "confirmed"), site_context("GS-01")
    variant = generate(intent, site, seed=5)
    worse = copy.deepcopy(variant)
    worse["metrics"]["buildable"]["breathability"] = 0.1
    better = copy.deepcopy(variant)
    better["metrics"]["buildable"]["breathability"] = 0.9
    lo = score_option(worse, intent, site)["scores"]["overall"]
    hi = score_option(better, intent, site)["scores"]["overall"]
    assert hi - lo == pytest.approx(BREATH_WEIGHT * 0.8, abs=2e-3)
