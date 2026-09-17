"""What every reader returns: raw, unrepaired boundary parts plus declared units / CRS."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

Coord = tuple[float, float]
Ring = list[Coord]
SourceFormat = Literal["dxf", "dwg", "3dm", "kml", "geojson", "map_pick"]

#: Layer / feature names that most likely hold the site boundary.
BOUNDARY_NAME = re.compile(r"boundary|site|plot|parcel|property|limit", re.IGNORECASE)

#: Metres per drawing unit.
UNIT_FACTORS: dict[str, float] = {
    "m": 1.0,
    "mm": 0.001,
    "cm": 0.01,
    "dm": 0.1,
    "km": 1000.0,
    "in": 0.0254,
    "ft": 0.3048,
    "us_ft": 1200 / 3937,
    "yd": 0.9144,
}

UNIT_NAMES: dict[str, str] = {
    "m": "metres",
    "mm": "millimetres",
    "cm": "centimetres",
    "dm": "decimetres",
    "km": "kilometres",
    "in": "inches",
    "ft": "feet",
    "us_ft": "US survey feet",
    "yd": "yards",
}


@dataclass
class RawPart:
    """One outline as found in the file. ``exterior`` may be open (repair closes it)."""

    exterior: Ring
    holes: list[Ring] = field(default_factory=list)
    layer: str | None = None


@dataclass
class RawBoundary:
    format: SourceFormat
    parts: list[RawPart]
    #: Coordinates are longitude/latitude degrees (KML, GeoJSON RFC 7946, map picks).
    geographic: bool = False
    #: ``EPSG:nnnn`` when the file declares one (legacy GeoJSON ``crs`` member).
    declared_crs: str | None = None
    #: Declared drawing unit (key of :data:`UNIT_FACTORS`), ``None`` when unknown / unitless.
    units: str | None = None
    #: Plain-language notes about choices the reader made (shown on request, never forced).
    notes: list[str] = field(default_factory=list)


def ring_area(ring: Ring) -> float:
    """Absolute shoelace area; works for open or closed rings."""
    if len(ring) < 3:
        return 0.0
    total = 0.0
    for (x1, y1), (x2, y2) in zip(ring, [*ring[1:], ring[0]], strict=True):
        total += x1 * y2 - x2 * y1
    return abs(total) / 2


def ring_gap(ring: Ring) -> float:
    (x1, y1), (x2, y2) = ring[0], ring[-1]
    return float(((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5)
