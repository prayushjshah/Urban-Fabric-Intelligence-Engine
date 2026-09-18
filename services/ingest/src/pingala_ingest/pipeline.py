"""Ingest pipeline: acquire (M1) -> normalise (M1) -> analyse (M2) -> index (M4).

Local, synchronous stand-in for ``IngestSampleWorkflow`` + ``AnalyseSampleWorkflow`` + indexing
(contracts/module-interfaces.md). Modules exchange UPS objects (CitySample, DatasetRecord,
MetricValue, FormVector, FeelVector) plus the M1 layer bundle.

Idempotency: the sample id is ``fid(key + bbox)``; raw downloads are cached by exact query; the
library entry for a key is overwritten in place. Re-running the same key + bbox with the same source
version reuses the cache (no network) and yields the same sample id and the same vectors.

Library layout (``LIBRARY_DIR``, default ``data/cache/library``; gitignored)::

    index.json                        {format, samples: {key: {sample_id, dir, ...}}}
    samples/<key>/sample.json         UPS CitySample (status indexed)
    samples/<key>/layers.json         normalised layers (local UTM metres)
    samples/<key>/metrics.json        UPS MetricValue[]
    samples/<key>/form_vector.json    UPS FormVector (analysed)
    samples/<key>/feel_vector.json    UPS FeelVector (synthetic-seed placeholder)
    samples/<key>/knowledge.json      M4 knowledge entry (with the precomputed search headline)
    samples/<key>/run.json            run statistics (runtimes, counts, coverage, basis)

Provenance (UPS 1.3.0, RFC-0005): every ``DatasetRecord`` carries ``source_version``; the sample's
``layers`` manifest points at ``layers.json`` as ``store://samples/<key>/layers.json`` (a key under
``LIBRARY_DIR``) with its checksum, CRS, counts and dataset ids; the form vector carries
``origin: analysed`` and ``version_stamp.analysis_versions``. :func:`reindex_library` re-runs the
analyses on the stored layers when the analysis registry moves on (seconds for a few tiles).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pingala_common.config import Settings, get_settings
from pingala_common.errors import PingalaError
from pingala_common.storage import LocalStorage, legacy_storage_uri, sha256_bytes, store_uri
from pingala_schema import validate
from pingala_schema.invariants import check_layer_datasets

from pingala_ingest.adapters import OsmOverpassAdapter, OverpassClient, SourceAdapter, Tile
from pingala_ingest.adapters.base import utc_now_iso
from pingala_ingest.normalise import NormalisedLayers, layers_to_json, normalise

#: 0.2.0: layers manifest, source versions, vector origin and analysis versions (UPS 1.3.0).
PIPELINE_VERSION = "0.2.0"

#: Headline metrics shown to people (report, fingerprint cards): (analysis id, label, unit).
HEADLINES: tuple[tuple[str, str, str], ...] = (
    ("form.block.mean_area", "Typical block", "m²"),
    ("form.street.median_width", "Typical street width", "m"),
    ("form.network.intersection_density", "Intersections", "per km²"),
    ("form.fsi", "Built intensity (FSI)", ""),
    ("form.network.orientation_entropy", "Street orientation entropy", ""),
    ("form.height.mean", "Average height", "m"),
    ("form.building.coverage", "Ground coverage", "share"),
    ("form.open_space.ratio", "Open space", "share"),
)

Progress = Callable[[int, int, str], None]


@dataclass(slots=True)
class IngestRequest:
    name: str
    tile: Tile
    tags: Sequence[str] = ()
    city: str | None = None
    country: str | None = None
    region: str | None = None
    climate_zone: str | None = None
    era_tags: Sequence[str] = ()
    refresh: bool = False


@dataclass(slots=True)
class IngestResult:
    sample: dict[str, Any]
    metrics: list[dict[str, Any]]
    form_vector: dict[str, Any]
    run: dict[str, Any]
    library_dir: Path
    timings_s: dict[str, float] = field(default_factory=dict)


def _seed_entry(key: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    from pingala_knowledge.seed import load_library

    library = load_library()
    entry = next((e for e in library["samples"] if e["key"] == key), None)
    return entry, library


def resolve_metadata(req: IngestRequest) -> dict[str, Any]:
    """City metadata from the curated seed library (same key) or the request; request values win."""
    seed, _ = _seed_entry(req.tile.key)
    if "\ufffd" in req.name:
        raise PingalaError(
            "VALIDATION_FAILED",
            "The sample name arrived garbled (the terminal could not pass its characters). "
            "Run the command from PowerShell, or leave out --name for a curated key.",
            detail=f"name {req.name!r} contains U+FFFD",
        )
    name = req.name.strip() or (seed or {}).get("name", "")
    if not name:
        raise PingalaError("VALIDATION_FAILED", "Give the sample a name and try again.")
    meta = {
        "name": name,
        "city": req.city or (seed or {}).get("city"),
        "country": req.country or (seed or {}).get("country"),
        "region": req.region or (seed or {}).get("region"),
        "climate_zone": req.climate_zone or (seed or {}).get("climate_zone"),
        "style_tags": list(dict.fromkeys([*(seed or {}).get("style_tags", []), *req.tags])),
        "era_tags": list(dict.fromkeys([*(seed or {}).get("era_tags", []), *req.era_tags])),
        "description": (seed or {}).get("description")
        or (
            f"{name}: street network, blocks and building footprints measured from "
            "OpenStreetMap. Street-level character has not been perceived yet."
        ),
        "seed_key": seed["key"] if seed else None,
    }
    missing = [k for k in ("city", "country", "region", "climate_zone") if not meta[k]]
    if missing:
        raise PingalaError(
            "VALIDATION_FAILED",
            "This tile isn't in the curated library, so tell us about the place: "
            + ", ".join(f"--{m.replace('_zone', '')}" for m in missing)
            + ".",
            detail=f"missing metadata {missing} for key {req.tile.key!r}",
        )
    return meta


def default_adapter(settings: Settings, refresh: bool = False) -> OsmOverpassAdapter:
    client = OverpassClient(
        settings.overpass_url,
        settings.ingest_user_agent,
        timeout_s=settings.overpass_timeout_s,
        min_interval_s=settings.overpass_min_interval_s,
        max_retries=settings.overpass_max_retries,
    )
    return OsmOverpassAdapter(
        LocalStorage(settings.raw_data_root),
        client,
        max_request_km2=settings.ingest_max_request_km2,
        refresh=refresh,
    )


def headline_metrics(metrics: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    by_id = {m["analysis_id"]: m for m in metrics}
    out = []
    for analysis_id, label, unit in HEADLINES:
        m = by_id.get(analysis_id)
        if m is None or "scalar" not in m:
            continue
        out.append(
            {
                "analysis_id": analysis_id,
                "label": label,
                "value": m["scalar"],
                "unit": unit,
                "estimated": m["estimated"],
                "confidence": m.get("confidence", 1.0),
            }
        )
    return out


def _json_bytes(data: Any) -> bytes:
    return json.dumps(data, indent=1, ensure_ascii=False, sort_keys=False).encode("utf-8")


def _write_json(path: Path, data: Any) -> None:
    _write_bytes(path, _json_bytes(data))


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".partial")
    tmp.write_bytes(data)
    tmp.replace(path)


def layer_counts(layers: NormalisedLayers) -> dict[str, int]:
    """UPS ``LayerCounts`` (the same numbers as ``run.json`` ``counts``)."""
    return {
        "streets_all": len(layers.streets),
        "streets_analysis": sum(1 for s in layers.streets if s.analysis),
        "buildings": len(layers.buildings),
        "blocks": len(layers.blocks),
        "blocks_interior": sum(1 for b in layers.blocks if not b.edge and not b.sliver),
        "open_space": len(layers.open_space),
        "land_use": len(layers.land_use),
        "trees": len(layers.trees),
        "pois": len(layers.pois),
        "repaired_geometries": layers.repairs,
    }


def layer_manifest(
    key: str,
    bundle_bytes: bytes,
    crs: str,
    datasets: Sequence[Mapping[str, Any]],
    counts: Mapping[str, int] | None = None,
    fmt: str = "pingala-layers/0.1",
    pipeline_version: str | None = PIPELINE_VERSION,
) -> dict[str, Any]:
    """UPS ``LayerManifest`` for ``samples/<key>/layers.json`` (a ``store://`` key under
    ``LIBRARY_DIR``; the checksum is of the exact bytes written)."""
    manifest: dict[str, Any] = {
        "format": fmt,
        "uri": store_uri(f"samples/{key}/layers.json"),
        "checksum": sha256_bytes(bundle_bytes),
        "crs": crs,
    }
    if pipeline_version:
        manifest["pipeline_version"] = pipeline_version
    if counts is not None:
        manifest["counts"] = dict(counts)
    manifest["dataset_ids"] = list(dict.fromkeys(d["id"] for d in datasets))
    return manifest


def with_source_version(
    records: Sequence[Mapping[str, Any]], source_version: str
) -> list[dict[str, Any]]:
    """Copy ``FetchResult.source_version`` into records that lack one (RFC-0005 §4)."""
    out = []
    for r in records:
        rec = dict(r)
        if source_version and not rec.get("source_version"):
            rec["source_version"] = source_version
        out.append(rec)
    return out


def run_ingest(
    req: IngestRequest,
    settings: Settings | None = None,
    *,
    adapter: SourceAdapter | None = None,
    progress: Progress | None = None,
) -> IngestResult:
    """Run the four stages for one tile and persist the result to the local library."""
    from pingala_fabric.analyse import analyse_layers
    from pingala_knowledge.analysed import (
        LIBRARY_FORMAT,
        knowledge_entry,
        placeholder_feel,
        read_index,
    )
    from pingala_knowledge.seed import build_sample

    settings = settings or get_settings()
    tile = req.tile
    if tile.area_km2 > settings.ingest_max_tile_km2:
        raise PingalaError(
            "VALIDATION_FAILED",
            f"That tile is {tile.area_km2:.1f} km². Keep tiles under "
            f"{settings.ingest_max_tile_km2:g} km² (about 500 m x 500 m is ideal).",
            detail="tile too large for a polite development run",
        )
    say = progress or (lambda n, of, label: None)
    meta = resolve_metadata(req)
    timings: dict[str, float] = {}
    t_all = time.perf_counter()

    # 1. Acquire (M1)
    say(1, 4, "Downloading OpenStreetMap data")
    t0 = time.perf_counter()
    adapter = adapter or default_adapter(settings, refresh=req.refresh)
    fetched = adapter.acquire(tile)
    timings["acquire"] = time.perf_counter() - t0

    # 2. Normalise (M1)
    say(2, 4, "Building streets, blocks and buildings")
    t0 = time.perf_counter()
    layers = normalise(fetched.payload, tile)
    bundle = layers_to_json(layers)
    bundle_bytes = _json_bytes(bundle)
    cov = bundle["coverage"]
    counts = layer_counts(layers)
    datasets = with_source_version(fetched.records, fetched.source_version)
    sample: dict[str, Any] = {
        "id": tile.sample_id,
        "name": meta["name"],
        "city": meta["city"],
        "country": meta["country"],
        "region": meta["region"],
        "climate_zone": meta["climate_zone"],
        "era_tags": meta["era_tags"],
        "style_tags": meta["style_tags"],
        "tile": tile.polygon(),
        "local_crs": layers.crs,
        "area_ha": round(layers.area_ha, 4),
        "datasets": datasets,
        "coverage": {
            "height_pct": cov["height_pct"],
            "imagery_pct": 0.0,
            "pricing_available": False,
            # Every building without a tagged height carries height_estimated=True.
            "heights_estimated_flagged": all(
                b.height_estimated == b.height_source.startswith("estimate")
                for b in layers.buildings
            ),
        },
        "status": "acquired",
        "layers": layer_manifest(
            tile.key, bundle_bytes, layers.crs, datasets, counts, str(bundle["format"])
        ),
    }
    validate("CitySample", sample)
    check_layer_datasets(sample)
    timings["normalise"] = time.perf_counter() - t0

    # 3. Analyse (M2)
    say(3, 4, "Measuring the fabric")
    t0 = time.perf_counter()
    sample["status"] = "analysing"
    analysis = analyse_layers(bundle, sample["id"])
    metrics, fv = analysis["metrics"], analysis["form_vector"]
    fv["origin"] = "analysed"  # measured on real geometry (RFC-0005 VectorOrigin)
    for m in metrics:
        validate("MetricValue", m)
    validate("FormVector", fv)
    sample["status"] = "analysed"
    timings["analyse"] = time.perf_counter() - t0

    # 4. Index (M4)
    say(4, 4, "Adding to the library")
    t0 = time.perf_counter()
    tags = [*meta["style_tags"], *meta["era_tags"]]
    feel_key = meta["seed_key"] or tile.key
    if meta["seed_key"]:
        seed, library = _seed_entry(meta["seed_key"])
        assert seed is not None and library is not None
        feel = dict(build_sample(seed, library)[1].feel)
        feel["subject_id"] = sample["id"]
    else:
        feel = placeholder_feel(sample["id"], feel_key, tags, meta["description"])
    validate("FeelVector", feel)
    sample["status"] = "indexed"
    headlines = headline_metrics(metrics)
    entry = knowledge_entry(
        sample=sample,
        key=tile.key,
        description=meta["description"],
        form=fv,
        feel=feel,
        metrics=metrics,
        headline_metrics=headlines,
        supersedes_seed_key=meta["seed_key"],
        indexed_at=utc_now_iso(),
    )
    feel = entry["feel"]  # origin stamped, confidence capped (synthetic-seed)
    library_dir = Path(settings.library_dir)
    rel = f"samples/{tile.key}"
    out = library_dir / rel
    index = read_index(library_dir)
    previous = index["samples"].get(tile.key)
    replaced_id = (
        previous["sample_id"] if previous and previous["sample_id"] != sample["id"] else None
    )
    _write_json(out / "sample.json", sample)
    _write_bytes(out / "layers.json", bundle_bytes)
    _write_json(out / "metrics.json", metrics)
    _write_json(out / "form_vector.json", fv)
    _write_json(out / "feel_vector.json", feel)
    _write_json(out / "knowledge.json", entry)
    index["format"] = LIBRARY_FORMAT
    index["samples"][tile.key] = {
        "sample_id": sample["id"],
        "name": meta["name"],
        "dir": rel,
        "bbox_wgs84": list(tile.bbox),
        "source_version": fetched.source_version,
        "vectors_provenance": "analysed",
        "feel_provenance": entry["feel_provenance"],
        "pipeline_version": PIPELINE_VERSION,
        "analysis_versions": fv["version_stamp"].get("analysis_versions", {}),
    }
    index["samples"] = dict(sorted(index["samples"].items()))
    _write_json(library_dir / "index.json", index)
    timings["index"] = time.perf_counter() - t0
    timings["total"] = time.perf_counter() - t_all
    run = {
        "pipeline_version": PIPELINE_VERSION,
        "sample_id": sample["id"],
        "key": tile.key,
        "name": meta["name"],
        "bbox_wgs84": list(tile.bbox),
        "source_version": fetched.source_version,
        "requests_made": fetched.requests_made,
        "cache_hits": fetched.cache_hits,
        "raw_keys": fetched.raw_keys,
        "counts": counts,
        "coverage": cov,
        "basis": analysis["basis"],
        "headline_metrics": headlines,
        "feel_provenance": entry["feel_provenance"],
        "replaced_sample_id": replaced_id,
        "timings_s": {k: round(v, 3) for k, v in timings.items()},
    }
    _write_json(out / "run.json", run)
    return IngestResult(sample, metrics, fv, run, library_dir, timings)


# ---------------------------------------------------------------------------------------------
# Re-index (RFC-0004 headline rebuild, RFC-0005 migration of cached samples)


def _stale_sample(metrics: Sequence[Mapping[str, Any]], fv: Mapping[str, Any]) -> bool:
    from pingala_analysis import feature_analysis_versions
    from pingala_knowledge.headline import stale_ids

    recorded = fv.get("version_stamp", {}).get("analysis_versions")
    if recorded != feature_analysis_versions():
        return True
    return bool(stale_ids({m["analysis_id"]: m["analysis_version"] for m in metrics}))


def migrate_sample(
    sample: Mapping[str, Any],
    key: str,
    bundle_bytes: bytes,
    settings: Settings,
    run: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """A cached CitySample brought to UPS 1.3.0: legacy ``file://`` storage URIs become
    ``store://`` keys under ``RAW_DATA_ROOT`` and a missing ``layers`` manifest is added (counts
    and pipeline version from the sample's ``run.json``, which made the bundle)."""
    run = run or {}
    out = dict(sample)
    out["datasets"] = [
        {**d, "storage_uri": legacy_storage_uri(d["storage_uri"], settings.raw_data_root)}
        for d in sample["datasets"]
    ]
    if "layers" not in out:
        bundle = json.loads(bundle_bytes)
        out["layers"] = layer_manifest(
            key,
            bundle_bytes,
            str(sample["local_crs"]),
            out["datasets"],
            run.get("counts"),
            bundle["format"],
            run.get("pipeline_version"),
        )
    validate("CitySample", out)
    check_layer_datasets(out)
    return out


def reindex_library(settings: Settings | None = None, *, force: bool = False) -> list[str]:
    """Re-analyse cached library samples whose analysis versions differ from the registry (all of
    them with ``force``), rebuilding metrics, the form vector and the knowledge entry with a fresh
    search headline. Also migrates 1.2.0-era samples (storage URIs, layers manifest). No network:
    the analyses run on the stored ``layers.json`` (ingested tiles and Data Hub samples alike;
    ``pingala library build`` re-reads the Data Hub itself). Returns the keys re-indexed."""
    from pingala_fabric.analyse import analyse_layers
    from pingala_knowledge.analysed import knowledge_entry, read_index

    settings = settings or get_settings()
    library_dir = Path(settings.library_dir)
    index = read_index(library_dir)
    done: list[str] = []
    for key, meta in sorted(index["samples"].items()):
        out = library_dir / meta["dir"]
        if not (out / "knowledge.json").is_file() or not (out / "layers.json").is_file():
            continue
        entry = json.loads((out / "knowledge.json").read_text("utf-8"))
        metrics = json.loads((out / "metrics.json").read_text("utf-8"))
        fv = json.loads((out / "form_vector.json").read_text("utf-8"))
        sample = json.loads((out / "sample.json").read_text("utf-8"))
        legacy = "layers" not in sample or any(
            d["storage_uri"].startswith("file:") for d in sample["datasets"]
        )
        if not (force or legacy or _stale_sample(metrics, fv)):
            continue
        bundle_bytes = (out / "layers.json").read_bytes()
        run_path = out / "run.json"
        run = json.loads(run_path.read_text("utf-8")) if run_path.is_file() else {}
        sample = migrate_sample(sample, key, bundle_bytes, settings, run)
        analysis = analyse_layers(json.loads(bundle_bytes), sample["id"])
        metrics, fv = analysis["metrics"], analysis["form_vector"]
        fv["origin"] = "analysed"
        validate("FormVector", fv)
        fresh = knowledge_entry(
            sample=sample,
            key=key,
            description=entry["description"],
            form=fv,
            feel=entry["feel"],
            metrics=metrics,
            headline_metrics=headline_metrics(metrics),
            supersedes_seed_key=entry.get("supersedes_seed_key"),
            indexed_at=utc_now_iso(),
        )
        # keep what other writers recorded (e.g. Data Hub samples: origin, data_status,
        # attributions, datahub provenance); the rebuilt fields win
        entry = {**{k: v for k, v in entry.items() if k not in fresh}, **fresh}
        _write_json(out / "sample.json", sample)
        _write_json(out / "metrics.json", metrics)
        _write_json(out / "form_vector.json", fv)
        _write_json(out / "feel_vector.json", entry["feel"])
        _write_json(out / "knowledge.json", entry)
        meta["analysis_versions"] = fv["version_stamp"].get("analysis_versions", {})
        meta["feel_provenance"] = entry["feel_provenance"]
        done.append(key)
    if done:
        _write_json(library_dir / "index.json", index)
    return done


if __name__ == "__main__":  # uv run python -m pingala_ingest.pipeline  (re-index LIBRARY_DIR)
    import sys

    keys = reindex_library(force="--force" in sys.argv[1:])
    print(f"Re-indexed {len(keys)} sample(s): {', '.join(keys) or 'none needed'}")
