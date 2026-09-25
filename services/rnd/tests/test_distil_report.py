"""The evidence tables are generated from the measured JSON, and only inside their markers."""

from __future__ import annotations

import json
from pathlib import Path

from pingala_rnd.distil import report as dr

DOC = """# Distillation

Prose a person wrote, which must survive untouched.

<!-- distil:reader -->
_placeholder_
<!-- /distil:reader -->

More prose.

<!-- distil:iterate -->
_placeholder_
<!-- /distil:iterate -->
"""

READER = {
    "model_id": "local:distilled-reader-abc123",
    "training": {"rows": 1592, "words": 775},
    "heldout": {"rows": 408, "readers": {
        "shipped": {"mean": 0.99, "every_attribute": 0.9,
                    "per_attribute": {"fsi_target": 1.0, "feel": 0.88}},
        "student": {"mean": 0.983, "every_attribute": 0.855,
                    "per_attribute": {"fsi_target": 0.998, "feel": 0.875}},
        "rules": {"mean": 0.955, "every_attribute": 0.667,
                  "per_attribute": {"fsi_target": 0.998, "feel": 0.755}},
    }},
    "train": {"readers": {"shipped": {"mean": 0.995}}},
    "teacher_vs_ground_truth": {
        "per_key": {"fsi": {"stated": 96, "exact": 0.9896},
                    "height_max_m": {"stated": 43, "exact": 0.9767},
                    "storeys_max": {"stated": 69, "exact": 1.0},
                    "open_space_min": {"stated": 63, "exact": 1.0}},
        "said_when_the_brief_did_not": {"fsi": 0, "storeys_max": 1}},
    "rules_vs_ground_truth": {
        "per_key": {k: {"stated": 10, "exact": 1.0}
                    for k in ("fsi", "height_max_m", "storeys_max", "open_space_min")},
        "said_when_the_brief_did_not": {}},
    "self_consistency": {
        "student": {"briefs": 93, "density_tier": 0.871, "style_class": 0.656, "both": 0.613},
        "rules": {"briefs": 93, "density_tier": 0.667, "style_class": 0.602, "both": 0.366}},
}


def test_the_reader_table_is_built_from_the_report() -> None:
    got = dr.reader_block(READER)
    assert "**99.0%**" in got  # the shipped reader's mean
    assert "student alone" in got and "rule reader" in got
    assert "408 held-out briefs" in got
    assert "local:distilled-reader-abc123" in got


def test_the_guardrail_table_names_every_reader_and_the_invented_numbers() -> None:
    got = dr.truth_block(READER)
    assert "the teacher" in got and "rule reader" in got
    assert "98.96%" in got or "99.0%" in got
    assert got.count("|") > 10
    assert "| 1 |" in got, "the storey cap the teacher invented must be counted"


def test_a_missing_report_does_not_invent_a_table() -> None:
    assert "_Not measured" in dr.self_consistency_block({})
    assert "Not measured yet" in dr.iterate_block({})


def test_rendering_only_touches_the_markers(tmp_path: Path) -> None:
    doc = tmp_path / "README.md"
    doc.write_text(DOC, encoding="utf-8")
    filled = dr.render(doc, {"reader": "GENERATED READER", "iterate": "GENERATED ITERATE"})
    text = doc.read_text(encoding="utf-8")
    assert filled == ["iterate", "reader"]
    assert "Prose a person wrote, which must survive untouched." in text
    assert "More prose." in text
    assert "GENERATED READER" in text and "_placeholder_" not in text


def test_rendering_twice_gives_the_same_file(tmp_path: Path) -> None:
    doc = tmp_path / "README.md"
    doc.write_text(DOC, encoding="utf-8")
    made = {"reader": "ONE", "iterate": "TWO"}
    dr.render(doc, made)
    once = doc.read_text(encoding="utf-8")
    dr.render(doc, made)
    assert doc.read_text(encoding="utf-8") == once


def test_a_block_with_no_marker_is_reported_not_appended(tmp_path: Path) -> None:
    doc = tmp_path / "README.md"
    doc.write_text(DOC, encoding="utf-8")
    filled = dr.render(doc, {"reader": "X", "nowhere": "Y"})
    assert filled == ["reader"]
    assert "Y" not in doc.read_text(encoding="utf-8")


def test_the_iterate_table_shows_the_delta() -> None:
    got = dr.iterate_block({
        "label": "distil-1", "baseline": "final", "ids": ["C0001", "C0002"],
        "delta": {
            "split.heldout.oracle_original": {"before": 0.505, "after": 0.60, "change": 0.095},
            "split.heldout.hard_original": {"before": 0.999, "after": 0.999, "change": 0.0},
            "tier.feel.oracle_edit": {"before": 0.2727, "after": 0.3182, "change": 0.0455},
            "split.train.hard_edit": {"before": None, "after": None, "change": None},
        },
    })
    assert "distil-1" in got and "final" in got
    assert "**+9.5 pt**" in got, "the headline change is shown in points"
    assert "no change" in got, "a metric that did not move says so"
    assert "`feel.oracle_edit`" in got, "the tiers that moved are listed"
    assert "split.train" not in got, "a split with no data is left out"


def test_the_iterate_table_says_when_a_run_was_partial() -> None:
    got = dr.iterate_block({
        "label": "distil-1", "baseline": "final", "ids": ["C0001"], "partial": True,
        "delta": {"split.heldout.oracle_original": {"before": 0.5, "after": 0.5, "change": 0.0}},
    })
    assert "Partial" in got


def test_blocks_survive_an_empty_workspace(tmp_path: Path) -> None:
    """A fresh machine with no reports must still render, saying nothing was measured."""
    made = dr.blocks(tmp_path / "distil", tmp_path / "conformance")
    assert set(made) >= {"calls", "labels", "reader", "expect", "truth", "iterate"}
    assert all(isinstance(v, str) for v in made.values())


def test_the_expectation_table_marks_what_beat_its_baseline() -> None:
    got = dr.expectation_block({
        "training": {"rows": {"fit": 328, "tuning": 89, "heldout": 103},
                     "numeric": {"block_aspect": {"skipped": "too few"}}},
        "engine_baseline": {"rows": 500, "run_group": "conformance-final"},
        "heldout": {"engine_rows": 100, "numeric": {
            "fsi": {"rows": 103, "mdlr": 0.1009, "mdlr_median_baseline": 0.1249,
                    "engine_rows": 100, "mdlr_on_engine_rows": 0.0885,
                    "mdlr_engine_baseline": 0.1928},
            "height_max_m": {"rows": 103, "mdlr": 0.2, "mdlr_median_baseline": 0.1}},
            "labels": {"typology": {"rows": 103, "agreement": 0.55,
                                    "commonest_baseline": 0.495, "commonest": "slab",
                                    "engine_rows": 100, "agreement_on_engine_rows": 0.52,
                                    "engine_baseline": 0.21}}},
    })
    assert "**0.1009**" in got, "a number that beat the median baseline is marked"
    assert "0.2000" in got and "**0.2000**" not in got, "a number that did not is not marked"
    assert "**0.0885**" in got and "0.1928" in got, "the engine baseline is shown beside it"
    assert "**52.0%**" in got and "21.0%" in got, "labels too"
    assert "`block_aspect`" in got, "a skipped target must be said"
    assert "328 fitted, 89 kept back" in got
    assert "cover the 100 held-out scenarios the harness actually ran" in got
    assert "of 500 in `conformance-final`" in got


def test_the_labels_table_counts_the_imported_ones() -> None:
    got = dr.labels_block(
        {"reading": {"labels": 2000, "imported": 0},
         "expectation": {"labels": 1280, "imported": 500},
         "paraphrase": {"labels": 100, "imported": 0}},
        {"reading": {"train": 1592, "heldout": 408}})
    assert "**2000**" in got and "incl. 500 imported" in got
    assert "1592" in got and "408" in got


def test_a_report_file_is_read_as_json(tmp_path: Path) -> None:
    path = tmp_path / "r.json"
    path.write_text(json.dumps({"a": 1}), encoding="utf-8")
    assert dr._read(path) == {"a": 1}
    assert dr._read(tmp_path / "absent.json") == {}
    (tmp_path / "bad.json").write_text("not json", encoding="utf-8")
    assert dr._read(tmp_path / "bad.json") == {}
