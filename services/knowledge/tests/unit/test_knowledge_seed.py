"""Seed library content, licence records, bias quota and loader idempotency."""

from __future__ import annotations

import copy
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from pingala_knowledge import InMemoryStore, load_library, load_seed, sample_id
from pingala_knowledge.seed import SeedLibraryError, build_sample, main
from pingala_schema import factories, is_valid

INDIAN_FABRICS = {
    "pune-kasba",
    "ahmedabad-pol",
    "jaipur-walled-city",
    "varanasi-ghats",
    "delhi-shahjahanabad",
    "mumbai-fort",
    "mumbai-kalbadevi",
    "chandigarh-sector-22",
    "kochi-fort-kochi",
}
GLOBAL_SOUTH = {"south_asia", "east_asia", "southeast_asia", "west_asia", "africa", "latin_america"}


@pytest.fixture(scope="module")
def library() -> dict[str, Any]:
    return load_library()


def test_library_size_and_provenance(library: dict[str, Any]) -> None:
    assert 28 <= len(library["samples"]) <= 40
    assert library["vectors_provenance"] == "synthetic-seed"
    assert any("PLACEHOLDER" in note for note in library["notes"])


def test_bias_quota(library: dict[str, Any]) -> None:
    samples = library["samples"]
    keys = {s["key"] for s in samples}
    assert keys >= INDIAN_FABRICS
    assert sum(1 for s in samples if s["country"] == "IN") >= 8
    share = sum(1 for s in samples if s["region"] in GLOBAL_SOUTH) / len(samples)
    assert share >= 0.6
    regions = Counter(s["region"] for s in samples)
    assert regions["africa"] >= 3 and regions["latin_america"] >= 3


def test_factory_seed_keys_share_ids(library: dict[str, Any]) -> None:
    keys = {s["key"] for s in library["samples"]}
    for meta in factories.SEED_SAMPLES:
        assert meta["key"] in keys
        assert sample_id(meta["key"]) == factories.city_sample(meta["key"])["id"]


def test_every_sample_builds_valid_records(library: dict[str, Any]) -> None:
    for entry in library["samples"]:
        record, vectors = build_sample(entry, library)
        assert record.licences, entry["key"]
        for lic in record.licences:
            assert is_valid("DatasetRecord", lic)
            assert lic["licence"] == "ODbL-1.0" and lic["derived_only"] is True
        assert "derived features only" in record.licence_summary
        assert is_valid("FormVector", vectors.form)
        assert is_valid("FeelVector", vectors.feel)
        assert all(vectors.form["estimated_mask"])
        assert vectors.feel["version_stamp"]["perception_model"] == "synthetic-seed"
        assert record.metadata["vectors_provenance"] == "synthetic-seed"


def test_synthetic_vectors_are_deterministic(library: dict[str, Any]) -> None:
    entry = library["samples"][0]
    a, b = build_sample(entry, library), build_sample(entry, library)
    assert a[1].form == b[1].form and a[1].feel == b[1].feel
    assert (a[1].text == b[1].text).all()


def test_load_seed_is_idempotent() -> None:
    store = InMemoryStore()
    n = load_seed(store)
    assert store.count() == n
    load_seed(store)
    assert store.count() == n


def _write(tmp_path: Path, data: dict[str, Any]) -> Path:
    p = tmp_path / "library.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("region", "antarctica"),
        ("country", "India"),
        ("climate_zone", "Z9"),
        ("licences", []),
        ("description", "too short"),
    ],
)
def test_invalid_entries_rejected(
    tmp_path: Path, library: dict[str, Any], field: str, value: Any
) -> None:
    data = copy.deepcopy(library)
    data["samples"][0][field] = value
    with pytest.raises(SeedLibraryError):
        load_library(_write(tmp_path, data))


def test_duplicate_keys_rejected(tmp_path: Path, library: dict[str, Any]) -> None:
    data = copy.deepcopy(library)
    data["samples"].append(copy.deepcopy(data["samples"][0]))
    with pytest.raises(SeedLibraryError):
        load_library(_write(tmp_path, data))


def test_cli_falls_back_to_memory(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--database-url", "not a valid dsn"]) == 0
    out = capsys.readouterr().out
    assert "memory store" in out and "synthetic-seed" in out
