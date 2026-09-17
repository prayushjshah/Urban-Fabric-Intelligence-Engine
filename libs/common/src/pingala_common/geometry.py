"""Small geometry helpers shared by mocks and the gateway (not the kernel: no design geometry)."""

from __future__ import annotations

import math
from typing import Any

from shapely.geometry import mapping, shape
from shapely.geometry.base import BaseGeometry

EARTH_RADIUS_M = 6_371_008.8


def _coords(geometry: dict[str, Any]) -> list[tuple[float, float]]:
    geom = shape(geometry)
    if geom.is_empty:
        return []
    minx, miny, maxx, maxy = geom.bounds
    return [(minx, miny), (maxx, maxy)]


def is_geographic(geometry: dict[str, Any]) -> bool:
    """Heuristic: every coordinate fits lon/lat ranges (projected metres rarely do)."""
    corners = _coords(geometry)
    return bool(corners) and all(abs(x) <= 180 and abs(y) <= 90 for x, y in corners)


def area_m2(geometry: dict[str, Any]) -> float:
    """Planar area in m²; lon/lat input is projected with a local equirectangular approximation."""
    geom = shape(geometry)
    if not is_geographic(geometry):
        return float(geom.area)
    lat0 = math.radians(geom.centroid.y)
    kx = math.radians(1) * EARTH_RADIUS_M * math.cos(lat0)
    ky = math.radians(1) * EARTH_RADIUS_M
    from shapely.affinity import scale

    return float(scale(geom, xfact=kx, yfact=ky, origin=(0, 0)).area)


def area_ha(geometry: dict[str, Any]) -> float:
    return area_m2(geometry) / 10_000


def to_geojson(geom: BaseGeometry, ndigits: int = 3) -> dict[str, Any]:
    """Shapely geometry → plain JSON (lists, rounded) matching UPS geometry definitions."""

    def clean(value: Any) -> Any:
        if isinstance(value, tuple | list):
            if value and isinstance(value[0], int | float):
                return [round(float(v), ndigits) for v in value]
            return [clean(v) for v in value]
        return value

    raw = mapping(geom)
    return {"type": raw["type"], "coordinates": clean(raw["coordinates"])}
