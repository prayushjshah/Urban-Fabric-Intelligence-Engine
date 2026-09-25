"""Reading the lab's corpus safely, and the dilated model's arithmetic and its trigger."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pingala_surrogate import lab, raster
from pingala_surrogate.features import FEATURE_NAMES
from pingala_surrogate.targets import TARGET_NAMES


def _lab_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "experiment_id": "e" * 32,
        "scenario_id": "W000001",
        "kernel_version": "0.9.0",
        "status": "survived",
        "split": "train",
        "source": "sweep",
        "view": "space",
        "run_group": "sweep-10k",
        "seed": 12345,
        "wall_time_s": 1.2,
        "design_hash": "sha256:abc",
        "p_massing_fsi_target": 1.5,
        "p_massing_height_mean": 18.0,
        "p_open_space_ratio": 0.2,
        "s_area_ha": 2.9,
        "s_compactness": 0.81,
        "s_elongation": 1.09,
        "s_adjacent_roads": 8.0,
        "s_widest_road_m": 27.9,
        "s_neighbour_mean_height_m": 13.8,
        "s_context_streets": 305.0,
        "s_code_pack": "generic",
        "c_mode": "explore",
        "c_compliant": 1.0,
        "c_violations": 0.0,
        "g_fsi": 1.45,
        "g_open_share": 0.21,
        "g_daylight_proxy": 0.7,
        "g_spacing_violations": 0.0,
        "g_street_continuity": 0.6,
        "g_intersection_density": 137.7,
        "g_narrow_edges": 0.0,
        "g_street_issues": 0.0,
        # judge columns: present in the data, and this contract must not read them
        "j_fidelity": 0.9,
        "j_realism": 0.5,
        "x_realism": 0.4,
    }
    row.update(overrides)
    # each fixture row is its own experiment unless a test repeats the id deliberately, because
    # ``lab.load`` reads an experiment once
    if "experiment_id" not in overrides:
        row["experiment_id"] = f"exp-{row['scenario_id']}"
    return row


def _write(tmp_path: Path, rows: list[dict[str, object]]) -> Path:
    import pyarrow as pa
    import pyarrow.parquet as pq

    directory = tmp_path / "parquet" / "group"
    directory.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(rows), directory / "part.parquet")
    return tmp_path


# ------------------------------------------------------------------------------------- lab rows


def test_a_lab_row_becomes_a_corpus_row(tmp_path: Path) -> None:
    root = _write(tmp_path, [_lab_row()])
    rows, note = lab.load(root, exclusion=tmp_path / "missing.json")
    assert note["rows"] == 1
    row = rows[0]
    assert row["fsi"] == pytest.approx(1.45)
    assert row["open_space_share"] == pytest.approx(0.21)
    assert row["intersection_density"] == pytest.approx(137.7)
    assert row["hard_rule_compliance"] == 1.0
    assert row["site_area_m2"] == pytest.approx(29_000.0)
    assert row["pack_generic"] == 1.0
    assert row["mode_comply"] == 0.0
    assert row["p_massing_fsi_target"] == pytest.approx(1.5)


def test_no_judge_column_ever_becomes_a_feature(tmp_path: Path) -> None:
    """Judge v2 filters; it never labels, and it is never an input."""
    root = _write(tmp_path, [_lab_row()])
    rows, note = lab.load(root, exclusion=tmp_path / "missing.json")
    assert note["judge_columns_read"] == []
    assert set(rows[0]) & {"j_fidelity", "j_realism", "x_realism"} == set()
    for name in FEATURE_NAMES:
        assert not name.startswith(("j_", "x_"))


def test_another_kernel_version_is_dropped_not_mixed(tmp_path: Path) -> None:
    root = _write(tmp_path, [_lab_row(), _lab_row(kernel_version="0.8.0", scenario_id="S1")])
    rows, note = lab.load(root, kernel_version="0.9.0", exclusion=tmp_path / "missing.json")
    assert len(rows) == 1
    assert note["dropped"]["kernel"] == 1


def test_the_frozen_benchmark_is_excluded(tmp_path: Path) -> None:
    root = _write(tmp_path, [_lab_row(scenario_id="BENCH1"), _lab_row(scenario_id="OK1")])
    exclusion = tmp_path / "excluded.json"
    exclusion.write_text(json.dumps({"excluded": ["BENCH1"]}), encoding="utf-8")
    rows, note = lab.load(root, exclusion=exclusion)
    assert [r["scenario_id"] for r in rows] == ["OK1"]
    assert note["dropped"]["benchmark"] == 1
    assert note["benchmark_ids_excluded"] == 1


def test_a_held_out_lab_row_stays_held_out(tmp_path: Path) -> None:
    root = _write(tmp_path, [_lab_row(split="heldout")])
    rows, _ = lab.load(root, exclusion=tmp_path / "missing.json")
    assert rows[0]["split"] == "heldout"


def test_a_row_with_no_measured_outcome_is_dropped(tmp_path: Path) -> None:
    root = _write(tmp_path, [_lab_row(g_fsi=None)])
    rows, note = lab.load(root, exclusion=tmp_path / "missing.json")
    assert rows == []
    assert note["dropped"]["no_outcome"] == 1


def test_failure_labels_come_from_the_measurements(tmp_path: Path) -> None:
    root = _write(
        tmp_path,
        [
            _lab_row(g_spacing_violations=2.0, scenario_id="A"),
            _lab_row(c_violations=1.0, c_compliant=0.0, scenario_id="B"),
            _lab_row(g_fsi=0.3, scenario_id="C"),  # goal 1.5 -> a miss
            _lab_row(g_street_continuity=0.1, scenario_id="D"),
            _lab_row(g_daylight_proxy=0.1, scenario_id="E"),
        ],
    )
    rows, _ = lab.load(root, exclusion=tmp_path / "missing.json")
    by_id = {r["scenario_id"]: r for r in rows}
    assert by_id["A"]["f_spacing"] == 1.0
    assert by_id["B"]["f_code"] == 1.0
    assert by_id["C"]["f_fsi_miss"] == 1.0
    assert by_id["D"]["f_connectivity"] == 1.0
    assert by_id["E"]["f_daylight"] == 1.0


def test_shared_features_are_a_subset_of_the_contract() -> None:
    shared = lab.shared_features(
        ["p_massing_fsi_target", "s_compactness", "s_area_ha", "s_code_pack"]
    )
    assert set(shared) <= set(FEATURE_NAMES)
    assert "p_massing_fsi_target" in shared
    assert "site_compactness" in shared


def test_masking_hides_everything_outside_the_shared_contract() -> None:
    row = dict.fromkeys(FEATURE_NAMES, 1.0)
    row.update(dict.fromkeys(TARGET_NAMES, 0.5))
    masked = lab.mask_to([row], ["p_massing_fsi_target"])[0]
    assert masked["p_massing_fsi_target"] == 1.0
    assert masked["p_massing_height_mean"] is None
    assert masked["fsi"] == 0.5  # targets are untouched


# ---------------------------------------------------------------------------- the dilated model


def test_the_dilation_schedule_reaches_a_block_and_the_context_window() -> None:
    """The reason the owner asked for atrous convolutions, as arithmetic rather than belief."""
    field = raster.receptive_field()
    assert field == 127
    assert field * raster.PIXEL_M > 300  # metres: the whole context band
    assert field > raster.BLOCK_PX
    assert raster.covers_context()


def test_a_shallow_stack_does_not_reach_the_context_window() -> None:
    assert not raster.covers_context(dilations=(1, 1, 1))


def test_the_receptive_field_in_metres_is_reported() -> None:
    assert raster.RasterConfig().field_m() == pytest.approx(127 * 3.125)


def test_the_model_is_not_trained_while_trees_meet_the_threshold() -> None:
    train, why = raster.should_train(
        "fsi", heldout_error=0.08, threshold=0.15, error_history=[0.2, 0.08]
    )
    assert train is False
    assert "inside the 0.15 threshold" in why


def test_the_model_is_not_trained_while_more_rows_still_help() -> None:
    train, why = raster.should_train(
        "fsi", heldout_error=0.30, threshold=0.15, error_history=[0.60, 0.30]
    )
    assert train is False
    assert "more rows are still helping" in why


def test_the_model_is_trained_when_trees_plateau_outside_the_threshold() -> None:
    train, why = raster.should_train(
        "fsi", heldout_error=0.30, threshold=0.15, error_history=[0.31, 0.30]
    )
    assert train is True
    assert "train the dilated model" in why


def test_the_architecture_builds_and_stays_small() -> None:
    pytest.importorskip("torch")
    config = raster.RasterConfig(tabular_features=8)
    count = raster.parameter_count(config)
    assert 100_000 < count < 5_000_000, count


def test_the_model_keeps_the_raster_resolution() -> None:
    """No pooling inside the trunk: a 3-5 pixel plot width survives to the last layer."""
    torch = pytest.importorskip("torch")
    config = raster.RasterConfig(width=8, dilations=(1, 2))
    model = raster.build_model(config)
    x = torch.zeros(1, config.in_channels, 64, 64)
    assert model.trunk(x).shape[-2:] == (64, 64)


def test_the_same_experiment_is_read_once(tmp_path: Path) -> None:
    """A superseded row left in an old shard must not be counted twice, nor carry a second label."""
    root = _write(
        tmp_path,
        [
            _lab_row(experiment_id="dup", g_spacing_violations=0.0),
            _lab_row(experiment_id="dup", g_spacing_violations=5.0),
            _lab_row(experiment_id="other"),
        ],
    )
    rows, note = lab.load(root, exclusion=tmp_path / "missing.json")
    assert len(rows) == 2
    assert note["dropped"]["duplicate"] == 1
    # the first reading wins and the second label never reaches the failure predictor
    assert [r["f_spacing"] for r in rows if r["run_id"].startswith("dup")] == [0.0]


def test_the_schema_digest_is_read_from_the_file_not_pinned(tmp_path: Path) -> None:
    root = _write(tmp_path, [_lab_row()])
    (root / "schema").mkdir(parents=True)
    (root / "schema" / "parquet-columns.json").write_text(
        json.dumps({"columns_digest": "deadbeefdeadbeef", "columns": []}), encoding="utf-8"
    )
    assert lab.columns_digest(root) == "deadbeefdeadbeef"
    _, note = lab.load(root, exclusion=tmp_path / "missing.json")
    assert note["columns_digest"] == "deadbeefdeadbeef"


def test_a_missing_schema_file_is_not_an_error(tmp_path: Path) -> None:
    assert lab.columns_digest(tmp_path) is None


def test_a_column_nobody_mapped_is_ignored(tmp_path: Path) -> None:
    """The lab may add columns (it added ``g_heights_ok``); an unmapped one changes nothing here."""
    root = _write(tmp_path, [_lab_row(g_heights_ok=1.0, some_future_column=7.0)])
    rows, _ = lab.load(root, exclusion=tmp_path / "missing.json")
    assert "g_heights_ok" not in rows[0]
    assert "some_future_column" not in rows[0]
    assert rows[0]["fsi"] == pytest.approx(1.45)
