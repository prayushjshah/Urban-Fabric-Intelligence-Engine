"""Corpus rows: every column present, shards round-trip, foreign rows adapted not guessed."""

from __future__ import annotations

from pathlib import Path

from pingala_schema.factories import design_intent, design_variant, site_context
from pingala_surrogate import corpus, features, targets


def _row(scenario: str = "C0001", split: str = "train", **kwargs: object) -> dict[str, object]:
    variant = design_variant()
    return corpus.row(
        scenario_id=scenario,
        site_id="site:1",
        split=split,
        sample_kind="briefed",
        sample_index=0,
        seed=17,
        label="kernel-0.9.0",
        kernel_version="0.9.0",
        features=features.feature_row(design_intent(), site_context()),
        targets=targets.measure(variant),
        failures=targets.failures(variant),
        content_hash="sha256:abc",
        fsi_goal=2.4,
        wall_time_s=0.42,
        **kwargs,  # type: ignore[arg-type]
    )


def test_a_row_has_every_column() -> None:
    row = _row()
    assert set(row) == set(corpus.COLUMNS)
    assert row["features_hash"] == features.features_hash()
    assert row["corpus_version"] == corpus.CORPUS_VERSION


def test_run_id_is_stable_and_distinguishing() -> None:
    assert corpus.run_id("C1", "briefed", 0, 7) == corpus.run_id("C1", "briefed", 0, 7)
    assert corpus.run_id("C1", "briefed", 0, 7) != corpus.run_id("C1", "briefed", 1, 7)


def test_shard_round_trips(tmp_path: Path) -> None:
    path = corpus.write_shard([_row("C0001"), _row("C0002")], tmp_path / "s" / "C0001.parquet")
    assert path.exists()
    assert not list(path.parent.glob("*.tmp"))
    rows = corpus.read_shards(path.parent)
    assert len(rows) == 2
    assert rows[0]["scenario_id"] == "C0001"
    assert rows[0]["fsi"] is not None


def test_a_kernel_error_row_keeps_its_features_and_no_targets() -> None:
    row = corpus.row(
        scenario_id="C9",
        site_id="site:9",
        split="train",
        sample_kind="wide_sobol",
        sample_index=3,
        seed=5,
        label="kernel-0.9.0",
        kernel_version="0.9.0",
        features=features.feature_row(design_intent(), site_context()),
        status="kernel_error",
        error="ValueError: no buildable area",
    )
    assert row["status"] == "kernel_error"
    assert row["fsi"] is None
    assert row["p_massing_fsi_target"] is not None


def test_dataset_hash_ignores_row_order() -> None:
    a, b = _row("C1"), _row("C2")
    assert corpus.dataset_hash([a, b]) == corpus.dataset_hash([b, a])


def test_foreign_rows_keep_known_columns_and_drop_unknown_ones() -> None:
    row = _row()
    foreign = {
        "experiment_id": "abc123",
        "scenario_id": "X1",
        "parameters": {name: row[name] for name in features.FEATURE_NAMES},
        "geometry_metrics": {"fsi_achieved": 1.8, "open_space_ratio": 0.2},
        "some_column_we_never_heard_of": 9.9,
        "wall_time": 3.2,
    }
    adapted = corpus.adapt_experiment_rows([foreign], label="experiments:test")
    assert len(adapted) == 1
    assert adapted[0]["fsi"] == 1.8
    assert adapted[0]["wall_time_s"] == 3.2
    assert adapted[0]["label"] == "experiments:test"
    assert "some_column_we_never_heard_of" not in adapted[0]
    assert set(adapted[0]) == set(corpus.COLUMNS)


def test_a_foreign_row_without_the_feature_contract_is_dropped() -> None:
    """Half a feature vector would teach the model where the gaps are, not what the kernel does."""
    assert corpus.adapt_experiment_rows([{"fsi_achieved": 2.0}], label="x") == []


def test_the_frozen_benchmark_is_named_as_forbidden() -> None:
    assert "benchmarks/briefs-300" in corpus.FORBIDDEN_SOURCES
    assert "benchmarks/golden-sites" in corpus.FORBIDDEN_SOURCES
