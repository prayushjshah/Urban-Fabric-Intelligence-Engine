"""Test fixture: a small analysed precedent library on disk (never the real ``data/cache/library``).

``write_fixture_library(dir)`` writes the six UPS factory samples (``pingala_schema.factories.
SEED_SAMPLES``: Siena, Barcelona Eixample, Pune Kasba, Ahmedabad pols, Kyoto machiya, Marrakech
medina) as analysed library entries, with the curated seed descriptions (so text search behaves as
it does on the seed), measured-looking metrics, WGS84 extents and, for two of them, a small
``layers.json``. Their ids are the seed ids (``fid("sample:<key>")``), so contract tests written
against the mock hold for the real service. It also writes ``seed.json``, a seed library with no
samples, for ``KNOWLEDGE_SEED_LIBRARY``.

Everything here is synthetic test data; nothing is presented as a measurement of the real places.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

from pingala_analysis import FEATURE_INDEX, FEATURE_INDEX_VERSION, get
from pingala_schema.factories import SEED_SAMPLES, city_sample, fid

from pingala_knowledge.analysed import knowledge_entry, placeholder_feel
from pingala_knowledge.seed import library_path

#: Which fixture samples count as validated (the rest are provisional Data Hub previews).
VALIDATED_KEYS: Final = frozenset({"barcelona-eixample", "kyoto-machiya"})
#: Fixture samples that get a ``layers.json`` (plan preview).
LAYERED_KEYS: Final = ("barcelona-eixample", "siena")

_BASE_METRICS: Final = {
    "form.network.intersection_density": 120.0,
    "form.block.mean_area": 6_000.0,
    "form.fsi": 2.0,
    "form.open_space.ratio": 0.12,
    "form.height.mean": 15.0,
    "form.building.coverage": 0.55,
    "form.street.median_width": 9.0,
}


def fixture_metrics(sample_id: str, index: int) -> list[dict[str, Any]]:
    out = []
    for analysis_id, base in sorted(_BASE_METRICS.items()):
        out.append(
            {
                "subject_id": sample_id,
                "analysis_id": analysis_id,
                "analysis_version": get(analysis_id).version,
                "scalar": round(base * (1 + 0.1 * index), 4),
                "estimated": analysis_id == "form.fsi",
                "confidence": 0.9,
            }
        )
    return out


def fixture_layers(key: str, *, buildings: int = 40) -> dict[str, Any]:
    """Streets on a 100 m grid and small square buildings, in a projected CRS (UTM-like)."""
    x0, y0, size = 430_000.0, 4_580_000.0, 500.0
    streets = [
        {"geometry": {"type": "LineString", "coordinates": [[x0 + x, y0], [x0 + x, y0 + size]]}}
        for x in range(0, 501, 100)
    ] + [
        {"geometry": {"type": "LineString", "coordinates": [[x0, y0 + y], [x0 + size, y0 + y]]}}
        for y in range(0, 501, 100)
    ]
    blds = []
    for i in range(buildings):
        bx = x0 + 10 + (i % 20) * 24.0
        by = y0 + 10 + (i // 20) * 24.0
        ring = [[bx, by], [bx + 18, by], [bx + 18, by + 18], [bx, by + 18], [bx, by]]
        blds.append({"geometry": {"type": "Polygon", "coordinates": [ring]}, "height_m": 12.0})
    tile = [[x0, y0], [x0 + size, y0], [x0 + size, y0 + size], [x0, y0 + size], [x0, y0]]
    return {
        "format": "pingala-layers/0.1",
        "tile_key": key,
        "crs": "EPSG:32632",
        "tile": {"type": "Polygon", "coordinates": [tile]},
        "streets": streets,
        "buildings": blds,
    }


def write_fixture_library(library_dir: Path, *, keys: tuple[str, ...] | None = None) -> Path:
    """Write the fixture library into ``library_dir`` (created) and return it."""
    library_dir.mkdir(parents=True, exist_ok=True)
    seed = json.loads(library_path().read_text(encoding="utf-8"))
    curated = {s["key"]: s for s in seed["samples"]}
    (library_dir / "seed.json").write_text(
        json.dumps({**seed, "samples": []}, ensure_ascii=False), encoding="utf-8"
    )
    index: dict[str, Any] = {"format": "pingala-library/0.1", "samples": {}}
    chosen = [m for m in SEED_SAMPLES if keys is None or m["key"] in keys]
    for i, meta in enumerate(chosen):
        key = meta["key"]
        sample = city_sample(key)
        sid = sample["id"]
        assert sid == fid(f"sample:{key}")
        description = curated[key]["description"]
        tags = [*meta["styles"], *meta["era"]]
        form = {
            "subject_id": sid,
            "features": [
                round(0.2 + 0.6 * ((i * 7 + j) % 11) / 10, 4) for j in range(len(FEATURE_INDEX))
            ],
            "feature_index_version": FEATURE_INDEX_VERSION,
            "estimated_mask": [False] * len(FEATURE_INDEX),
            "version_stamp": {"schema": "1.0.0", "analysis_catalogue": "0.1.0"},
        }
        entry = knowledge_entry(
            sample=sample,
            key=key,
            description=description,
            form=form,
            feel=placeholder_feel(sid, key, tags, description),
            metrics=fixture_metrics(sid, i),
            supersedes_seed_key=key,
            indexed_at="2026-09-18T00:00:00+00:00",
        )
        status = "verified" if key in VALIDATED_KEYS else "provisional"
        entry.update(origin="datahub", data_status=status)
        sample_dir = library_dir / "samples" / key
        sample_dir.mkdir(parents=True, exist_ok=True)
        (sample_dir / "knowledge.json").write_text(json.dumps(entry), encoding="utf-8")
        if key in LAYERED_KEYS:
            (sample_dir / "layers.json").write_text(json.dumps(fixture_layers(key)), "utf-8")
        lon, lat = curated[key]["approx_centroid_wgs84"]
        index["samples"][key] = {
            "sample_id": sid,
            "name": entry["name"],
            "dir": f"samples/{key}",
            "bbox_wgs84": [lon - 0.003, lat - 0.002, lon + 0.003, lat + 0.002],
            "vectors_provenance": "analysed",
            "origin": "datahub",
            "data_status": status,
        }
    (library_dir / "index.json").write_text(json.dumps(index), encoding="utf-8")
    return library_dir
