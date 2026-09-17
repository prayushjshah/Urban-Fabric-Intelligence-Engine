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
    samples/<key>/knowledge.json      M4 knowledge entry
    samples/<key>/run.json            run statistics (runtimes, counts, coverage, basis)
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
from pingala_common.storage import LocalStorage
from pingala_schema import validate

from pingala_ingest.adapters import OsmOverpassAdapter, OverpassClient, SourceAdapter, Tile
from pingala_ingest.normalise import layers_to_json, normalise

PIPELINE_VERSION = "0.1.0"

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


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".partial")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False, sort_keys=False), "utf-8")
    tmp.replace(path)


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
    cov = bundle["coverage"]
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
        "datasets": fetched.records,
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
    }
    validate("CitySample", sample)
    timings["normalise"] = time.perf_counter() - t0

    # 3. Analyse (M2)
    say(3, 4, "Measuring the fabric")
    t0 = time.perf_counter()
    sample["status"] = "analysing"
    analysis = analyse_layers(bundle, sample["id"])
    metrics, fv = analysis["metrics"], analysis["form_vector"]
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
        headline_metrics=headlines,
        supersedes_seed_key=meta["seed_key"],
    )
    library_dir = Path(settings.library_dir)
    rel = f"samples/{tile.key}"
    out = library_dir / rel
    index = read_index(library_dir)
    previous = index["samples"].get(tile.key)
    replaced_id = (
        previous["sample_id"] if previous and previous["sample_id"] != sample["id"] else None
    )
    _write_json(out / "sample.json", sample)
    _write_json(out / "layers.json", bundle)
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
        "counts": {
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
        },
        "coverage": cov,
        "basis": analysis["basis"],
        "headline_metrics": headlines,
        "feel_provenance": entry["feel_provenance"],
        "replaced_sample_id": replaced_id,
        "timings_s": {k: round(v, 3) for k, v in timings.items()},
    }
    _write_json(out / "run.json", run)
    return IngestResult(sample, metrics, fv, run, library_dir, timings)
