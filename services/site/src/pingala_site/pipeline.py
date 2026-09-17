"""Raw boundary → metric, repaired, georeferenced, size-checked boundary."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from shapely.geometry import MultiPolygon, Polygon

from pingala_site import georef
from pingala_site.georef import LocationBasis, MapPin
from pingala_site.problems import MAX_HA, MIN_HA, invalid, out_of_range
from pingala_site.readers.base import UNIT_FACTORS, UNIT_NAMES, RawBoundary, RawPart, ring_area
from pingala_site.repair import Repairs, finish, geometry_json, repair_parts
from pingala_site.units import guess_unit


@dataclass
class Prepared:
    geometry: Polygon | MultiPolygon
    crs: str
    area_ha: float
    repairs: Repairs
    basis: LocationBasis
    units: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def boundary(self) -> dict[str, Any]:
        return geometry_json(self.geometry)

    @property
    def lonlat(self) -> tuple[float, float] | None:
        """Site centroid as (lon, lat), when the location is known or plausibly assumed."""
        if self.basis == "unknown":
            return None
        c = self.geometry.centroid
        return georef.to_lonlat(c.x, c.y, self.crs)


def _scaled(parts: list[RawPart], factor: float) -> list[RawPart]:
    if factor == 1.0:
        return parts
    return [
        RawPart(
            [(x * factor, y * factor) for x, y in p.exterior],
            [[(x * factor, y * factor) for x, y in h] for h in p.holes],
            p.layer,
        )
        for p in parts
    ]


def _centre(parts: list[RawPart], crs: str) -> tuple[float, float]:
    points = [pt for p in parts for pt in p.exterior]
    x = sum(pt[0] for pt in points) / len(points)
    y = sum(pt[1] for pt in points) / len(points)
    lon, lat = georef.to_lonlat(x, y, crs)
    if not (math.isfinite(lon) and math.isfinite(lat) and -80 <= lat <= 84):
        raise invalid(
            f"The boundary doesn't fall on the map in {crs}. Check the coordinate system, or leave "
            "it out and place the site with a map pin instead."
        )
    return lon, lat


def _reprojected(parts: list[RawPart], source: str, target: str) -> list[RawPart]:
    move = georef.point_transformer(source, target)
    return [
        RawPart(
            [move(x, y) for x, y in p.exterior],
            [[move(x, y) for x, y in h] for h in p.holes],
            p.layer,
        )
        for p in parts
    ]


def _unit(raw: RawBoundary, override: str | None) -> tuple[str, Repairs]:
    if override is not None:
        if override not in UNIT_FACTORS:
            raise invalid(
                f"We don't know the unit '{override}'. Choose one of: "
                + ", ".join(UNIT_NAMES[u] for u in ("m", "ft", "mm", "cm", "in")),
            )
        if override == "m":
            return "m", []
        return override, [
            {
                "type": "unit_converted",
                "description": f"Read the drawing in {UNIT_NAMES[override]}, as you chose, and "
                "converted it to metres.",
            }
        ]
    if raw.units is not None:
        if raw.units == "m":
            return "m", []
        return raw.units, [
            {
                "type": "unit_converted",
                "description": f"The drawing was in {UNIT_NAMES[raw.units]}; converted to metres.",
            }
        ]
    largest = max((ring_area(p.exterior) for p in raw.parts), default=0.0)
    guessed = guess_unit(largest) if raw.format in ("dxf", "dwg", "3dm") else None
    if guessed is None or guessed == "m":
        return "m", []
    return guessed, [
        {
            "type": "unit_converted",
            "description": f"The drawing had no units; from its size we read it as "
            f"{UNIT_NAMES[guessed]} and converted to metres. Check this before confirming.",
        }
    ]


def prepare(
    raw: RawBoundary,
    *,
    crs: str | None = None,
    units: str | None = None,
    pin: MapPin | None = None,
) -> Prepared:
    """Turn a reader result into a stored boundary. ``crs``/``units``/``pin`` come from the user."""
    repairs: Repairs = []
    declared = crs or raw.declared_crs
    geographic = raw.geographic
    if declared is not None:
        declared, geographic = georef.validate_crs(declared)
    parts = raw.parts
    unit: str | None = None
    basis: LocationBasis
    source = (declared or "EPSG:4326") if geographic else declared
    if not geographic:
        unit, unit_repairs = _unit(raw, units)
        repairs += unit_repairs
        parts = _scaled(parts, UNIT_FACTORS[unit])
    if source is not None:
        target = georef.utm_epsg(*_centre(parts, source))
        if target != source:
            parts = _reprojected(parts, source, target)
            what = "longitude/latitude" if geographic else f"the drawing from {source}"
            repairs.append(
                {
                    "type": "reprojected",
                    "description": f"Converted {what} to metres (UTM, {target}).",
                }
            )
        crs_out: str = target
        basis = "geographic" if geographic else "declared_crs"
    geom, fixes = repair_parts(parts)
    repairs += fixes
    if source is None:
        crs_out = georef.DEFAULT_CRS
        basis = "assumed" if georef.looks_like_utm43(geom) else "unknown"

    if pin is not None:
        geom, crs_out = georef.apply_pin(geom, pin)
        basis = "user_pin"
        turned = f", turned {pin.rotation_deg:g}°" if pin.rotation_deg else ""
        repairs.append(
            {
                "type": "georeferenced_by_user",
                "description": f"Placed the site on the map at your pin{turned}.",
            }
        )

    geom = finish(geom)
    size = round(geom.area / 10_000, 3)
    if not MIN_HA <= size <= MAX_HA:
        raise out_of_range(size)
    return Prepared(
        geometry=geom,
        crs=crs_out,
        area_ha=size,
        repairs=repairs,
        basis=basis,
        units=unit,
        notes=list(raw.notes),
    )
