"""Analysed library samples (M1 -> M2 -> M4) persisted on local disk.

The ingest pipeline writes one knowledge entry per analysed tile to
``<library_dir>/samples/<key>/knowledge.json`` and lists it in ``<library_dir>/index.json``
(``data/cache/library`` by default, gitignored: it contains ODbL-derived data).

Provenance is explicit per modality:

- ``form``: measured by M2 on real OSM geometry (``vectors_provenance = "analysed"``); individual
  features stay flagged in ``estimated_mask`` where inputs were modelled (heights, widths);
- ``feel``: still the PLACEHOLDER synthetic vector derived from curated tags
  (``feel_provenance = "synthetic-seed"``) until M3 perception runs on street imagery.

``load_analysed`` upserts entries into a store; ``pingala_knowledge.seed.load_seed`` merges them on
top of the seed library, where an analysed entry replaces the seed sample with the same key.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final
from urllib.parse import unquote, urlparse

from pingala_common.config import get_settings
from pingala_schema import validate

from pingala_knowledge.embedding import sample_text, text_embedding
from pingala_knowledge.store import SampleRecord, SampleVectors, VectorStore
from pingala_knowledge.synthetic import SYNTHETIC_PROVENANCE, synthetic_feel_vector

LIBRARY_FORMAT: Final = "pingala-library/0.1"
ENTRY_FORMAT: Final = "pingala-knowledge-entry/0.1"
ANALYSED_PROVENANCE: Final = "analysed"


class AnalysedLibraryError(ValueError):
    pass


def default_library_dir() -> Path:
    """``LIBRARY_DIR`` setting (``pingala_common.config.Settings.library_dir``)."""
    return Path(get_settings().library_dir)


def placeholder_feel(
    subject_id: str, key: str, tags: Sequence[str], description: str
) -> dict[str, Any]:
    """Synthetic feel vector used until M3 perception exists (clearly marked synthetic-seed)."""
    return synthetic_feel_vector(subject_id, key, tags, description)


def knowledge_entry(
    *,
    sample: Mapping[str, Any],
    key: str,
    description: str,
    form: Mapping[str, Any],
    feel: Mapping[str, Any],
    headline_metrics: Sequence[Mapping[str, Any]],
    supersedes_seed_key: str | None,
) -> dict[str, Any]:
    """Build a validated knowledge entry for an analysed CitySample."""
    validate("CitySample", sample)
    validate("FormVector", form)
    validate("FeelVector", feel)
    if form["subject_id"] != sample["id"] or feel["subject_id"] != sample["id"]:
        raise AnalysedLibraryError("vectors must belong to the sample")
    return {
        "format": ENTRY_FORMAT,
        "id": sample["id"],
        "key": key,
        "name": sample["name"],
        "city": sample["city"],
        "country": sample["country"],
        "region": sample["region"],
        "climate_zone": sample["climate_zone"],
        "style_tags": list(sample.get("style_tags", [])),
        "era_tags": list(sample.get("era_tags", [])),
        "description": description,
        "licences": list(sample["datasets"]),
        "vectors_provenance": ANALYSED_PROVENANCE,
        "form_provenance": ANALYSED_PROVENANCE,
        "feel_provenance": SYNTHETIC_PROVENANCE,
        "form": dict(form),
        "feel": dict(feel),
        "headline_metrics": [dict(m) for m in headline_metrics],
        "supersedes_seed_key": supersedes_seed_key,
        "tile": sample["tile"],
    }


def read_index(library_dir: Path) -> dict[str, Any]:
    path = library_dir / "index.json"
    if not path.is_file():
        return {"format": LIBRARY_FORMAT, "samples": {}}
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != LIBRARY_FORMAT:
        raise AnalysedLibraryError(f"{path}: expected format {LIBRARY_FORMAT}")
    return data


def read_analysed(library_dir: Path | None) -> list[dict[str, Any]]:
    """All knowledge entries listed in the library index, ordered by key. Missing dir -> []."""
    if library_dir is None or not library_dir.is_dir():
        return []
    entries = []
    for key, meta in sorted(read_index(library_dir)["samples"].items()):
        path = library_dir / meta["dir"] / "knowledge.json"
        if not path.is_file():
            continue
        entry: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if entry.get("format") != ENTRY_FORMAT or entry.get("key") != key:
            raise AnalysedLibraryError(f"{path}: not a knowledge entry for {key!r}")
        entries.append(entry)
    return entries


def legacy_storage_uri(uri: str) -> str:
    """Read shim for entries written before UPS 1.3.0 (RFC-0005): their ``storage_uri`` is an
    absolute ``file://`` path under the raw-data root; map ``.../raw/<key>`` to ``store://<key>``.
    Anything else is returned unchanged (and still has to pass validation)."""
    if not uri.startswith("file:"):
        return uri
    path = unquote(urlparse(uri).path)
    return "store://" + path.rsplit("/raw/", 1)[1] if "/raw/" in path else uri


def build_analysed_sample(entry: Mapping[str, Any]) -> tuple[SampleRecord, SampleVectors]:
    validate("FormVector", entry["form"])
    validate("FeelVector", entry["feel"])
    licences = [
        {**lic, "storage_uri": legacy_storage_uri(lic["storage_uri"])} for lic in entry["licences"]
    ]
    for lic in licences:
        validate("DatasetRecord", lic)
    text = sample_text(
        entry["name"],
        entry["city"],
        entry["country"],
        entry["region"],
        entry["style_tags"],
        entry["era_tags"],
        entry["description"],
    )
    record = SampleRecord(
        id=entry["id"],
        key=entry["key"],
        name=entry["name"],
        city=entry["city"],
        country=entry["country"],
        region=entry["region"],
        climate_zone=entry["climate_zone"],
        style_tags=tuple(entry["style_tags"]),
        era_tags=tuple(entry["era_tags"]),
        description=entry["description"],
        licences=tuple(licences),
        vectors_provenance=ANALYSED_PROVENANCE,
        metadata={
            "vectors_provenance": ANALYSED_PROVENANCE,
            "form_provenance": entry["form_provenance"],
            "feel_provenance": entry["feel_provenance"],
            "supersedes_seed_key": entry.get("supersedes_seed_key"),
            "headline_metrics": entry.get("headline_metrics", []),
        },
    )
    vectors = SampleVectors(
        form=entry["form"], feel=entry["feel"], text=text_embedding(text), source_text=text
    )
    return record, vectors


def load_analysed(store: VectorStore, library_dir: Path | None = None) -> int:
    """Upsert analysed samples from ``library_dir`` (default ``default_library_dir()``)."""
    entries = read_analysed(library_dir if library_dir is not None else default_library_dir())
    for entry in entries:
        store.upsert(*build_analysed_sample(entry))
    return len(entries)
