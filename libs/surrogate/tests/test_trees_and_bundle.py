"""Fitting, uncertainty and the kernel binding.

Small models on a synthetic table: fast, deterministic, and nothing hosted is ever called.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pingala_surrogate import report as report_mod
from pingala_surrogate.bundle import Bundle, FeatureMismatch, KernelMismatch, find_bundle
from pingala_surrogate.train import split_rows, train_bundle, train_failure_predictor


@pytest.fixture
def trained(synthetic_rows: list[dict[str, Any]]) -> tuple[Bundle, dict[str, Any]]:
    bundle, parts = train_bundle(
        synthetic_rows, corpus_label="test", kernel_version="0.9.0", max_iter=60
    )
    bundle.metrics = {"targets": report_mod.evaluate(bundle, parts["heldout"])}
    return bundle, parts


def test_the_split_is_by_scenario_not_by_row(synthetic_rows: list[dict[str, Any]]) -> None:
    """A row split would put ±5% twins on both sides and flatter the error table."""
    parts = split_rows(synthetic_rows)
    sides = {name: {str(r["scenario_id"]) for r in rows} for name, rows in parts.items()}
    assert sides["heldout"] and sides["train"]
    assert not sides["heldout"] & sides["train"]
    assert not sides["heldout"] & sides["valid"]
    assert not sides["train"] & sides["valid"]


def test_a_surrogate_learns_the_function(trained: tuple[Bundle, dict[str, Any]]) -> None:
    bundle, parts = trained
    metrics = report_mod.evaluate(bundle, parts["heldout"])
    assert metrics["fsi"]["mae"] < 0.15, metrics["fsi"]
    assert metrics["fsi"]["mae_over_sd"] < 0.5  # clearly better than predicting the average


def test_the_interval_covers_about_what_it_claims(trained: tuple[Bundle, dict[str, Any]]) -> None:
    bundle, parts = trained
    metrics = report_mod.evaluate(bundle, parts["heldout"])
    assert metrics["fsi"]["coverage_90"] >= 0.8


def test_a_binary_output_is_fitted_as_a_classifier(trained: tuple[Bundle, dict[str, Any]]) -> None:
    bundle, parts = trained
    metrics = report_mod.evaluate(bundle, parts["heldout"])
    row = metrics["hard_rule_compliance"]
    assert "error_rate" in row and "brier" in row
    assert row["error_rate"] < 0.2


def test_a_masked_output_is_not_fitted(trained: tuple[Bundle, dict[str, Any]]) -> None:
    """Street continuity is ``None`` on every synthetic row, so no model may claim to predict it."""
    bundle, _ = trained
    assert "street_continuity" not in bundle.models


def test_fitting_is_deterministic(synthetic_rows: list[dict[str, Any]]) -> None:
    import numpy as np
    from pingala_surrogate.train import build_table

    a, parts = train_bundle(
        synthetic_rows, corpus_label="t", kernel_version="0.9.0", seed=3, max_iter=40
    )
    b, _ = train_bundle(
        synthetic_rows, corpus_label="t", kernel_version="0.9.0", seed=3, max_iter=40
    )
    x = build_table(parts["heldout"]).x
    assert np.allclose(a.models["fsi"].predict(x).mean, b.models["fsi"].predict(x).mean)


def test_the_bundle_refuses_another_kernel(trained: tuple[Bundle, dict[str, Any]]) -> None:
    bundle, _ = trained
    bundle.check("0.9.0")
    with pytest.raises(KernelMismatch, match="retrain"):
        bundle.check("0.10.0")
    assert bundle.usable("0.9.0")
    assert not bundle.usable("0.10.0")


def test_the_bundle_refuses_another_feature_contract(
    trained: tuple[Bundle, dict[str, Any]]
) -> None:
    bundle, _ = trained
    bundle.feature_hash = "0000000000000000"
    with pytest.raises(FeatureMismatch):
        bundle.check("0.9.0")


def test_usable_targets_follow_the_decision_threshold(
    trained: tuple[Bundle, dict[str, Any]]
) -> None:
    bundle, _ = trained
    assert "fsi" in bundle.usable_targets()
    bundle.metrics["targets"]["fsi"]["mae"] = 99.0
    assert "fsi" not in bundle.usable_targets()


def test_the_bundle_saves_loads_and_carries_a_card(
    trained: tuple[Bundle, dict[str, Any]], tmp_path: Path
) -> None:
    bundle, _ = trained
    bundle.save(tmp_path)
    assert (tmp_path / "model-card.json").exists()
    again = Bundle.load(tmp_path)
    assert again.kernel_version == "0.9.0"
    assert again.dataset_hash == bundle.dataset_hash
    card = again.card()
    assert "surrogates filter; the kernel decides geometry and compliance" in card["rules"]


def test_find_bundle_returns_none_when_there_is_none(tmp_path: Path) -> None:
    """The product must run with no surrogates at all, exactly as it does today."""
    assert find_bundle(tmp_path) is None


def test_the_error_table_renders_every_output(trained: tuple[Bundle, dict[str, Any]]) -> None:
    bundle, parts = trained
    table = report_mod.error_table(report_mod.evaluate(bundle, parts["heldout"]))
    assert "`fsi`" in table and "`street_continuity`" in table
    assert "not fitted" in table  # continuity was never measured, and the table says so


def test_the_failure_predictor_models_what_it_can_and_says_what_it_cannot(
    synthetic_rows: list[dict[str, Any]]
) -> None:
    parts = split_rows(synthetic_rows)
    predictor = train_failure_predictor(parts, kernel_version="0.9.0", max_iter=40)
    assert "connectivity" in predictor.skipped  # never happens in the synthetic table
    assert "code" in predictor.classes
    metrics = report_mod.evaluate_failures(predictor, parts["heldout"])
    assert metrics["connectivity"]["modelled"] is False
    assert metrics["code"]["modelled"] is True
    table = report_mod.failure_table(metrics)
    assert "`spacing`" in table and "hard" in table
