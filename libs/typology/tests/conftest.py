"""Small synthetic areas (local metres) for the typology tests."""

from __future__ import annotations

import pytest
from pingala_typology.extract import AreaInput, BuildingIn, LotIn, StreetIn
from shapely.geometry import LineString, Point, box

#: one 60 m x 40 m block (0..60, 0..40) ringed by 10 m streets; the tile is larger than the block
BLOCK = box(0, 0, 60, 40)


def ring_streets(width: float = 10.0) -> list[StreetIn]:
    h = width / 2
    return [
        StreetIn(LineString([(-30, -h), (90, -h)]), width, "residential", True, False),
        StreetIn(LineString([(-30, 40 + h), (90, 40 + h)]), width, "residential", True, False),
        StreetIn(LineString([(-h, -30), (-h, 70)]), width, "residential", True, False),
        StreetIn(LineString([(60 + h, -30), (60 + h, 70)]), width, "residential", True, False),
    ]


def area(buildings: list[BuildingIn], lots: list[LotIn] | None = None, **kw: object) -> AreaInput:
    return AreaInput(
        key=str(kw.pop("key", "test-area")),
        area_id="01TESTAREA",
        name="Testville - Grid",
        city="Testville",
        tile=box(-30, -30, 90, 70),
        streets=ring_streets(),
        buildings=buildings,
        lots=lots or [],
        country="IN",
        region="south_asia",
        climate_zone="Am",
        source="datahub:01TESTAREA",
        licence_refs=("osm_overpass",),
        crs="EPSG:32643",
        **kw,  # type: ignore[arg-type]
    )


def b(x0: float, y0: float, x1: float, y1: float, h: float = 9.6, ref: str = "") -> BuildingIn:
    return BuildingIn(
        box(x0, y0, x1, y1), h, False, "official:test", None, "yes", ref or f"b{x0:g}-{y0:g}"
    )


@pytest.fixture
def terrace_area() -> AreaInput:
    """Two rows of 8 attached 6 m houses, back to back, 2 m front gardens, open block ends."""
    houses = [b(x, 2, x + 6, 14) for x in range(6, 54, 6)]
    houses += [b(x, 26, x + 6, 38) for x in range(6, 54, 6)]
    return area(houses)


@pytest.fixture
def detached_area() -> AreaInput:
    """Six detached 10 x 10 houses with generous setbacks."""
    houses = [b(x, 5, x + 10, 15, 7.0) for x in (5, 25, 45)]
    houses += [b(x, 25, x + 10, 35, 7.0) for x in (5, 25, 45)]
    return area(houses)


@pytest.fixture
def lot_point_area() -> AreaInput:
    """Two official lots (points + tagged official footprints), NYC-style."""
    fp1, fp2 = box(0, 0, 30, 15), box(30, 0, 60, 15)
    lots = [
        LotIn(
            "L1", "nyc_pluto", Point(15, 20), lot_area_m2=1200.0, far_built=2.0, footprints=(fp1,)
        ),
        LotIn(
            "L2", "nyc_pluto", Point(45, 20), lot_area_m2=1200.0, far_built=2.0, footprints=(fp2,)
        ),
    ]
    return area([b(0, 0, 30, 15, 20.0, "o1"), b(30, 0, 60, 15, 20.0, "o2")], lots)


@pytest.fixture
def parcel_area() -> AreaInput:
    """Two official parcels splitting the block down the middle."""
    lots = [
        LotIn("P1", "sg_ura_mp19", box(0, 0, 30, 40), far_max=2.8, zone_code="RESIDENTIAL"),
        LotIn("P2", "sg_ura_mp19", box(30, 0, 60, 40), far_max=2.8, zone_code="RESIDENTIAL"),
    ]
    return area([b(10, 10, 20, 25, 40.0, "t1"), b(40, 10, 50, 25, 40.0, "t2")], lots)
