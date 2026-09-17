"""Boundary repair (T063): snap, close, make valid, merge touching parts, drop slivers.

Works in metres (after unit conversion / projection). Every change is recorded as a UPS
``repairs[]`` entry with one plain sentence, so the designer sees exactly what was done before
confirming.
"""

from __future__ import annotations

import math
from typing import Any

import shapely
from pingala_common.geometry import to_geojson
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from shapely.validation import make_valid

from pingala_site.problems import unreadable
from pingala_site.readers.base import RawPart, Ring, ring_gap

SNAP_TOLERANCE_M = 0.05
MERGE_TOLERANCE_M = 0.05
SLIVER_AREA_M2 = 1.0
SLIVER_SHARE = 0.005
SLIVER_COMPACTNESS = 0.05
PRECISION_M = 0.001

Repairs = list[dict[str, str]]


def _repair(kind: str, description: str) -> dict[str, str]:
    return {"type": kind, "description": description}


def _snap(ring: Ring) -> tuple[Ring, int]:
    """Drop consecutive vertices closer than the snap tolerance (and exact duplicates)."""
    out: Ring = []
    removed = 0
    for point in ring:
        if out and math.dist(point, out[-1]) <= SNAP_TOLERANCE_M:
            removed += 1
            continue
        out.append(point)
    # a last vertex a hair away from the first is a closing vertex, not a new corner
    if len(out) > 3 and 0 < math.dist(out[0], out[-1]) <= SNAP_TOLERANCE_M:
        out[-1] = out[0]
        removed += 1
    return out, removed


def _polygons(geom: BaseGeometry) -> list[Polygon]:
    if isinstance(geom, Polygon):
        return [geom] if not geom.is_empty else []
    if isinstance(geom, MultiPolygon | GeometryCollection):
        return [p for g in geom.geoms for p in _polygons(g)]
    return []


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def repair_parts(parts: list[RawPart]) -> tuple[Polygon | MultiPolygon, Repairs]:
    repairs: Repairs = []
    snapped = 0
    gaps: list[float] = []
    polygons: list[Polygon] = []
    for part in parts:
        rings: list[Ring] = []
        for raw in [part.exterior, *part.holes]:
            ring, removed = _snap(raw)
            snapped += removed
            if len(ring) >= 3 and ring[0] != ring[-1]:
                gaps.append(ring_gap(ring))
                ring = [*ring, ring[0]]
            if len(ring) >= 4:
                rings.append(ring)
            elif raw is part.exterior:
                rings = []
                break
        if rings:
            polygons.append(Polygon(rings[0], rings[1:]))
    if not polygons:
        raise unreadable(
            "no ring with three distinct corners",
            "The outline has fewer than three corners. Draw the site as a closed shape.",
        )
    if snapped:
        repairs.append(
            _repair(
                "snapped_vertices",
                f"Joined {_plural(snapped, 'duplicate point')} that sat almost on top of each "
                "other.",
            )
        )
    if gaps:
        widest = max(gaps)
        repairs.append(
            _repair(
                "closed_ring",
                f"Closed a {widest:.2f} m gap so the boundary forms a complete shape."
                if widest <= 1.0
                else "Closed an open boundary so it forms a complete shape.",
            )
        )

    valid: list[Polygon] = []
    fixed_any = False
    for polygon in polygons:
        if polygon.is_valid:
            valid.append(polygon)
            continue
        fixed_any = True
        valid.extend(_polygons(make_valid(polygon)))
    if fixed_any:
        repairs.append(
            _repair("made_valid", "Fixed edges that crossed each other so the boundary is valid.")
        )

    count_before = len(valid)
    merged = _polygons(unary_union(valid))
    if len(merged) > 1:
        bridged = _polygons(
            unary_union([p.buffer(MERGE_TOLERANCE_M, join_style="mitre") for p in merged]).buffer(
                -MERGE_TOLERANCE_M, join_style="mitre"
            )
        )
        if bridged and len(bridged) < len(merged):
            merged = bridged
    if count_before > 1 and len(merged) < count_before:
        repairs.append(
            _repair(
                "merged_parts",
                f"Joined {_plural(count_before, 'touching or overlapping shape')} into "
                f"{_plural(len(merged), 'site part')}.",
            )
        )

    largest = max((p.area for p in merged), default=0.0)
    kept = [p for p in merged if not _is_sliver(p, largest)]
    dropped = len(merged) - len(kept)
    if not kept:
        raise unreadable(
            "boundary has no area after repair",
            "The outline has no area (its edges collapse onto each other). Redraw the site as a "
            "closed shape.",
        )
    if dropped:
        repairs.append(
            _repair(
                "made_valid",
                f"Removed {_plural(dropped, 'tiny sliver shape')} left over from the drawing.",
            )
        )
    return _finish(kept), repairs


def _is_sliver(polygon: Polygon, largest: float) -> bool:
    if polygon.area < SLIVER_AREA_M2:
        return True
    compactness = 4 * math.pi * polygon.area / (polygon.length**2 or 1)
    return polygon.area < SLIVER_SHARE * largest and compactness < SLIVER_COMPACTNESS


def _finish(polygons: list[Polygon]) -> Polygon | MultiPolygon:
    geom: BaseGeometry = polygons[0] if len(polygons) == 1 else MultiPolygon(polygons)
    return finish(geom)


def finish(geom: BaseGeometry) -> Polygon | MultiPolygon:
    """Snap to millimetres, keep validity, orient counter-clockwise, deterministic part order."""
    geom = shapely.set_precision(geom, PRECISION_M)
    polygons = sorted(
        (orient(p, 1.0) for p in _polygons(geom)),
        key=lambda p: (-round(p.area, 3), p.bounds),
    )
    if not polygons:
        raise unreadable("boundary collapsed at millimetre precision")
    return polygons[0] if len(polygons) == 1 else MultiPolygon(polygons)


def polygons_of(geom: BaseGeometry) -> list[Polygon]:
    return _polygons(geom)


def geometry_json(geom: BaseGeometry) -> dict[str, Any]:
    return to_geojson(geom, ndigits=3)
