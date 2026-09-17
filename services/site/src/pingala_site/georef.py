"""Georeferencing (T064): every stored site is in metres, in the UTM zone of the site (EPSG:326xx).

How the location is known (``LocationBasis``):

- ``geographic``: the input was longitude/latitude (KML, GeoJSON, map pick) and was projected.
- ``declared_crs``: the file or request named a CRS; projected CRS other than UTM are re-projected.
- ``user_pin``: the designer dropped a map pin (plus optional rotation) in the confirm step.
- ``assumed``: projected coordinates with no CRS that look like UTM zone 43N metres (the default
  zone of the first markets, Mumbai and Pune) — the location is used for suggestions only.
- ``unknown``: local CAD coordinates; the site is still measured in metres, but the designer is
  asked for a map pin before any location-based suggestion is made.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from typing import Literal

from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError
from shapely import affinity
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform

from pingala_site.problems import invalid

LocationBasis = Literal["geographic", "declared_crs", "user_pin", "assumed", "unknown"]

DEFAULT_CRS = "EPSG:32643"  # UTM 43N: Mumbai, Pune, most of Maharashtra and Gujarat
#: UTM 43N metres plausibly inside India's zone-43 band (easting / northing bounds).
_ASSUMED_BOUNDS = (160_000.0, 840_000.0, 700_000.0, 4_000_000.0)


@dataclass(frozen=True)
class MapPin:
    lon: float
    lat: float
    rotation_deg: float = 0.0
    reference_point: tuple[float, float] | None = None


def utm_epsg(lon: float, lat: float) -> str:
    zone = min(max(math.floor((lon + 180) / 6) + 1, 1), 60)
    return f"EPSG:{(32600 if lat >= 0 else 32700) + zone}"


@cache
def _transformer(source: str, target: str) -> Transformer:
    return Transformer.from_crs(source, target, always_xy=True)


def point_transformer(source: str, target: str) -> Callable[[float, float], tuple[float, float]]:
    t = _transformer(source, target)

    def move(x: float, y: float) -> tuple[float, float]:
        nx, ny = t.transform(x, y)
        if not (math.isfinite(nx) and math.isfinite(ny)):
            raise invalid(
                "Some boundary points are outside the area this coordinate system covers. Check "
                "the coordinate system and try again."
            )
        return float(nx), float(ny)

    return move


def to_lonlat(x: float, y: float, crs: str) -> tuple[float, float]:
    if crs == "EPSG:4326":
        return x, y
    lon, lat = _transformer(crs, "EPSG:4326").transform(x, y)
    return float(lon), float(lat)


def reproject(geom: BaseGeometry, source: str, target: str) -> BaseGeometry:
    if source == target:
        return geom
    t = _transformer(source, target)
    return transform(lambda x, y, z=None: t.transform(x, y), geom)


def validate_crs(value: str) -> tuple[str, bool]:
    """Normalise ``value`` to ``EPSG:n``; returns ``(code, is_geographic)``."""
    try:
        crs = CRS.from_user_input(value)
        epsg = crs.to_epsg()
    except CRSError as exc:
        raise invalid(
            f"We don't recognise the coordinate system '{value}'. Use an EPSG code such as "
            "EPSG:32643 (UTM 43N) or EPSG:4326 (longitude/latitude).",
            detail=str(exc),
        ) from exc
    if epsg is None:
        raise invalid(
            f"The coordinate system '{value}' has no EPSG code. Use an EPSG code such as "
            "EPSG:32643.",
        )
    if not crs.is_geographic and not crs.is_projected:
        raise invalid(f"EPSG:{epsg} isn't a map coordinate system. Use a projected one in metres.")
    return f"EPSG:{epsg}", bool(crs.is_geographic)


def looks_like_utm43(geom: BaseGeometry) -> bool:
    minx, miny, maxx, maxy = geom.bounds
    x0, x1, y0, y1 = _ASSUMED_BOUNDS
    return x0 <= minx and maxx <= x1 and y0 <= miny and maxy <= y1


def utm_for(geom: BaseGeometry, crs: str) -> str:
    c = geom.centroid
    lon, lat = to_lonlat(c.x, c.y, crs)
    return utm_epsg(lon, lat)


def apply_pin(geom: BaseGeometry, pin: MapPin) -> tuple[BaseGeometry, str]:
    """Move (and rotate) a metric boundary so its reference point sits on the pin.

    ``reference_point`` is in the boundary's current coordinates (default: its centroid).
    ``rotation_deg`` turns the drawing counter-clockwise about that point (to align drawing north
    with true north). Returns the geometry in the pin's UTM zone and that CRS.
    """
    if not (-180 <= pin.lon <= 180 and -80 <= pin.lat <= 84):
        raise invalid("The map pin is outside the mapped world. Drop the pin on the site again.")
    target = utm_epsg(pin.lon, pin.lat)
    px, py = _transformer("EPSG:4326", target).transform(pin.lon, pin.lat)
    if pin.reference_point is not None:
        rx, ry = pin.reference_point
    else:
        c = geom.centroid
        rx, ry = c.x, c.y
    moved = affinity.rotate(geom, pin.rotation_deg, origin=(rx, ry), use_radians=False)
    moved = affinity.translate(moved, xoff=px - rx, yoff=py - ry)
    return moved, target
