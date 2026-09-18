"""Analysed library entries merged on top of the seed library (M4)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pingala_analysis import FEATURE_INDEX, FEATURE_INDEX_VERSION
from pingala_knowledge import (
    Filters,
    InMemoryStore,
    load_analysed,
    load_seed,
    sample_id,
    search,
)
from pingala_knowledge.analysed import (
    AnalysedLibraryError,
    knowledge_entry,
    placeholder_feel,
    read_analysed,
)
from pingala_schema import is_valid
from pingala_schema.factories import city_sample, fid


def metric(
    sample_id: str, analysis_id: str, value: float, version: str = "0.1.0"
) -> dict[str, Any]:
    return {
        "subject_id": sample_id,
        "analysis_id": analysis_id,
        "analysis_version": version,
        "scalar": value,
        "estimated": analysis_id == "form.fsi",
        "confidence": 0.9,
    }


def entry_metrics(sample_id: str) -> list[dict[str, Any]]:
    from pingala_analysis import get

    values = {
        "form.block.mean_area": 12_900.0,
        "form.network.intersection_density": 96.0,
        "form.fsi": 3.4,
        "form.open_space.ratio": 0.08,
        "form.height.mean": 21.0,
        "form.street.median_width": 20.0,
    }
    return [metric(sample_id, a, v, get(a).version) for a, v in sorted(values.items())]


def write_entry(library: Path, key: str = "barcelona-eixample") -> dict[str, Any]:
    sample = city_sample("barcelona-eixample")
    sample.update(id=fid(f"sample:{key}:bbox"), status="indexed")
    form = {
        "subject_id": sample["id"],
        "features": [0.5] * len(FEATURE_INDEX),
        "feature_index_version": FEATURE_INDEX_VERSION,
        "estimated_mask": [False] * len(FEATURE_INDEX),
        "version_stamp": {"schema": "1.0.0", "analysis_catalogue": "0.1.0"},
    }
    feel = placeholder_feel(sample["id"], key, ["grid"], "Chamfered perimeter blocks on a grid.")
    entry = knowledge_entry(
        sample=sample,
        key=key,
        description="Chamfered perimeter blocks on a strict grid with wide streets.",
        form=form,
        feel=feel,
        metrics=entry_metrics(sample["id"]),
        supersedes_seed_key=key,
    )
    d = library / "samples" / key
    d.mkdir(parents=True)
    (d / "knowledge.json").write_text(json.dumps(entry), "utf-8")
    index = {
        "format": "pingala-library/0.1",
        "samples": {key: {"sample_id": entry["id"], "dir": f"samples/{key}"}},
    }
    (library / "index.json").write_text(json.dumps(index), "utf-8")
    return entry


def test_merge_replaces_seed_sample_with_same_key(tmp_path: Path) -> None:
    entry = write_entry(tmp_path)
    seed = InMemoryStore()
    n_seed = load_seed(seed)
    store = InMemoryStore()
    assert load_seed(store, analysed_dir=tmp_path) == n_seed
    assert store.get(sample_id("barcelona-eixample")) is None
    record = store.get(entry["id"])
    assert record is not None and record.vectors_provenance == "analysed"
    assert record.metadata["feel_provenance"] == "synthetic-seed"
    hits = search(store, query_text="Barcelona Eixample chamfered grid", k=1)
    assert hits[0]["sample_id"] == entry["id"]
    # RFC-0004: placeholder feel is never shown as measured.
    assert hits[0]["vector_origins"] == {"form": "analysed", "feel": "synthetic-seed"}
    assert hits[0]["headline"] == entry["headline"]


def test_load_analysed_and_delete(tmp_path: Path) -> None:
    entry = write_entry(tmp_path)
    store = InMemoryStore()
    assert load_analysed(store, tmp_path) == 1 and store.count() == 1
    store.delete(entry["id"])
    store.delete(entry["id"])  # no-op when absent
    assert store.count() == 0 and store.get_vectors(entry["id"]) is None


def test_missing_or_foreign_library(tmp_path: Path) -> None:
    assert read_analysed(tmp_path / "missing") == []
    assert read_analysed(None) == []
    (tmp_path / "index.json").write_text(json.dumps({"format": "other"}), "utf-8")
    with pytest.raises(AnalysedLibraryError):
        read_analysed(tmp_path)


def test_entry_vectors_must_belong_to_sample(tmp_path: Path) -> None:
    sample = city_sample("siena")
    feel = placeholder_feel(fid("other"), "siena", ["organic"], "Winding lanes.")
    form = {
        "subject_id": sample["id"],
        "features": [0.5] * len(FEATURE_INDEX),
        "feature_index_version": FEATURE_INDEX_VERSION,
        "version_stamp": {"schema": "1.0.0"},
    }
    with pytest.raises(AnalysedLibraryError):
        knowledge_entry(
            sample=sample,
            key="siena",
            description="x",
            form=form,
            feel=feel,
            supersedes_seed_key=None,
        )


def test_legacy_file_storage_uris_are_read_as_store_keys() -> None:
    """UPS 1.3.0 (RFC-0005): entries written before 1.3.0 hold absolute file:// paths."""
    from pingala_knowledge.analysed import legacy_storage_uri

    legacy = "file:///C:/Users/someone/ULM_P1/data/raw/osm/pune-kasba/pune-kasba-merged-d63f.json"
    assert legacy_storage_uri(legacy) == "store://osm/pune-kasba/pune-kasba-merged-d63f.json"
    assert legacy_storage_uri("s3://pingala/raw/x.json") == "s3://pingala/raw/x.json"
    assert legacy_storage_uri("file:///tmp/elsewhere.json") == "file:///tmp/elsewhere.json"


def test_entry_precomputes_compact_headline(tmp_path: Path) -> None:
    """RFC-0004 decision 1: <= 4 values, chosen in a fixed order, with their analysis versions."""
    from pingala_knowledge.headline import HEADLINE_SPEC

    entry = write_entry(tmp_path)
    headline = entry["headline"]
    ids = [m["analysis_id"] for m in headline["metrics"]]
    assert ids == [a for a, _, _ in HEADLINE_SPEC]
    assert set(headline["analysis_versions"]) == set(ids)
    fsi = next(m for m in headline["metrics"] if m["analysis_id"] == "form.fsi")
    assert fsi["value"] == 3.4 and fsi["estimated"] is True
    assert entry["vector_origins"] == {"form": "analysed", "feel": "synthetic-seed"}
    assert entry["form"]["origin"] == "analysed" and entry["feel"]["origin"] == "synthetic-seed"
    match = {"sample_id": entry["id"], "name": entry["name"], "similarity": 1, "headline": headline}
    assert is_valid("PrecedentMatch", match)


def test_headline_rebuilt_when_an_analysis_version_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pingala_analysis import get
    from pingala_knowledge.analysed import build_analysed_sample

    entry = write_entry(tmp_path)
    old = entry["headline"]
    # Same versions: the stored (precomputed) headline is reused as is, even if metrics moved.
    moved = [dict(m, scalar=m["scalar"] + 1) for m in entry["metrics"]]
    record, _ = build_analysed_sample({**entry, "metrics": moved})
    assert record.metadata["headline"] == old

    # Bump form.fsi in the registry; the re-indexed metrics carry the new version and value.
    monkeypatch.setattr(type(get("form.fsi")), "version", "9.9.9")
    fresh = [
        dict(m, analysis_version="9.9.9", scalar=3.9) if m["analysis_id"] == "form.fsi" else m
        for m in entry["metrics"]
    ]
    record, _ = build_analysed_sample({**entry, "metrics": fresh})
    rebuilt = record.metadata["headline"]
    assert rebuilt != old
    assert rebuilt["analysis_versions"]["form.fsi"] == "9.9.9"
    assert next(m for m in rebuilt["metrics"] if m["analysis_id"] == "form.fsi")["value"] == 3.9


def test_entries_without_metrics_read_metrics_json(tmp_path: Path) -> None:
    """Entries written before UPS 1.3.0 have no metrics/headline: metrics.json fills the gap."""
    entry = write_entry(tmp_path)
    legacy = {k: v for k, v in entry.items() if k not in ("metrics", "headline", "vector_origins")}
    d = tmp_path / "samples" / entry["key"]
    (d / "knowledge.json").write_text(json.dumps(legacy), "utf-8")
    (d / "metrics.json").write_text(json.dumps(entry["metrics"]), "utf-8")
    store = InMemoryStore()
    load_analysed(store, tmp_path)
    record = store.get(entry["id"])
    assert record is not None and record.metadata["headline"]["metrics"]
    assert record.metadata["vector_origins"] == {"form": "analysed", "feel": "synthetic-seed"}


def test_synthetic_feel_confidence_is_capped(tmp_path: Path) -> None:
    """RFC-0005 decision 5: not a schema invariant, so the knowledge service enforces it."""
    from pingala_knowledge.analysed import build_analysed_sample
    from pingala_knowledge.synthetic import SYNTHETIC_FEEL_CONFIDENCE_CAP, cap_synthetic_confidence

    entry = write_entry(tmp_path)
    confident = dict(entry["feel"], confidence=0.9)
    assert is_valid("FeelVector", confident)  # the schema allows it on purpose
    _, vectors = build_analysed_sample({**entry, "feel": confident})
    assert vectors.feel["confidence"] == SYNTHETIC_FEEL_CONFIDENCE_CAP == 0.3
    # Legacy vectors without origin are recognised by perception_model.
    legacy = {k: v for k, v in confident.items() if k != "origin"}
    assert cap_synthetic_confidence(legacy)["confidence"] == 0.3
    # Measured feel keeps its confidence.
    measured = dict(confident, origin="analysed", version_stamp={"schema": "1.3.0"})
    assert cap_synthetic_confidence(measured)["confidence"] == 0.9
    seeded = InMemoryStore()
    load_seed(seeded)
    for sid in seeded.list_ids(Filters()):
        vec = seeded.get_vectors(sid)
        assert vec is not None and vec.feel["confidence"] <= SYNTHETIC_FEEL_CONFIDENCE_CAP
        assert vec.feel["origin"] == vec.form["origin"] == "synthetic-seed"


def test_blend_never_drops_synthetic_inputs(tmp_path: Path) -> None:
    """RFC-0004 section 2.3: a synthetic-seed input always shows in vector_origins, even when it
    carries no weight; an analysed form next to synthetic feel is reported per modality."""
    from pingala_knowledge import blend

    entry = write_entry(tmp_path, key="barcelona-eixample")
    mixed = InMemoryStore()
    load_seed(mixed, analysed_dir=tmp_path)
    analysed, seed = entry["id"], sample_id("siena")
    out = blend(mixed, [{"sample_id": analysed, "weight": 0.6}, {"sample_id": seed, "weight": 0.4}])
    assert out["vector_origins"] == {
        "form": ["synthetic-seed", "analysed"],
        "feel": ["synthetic-seed"],
    }
    assert is_valid("BlendResult", out) and out["provenance"]["source"] == "precedent"
    zero = blend(
        mixed, [{"sample_id": analysed, "weight": 1.0}, {"sample_id": seed, "weight": 0.0}]
    )
    assert "synthetic-seed" in zero["vector_origins"]["form"]
    only_analysed = blend(mixed, [{"sample_id": analysed, "weight": 1.0}])
    assert only_analysed["vector_origins"] == {"form": ["analysed"], "feel": ["synthetic-seed"]}
    # Every input is accounted for: one origin list entry per distinct input origin, none lost.
    for result in (out, zero, only_analysed):
        assert set(result) <= {"form", "feel", "provenance", "vector_origins"}


def write_datahub_entry(library: Path, *, status: str, key: str = "dh-barcelona-eixample") -> Any:
    """A Data Hub sample (``pingala_datahub.precedents``) naming the seed sample it supersedes."""
    entry = write_entry(library, key)
    entry["supersedes_seed_key"] = "barcelona-eixample"
    entry.update(
        origin="datahub",
        data_status=status,
        attributions=[{"source_id": "osm_overpass", "licence": "ODbL-1.0"}],
        datahub={"area_id": "01J0AREA000000000000000001"},
    )
    (library / "samples" / key / "knowledge.json").write_text(json.dumps(entry), "utf-8")
    return entry


def test_datahub_sample_supersedes_named_seed_and_keeps_status(tmp_path: Path) -> None:
    entry = write_datahub_entry(tmp_path, status="verified")
    store = InMemoryStore()
    load_seed(store, analysed_dir=tmp_path)
    assert store.get(sample_id("barcelona-eixample")) is None  # the synthetic seed is replaced
    rec = store.get(entry["id"])
    assert rec is not None and rec.name == entry["name"]
    assert rec.metadata["data_status"] == "verified" and rec.metadata["origin"] == "datahub"
    assert rec.metadata["attributions"][0]["licence"] == "ODbL-1.0"


def test_provisional_datahub_sample_is_labelled_in_search(tmp_path: Path) -> None:
    entry = write_datahub_entry(tmp_path, status="provisional")
    store = InMemoryStore()
    load_seed(store, analysed_dir=tmp_path)
    rec = store.get(entry["id"])
    assert rec is not None and rec.name.endswith("(provisional data)")
    assert rec.metadata["data_status"] == "provisional"
    matches = search(store, query_text="chamfered perimeter blocks grid Barcelona", k=5)
    hit = next(m for m in matches if m["sample_id"] == entry["id"])
    assert hit["name"].endswith("(provisional data)")  # designers are always told
    assert hit["vector_origins"] == {"form": "analysed", "feel": "synthetic-seed"}
