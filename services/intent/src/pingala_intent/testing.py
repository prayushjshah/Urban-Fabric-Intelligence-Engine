"""Test helpers: an in-memory library, layer statistics and typology profiles from a fixture file.

Fixture format (``services/intent/tests/fixtures/data_library.json``): one entry per library
sample with its measured metrics ``{analysis_id: [value, confidence]}`` and, optionally, its
``layer_stats`` (the per-sample part of ``layer_stats.json``). Tests never read the developer's
``data/cache/library`` or typology dataset; they build everything here from committed fixtures.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from pingala_knowledge.analysed import PROVISIONAL_LABEL
from pingala_knowledge.embedding import sample_text, text_embedding
from pingala_knowledge.store import InMemoryStore, SampleRecord, SampleVectors
from pingala_knowledge.synthetic import synthetic_feel_vector, synthetic_form_vector
from pingala_schema.factories import fid

from pingala_intent.estimate import load_profiles
from pingala_intent.layer_stats import LayerStats, parse_layer_stats


def fixture_entries(path: Path, keys: Iterable[str] | None = None) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))["samples"]
    wanted = set(keys) if keys is not None else None
    return [s for s in samples if wanted is None or s["key"] in wanted]


def fixture_record(entry: dict[str, Any]) -> tuple[SampleRecord, SampleVectors]:
    sid = fid(f"sample:{entry['key']}")
    provisional = entry.get("data_status") == "provisional"
    name = entry["name"] + (PROVISIONAL_LABEL if provisional else "")
    metrics = [
        {"analysis_id": aid, "scalar": value, "confidence": conf, "estimated": conf < 1.0}
        for aid, (value, conf) in sorted(entry["metrics"].items())
    ]
    record = SampleRecord(
        id=sid,
        key=entry["key"],
        name=name,
        city=entry["city"],
        country=entry["country"],
        region=entry["region"],
        climate_zone=entry["climate_zone"],
        style_tags=tuple(entry["style_tags"]),
        era_tags=tuple(entry.get("era_tags", ())),
        description=entry["description"],
        licences=(),
        vectors_provenance="analysed",
        metadata={
            "metrics": metrics,
            "data_status": entry.get("data_status", "verified"),
            "origin": "datahub",
        },
    )
    tags = [*entry["style_tags"], *entry.get("era_tags", ())]
    text = sample_text(
        name,
        entry["city"],
        entry["country"],
        entry["region"],
        entry["style_tags"],
        entry.get("era_tags", []),
        entry["description"],
    )
    vectors = SampleVectors(
        form=synthetic_form_vector(sid, entry["key"], tags),
        feel=synthetic_feel_vector(sid, entry["key"], tags, entry["description"]),
        text=text_embedding(text),
        source_text=text,
    )
    return record, vectors


def fixture_store(entries: list[dict[str, Any]]) -> InMemoryStore:
    store = InMemoryStore()
    for entry in entries:
        store.upsert(*fixture_record(entry))
    return store


def fixture_layer_stats(entries: list[dict[str, Any]]) -> LayerStats:
    samples = {
        e["key"]: {
            **e["layer_stats"],
            "sample_id": fid(f"sample:{e['key']}"),
            "city": e["city"],
            "region": e["region"],
            "climate_zone": e["climate_zone"],
        }
        for e in entries
        if e.get("layer_stats")
    }
    return parse_layer_stats({"samples": samples, "source": "fixture"})


def fixture_profiles(folder: Path) -> list[dict[str, Any]]:
    return load_profiles(folder)
