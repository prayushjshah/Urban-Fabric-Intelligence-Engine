"""Seed precedent library loader.

``load_seed(store)`` reads ``services/knowledge/seed/library.json``, validates every entry (metadata
against the CitySample enums, licence records against UPS ``DatasetRecord``), derives PLACEHOLDER
synthetic vectors (see ``pingala_knowledge.synthetic``) and upserts them. Idempotent: sample ids
are stable (``fid("sample:<key>")``), so re-running replaces rather than duplicates.

CLI::

    uv run pingala-knowledge-seed [--library PATH] [--database-url URL]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Mapping, Sequence
from functools import cache
from pathlib import Path
from typing import Any

from pingala_schema import schema_dir, validate
from pingala_schema.factories import fid

from pingala_knowledge.embedding import sample_text, text_embedding
from pingala_knowledge.headline import empty_headline
from pingala_knowledge.store import SampleRecord, SampleVectors, VectorStore, open_store
from pingala_knowledge.synthetic import (
    SYNTHETIC_PROVENANCE,
    cap_synthetic_confidence,
    synthetic_feel_vector,
    synthetic_form_vector,
)

REQUIRED_FIELDS = (
    "key",
    "name",
    "city",
    "country",
    "region",
    "climate_zone",
    "style_tags",
    "era_tags",
    "description",
    "licences",
)
_KEY = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class SeedLibraryError(ValueError):
    pass


def library_path() -> Path:
    return Path(__file__).resolve().parents[2] / "seed" / "library.json"


def sample_id(key: str) -> str:
    """Stable sample id; matches ``pingala_schema.factories.city_sample(key)["id"]``."""
    return str(fid(f"sample:{key}"))


@cache
def _city_sample_schema() -> dict[str, Any]:
    schema: dict[str, Any] = json.loads(
        (schema_dir() / "city-sample.schema.json").read_text(encoding="utf-8")
    )
    return schema


def region_enum() -> tuple[str, ...]:
    return tuple(_city_sample_schema()["properties"]["region"]["enum"])


def licence_records(
    entry: Mapping[str, Any], sources: Mapping[str, Mapping[str, Any]], curated_at: str
) -> list[dict[str, Any]]:
    """Expand an entry's licence references into schema-valid ``DatasetRecord`` dicts."""
    records: list[dict[str, Any]] = []
    for ref in entry["licences"]:
        source = sources.get(ref["source_id"])
        if source is None:
            raise SeedLibraryError(f"{entry['key']}: unknown licence source {ref['source_id']!r}")
        for kind in ref["kinds"]:
            label = f"seed:{entry['key']}:{source['source_id']}:{kind}"
            record = {
                "id": fid(label),
                "source_id": source["source_id"],
                "kind": kind,
                "access_mode": source["access_mode"],
                "licence": source["licence"],
                "terms_url": source["terms_url"],
                "attribution": source["attribution"],
                "acquired_at": curated_at,
                # Placeholder: nothing is downloaded for the seed; M1 replaces with a content hash.
                "checksum": "sha256:" + hashlib.sha256(label.encode()).hexdigest(),
                "storage_uri": f"seed://library/{entry['key']}/{source['source_id']}/{kind}",
                "derived_only": bool(source["derived_only"]),
            }
            validate("DatasetRecord", record)
            records.append(record)
    return records


def validate_entry(entry: Mapping[str, Any], sources: Mapping[str, Mapping[str, Any]]) -> None:
    key = entry.get("key", "<missing key>")
    missing = [f for f in REQUIRED_FIELDS if f not in entry]
    if missing:
        raise SeedLibraryError(f"{key}: missing fields {missing}")
    if not _KEY.match(entry["key"]):
        raise SeedLibraryError(f"{key}: key must be kebab-case")
    if not re.fullmatch(r"[A-Z]{2}", entry["country"]):
        raise SeedLibraryError(f"{key}: country must be ISO 3166-1 alpha-2")
    if entry["region"] not in region_enum():
        raise SeedLibraryError(f"{key}: region {entry['region']!r} not in CitySample enum")
    if not re.fullmatch(r"[A-E][a-zA-Z]{0,2}", entry["climate_zone"]):
        raise SeedLibraryError(f"{key}: climate_zone must be a Koppen code")
    if not entry["style_tags"] or not entry["era_tags"]:
        raise SeedLibraryError(f"{key}: style_tags and era_tags must be non-empty")
    if len(entry["description"].split()) < 15:
        raise SeedLibraryError(f"{key}: description too short for retrieval")
    if not entry["licences"]:
        raise SeedLibraryError(f"{key}: at least one licence record is required")
    for ref in entry["licences"]:
        if ref.get("source_id") not in sources or not ref.get("kinds"):
            raise SeedLibraryError(f"{key}: licence refs need a known source_id and kinds")


def load_library(path: Path | None = None) -> dict[str, Any]:
    """Read and validate the library file."""
    data: dict[str, Any] = json.loads((path or library_path()).read_text(encoding="utf-8"))
    if data.get("vectors_provenance") != SYNTHETIC_PROVENANCE:
        raise SeedLibraryError("seed library must declare vectors_provenance = 'synthetic-seed'")
    sources = data["licence_sources"]
    keys: set[str] = set()
    for entry in data["samples"]:
        validate_entry(entry, sources)
        if entry["key"] in keys:
            raise SeedLibraryError(f"duplicate sample key: {entry['key']}")
        keys.add(entry["key"])
    return data


def build_sample(
    entry: Mapping[str, Any], library: Mapping[str, Any]
) -> tuple[SampleRecord, SampleVectors]:
    sid = sample_id(entry["key"])
    tags = [*entry["style_tags"], *entry["era_tags"]]
    record = SampleRecord(
        id=sid,
        key=entry["key"],
        name=entry["name"],
        city=entry["city"],
        country=entry["country"],
        region=entry["region"],
        climate_zone=entry["climate_zone"],
        style_tags=tuple(entry["style_tags"]),
        era_tags=tuple(entry["era_tags"]),
        description=entry["description"],
        licences=tuple(licence_records(entry, library["licence_sources"], library["curated_at"])),
        vectors_provenance=SYNTHETIC_PROVENANCE,
        metadata={
            "vectors_provenance": SYNTHETIC_PROVENANCE,
            "vector_origins": {"form": SYNTHETIC_PROVENANCE, "feel": SYNTHETIC_PROVENANCE},
            # Placeholder vectors carry no measured metrics, so the headline is honestly empty.
            "headline": empty_headline(),
            "library_version": library["library_version"],
            "approx_centroid_wgs84": entry.get("approx_centroid_wgs84"),
        },
    )
    text = sample_text(
        entry["name"],
        entry["city"],
        entry["country"],
        entry["region"],
        entry["style_tags"],
        entry["era_tags"],
        entry["description"],
    )
    vectors = SampleVectors(
        form=synthetic_form_vector(sid, entry["key"], tags),
        feel=cap_synthetic_confidence(
            synthetic_feel_vector(sid, entry["key"], tags, entry["description"])
        ),
        text=text_embedding(text),
        source_text=text,
    )
    return record, vectors


def load_seed(
    store: VectorStore, path: Path | None = None, *, analysed_dir: Path | None = None
) -> int:
    """Load (upsert) the seed library into ``store``. Returns the number of samples loaded.

    With ``analysed_dir`` (e.g. ``pingala_knowledge.analysed.default_library_dir()``), analysed
    samples written by the ingest pipeline and the Data Hub are merged on top: an analysed sample
    replaces the seed sample with the same key or the one it names in ``supersedes_seed_key`` (its
    synthetic placeholder is removed from the store).
    """
    from pingala_knowledge.analysed import build_analysed_sample, read_analysed

    library = load_library(path)
    analysed = read_analysed(analysed_dir)
    superseded = {e["key"] for e in analysed} | {
        str(e["supersedes_seed_key"]) for e in analysed if e.get("supersedes_seed_key")
    }
    n = 0
    for entry in library["samples"]:
        if entry["key"] in superseded:
            store.delete(sample_id(entry["key"]))
            continue
        store.upsert(*build_sample(entry, library))
        n += 1
    for entry in analysed:
        store.upsert(*build_analysed_sample(entry))
        n += 1
    return n


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load the Pingala seed precedent library.")
    parser.add_argument("--library", type=Path, default=None, help="path to library.json")
    parser.add_argument(
        "--database-url", default=None, help="PostgreSQL URL (default $DATABASE_URL)"
    )
    args = parser.parse_args(argv)
    store = open_store(args.database_url)
    try:
        n = load_seed(store, args.library)
        print(
            f"Loaded {n} seed samples into the {store.backend} store "
            f"(vectors_provenance={SYNTHETIC_PROVENANCE}; placeholder vectors)."
        )
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
