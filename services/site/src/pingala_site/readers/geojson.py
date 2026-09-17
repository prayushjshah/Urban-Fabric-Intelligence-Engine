"""GeoJSON reader: Polygon, MultiPolygon, Feature, FeatureCollection, GeometryCollection.

RFC 7946 GeoJSON is longitude/latitude. Legacy (2008) files may carry a ``crs`` member naming an
EPSG code; projected coordinates without one are treated as metres in an unknown CRS.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

from pingala_site.problems import unreadable
from pingala_site.readers.base import BOUNDARY_NAME, RawBoundary, RawPart, Ring, SourceFormat

_EPSG = re.compile(r"EPSG:{1,2}(?:[\d.]*:)?(\d{4,5})$", re.IGNORECASE)


def _ring(raw: Any) -> Ring:
    if not isinstance(raw, list):
        raise ValueError("ring is not a list of positions")
    ring: Ring = []
    for position in raw:
        if not isinstance(position, list | tuple) or len(position) < 2:
            raise ValueError(f"bad position {position!r}")
        x, y = float(position[0]), float(position[1])
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("non-finite coordinate")
        ring.append((x, y))
    return ring


def _polygon(coords: Any, layer: str | None) -> RawPart:
    if not isinstance(coords, list) or not coords:
        raise ValueError("polygon has no rings")
    return RawPart(_ring(coords[0]), [_ring(r) for r in coords[1:]], layer=layer)


def _parts(geometry: Any, layer: str | None = None) -> list[RawPart]:
    if not isinstance(geometry, dict):
        return []
    kind = geometry.get("type")
    coords = geometry.get("coordinates")
    if kind == "Polygon":
        return [_polygon(coords, layer)]
    if kind == "MultiPolygon":
        if not isinstance(coords, list):
            raise ValueError("MultiPolygon coordinates are not a list")
        return [_polygon(c, layer) for c in coords]
    if kind == "GeometryCollection":
        return [p for g in geometry.get("geometries") or [] for p in _parts(g, layer)]
    return []


def _feature_name(feature: dict[str, Any]) -> str | None:
    props = feature.get("properties")
    if not isinstance(props, dict):
        return None
    for key in ("layer", "name", "Name", "type", "kind", "class"):
        if isinstance(props.get(key), str):
            return str(props[key])
    return None


def _declared_crs(data: dict[str, Any]) -> str | None:
    crs = data.get("crs")
    name = ((crs or {}).get("properties") or {}).get("name") if isinstance(crs, dict) else None
    if isinstance(name, str):
        match = _EPSG.search(name.replace("urn:ogc:def:crs:", "").replace("::", ":"))
        if match:
            return f"EPSG:{match.group(1)}"
        if "CRS84" in name.upper():
            return "EPSG:4326"
    return None


def looks_geographic(parts: list[RawPart]) -> bool:
    points = [p for part in parts for p in part.exterior]
    return bool(points) and all(abs(x) <= 180 and abs(y) <= 90 for x, y in points)


def read_geojson_object(data: Any, *, fmt: SourceFormat = "geojson") -> RawBoundary:
    """Read a parsed GeoJSON object (also used for JSON ``{geometry}`` bodies and map picks)."""
    if not isinstance(data, dict):
        raise unreadable("GeoJSON root is not an object")
    try:
        if data.get("type") == "FeatureCollection":
            features = [f for f in data.get("features") or [] if isinstance(f, dict)]
            named = [f for f in features if BOUNDARY_NAME.search(_feature_name(f) or "")]
            chosen = [p for f in named for p in _parts(f.get("geometry"), _feature_name(f))]
            notes = []
            if chosen:
                notes.append("Used the features named like a site boundary.")
            else:
                chosen = [p for f in features for p in _parts(f.get("geometry"), _feature_name(f))]
        elif data.get("type") == "Feature":
            chosen, notes = _parts(data.get("geometry"), _feature_name(data)), []
        else:
            chosen, notes = _parts(data), []
    except (TypeError, ValueError) as exc:
        raise unreadable(f"invalid GeoJSON coordinates: {exc}") from exc
    chosen = [p for p in chosen if len(p.exterior) >= 3]
    if not chosen:
        raise unreadable(
            "GeoJSON has no Polygon or MultiPolygon with at least three points",
            "The file has no closed area in it. Export the site boundary as a Polygon and try "
            "again.",
        )
    declared = _declared_crs(data)
    geographic = declared == "EPSG:4326" or (declared is None and looks_geographic(chosen))
    return RawBoundary(
        format=fmt,
        parts=chosen,
        geographic=geographic,
        declared_crs=None if declared == "EPSG:4326" else declared,
        units=None if geographic else "m",
        notes=notes,
    )


def read_geojson(data: bytes) -> RawBoundary:
    try:
        parsed = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise unreadable(
            f"invalid JSON: {exc}",
            "The file isn't valid GeoJSON. Export it again from your GIS or CAD tool.",
        ) from exc
    return read_geojson_object(parsed)
