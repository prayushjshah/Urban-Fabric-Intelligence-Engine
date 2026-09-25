"""Experiment records: the schema, the flat training table, the store and the failure taxonomy.

No test calls a model and none touches ``D:``: every store is a ``tmp_path``.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from pingala_rnd.lab import failures as fx
from pingala_rnd.lab.features import (
    code_metrics,
    geometry_metrics,
    judge_metrics,
    parameters_of,
    site_descriptors,
)
from pingala_rnd.lab.records import (
    BODY_KEYS,
    COLUMN_NAMES,
    POSTGRES_DDL,
    ExperimentStore,
    brief_hash,
    columns_digest,
    flatten,
    make_record,
    read_jsonl,
    table,
    validate,
)


def a_record(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "source": "sweep",
        "run_group": "g1",
        "status": "survived",
        "seed": 18372,
        "brief_hash": brief_hash("FSI 3. Max 40 m."),
        "site_hash": "site-1",
        "kernel_version": "0.9.0",
        "schema_version": "1.10.0",
        "scenario_id": "C0001",
        "view": "top",
        "parameters": {"/massing/fsi_target": 3.0, "/open_space/ratio": 0.25},
        "geometry_metrics": {"fsi": 2.9, "open_share": 0.26, "spacing_violations": 0,
                             "street_pattern": "grid"},
        "code_metrics": {"compliant": True, "violations": 0, "mode": "explore"},
        "judge_scores": {"fidelity": 0.8, "gated_total": 0.61},
        "failures": [{"class": "fsi_miss", "rule": "stated.fsi:short", "detail": "2.9 vs 3.0"}],
        "fitness": {"total": 0.61},
        "mutation": {"param": "/massing/height_mean", "delta": 0.1},
        "parent_ids": ["abc", "def"],
        "wall_time_s": 4.12,
        "site_descriptors": {"area_ha": 7.1, "code_pack": "generic"},
        "tags": ["tier:numbers", "split:train"],
    }
    base.update(over)
    return make_record(**base)


def test_record_has_the_consultants_body_and_validates() -> None:
    record = a_record()
    for key in BODY_KEYS:
        assert key in record, key
    validate(record)
    assert record["status"] == "survived"
    assert len(record["experiment_id"]) == 32


def test_experiment_id_is_stable_for_the_same_run() -> None:
    one = a_record(design_hash="sha256:aa")
    two = a_record(design_hash="sha256:aa")
    assert one["experiment_id"] == two["experiment_id"]
    other = a_record(design_hash="sha256:bb")
    assert other["experiment_id"] != one["experiment_id"]


def test_unknown_source_or_status_is_refused() -> None:
    with pytest.raises(ValueError):
        a_record(source="guesswork")
    with pytest.raises(ValueError):
        a_record(status="maybe")


def test_flatten_puts_every_value_in_a_named_column() -> None:
    row = flatten(a_record())
    assert set(row) == set(COLUMN_NAMES)
    assert row["p_massing_fsi_target"] == 3.0
    assert row["g_fsi"] == 2.9
    assert row["g_street_pattern"] == "grid"
    assert row["c_compliant"] == 1.0
    assert row["j_fidelity"] == 0.8
    assert row["s_area_ha"] == 7.1
    assert row["failure_class"] == "fsi_miss"
    assert row["failure_count"] == 1
    assert row["tier"] == "numbers" and row["split"] == "train"
    assert row["parent_ids"] == "abc,def"
    assert row["mutation_delta"] == 0.1


def test_arrow_table_matches_the_published_columns() -> None:
    t = table([a_record(), a_record(scenario_id="C0002")])
    assert t.num_rows == 2
    assert list(t.column_names) == list(COLUMN_NAMES)
    assert len(columns_digest()) == 16
    assert "CREATE TABLE IF NOT EXISTS experiments" in POSTGRES_DDL
    assert "experiments_failure_class_idx" in POSTGRES_DDL


def test_store_appends_compacts_and_indexes(tmp_path: Path) -> None:
    with ExperimentStore(tmp_path) as store:
        writer = store.writer("g1", "shard0")
        writer.write_all([a_record(scenario_id=f"C{i:04d}") for i in range(5)])
        assert writer.path.is_file()
        assert len(list(read_jsonl(writer.path))) == 5
        result = store.compact()
        assert result["rows"] == 5 and store.count() == 5
        # idempotent: a second compaction of an unchanged shard adds nothing
        assert store.compact()["rows"] == 0 and store.count() == 5
        assert store.counts_by("status") == {"survived": 5}
        assert store.count(source="sweep") == 5
        assert store.count(status="rejected") == 0
        assert store.counts_by("failure_class") == {"fsi_miss": 5}
        rows = store.records(limit=2)
        assert rows[0]["parameters"]["/massing/fsi_target"] == 3.0
        assert store.dataset().num_rows == 5
        manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["rows"] == 5
        assert (tmp_path / "schema" / "postgres.sql").is_file()
        assert (tmp_path / "schema" / "parquet-columns.json").is_file()


def test_store_indexes_are_the_consultants_five(tmp_path: Path) -> None:
    with ExperimentStore(tmp_path) as store:
        names = {
            r[0]
            for r in store.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='experiments'"
            )
        }
    for want in ("brief_hash", "site_hash", "kernel_version", "status", "failure_class"):
        assert any(want in n for n in names), want


def test_a_truncated_last_line_is_skipped_not_fatal(tmp_path: Path) -> None:
    with ExperimentStore(tmp_path) as store:
        writer = store.writer("g1", "shard0")
        writer.write(a_record())
        with writer.path.open("a", encoding="utf-8") as fh:
            fh.write('{"experiment_id": "hal')  # a native crash mid-line
        assert len(list(read_jsonl(writer.path))) == 1
        assert store.compact()["rows"] == 1


def test_rerun_of_a_scenario_replaces_its_row(tmp_path: Path) -> None:
    with ExperimentStore(tmp_path) as store:
        store.writer("g1", "s0").write(a_record(wall_time_s=4.0))
        store.compact()
        store.writer("g1", "s1").write(a_record(wall_time_s=9.0))
        store.compact()
        assert store.count() == 1
        assert store.records()[0]["wall_time_s"] == 9.0


# ------------------------------------------------------------------------------ the taxonomy


def test_metric_failures_name_the_safety_floor() -> None:
    measured = {"spacing_violations": 2, "street_issues": 0, "narrow_edges": 0, "edges": 12,
                "blocks": 3, "buildings": 9, "heights_ok": True, "passed": True, "violations": 0}
    fails = fx.from_metrics(measured)
    assert [f["class"] for f in fails] == ["spacing"]
    assert fails[0]["rule"] == "safety.spacing"
    assert fx.status_for(fails) == "rejected"


def test_a_clean_design_survives_and_the_shown_one_is_shown() -> None:
    measured = {"spacing_violations": 0, "street_issues": 0, "narrow_edges": 0, "edges": 12,
                "blocks": 3, "buildings": 9, "heights_ok": True, "passed": True, "violations": 0}
    assert fx.from_metrics(measured) == []
    assert fx.status_for([]) == "survived"
    assert fx.status_for([], shown=True) == "shown"


def test_comply_violations_fail_and_a_passing_report_with_violations_is_dishonest() -> None:
    base = {"spacing_violations": 0, "street_issues": 0, "narrow_edges": 0, "edges": 12,
            "blocks": 3, "buildings": 9, "heights_ok": True}
    comply = fx.from_metrics({**base, "passed": False, "violations": 2,
                              "violation_kinds": ["fsi_max"]}, mode="comply")
    assert [f["class"] for f in comply] == ["compliance"]
    lying = fx.from_metrics({**base, "passed": True, "violations": 1}, mode="explore")
    assert lying[0]["rule"] == "comply.honest"


def test_a_shortfall_with_no_named_cap_is_dishonest() -> None:
    base = {"spacing_violations": 0, "street_issues": 0, "narrow_edges": 0, "edges": 12,
            "blocks": 3, "buildings": 9, "heights_ok": True, "passed": True, "violations": 0}
    silent = fx.from_metrics({**base, "fsi": 1.0, "fsi_goal": 4.0, "plots_at_cap": {}})
    assert [f["class"] for f in silent] == ["honesty"]
    named = fx.from_metrics({**base, "fsi": 1.0, "fsi_goal": 4.0,
                             "plots_at_cap": {"brief_height": 3}})
    assert named == []


def test_check_failures_map_to_classes_and_keep_the_stage() -> None:
    rows = [
        {"id": "stated.fsi", "kind": "hard", "op": "fsi_target", "status": "fail",
         "reason": "short:intent_height", "subject": "original", "view": "top"},
        {"id": "edit.keep.height_cap", "kind": "hard", "op": "height_cap", "status": "fail",
         "reason": "kernel_exceeds", "subject": "edit", "view": "top"},
        {"id": "oracle.block_area_m2", "kind": "oracle", "op": "", "status": "fail",
         "reason": "kernel_high", "metric": "block_area_m2", "subject": "original"},
        {"id": "floor.spacing", "kind": "hard", "op": "safety_spacing", "status": "pass"},
    ]
    fails = fx.from_checks(rows)
    classes = [f["class"] for f in fails]
    assert classes == ["fsi_miss", "edit_regression", "oracle_gap"]
    assert fails[0]["rule"] == "stated.fsi:short"
    assert fx.status_for(fails) == "rejected"
    assert "oracle_gap" not in fx.HARD_CLASSES


def test_every_class_is_in_the_closed_list() -> None:
    for cls in fx.CHECK_CLASSES.values():
        assert cls in fx.FAILURE_CLASSES
    assert set(fx.FAILURE_CLASSES) >= fx.HARD_CLASSES


# ------------------------------------------------------------------------------ features


def test_parameters_are_read_by_pointer() -> None:
    intent = {"massing": {"fsi_target": {"value": 3.2}, "height_mean": {"value": 21}},
              "network": {"row_width_by_level": {"local": {"value": 12.0}}},
              "open_space": {"ratio": {"value": 0.3}}}
    params = parameters_of(intent)
    assert params["/massing/fsi_target"] == 3.2
    assert params["/network/row_width_by_level/local"] == 12.0
    assert params["/open_space/ratio"] == 0.3
    assert "/blocks/size_max" not in params  # absent, never invented


def test_site_descriptors_are_measured_or_left_out() -> None:
    site = {
        "area_ha": 7.0,
        "boundary": {"type": "Polygon",
                     "coordinates": [[[0, 0], [200, 0], [200, 350], [0, 350], [0, 0]]]},
        "hard_constraints": [{"kind": "fsi_max", "value": 2.2,
                              "provenance": {"source": "code"}}],
        "context": {"adjacent_roads": [{"width_m": 18.0}, {"width_m": 9.0}],
                    "neighbours": [{"height_m": 12.0}, {"height_m": 24.0}]},
        "code_pack": {"id": "dcpr"},
    }
    d = site_descriptors(site, city="Mumbai")
    assert d["area_ha"] == 7.0
    assert d["widest_road_m"] == 18.0
    assert d["neighbour_tallest_m"] == 24.0
    assert d["neighbour_mean_height_m"] == 18.0
    assert d["elongation"] == pytest.approx(1.75, abs=0.01)
    assert 0 < d["compactness"] <= 1
    assert d["code_pack"] == "dcpr" and d["code_fsi"] == 2.2
    assert d["city"] == "Mumbai"
    assert "context_entropy" not in d  # no surrounding streets: not guessed


def test_geometry_and_code_metrics_pass_measured_values_through() -> None:
    measured = {"fsi": 2.1, "open_share": 0.3, "spacing_violations": 0, "street_pattern": "grid",
                "content_hash": "sha256:x"}
    g = geometry_metrics(None, measured)
    assert g == {"fsi": 2.1, "open_share": 0.3, "spacing_violations": 0, "street_pattern": "grid"}
    c = code_metrics(None, {"code_fsi": 2.2, "pack": "dcpr"}, mode="comply")
    assert c == {"code_fsi": 2.2, "code_pack": "dcpr", "mode": "comply"}
    assert judge_metrics({"fidelity": 0.7, "nonsense": "x"}) == {"fidelity": 0.7}


def test_sqlite_schema_matches_the_postgres_field_list(tmp_path: Path) -> None:
    """The local store must not drift from the schema that moves to Postgres."""
    with ExperimentStore(tmp_path) as store:
        local = {r[1] for r in store.conn.execute("PRAGMA table_info(experiments)")}
    conn = sqlite3.connect(":memory:")
    postgres_like = POSTGRES_DDL.split("CREATE TABLE IF NOT EXISTS experiments (")[1]
    fields = {
        line.strip().split()[0]
        for line in postgres_like.split(");")[0].splitlines()
        if line.strip() and not line.strip().startswith("--")
    }
    conn.close()
    assert fields == local


# ------------------------------------------------------------------------------ reclassifying


def test_a_design_that_built_nothing_is_a_geometry_failure_not_a_height_one() -> None:
    nothing = {"spacing_violations": 0, "street_issues": 0, "narrow_edges": 0, "edges": 8,
               "blocks": 2, "buildings": 0, "heights_ok": False, "passed": True, "violations": 0}
    fails = fx.from_metrics(nothing)
    assert [f["class"] for f in fails] == ["geometry"]
    built_but_flat = {**nothing, "buildings": 5, "heights_ok": False}
    assert [f["class"] for f in fx.from_metrics(built_but_flat)] == ["heights"]


def test_reclassify_corrects_the_taxonomy_without_rerunning_anything(tmp_path: Path) -> None:
    from pingala_rnd.lab.records import reclassify

    stale = a_record(
        status="rejected",
        geometry_metrics={"fsi": 0.0, "blocks": 2, "buildings": 0, "edges": 8,
                          "street_issues": 0, "narrow_edges": 0, "spacing_violations": 0,
                          "heights_ok": False},
        code_metrics={"compliant": True, "violations": 0, "mode": "explore"},
        failures=[{"class": "heights", "rule": "safety.heights_present", "detail": "old"},
                  {"class": "geometry", "rule": "geometry.empty", "detail": "old"}],
    )
    with ExperimentStore(tmp_path) as store:
        store.writer("g1", "s0").write(stale)
        store.compact()
        result = reclassify(store, run_group="g1")
        assert result["examined"] == 1 and result["rewritten"] == 1
        store.compact("g1")
        assert store.count() == 1  # the row was replaced, not added
        row = store.records()[0]
        assert [f["class"] for f in row["failures"]] == ["geometry"]
        assert row["status"] == "rejected"
        # the measurements are untouched
        assert row["geometry_metrics"]["blocks"] == 2
        assert row["experiment_id"] == stale["experiment_id"]


def test_reclassify_keeps_the_classes_it_cannot_recompute(tmp_path: Path) -> None:
    """A conformance record also carries classes derived from its check results. Those are kept."""
    from pingala_rnd.lab.records import reclassify

    record = a_record(
        source="conformance",
        status="rejected",
        geometry_metrics={"fsi": 2.9, "blocks": 3, "buildings": 9, "edges": 12,
                          "street_issues": 0, "narrow_edges": 0, "spacing_violations": 0,
                          "heights_ok": True},
        code_metrics={"compliant": True, "violations": 0, "mode": "explore"},
        failures=[{"class": "fsi_miss", "rule": "stated.fsi:short", "detail": "from a check"},
                  {"class": "spacing", "rule": "safety.spacing", "detail": "stale"}],
    )
    with ExperimentStore(tmp_path) as store:
        store.writer("g1", "s0").write(record)
        store.compact()
        reclassify(store, run_group="g1")
        store.compact("g1")
        classes = [f["class"] for f in store.records()[0]["failures"]]
    assert "fsi_miss" in classes  # a check-derived class survives
    assert "spacing" not in classes  # a stale metric-derived class is dropped


def test_reclassify_leaves_a_correct_record_alone(tmp_path: Path) -> None:
    from pingala_rnd.lab.records import reclassify

    good = a_record(
        status="survived",
        geometry_metrics={"fsi": 2.9, "blocks": 3, "buildings": 9, "edges": 12,
                          "street_issues": 0, "narrow_edges": 0, "spacing_violations": 0,
                          "heights_ok": True},
        code_metrics={"compliant": True, "violations": 0, "mode": "explore"},
        failures=[],
    )
    with ExperimentStore(tmp_path) as store:
        store.writer("g1", "s0").write(good)
        store.compact()
        assert reclassify(store, run_group="g1")["rewritten"] == 0


def test_a_replaced_record_is_not_duplicated_in_the_parquet(tmp_path: Path) -> None:
    """A rerun or a reclassification writes a new shard for records already in the store. If the
    superseded rows stayed in their old Parquet part, a training job reading every part would see the
    same experiment twice with different derived columns and double-count it."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    with ExperimentStore(tmp_path) as store:
        store.writer("g1", "first").write_all(
            [a_record(scenario_id=f"C{i:04d}", wall_time_s=1.0) for i in range(4)]
        )
        store.compact()
        assert store.count() == 4
        # the same four runs come back corrected
        store.writer("g1", "second").write_all(
            [a_record(scenario_id=f"C{i:04d}", wall_time_s=9.0, status="rejected")
             for i in range(4)]
        )
        result = store.compact()
        assert result["rebuilt"] == [{"run_group": "g1", "rows": 4}]
        assert store.count() == 4
        parts = store.parquet_paths("g1")
        assert len(parts) == 1, parts
        table = pa.concat_tables([pq.read_table(p) for p in parts], promote_options="default")
        assert table.num_rows == 4
        assert len(set(table.column("experiment_id").to_pylist())) == 4
        assert set(table.column("wall_time_s").to_pylist()) == {9.0}
        assert set(table.column("status").to_pylist()) == {"rejected"}
        assert store.dataset("g1").num_rows == 4


def test_a_fresh_shard_does_not_trigger_a_rebuild(tmp_path: Path) -> None:
    with ExperimentStore(tmp_path) as store:
        store.writer("g1", "a").write_all([a_record(scenario_id="C0001")])
        assert store.compact()["rebuilt"] == []
        store.writer("g1", "b").write_all([a_record(scenario_id="C0002")])
        assert store.compact()["rebuilt"] == []
        assert len(store.parquet_paths("g1")) == 2
        assert store.dataset("g1").num_rows == 2
