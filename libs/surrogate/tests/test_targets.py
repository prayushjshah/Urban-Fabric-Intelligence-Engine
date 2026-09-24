"""The output contract: what the kernel measured, and which failures may ever discard."""

from __future__ import annotations

import pytest
from pingala_schema.factories import design_intent, design_variant
from pingala_surrogate import targets


def test_every_target_has_a_decision_threshold_with_a_reason() -> None:
    for target in targets.TARGETS:
        assert target.threshold > 0
        assert len(target.threshold_note) > 8, target.name


def test_hard_classes_are_only_safety_and_code() -> None:
    assert targets.HARD_CLASSES == ("spacing", "code")
    assert set(targets.SOFT_CLASSES) == {"fsi_miss", "connectivity", "daylight"}
    assert targets.DISCARD_P == 0.95


def test_measure_reads_the_kernel_fields() -> None:
    m = targets.measure(design_variant())
    assert m["fsi"] == pytest.approx(2.288)
    assert m["open_space_share"] == pytest.approx(0.061)
    assert m["hard_rule_compliance"] == 1.0
    assert m["spacing_violations"] == 0.0


def test_an_unmeasured_output_stays_none() -> None:
    """Street continuity is undefined without surrounding streets; it is masked, never zeroed."""
    assert targets.measure(design_variant())["street_continuity"] is None


def test_spacing_takes_the_worse_of_the_two_places_the_kernel_writes_it() -> None:
    variant = design_variant()
    variant["previews"] = {"as_designed": {"spacing_violations": 2}}
    variant.setdefault("metrics", {})["buildable"] = {"spacing_violations": 5}
    assert targets.measure(variant)["spacing_violations"] == 5.0


def test_failures_flag_a_code_violation() -> None:
    variant = design_variant()
    variant["constraint_report"] = {
        "passed": False,
        "violations": [{"kind": "fsi_max", "limit": 2.5, "actual": 3.0}],
    }
    assert targets.failures(variant)["code"] == 1.0


def test_failures_flag_an_fsi_miss_outside_the_band() -> None:
    variant = design_variant()
    variant["metrics"]["fsi_achieved"] = 1.0
    intent = design_intent()
    intent["massing"]["fsi_target"]["value"] = 3.0
    assert targets.failures(variant, intent)["fsi_miss"] == 1.0
    intent["massing"]["fsi_target"]["value"] = 1.05
    assert targets.failures(variant, intent)["fsi_miss"] == 0.0


def test_failures_flag_a_street_a_fire_engine_cannot_use() -> None:
    variant = design_variant()
    variant["network"] = {"edges": [{"id": "e1", "row_width_m": 2.0}]}
    assert targets.failures(variant)["connectivity"] == 1.0


def test_fsi_goal_prefers_the_kernels_own_goal() -> None:
    variant = design_variant()
    variant["metrics"]["block_metrics"]["fsi_shortfall"] = {"goal_fsi": 1.9}
    intent = design_intent()
    intent["massing"]["fsi_target"]["value"] = 4.0
    assert targets.fsi_goal(variant, intent) == pytest.approx(1.9)
