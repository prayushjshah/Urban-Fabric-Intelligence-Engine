"""The rejection rule and the failure gate: the two places this layer could cost a good design."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pingala_surrogate.failure import DiscardLog, audit
from pingala_surrogate.reject import (
    MAX_FALSE_REJECTION,
    Requirement,
    Rule,
    false_rejection_rate,
    requirements_for,
)
from pingala_surrogate.trees import Prediction


def _prediction(mean: list[float], lo: list[float], hi: list[float]) -> Prediction:
    import numpy as np

    return Prediction(
        mean=np.array(mean), lo=np.array(lo), hi=np.array(hi), sigma=np.zeros(len(mean))
    )


def test_a_straddling_interval_is_never_discarded() -> None:
    """Uncertainty routes work upward: only a whole interval that fails is thrown away."""
    rule = Rule.build([Requirement("fsi", "min", 1.0)], ["fsi"])
    #                  confident fail | straddles the line | confident pass
    p = _prediction([0.4, 0.9, 2.0], [0.2, 0.5, 1.7], [0.6, 1.4, 2.3])
    mask, reasons = rule.reject({"fsi": p})
    assert list(mask) == [True, False, False]
    assert reasons[0] == ["fsi min 1"]


def test_a_max_requirement_looks_at_the_lower_bound() -> None:
    rule = Rule.build([Requirement("spacing_violations", "max", 0.0, hard=True)],
                      ["spacing_violations"])
    p = _prediction([3.0, 0.4], [2.0, -0.2], [4.0, 1.0])
    assert list(rule.reject({"spacing_violations": p})[0]) == [True, False]


def test_a_band_requirement_rejects_on_both_sides() -> None:
    rule = Rule.build([Requirement("fsi", "band", 2.0, band=0.25)], ["fsi"])
    p = _prediction([0.5, 2.0, 6.0], [0.4, 1.8, 5.5], [0.6, 2.2, 6.5])
    assert list(rule.reject({"fsi": p})[0]) == [True, False, True]


def test_a_binary_requirement_rejects_only_when_even_the_optimistic_case_fails() -> None:
    rule = Rule.build([Requirement("hard_rule_compliance", "binary_true", 1.0, hard=True)],
                      ["hard_rule_compliance"])
    p = _prediction([0.1, 0.3], [0.0, 0.1], [0.2, 0.8])
    assert list(rule.reject({"hard_rule_compliance": p})[0]) == [True, False]


def test_a_target_the_bundle_cannot_predict_well_gets_no_vote() -> None:
    rule = Rule.build([Requirement("fsi", "min", 1.0)], allowed=[])
    p = _prediction([0.1], [0.0], [0.2])
    assert list(rule.reject({"fsi": p})[0]) == [False]
    assert rule.active() == ()


def test_the_false_rejection_rate_counts_the_good_designs_lost() -> None:
    """Four candidates: two good, two bad. The rule discards one good one — 50% of the good."""
    rule = Rule.build([Requirement("fsi", "min", 1.0)], ["fsi"])
    p = _prediction([0.5, 0.5, 1.5, 1.5], [0.4, 0.4, 1.4, 1.4], [0.6, 0.6, 1.6, 1.6])
    measured = [
        {"fsi": 1.2},  # good, but the surrogate was confidently wrong -> a false rejection
        {"fsi": 0.3},  # bad, correctly discarded
        {"fsi": 1.9},  # good, kept
        {"fsi": 0.2},  # bad, wrongly kept (cheap: one kernel run)
    ]
    result = false_rejection_rate(rule, {"fsi": p}, measured)
    assert result.rows == 4
    assert result.good == 2
    assert result.discarded == 2
    assert result.discarded_good == 1
    assert result.false_rejection_rate == pytest.approx(0.5)
    assert result.wrong_share_of_all == pytest.approx(0.25)
    assert result.discard_precision == pytest.approx(0.5)
    assert not result.within_budget()
    assert result.to_json()["budget"] == MAX_FALSE_REJECTION


def test_a_perfect_screen_has_a_zero_false_rejection_rate() -> None:
    rule = Rule.build([Requirement("fsi", "min", 1.0)], ["fsi"])
    p = _prediction([0.2, 1.8], [0.1, 1.7], [0.3, 1.9])
    result = false_rejection_rate(rule, {"fsi": p}, [{"fsi": 0.2}, {"fsi": 1.8}])
    assert result.false_rejection_rate == 0.0
    assert result.within_budget()
    assert result.kept_share == pytest.approx(0.5)


def test_requirements_always_include_the_safety_floor() -> None:
    from pingala_schema.factories import design_intent

    intent = design_intent()
    hard = [r for r in requirements_for(intent) if r.hard]
    assert any(r.target == "spacing_violations" for r in hard)
    comply = requirements_for({**intent, "mode": "comply"})
    assert any(r.target == "hard_rule_compliance" and r.hard for r in comply)


def test_only_a_hard_class_above_the_gate_discards(
    synthetic_rows: list[dict[str, Any]]
) -> None:
    import numpy as np
    from pingala_surrogate.train import build_table, split_rows, train_failure_predictor

    parts = split_rows(synthetic_rows)
    predictor = train_failure_predictor(parts, kernel_version="0.9.0", max_iter=40)
    x = build_table(parts["heldout"]).x
    mask, reasons = predictor.discard(x)
    flat = {r.split(" p=")[0] for row in reasons for r in row}
    assert flat <= {"spacing", "code"}, flat
    # every discard names a hard class above the gate, and nothing is discarded silently
    for i in np.nonzero(mask)[0]:
        assert reasons[int(i)]


def test_a_soft_class_never_discards_on_its_own(synthetic_rows: list[dict[str, Any]]) -> None:
    from pingala_surrogate.train import build_table, split_rows, train_failure_predictor

    parts = split_rows(synthetic_rows)
    predictor = train_failure_predictor(parts, kernel_version="0.9.0", max_iter=40)
    predictor.classes = {k: v for k, v in predictor.classes.items() if k in ("fsi_miss",)}
    x = build_table(parts["heldout"]).x
    mask, _ = predictor.discard(x)
    assert not mask.any()


def test_the_predictor_refuses_another_kernel(synthetic_rows: list[dict[str, Any]]) -> None:
    from pingala_surrogate.bundle import KernelMismatch
    from pingala_surrogate.train import split_rows, train_failure_predictor

    predictor = train_failure_predictor(
        split_rows(synthetic_rows), kernel_version="0.1.0", max_iter=30
    )
    assert not predictor.usable()
    with pytest.raises(KernelMismatch):
        predictor.check()


def test_every_discard_is_logged_and_auditable(tmp_path: Path) -> None:
    log = DiscardLog(path=tmp_path / "discards.jsonl")
    log.record(
        stage="screen",
        study="study-1",
        candidates=1000,
        discarded=[1, 2, 3],
        reasons=[[], ["spacing p=0.99"], ["spacing p=0.98"], ["code p=0.97"]],
        kernel_version="0.9.0",
    )
    log.record(
        stage="screen",
        study="study-2",
        candidates=500,
        discarded=[0],
        reasons=[["code p=0.99"]],
        kernel_version="0.9.0",
    )
    result = audit(tmp_path / "discards.jsonl")
    assert result["candidates"] == 1500
    assert result["discarded"] == 4
    assert result["by_reason"] == {"code": 2, "spacing": 2}
    assert result["discard_rate"] == round(4 / 1500, 5)
