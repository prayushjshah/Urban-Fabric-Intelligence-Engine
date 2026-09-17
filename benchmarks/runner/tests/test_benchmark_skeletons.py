"""Benchmark skeleton files: READMEs state gates, seed JSONL validates, CSV headers exist."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from pingala_knowledge import InMemoryStore, load_library, load_seed, search

BENCH = Path(__file__).resolve().parents[2]

GATES = {
    "briefs-300": ["90%", "4/5"],
    "queries-200": ["80%", "150 ms"],
    "perception-500": ["0.7", "±10%"],
    "codepack-20": ["20 sites"],
    "hand-measured-20": ["±5%", "60 s"],
}


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


@pytest.mark.parametrize(("folder", "phrases"), sorted(GATES.items()))
def test_readme_states_gate(folder: str, phrases: list[str]) -> None:
    text = (BENCH / folder / "README.md").read_text(encoding="utf-8")
    assert "Gate" in text
    for phrase in phrases:
        assert phrase in text, f"{folder}: missing {phrase!r}"


@pytest.mark.parametrize(
    ("folder", "data_file", "min_lines"),
    [("briefs-300", "briefs.jsonl", 20), ("queries-200", "queries.jsonl", 20)],
)
def test_jsonl_validates(folder: str, data_file: str, min_lines: int) -> None:
    schema = json.loads((BENCH / folder / "schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    rows = _jsonl(BENCH / folder / data_file)
    assert len(rows) >= min_lines
    assert len({r["id"] for r in rows}) == len(rows)
    for row in rows:
        errors = list(validator.iter_errors(row))
        assert not errors, (row["id"], [e.message for e in errors])


def test_referenced_sample_keys_exist() -> None:
    keys = {s["key"] for s in load_library()["samples"]}
    for row in _jsonl(BENCH / "queries-200" / "queries.jsonl"):
        assert set(row["relevant_keys"]) <= keys, row["id"]
    for row in _jsonl(BENCH / "briefs-300" / "briefs.jsonl"):
        assert set(row["expected"]["precedent_hints"]) <= keys, row["id"]
        if row["site_ref"]:
            assert (BENCH / "golden-sites" / row["site_ref"]).is_dir()


def test_seed_queries_harness_hit_rate() -> None:
    """Harness smoke test on synthetic seed vectors (not a gate measurement)."""
    store = InMemoryStore()
    load_seed(store)
    rows = _jsonl(BENCH / "queries-200" / "queries.jsonl")
    hits = 0
    for row in rows:
        results = search(
            store, query_text=row["query_text"], feel=row.get("feel"), filters=row["filters"], k=5
        )
        hits += bool({r["key"] for r in results} & set(row["relevant_keys"]))
    assert hits / len(rows) >= 0.8


@pytest.mark.parametrize(
    ("path", "required"),
    [
        ("perception-500/panel.csv", {"image_id", "rater_id", "dimension", "rating_1_7"}),
        (
            "codepack-20/sites.csv",
            {
                "site_id",
                "code_pack",
                "constraint_kind",
                "verified_value",
                "clause_ref",
                "verified_by",
            },
        ),
        (
            "hand-measured-20/measurements.csv",
            {"sample_key", "analysis_id", "measured_value", "unit"},
        ),
    ],
)
def test_csv_headers(path: str, required: set[str]) -> None:
    with (BENCH / path).open(encoding="utf-8", newline="") as f:
        header = next(csv.reader(f))
    assert required <= set(header)
