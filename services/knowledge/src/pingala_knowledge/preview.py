"""Small plan preview of a library sample (streets and building footprints) for "Explore cities".

Read from the sample's ``layers.json`` (written by the ingest pipeline / Data Hub next to its
``knowledge.json``), in the sample's projected CRS. The preview is for a thumbnail, not for design:

- coordinates are whole metres relative to the south-west corner of the layers' extent
  (``origin``), so the numbers stay short and the drawing needs no reprojection;
- lines and rings are simplified (Douglas-Peucker, 1 m) and consecutive duplicates dropped;
- when the result would still exceed :data:`MAX_PREVIEW_BYTES`, the smallest buildings are left out
  first and ``truncated`` says so.

Deterministic: the same ``layers.json`` always gives the same preview.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, Final

from shapely.geometry import LineString, Polygon

log = logging.getLogger(__name__)

PREVIEW_FORMAT: Final = "pingala-plan-preview/0.1"
#: Upper bound of one encoded preview (the public API promises <= 300 KB).
MAX_PREVIEW_BYTES: Final = 250_000
SIMPLIFY_M: Final = 1.0

Coords = list[list[int]]


def _rounded(points: Iterable[Sequence[float]], x0: float, y0: float) -> Coords:
    out: Coords = []
    for p in points:
        q = [round(float(p[0]) - x0), round(float(p[1]) - y0)]
        if not out or out[-1] != q:
            out.append(q)
    return out


def _parts(geometry: dict[str, Any]) -> list[Any]:
    """The coordinate arrays of one GeoJSON geometry: lines for (multi)linestrings, exterior rings
    for (multi)polygons."""
    kind, coords = geometry.get("type"), geometry.get("coordinates") or []
    if kind == "LineString":
        return [coords]
    if kind == "MultiLineString":
        return list(coords)
    if kind == "Polygon":
        return [coords[0]] if coords else []
    if kind == "MultiPolygon":
        return [poly[0] for poly in coords if poly]
    return []


def _line(coords: Sequence[Sequence[float]], x0: float, y0: float) -> Coords | None:
    if len(coords) < 2:
        return None
    simple = LineString([(float(c[0]), float(c[1])) for c in coords]).simplify(SIMPLIFY_M)
    out = _rounded(simple.coords, x0, y0)
    return out if len(out) >= 2 else None


def _ring(coords: Sequence[Sequence[float]], x0: float, y0: float) -> tuple[Coords, float] | None:
    if len(coords) < 4:
        return None
    poly = Polygon([(float(c[0]), float(c[1])) for c in coords])
    if poly.is_empty or poly.area <= 0:
        return None
    simple = poly.simplify(SIMPLIFY_M, preserve_topology=True)
    ring_coords = simple.exterior.coords if isinstance(simple, Polygon) else poly.exterior.coords
    out = _rounded(ring_coords, x0, y0)
    if len(out) < 4:
        return None
    return out, float(poly.area)


def _extent(layers: dict[str, Any]) -> tuple[float, float, float, float] | None:
    tile = layers.get("tile") or {}
    xs: list[float] = []
    ys: list[float] = []
    for ring in _parts(tile):
        xs += [float(c[0]) for c in ring]
        ys += [float(c[1]) for c in ring]
    if not xs:
        for feature in [*layers.get("streets", []), *layers.get("buildings", [])]:
            for part in _parts(feature.get("geometry") or {}):
                xs += [float(c[0]) for c in part]
                ys += [float(c[1]) for c in part]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def _size(preview: dict[str, Any]) -> int:
    return len(json.dumps(preview, separators=(",", ":")))


def plan_preview(layers: dict[str, Any], *, max_bytes: int = MAX_PREVIEW_BYTES) -> dict[str, Any]:
    """A compact, deterministic plan preview of one sample's layers (see the module docstring)."""
    extent = _extent(layers)
    if extent is None:
        raise ValueError("layers have no geometry")
    x0, y0, x1, y1 = extent
    streets = [
        line
        for feature in layers.get("streets", [])
        for part in _parts(feature.get("geometry") or {})
        if (line := _line(part, x0, y0)) is not None
    ]
    rings = [
        ring
        for feature in layers.get("buildings", [])
        for part in _parts(feature.get("geometry") or {})
        if (ring := _ring(part, x0, y0)) is not None
    ]
    preview: dict[str, Any] = {
        "format": PREVIEW_FORMAT,
        "crs": str(layers.get("crs", "")),
        "origin": [round(x0, 2), round(y0, 2)],
        "size_m": [round(x1 - x0), round(y1 - y0)],
        "streets": streets,
        "buildings": [r for r, _ in rings],
        "truncated": False,
    }
    if _size(preview) <= max_bytes:
        return preview
    # Too big: keep the largest buildings (they carry the grain) and say the drawing is partial.
    by_area = sorted(range(len(rings)), key=lambda i: (-rings[i][1], i))
    keep = len(rings)
    while keep > 0:
        keep = int(keep * 0.8)
        chosen = sorted(by_area[:keep])
        preview["buildings"] = [rings[i][0] for i in chosen]
        preview["truncated"] = True
        if _size(preview) <= max_bytes:
            return preview
    preview["buildings"] = []
    while streets and _size(preview) > max_bytes:
        streets = streets[: int(len(streets) * 0.8)]
        preview["streets"] = streets
    return preview


def read_preview(layers_path: Path, *, max_bytes: int = MAX_PREVIEW_BYTES) -> dict[str, Any] | None:
    """Preview of a ``layers.json`` file; ``None`` when it is missing or unreadable."""
    if not layers_path.is_file():
        return None
    try:
        layers = json.loads(layers_path.read_text(encoding="utf-8"))
        return plan_preview(layers, max_bytes=max_bytes)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("plan preview of %s failed: %s", layers_path, exc)
        return None
