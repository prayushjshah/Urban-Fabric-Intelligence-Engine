"""Footprint deduplication between sources (T020).

A candidate footprint (e.g. Overture) is a duplicate of a reference footprint (OSM) when both
describe the same building: the same OSM record, or an intersection-over-union above 0.5. Partial
overlaps (IoU between 0.3 and 0.5) are kept and reported as conflicts for validators (research D8).
Geometry is compared in a local metric projection so areas are meaningful.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import shapely
from pyproj import Transformer
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry
from shapely.strtree import STRtree

DUPLICATE_IOU = 0.5
CONFLICT_IOU = 0.3


def utm_epsg(lon: float, lat: float) -> int:
    zone = min(60, max(1, int((lon + 180.0) // 6.0) + 1))
    return (32600 if lat >= 0 else 32700) + zone


def _project(geoms: list[BaseGeometry], epsg: int) -> list[BaseGeometry]:
    tr = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)

    def fn(coords: Any) -> Any:
        x, y = tr.transform(coords[:, 0], coords[:, 1])
        coords[:, 0], coords[:, 1] = x, y
        return coords

    return [shapely.transform(g, fn) for g in geoms]


def iou(a: BaseGeometry, b: BaseGeometry) -> float:
    if not a.intersects(b):
        return 0.0
    a2 = a if a.is_valid else a.buffer(0)
    b2 = b if b.is_valid else b.buffer(0)
    inter = a2.intersection(b2).area
    union = a2.union(b2).area
    return float(inter / union) if union > 0 else 0.0


@dataclass
class DedupeResult:
    kept: list[int] = field(default_factory=list)  # candidate indexes kept
    duplicates: dict[int, dict[str, Any]] = field(default_factory=dict)  # idx -> {ref, iou}
    conflicts: dict[int, dict[str, Any]] = field(default_factory=dict)  # idx -> {ref, iou}


def dedupe_footprints(
    candidates: list[dict[str, Any]],
    references: list[dict[str, Any]],
    *,
    duplicate_iou: float = DUPLICATE_IOU,
    conflict_iou: float = CONFLICT_IOU,
) -> DedupeResult:
    """``candidates`` / ``references``: ``{external_ref, geometry (WGS84 GeoJSON), attributes}``.

    Deterministic: candidates are examined in the given order; the best-overlapping reference wins.
    """
    result = DedupeResult()
    if not candidates:
        return result
    ref_by_osm = {r["external_ref"]: r for r in references}
    cand_geoms = [shape(c["geometry"]) for c in candidates]
    ref_geoms = [shape(r["geometry"]) for r in references]
    anchor = cand_geoms[0].representative_point()
    epsg = utm_epsg(anchor.x, anchor.y)
    cand_local = _project(cand_geoms, epsg)
    ref_local = _project(ref_geoms, epsg) if ref_geoms else []
    tree = STRtree(ref_local) if ref_local else None
    for i, cand in enumerate(candidates):
        osm_ref = (cand.get("attributes") or {}).get("osm_ref")
        if osm_ref and osm_ref in ref_by_osm:
            result.duplicates[i] = {"ref": osm_ref, "iou": None, "basis": "same OSM record"}
            continue
        best_iou, best_ref = 0.0, None
        if tree is not None:
            for j in tree.query(cand_local[i]):
                value = iou(cand_local[i], ref_local[int(j)])
                if value > best_iou:
                    best_iou, best_ref = value, references[int(j)]["external_ref"]
        if best_iou > duplicate_iou:
            result.duplicates[i] = {"ref": best_ref, "iou": round(best_iou, 3), "basis": "overlap"}
            continue
        result.kept.append(i)
        if best_iou >= conflict_iou:
            result.conflicts[i] = {"ref": best_ref, "iou": round(best_iou, 3)}
    return result
