"""RFC-0012: context fit (street continuity) as a scoring objective on sites with context."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from pingala_generator.optimiser import Optimiser
from pingala_generator.scoring import CONTEXT_WEIGHT, WEIGHTS, objectives, score_option
from pingala_generator.scoring.objectives import context_fit
from pingala_kernel import generate
from pingala_schema.factories import design_intent, site_context, site_with_context_streets


@pytest.fixture(scope="module")
def pair() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    intent = design_intent("GS-01", "confirmed")
    site = site_with_context_streets()
    return intent, site, generate(intent, site, seed=5)


def test_context_fit_is_the_kernels_street_continuity(pair: Any) -> None:
    intent, site, variant = pair
    fit = context_fit(variant)
    assert fit == variant["metrics"]["block_metrics"]["street_continuity"] == 1.0
    scored = score_option(variant, intent, site)
    assert scored["context_fit"] == 1.0
    assert len(objectives(scored)) == 6  # + breathability (RFC-0013)


def test_context_fit_takes_its_share_of_the_overall_score(pair: Any) -> None:
    intent, site, variant = pair
    scored = score_option(variant, intent, site)["scores"]
    without = copy.deepcopy(variant)
    del without["metrics"]["block_metrics"]["street_continuity"]
    base = score_option(without, intent, site)
    assert base["context_fit"] is None and len(objectives(base)) == 5
    expected = (1 - CONTEXT_WEIGHT) * base["scores"]["overall"] + CONTEXT_WEIGHT * 1.0
    assert scored["overall"] == pytest.approx(expected, abs=2e-3)
    assert sum(WEIGHTS.values()) == pytest.approx(1.0)


def test_sites_without_context_score_as_before() -> None:
    intent, site = design_intent("GS-01", "confirmed"), site_context("GS-01")
    variant = generate(intent, site, seed=5)
    scored = score_option(variant, intent, site)
    assert scored["context_fit"] is None
    assert len(objectives(scored)) == 5


def test_optimiser_uses_context_fit_as_an_objective() -> None:
    intent, site = design_intent("GS-01", "confirmed"), site_with_context_streets()
    optimiser = Optimiser(intent, site, 3, 11, generations=0)
    ranked, variants = optimiser.run()
    assert len(ranked) == 3
    for c in optimiser.evaluated:
        assert c.scored is not None and c.scored["context_fit"] is not None
        assert len(c.objectives) == 6
        assert (
            c.objectives[-1]
            == variants[c.variant_id]["metrics"]["block_metrics"]["street_continuity"]
        )
