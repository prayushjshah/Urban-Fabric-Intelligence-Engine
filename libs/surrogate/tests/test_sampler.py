"""The sampling plan: deterministic, covers three families, and never moves a value it may not."""

from __future__ import annotations

import pytest
from pingala_schema.factories import design_intent
from pingala_surrogate import sampler


def test_plan_is_deterministic() -> None:
    a = sampler.plan("C0001", ["height", "coverage"], n_gene=3, n_wide=3, n_perturb=4)
    b = sampler.plan("C0001", ["height", "coverage"], n_gene=3, n_wide=3, n_perturb=4)
    assert [s.key() for s in a] == [s.key() for s in b]


def test_a_different_scenario_gets_a_different_plan() -> None:
    a = sampler.plan("C0001", ["height"], n_gene=2, n_wide=2, n_perturb=2)
    b = sampler.plan("C0002", ["height"], n_gene=2, n_wide=2, n_perturb=2)
    assert [s.key() for s in a] != [s.key() for s in b]


def test_the_plan_starts_with_the_intent_as_briefed() -> None:
    plan = sampler.plan("C0001", ["height"], n_gene=2, n_wide=2, n_perturb=2)
    assert plan[0].family == "briefed"
    assert plan[0].settings == {}


def test_the_plan_covers_all_three_families() -> None:
    plan = sampler.plan("C0001", ["height"], n_gene=2, n_wide=2, n_perturb=4)
    families = {s.family for s in plan}
    assert families == {"briefed", "gene_lhs", "wide_sobol", "perturb"}


def test_every_seed_fits_in_a_signed_64_bit_column() -> None:
    plan = sampler.plan("C0123", ["height", "coverage"], n_gene=4, n_wide=4, n_perturb=8)
    assert all(0 <= s.seed < 2**63 for s in plan)


def test_knobs_move_the_intent_inside_their_clamp() -> None:
    intent = design_intent()
    high = sampler.apply_knobs(intent, {"/massing/height_mean": 1.0})
    low = sampler.apply_knobs(intent, {"/massing/height_mean": 0.0})
    base = intent["massing"]["height_mean"]["value"]
    assert high["massing"]["height_mean"]["value"] > base
    assert low["massing"]["height_mean"]["value"] < base
    assert 3 <= low["massing"]["height_mean"]["value"] <= 300


def test_a_user_value_is_never_moved() -> None:
    intent = design_intent()
    intent["massing"]["height_mean"]["provenance"] = {"source": "user"}
    base = intent["massing"]["height_mean"]["value"]
    moved = sampler.apply_knobs(intent, {"/massing/height_mean": 1.0})
    assert moved["massing"]["height_mean"]["value"] == base


def test_a_locked_value_is_never_moved() -> None:
    intent = design_intent()
    intent["massing"]["height_mean"]["locked"] = True
    base = intent["massing"]["height_mean"]["value"]
    moved = sampler.apply_knobs(intent, {"/massing/height_mean": 0.0})
    assert moved["massing"]["height_mean"]["value"] == base


def test_the_original_intent_is_not_changed() -> None:
    intent = design_intent()
    before = intent["massing"]["height_mean"]["value"]
    sampler.apply_knobs(intent, {"/massing/height_mean": 1.0})
    assert intent["massing"]["height_mean"]["value"] == before


def test_orderings_the_kernel_assumes_are_kept() -> None:
    intent = design_intent()
    intent["blocks"]["size_min"]["value"] = 5000.0
    intent["blocks"]["size_max"]["value"] = 5200.0
    moved = sampler.apply_knobs(intent, {"/blocks/size_max": 0.0, "/blocks/size_min": 1.0})
    assert moved["blocks"]["size_min"]["value"] <= moved["blocks"]["size_max"]["value"]


def test_perturbation_scales_one_parameter_only() -> None:
    intent = design_intent()
    base_h = intent["massing"]["height_mean"]["value"]
    base_c = intent["massing"]["ground_coverage"]["value"]
    moved = sampler.apply_perturbation(intent, {"/massing/height_mean": 1.10})
    assert moved["massing"]["height_mean"]["value"] == pytest.approx(base_h * 1.10, rel=0.02)
    assert moved["massing"]["ground_coverage"]["value"] == base_c


def test_perturbation_steps_are_the_five_and_ten_percent_the_plan_promises() -> None:
    assert sorted(sampler.PERTURB_STEPS) == [0.90, 0.95, 1.05, 1.10]
