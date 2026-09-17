"""Fixed geographic grid (research D1): 0.005 deg cells keyed ``g5:<lat_idx>:<lon_idx>``.

Deterministic keys make collection idempotent and let neighbouring requests join without seams.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.geometry import Polygon, box
from shapely.geometry.base import BaseGeometry

CELL_DEG = 0.005
PREFIX = "g5"
METRES_PER_DEG_LAT = 111_320.0


@dataclass(frozen=True, order=True)
class Cell:
    lat_idx: int
    lon_idx: int

    @property
    def key(self) -> str:
        return f"{PREFIX}:{self.lat_idx}:{self.lon_idx}"

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        """(min_lon, min_lat, max_lon, max_lat) in WGS84."""
        min_lat = round(self.lat_idx * CELL_DEG, 6)
        min_lon = round(self.lon_idx * CELL_DEG, 6)
        return (min_lon, min_lat, round(min_lon + CELL_DEG, 6), round(min_lat + CELL_DEG, 6))

    @property
    def polygon(self) -> Polygon:
        return box(*self.bbox)

    @classmethod
    def from_key(cls, key: str) -> Cell:
        prefix, lat, lon = key.split(":")
        if prefix != PREFIX:
            raise ValueError(f"Unknown cell key prefix: {key!r}")
        return cls(int(lat), int(lon))

    @classmethod
    def containing(cls, lon: float, lat: float) -> Cell:
        return cls(math.floor(lat / CELL_DEG), math.floor(lon / CELL_DEG))


def cells_for_bbox(min_lon: float, min_lat: float, max_lon: float, max_lat: float) -> list[Cell]:
    """All cells intersecting a WGS84 bounding box, sorted (deterministic)."""
    lo = Cell.containing(min_lon, min_lat)
    hi = Cell.containing(max_lon, max_lat)
    return [
        Cell(i, j)
        for i in range(lo.lat_idx, hi.lat_idx + 1)
        for j in range(lo.lon_idx, hi.lon_idx + 1)
    ]


def bbox_to_cells(bbox: tuple[float, float, float, float]) -> list[Cell]:
    """Alias used by the Data Hub API: ``(min_lon, min_lat, max_lon, max_lat)`` -> cells."""
    return cells_for_bbox(*bbox)


def cell_bbox(key: str) -> tuple[float, float, float, float]:
    return Cell.from_key(key).bbox


def cells_for_geometry(geom_wgs84: BaseGeometry) -> list[Cell]:
    """Cells that actually intersect a WGS84 geometry (not just its bounding box)."""
    return [c for c in cells_for_bbox(*geom_wgs84.bounds) if c.polygon.intersects(geom_wgs84)]


def context_band(geom_wgs84: BaseGeometry, band_m: float) -> BaseGeometry:
    """Site plus a surrounding band of ``band_m`` metres (approximate degrees at the site
    latitude)."""
    lat = geom_wgs84.centroid.y
    deg_lat = band_m / METRES_PER_DEG_LAT
    deg_lon = band_m / (METRES_PER_DEG_LAT * max(math.cos(math.radians(lat)), 0.01))
    # Buffer in degrees with the larger of the two to guarantee at least ``band_m`` all round.
    return geom_wgs84.buffer(max(deg_lat, deg_lon), join_style="mitre")
