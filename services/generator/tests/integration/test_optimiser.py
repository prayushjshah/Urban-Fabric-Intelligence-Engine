"""US4 options (T127): N scored options, compliance first, Pareto survival, seed reproducibility."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest
from pingala_generator.optimiser import (
    GENES,
    Candidate,
    Optimiser,
    active_genes,
    apply_genome,
    crowding_distance,
    dominates,
    environmental_selection,
    non_dominated_sort,
    realise,
    summary,
)
from pingala_generator.scoring import rank_key, score_option
from pingala_kernel import generate
from pingala_schema import validate
from pingala_schema.factories import design_intent, fid, site_context

REPO = Path(__file__).resolve().parents[4]
MUMBAI = REPO / "libs" / "kernel" / "tests" / "fixtures"
N = 6
SEED = 7


@pytest.fixture(scope="module")
def gs01() -> tuple[dict[str, Any], dict[str, Any]]:
    return design_intent("GS-01", "confirmed"), site_context("GS-01")


@pytest.fixture(scope="module")
def study(gs01: tuple[dict[str, Any], dict[str, Any]]) -> tuple[Optimiser, list[Candidate], dict]:
    intent, site = gs01
    optimiser = Optimiser(intent, site, N, SEED)
    ranked, variants = optimiser.run()
    return optimiser, ranked, variants


# ---------------------------------------------------------------------------- the options


def test_returns_n_schema_valid_scored_options(study: Any) -> None:
    optimiser, ranked, variants = study
    assert len(ranked) == N
    assert len({c.variant_id for c in ranked}) == N
    assert len(optimiser.evaluated) == optimiser.total_evaluations == N + min(N, 10)
    for c in ranked:
        variant = variants[c.variant_id]
        validate("DesignVariant", variant)
        # RFC-0008: the typed UPS fields...
        option = variant["option"]
        assert option["method"] == "nsga2" and option["front"] >= 1
        assert option["genome"] == c.genome and option["index"] == c.index
        assert option["base_seed"] == SEED and "set_id" not in option  # no job in a sync run
        assert set(variant["scores"]) == {
            "yield",
            "walkability",
            "character_match",
            "daylight_proxy",
            "open_space",
            "overall",
            "breathability",  # RFC-0013
        }
        assert variant["metrics"]["fsi_permissible"] == 2.5  # GS-01 code FSI
        # ...and, for one release, the old carrier with the same facts
        legacy = variant["metrics"]["block_metrics"]["option"]
        assert legacy["front"] == option["front"] and legacy["genome"] == option["genome"]
        assert legacy["open_space_score"] == variant["scores"]["open_space"]


def test_unranked_option_omits_front(gs01: tuple[dict[str, Any], dict[str, Any]]) -> None:
    intent, site = gs01
    v = realise(intent, site, 5, {}, label="As briefed", set_id=fid("options:test"))
    validate("DesignVariant", v)
    assert "front" not in v["option"] and v["option"]["set_id"] == fid("options:test")
    assert v["metrics"]["block_metrics"]["option"]["front"] is None
    facts = summary(v)
    assert facts["front"] is None and facts["as_briefed"]
    assert facts["scores"]["open_space"] == v["scores"]["open_space"]
    assert facts["fsi_permissible"] == v["metrics"]["fsi_permissible"]


def test_summary_reads_the_old_carrier_when_typed_fields_are_missing(
    gs01: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    intent, site = gs01
    v = realise(intent, site, 5, {}, label="As briefed")
    old = copy.deepcopy(v)
    del old["option"], old["scores"]["open_space"], old["metrics"]["fsi_permissible"]
    assert summary(old) == summary(v)


def test_every_option_is_compliant_on_a_feasible_site(study: Any) -> None:
    _, ranked, variants = study
    for c in ranked:
        report = variants[c.variant_id]["constraint_report"]
        assert report == {"passed": True, "violations": []}


def test_gallery_order_is_compliance_then_overall(study: Any) -> None:
    _, ranked, variants = study
    overall = [variants[c.variant_id]["scores"]["overall"] for c in ranked]
    assert overall == sorted(overall, reverse=True)


def test_first_candidate_is_the_intent_as_briefed(study: Any) -> None:
    optimiser, _, _ = study
    first = optimiser.evaluated[0]
    assert first.label == "As briefed" and first.seed == SEED
    assert set(first.genome.values()) == {0.5}


def test_options_differ_from_each_other(study: Any) -> None:
    _, ranked, variants = study
    hashes = {variants[c.variant_id]["content_hash"] for c in ranked}
    assert len(hashes) == N


# ---------------------------------------------------------------------------- Pareto survival


def test_no_dropped_candidate_dominates_a_survivor(study: Any) -> None:
    optimiser, ranked, _ = study
    kept = {c.variant_id for c in ranked}
    dropped = [c for c in optimiser.evaluated if c.variant_id not in kept]
    assert dropped, "the improvement round must compete with the explored options"
    for d in dropped:
        assert not any(dominates(d, k) for k in ranked)


def _cand(seed: int, objectives: tuple[float, ...], violation: float = 0.0) -> Candidate:
    return Candidate(
        index=seed,
        seed=seed,
        genome={},
        origin="explore",
        label=f"Option {seed}",
        objectives=objectives,
        violation=violation,
    )


def test_non_dominated_sort_and_crowding() -> None:
    a, b, c = _cand(1, (1.0, 0.0)), _cand(2, (0.0, 1.0)), _cand(3, (0.5, 0.5))
    d = _cand(4, (0.4, 0.4))  # dominated by c
    e = _cand(5, (0.9, 0.9), violation=1.5)  # best numbers, but breaks a rule
    fronts = non_dominated_sort([a, b, c, d, e])
    assert [sorted(x.seed for x in f) for f in fronts] == [[1, 2, 3], [4], [5]]
    crowding_distance(fronts[0])
    assert math.isinf(a.crowding) and math.isinf(b.crowding) and 0 < c.crowding < math.inf


def test_constraint_domination_puts_compliance_first() -> None:
    compliant = _cand(1, (0.1, 0.1))
    breaking = _cand(2, (1.0, 1.0), violation=1.2)
    worse = _cand(3, (1.0, 1.0), violation=3.0)
    assert dominates(compliant, breaking) and not dominates(breaking, compliant)
    assert dominates(breaking, worse)
    kept = environmental_selection([breaking, worse, compliant], 1)
    assert [k.seed for k in kept] == [1]


def test_rank_key_never_lets_a_violation_outrank_a_compliant_option() -> None:
    good = {"passed": True, "violations": 0, "scores": {"overall": 0.2}}
    bad = {"passed": False, "violations": 1, "scores": {"overall": 0.99}}
    assert sorted([bad, good], key=lambda s: rank_key(s, 0))[0] is good


# ---------------------------------------------------------------------------- reproducibility


def test_same_base_seed_reproduces_the_set(
    gs01: tuple[dict[str, Any], dict[str, Any]], study: Any
) -> None:
    intent, site = gs01
    _, ranked, variants = study
    again, again_variants = Optimiser(intent, site, N, SEED).run()
    assert [c.variant_id for c in again] == [c.variant_id for c in ranked]
    assert [again_variants[c.variant_id]["content_hash"] for c in again] == [
        variants[c.variant_id]["content_hash"] for c in ranked
    ]


def test_option_regenerates_from_its_seed_and_genome(
    gs01: tuple[dict[str, Any], dict[str, Any]], study: Any
) -> None:
    intent, site = gs01
    _, ranked, variants = study
    stored = variants[ranked[-1].variant_id]
    option = stored["metrics"]["block_metrics"]["option"]
    again = realise(intent, site, stored["seed"], option["genome"])
    assert again["id"] == stored["id"]
    assert again["content_hash"] == stored["content_hash"]
    # ... and the recorded parameter values are exactly what the kernel was given.
    child = copy.deepcopy(intent)
    for pointer, value in option["params"].items():
        group, name = pointer.strip("/").split("/")
        child[group][name]["value"] = value
    assert generate(child, site, stored["seed"])["content_hash"] == stored["content_hash"]


# ---------------------------------------------------------------------------- genes and scores


def test_genes_respect_locks_designer_values_and_bounds(
    gs01: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    intent = copy.deepcopy(gs01[0])
    intent["massing"]["height_mean"]["locked"] = True
    intent["open_space"]["ratio"]["provenance"] = {
        "source": "user",
        "user_ref": {"user_id": fid("user:designer")},
    }
    names = {g.name for g in active_genes(intent)}
    assert "height" not in names and "open_space" not in names
    for u in (0.0, 1.0):
        child, changed = apply_genome(intent, {g.name: u for g in GENES})
        assert child["massing"]["height_mean"] == intent["massing"]["height_mean"]
        assert child["open_space"]["ratio"] == intent["open_space"]["ratio"]
        assert changed and "/massing/height_mean" not in changed
        validate("DesignIntent", child)
        assert child["blocks"]["size_min"]["value"] <= child["blocks"]["size_max"]["value"]
    free = copy.deepcopy(gs01[0])
    m = free["massing"]
    for u in (0.0, 1.0):
        child, _ = apply_genome(free, {"height": u})
        h = child["massing"]["height_mean"]["value"]
        assert m["height_min"]["value"] <= h <= m["height_max"]["value"]


def test_scores_use_the_kernels_measures_for_the_intent_as_briefed(
    gs01: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    intent, site = gs01
    kernel = generate(intent, site, SEED)
    scored = score_option(kernel, intent, site)["scores"]
    assert scored["walkability"] == kernel["scores"]["walkability"]
    # heights are compared at the millimetre the variant stores them to
    assert scored["character_match"] == pytest.approx(kernel["scores"]["character_match"], abs=2e-3)
    # Yield is achieved FSI against the permissible FSI (2.5 on GS-01), not the brief's target.
    assert scored["yield"] == round(min(1.0, kernel["metrics"]["fsi_achieved"] / 2.5), 3)


def test_violations_are_reported_ranked_last_and_never_passed(
    gs01: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    """The kernel treats hard limits as feasibility filters, so a real breach is rare; inject one
    into every other option and check the search reports it and never ranks it first."""
    intent, site = gs01
    optimiser = Optimiser(intent, site, 4, SEED, generations=0)

    def with_breach(candidate: Candidate) -> dict[str, Any]:
        variant = optimiser.realise(candidate)
        if candidate.index % 2 == 1:
            variant["constraint_report"] = {
                "passed": False,
                "violations": [
                    {
                        "constraint_id": site["hard_constraints"][0]["id"],
                        "message": "Built intensity is above the allowed 2.5.",
                        "actual": 2.9,
                        "limit": 2.5,
                    }
                ],
            }
            variant["scores"]["overall"] = 1.0  # even a perfect score must not outrank compliance
        return variant

    ranked, variants = optimiser.run(with_breach)
    facts = [summary(variants[c.variant_id]) for c in ranked]
    assert [f["passed"] for f in facts] == [True, True, False, False]
    assert all(f["violations"] == 1 for f in facts if not f["passed"])
    for f in facts[2:]:
        validate("DesignVariant", variants[f["variant_id"]])


# ---------------------------------------------------------------------------- Mumbai (DCPR 2034)


def test_dcpr_options_are_compliant_and_report_permissible_fsi() -> None:
    site = json.loads((MUMBAI / "mumbai_demo_site.json").read_text(encoding="utf-8"))
    intent = json.loads((MUMBAI / "mumbai_demo_intent.json").read_text(encoding="utf-8"))
    ranked, variants = Optimiser(intent, site, 10, 42).run()
    assert len(ranked) == 10
    for c in ranked:
        facts = summary(variants[c.variant_id])
        assert facts["passed"] is True
        assert facts["fsi_permissible"] == 2.4
        assert facts["fsi_achieved"] <= 2.4 + 1e-6
        assert facts["open_space_ratio"] >= 0.25 - 1e-6  # DCPR Reg. 27 minimum
