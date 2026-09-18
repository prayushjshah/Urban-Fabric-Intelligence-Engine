"""Analysed library samples (M1 -> M2 -> M4) persisted on local disk.

The ingest pipeline writes one knowledge entry per analysed tile to
``<library_dir>/samples/<key>/knowledge.json`` and lists it in ``<library_dir>/index.json``
(``data/cache/library`` by default, gitignored: it contains ODbL-derived data).

Provenance is explicit per modality (UPS 1.3.0 ``VectorOrigin`` on each vector, RFC-0005):

- ``form``: measured by M2 on real OSM geometry (``origin = "analysed"``); individual features stay
  flagged in ``estimated_mask`` where inputs were modelled (heights, widths);
- ``feel``: still the PLACEHOLDER synthetic vector derived from curated tags
  (``origin = "synthetic-seed"``, confidence capped at 0.3) until M3 perception runs on imagery.

Each entry also carries the sample's full ``metrics`` (UPS ``MetricValue[]``) and its compact
``headline`` (``PrecedentHeadline``, RFC-0004), precomputed at library-index time. The index
reuses it while the analysis registry still runs the versions it records and rebuilds it otherwise
(``pingala_knowledge.headline.index_headline``).

``load_analysed`` upserts entries into a store; ``pingala_knowledge.seed.load_seed`` merges them on
top of the seed library, where an analysed entry replaces the seed sample with the same key (or the
one named by its ``supersedes_seed_key``).

Data Hub samples (``origin: "datahub"``, ``pingala_datahub.precedents``) also carry
``data_status``: ``verified`` (merged by professional validators) or ``provisional`` (internal
preview, built only on request). A provisional sample is indexed under a name ending in
:data:`PROVISIONAL_LABEL`, so every search result that shows it says so (UPS 1.3.0
``PrecedentMatch`` has no status field yet), and its metadata records the status.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from pingala_common.config import get_settings
from pingala_common.storage import legacy_storage_uri as _legacy_storage_uri
from pingala_schema import validate

from pingala_knowledge.embedding import sample_text, text_embedding
from pingala_knowledge.headline import build_headline, index_headline
from pingala_knowledge.store import SampleRecord, SampleVectors, VectorStore
from pingala_knowledge.synthetic import (
    cap_synthetic_confidence,
    synthetic_feel_vector,
    vector_origin,
)

LIBRARY_FORMAT: Final = "pingala-library/0.1"
ENTRY_FORMAT: Final = "pingala-knowledge-entry/0.1"
ANALYSED_PROVENANCE: Final = "analysed"
#: Appended to the indexed name of a sample built from data no professional has checked yet.
PROVISIONAL_LABEL: Final = " (provisional data)"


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


def entry_vectors(
    form: Mapping[str, Any], feel: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Vectors as indexed: ``origin`` stamped on both (a form vector without one and without a
    synthetic marker counts as ``analysed``), synthetic feel confidence capped, both valid."""
    form_out = {**form, "origin": vector_origin(form)}
    feel_out = cap_synthetic_confidence(feel)
    validate("FormVector", form_out)
    validate("FeelVector", feel_out)
    return form_out, feel_out


def knowledge_entry(
    *,
    sample: Mapping[str, Any],
    key: str,
    description: str,
    form: Mapping[str, Any],
    feel: Mapping[str, Any],
    supersedes_seed_key: str | None,
    metrics: Sequence[Mapping[str, Any]] = (),
    headline_metrics: Sequence[Mapping[str, Any]] = (),
    indexed_at: str | None = None,
) -> dict[str, Any]:
    """Build a validated knowledge entry for an analysed CitySample.

    ``metrics`` are the sample's UPS ``MetricValue``s; the compact search ``headline`` is built from
    them here. ``headline_metrics`` is the longer list shown in the library report (optional)."""
    validate("CitySample", sample)
    for m in metrics:
        validate("MetricValue", m)
    form_v, feel_v = entry_vectors(form, feel)
    if form_v["subject_id"] != sample["id"] or feel_v["subject_id"] != sample["id"]:
        raise AnalysedLibraryError("vectors must belong to the sample")
    origins = {"form": form_v["origin"], "feel": feel_v["origin"]}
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
        "form_provenance": origins["form"],
        "feel_provenance": origins["feel"],
        "vector_origins": origins,
        "form": form_v,
        "feel": feel_v,
        "metrics": [dict(m) for m in metrics],
        "headline": build_headline(metrics, indexed_at=indexed_at),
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
    """All knowledge entries listed in the library index, ordered by key. Missing dir -> [].

    Entries written before UPS 1.3.0 have no ``metrics``: they are read from the sample's
    ``metrics.json`` so the index can still build a headline."""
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
        metrics_path = path.parent / "metrics.json"
        if "metrics" not in entry and metrics_path.is_file():
            entry["metrics"] = json.loads(metrics_path.read_text(encoding="utf-8"))
        entries.append(entry)
    return entries


def legacy_storage_uri(uri: str) -> str:
    """Read shim for entries written before UPS 1.3.0 (RFC-0005): their ``storage_uri`` is an
    absolute ``file://`` path under the raw-data root; map ``.../raw/<key>`` to ``store://<key>``.
    Anything else is returned unchanged (and still has to pass validation).
    Same rule as ``pingala_common.storage.legacy_storage_uri``."""
    return _legacy_storage_uri(uri)


def build_analysed_sample(entry: Mapping[str, Any]) -> tuple[SampleRecord, SampleVectors]:
    """Index form of one entry. The stored headline is reused unless the analysis registry has
    moved on from the versions it records; then it is rebuilt from the entry's metrics."""
    form, feel = entry_vectors(entry["form"], entry["feel"])
    metrics = list(entry.get("metrics", []))
    headline = index_headline(entry.get("headline"), metrics, key=entry["key"])
    origins = {"form": form["origin"], "feel": feel["origin"]}
    licences = [
        {**lic, "storage_uri": legacy_storage_uri(lic["storage_uri"])} for lic in entry["licences"]
    ]
    for lic in licences:
        validate("DatasetRecord", lic)
    data_status = entry.get("data_status")
    name = str(entry["name"])
    if data_status == "provisional" and not name.endswith(PROVISIONAL_LABEL):
        name += PROVISIONAL_LABEL  # designers are always told (owner rule)
    text = sample_text(
        name,
        entry["city"],
        entry["country"],
        entry["region"],
        entry["style_tags"],
        entry["era_tags"],
        entry["description"],
    )
    extra: dict[str, Any] = {
        k: entry[k] for k in ("origin", "data_status", "attributions", "datahub") if k in entry
    }
    record = SampleRecord(
        id=entry["id"],
        key=entry["key"],
        name=name,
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
            "form_provenance": origins["form"],
            "feel_provenance": origins["feel"],
            "vector_origins": origins,
            "headline": headline,
            "metrics": metrics,
            "supersedes_seed_key": entry.get("supersedes_seed_key"),
            "headline_metrics": entry.get("headline_metrics", []),
            **extra,
        },
    )
    vectors = SampleVectors(form=form, feel=feel, text=text_embedding(text), source_text=text)
    return record, vectors


def load_analysed(store: VectorStore, library_dir: Path | None = None) -> int:
    """Upsert analysed samples from ``library_dir`` (default ``default_library_dir()``)."""
    entries = read_analysed(library_dir if library_dir is not None else default_library_dir())
    for entry in entries:
        store.upsert(*build_analysed_sample(entry))
    return len(entries)
