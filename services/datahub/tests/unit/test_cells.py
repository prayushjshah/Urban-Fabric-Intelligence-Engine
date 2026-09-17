"""T009: grid cells (keys, bbox <-> cells, context band)."""

from __future__ import annotations

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pingala_datahub.cells import (
    CELL_DEG,
    Cell,
    bbox_to_cells,
    cell_bbox,
    cells_for_bbox,
    cells_for_geometry,
    context_band,
)
from shapely.geometry import Point, box

lons = st.floats(min_value=-179.9, max_value=179.9, allow_nan=False)
lats = st.floats(min_value=-84.9, max_value=84.9, allow_nan=False)


def test_key_round_trip_and_bbox() -> None:
    cell = Cell.containing(73.79, 19.997)
    assert cell.key == f"g5:{math.floor(19.997 / CELL_DEG)}:{math.floor(73.79 / CELL_DEG)}"
    assert Cell.from_key(cell.key) == cell
    min_lon, min_lat, max_lon, max_lat = cell_bbox(cell.key)
    assert min_lon <= 73.79 < max_lon and min_lat <= 19.997 < max_lat
    assert math.isclose(max_lon - min_lon, CELL_DEG) and math.isclose(max_lat - min_lat, CELL_DEG)


def test_negative_coordinates_and_bad_prefix() -> None:
    cell = Cell.containing(-43.2, -22.9)  # Rio de Janeiro
    assert cell.lat_idx < 0 and cell.lon_idx < 0
    assert Cell.from_key(cell.key) == cell
    with pytest.raises(ValueError, match="prefix"):
        Cell.from_key("h3:1:2")


@given(lon=lons, lat=lats)
def test_containing_cell_contains_point(lon: float, lat: float) -> None:
    cell = Cell.containing(lon, lat)
    min_lon, min_lat, max_lon, max_lat = cell.bbox
    assert min_lon - 1e-6 <= lon <= max_lon + 1e-6
    assert min_lat - 1e-6 <= lat <= max_lat + 1e-6


def test_bbox_to_cells_is_sorted_complete_and_deterministic() -> None:
    bbox = (73.785, 19.992, 73.797, 20.002)
    cells = bbox_to_cells(bbox)
    assert cells == sorted(cells) == cells_for_bbox(*bbox)
    union = box(*bbox)
    assert all(c.polygon.intersects(union) for c in cells)
    assert len({c.key for c in cells}) == len(cells)
    # every corner of the bbox is covered
    for lon, lat in [(bbox[0], bbox[1]), (bbox[2], bbox[3]), (bbox[0], bbox[3])]:
        assert Cell.containing(lon, lat) in cells


def test_cells_for_geometry_skips_cells_the_shape_does_not_touch() -> None:
    diagonal = Point(73.79, 19.99).buffer(0.0001).union(Point(73.8, 20.0).buffer(0.0001))
    exact = cells_for_geometry(diagonal)
    assert len(exact) < len(cells_for_bbox(*diagonal.bounds))


def test_context_band_adds_at_least_the_band_all_round() -> None:
    site = box(73.789, 19.996, 73.7905, 19.9975)  # about 2 ha in Nashik
    band = context_band(site, 300)
    minx, miny, _maxx, _maxy = band.bounds
    metres_per_deg_lat = 111_320.0
    metres_per_deg_lon = metres_per_deg_lat * math.cos(math.radians(19.997))
    assert (site.bounds[1] - miny) * metres_per_deg_lat >= 299
    assert (minx - 0) < site.bounds[0]
    assert (site.bounds[0] - minx) * metres_per_deg_lon >= 299
    assert band.contains(site)
    assert 4 <= len(cells_for_geometry(band)) <= 16
