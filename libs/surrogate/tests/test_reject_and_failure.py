"""The rejection rule and the failure gate: the two places this layer could cost a good design."""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

import pytest
from pingala_surrogate.failure import DiscardLog, audit
from pingala_surrogate.reject import (
    MARGIN_GRID,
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


def test_comply_mode_adds_the_hard_rule_requirement() -> None:
    from pingala_schema.factories import design_intent

    intent = design_intent()
    comply = requirements_for({**intent, "mode": "comply"})
    assert any(r.target == "hard_rule_compliance" and r.hard for r in comply)
    explore = requirements_for({**intent, "mode": "explore"})
    assert not any(r.target == "hard_rule_compliance" for r in explore)


def test_spacing_is_not_a_rejection_requirement() -> None:
    """Measured: as a ``max 0`` regression requirement it threw away 1,448 good designs of 3,468.

    Spacing is a hard failure class and the failure predictor owns it, with a calibrated
    probability and the 0.95 gate. A count of violations is the wrong shape for that decision.
    """
    from pingala_schema.factories import design_intent

    for mode in ("explore", "comply"):
        targets = {r.target for r in requirements_for({**design_intent(), "mode": mode})}
        assert "spacing_violations" not in targets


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


def test_the_margin_makes_the_rule_bolder_or_more_cautious() -> None:
    rule = Rule.build([Requirement("fsi", "min", 1.0)], ["fsi"])
    # mean 0.9, calibrated interval [0.5, 1.3]: the band straddles the floor, so nothing goes
    p = _prediction([0.9], [0.5], [1.3])
    assert list(rule.reject({"fsi": p})[0]) == [False]
    bold = rule.with_margin(0.25)  # a quarter of the interval: 0.8 to 1.0, still touching it
    assert list(bold.reject({"fsi": p})[0]) == [False]
    bolder = rule.with_margin(0.1)  # 0.86 to 0.94, entirely below the floor
    assert list(bolder.reject({"fsi": p})[0]) == [True]
    cautious = rule.with_margin(3.0)
    assert list(cautious.reject({"fsi": p})[0]) == [False]


def test_tuning_picks_the_boldest_margin_inside_the_budget() -> None:
    from pingala_surrogate.reject import FalseRejection, tune_margin

    def score(margin: float) -> FalseRejection:
        # a made-up curve: bolder margins throw away more good designs
        rate = {0.25: 0.5, 0.5: 0.2, 0.75: 0.05, 1.0: 0.008, 1.25: 0.004}.get(margin, 0.0)
        return FalseRejection(
            rows=1000, good=900, discarded=100, discarded_good=int(rate * 900),
            false_rejection_rate=rate, wrong_share_of_all=rate, kept_share=0.9,
            discard_precision=1 - rate, by_reason={},
        )

    margin, sweep = tune_margin(score, target=0.01)
    assert margin == 1.0  # the boldest whose measured rate is inside 1%
    assert len(sweep) == len(MARGIN_GRID)
    assert sweep[0]["margin"] == MARGIN_GRID[0]


def test_tuning_falls_back_to_the_most_cautious_margin_when_nothing_fits() -> None:
    from pingala_surrogate.reject import FalseRejection, tune_margin

    def score(margin: float) -> FalseRejection:
        return FalseRejection(
            rows=10, good=10, discarded=5, discarded_good=5, false_rejection_rate=0.5,
            wrong_share_of_all=0.5, kept_share=0.5, discard_precision=0.0, by_reason={},
        )

    margin, sweep = tune_margin(score, target=0.01)
    assert margin == MARGIN_GRID[-1]
    assert all(not row["within_budget"] for row in sweep)


def test_a_rule_built_from_a_bundle_only_keeps_what_it_has_earned() -> None:
    """FSI error 0.30 is too coarse for a 15% decision and fine for a 50% band on FSI 2.0."""
    from pingala_schema.factories import design_intent

    class Stub:
        metrics: ClassVar[dict[str, Any]] = {
            "targets": {"fsi": {"mae": 0.30}, "daylight_proxy": {"mae": 0.40}}
        }
        notes: ClassVar[dict[str, Any]] = {"reject_margin": 0.75}

    intent = design_intent()
    intent["massing"]["fsi_target"]["value"] = 2.0
    rule = Rule.from_bundle(intent, Stub())
    assert "fsi" in rule.allowed  # budget 2.0 * 0.5 / 3 = 0.33, and 0.30 is inside it
    assert "daylight_proxy" not in rule.allowed  # 0.40 is far outside the 0.05 threshold
    assert rule.margin == 0.75
