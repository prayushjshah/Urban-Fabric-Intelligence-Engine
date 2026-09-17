"""Hand-computable geometry fixtures for form metric tests.

GRID: a 3x3 grid of 100 m x 100 m blocks separated by 10 m streets.
  - Street centrelines at x in {0, 110, 220, 330} (vertical) and y in the same set (horizontal),
    each 330 m long; 10 m wide.
  - Blocks: [5 + 110 i, 105 + 110 i] x [5 + 110 j, 105 + 110 j]  (area 10 000 m2 each).
  - One 80 m x 80 m building centred in each block (10 m set back from the block edge, 15 m from
    the street centreline). Floors by column i: 3, 4, 5 at 3 m/floor -> heights 9, 12, 15 m.
  - Tile: [-5, 335]^2 = 340 m x 340 m = 115 600 m2.
  - Open space: one 40 m x 40 m square = 1 600 m2.
"""

from __future__ import annotations

import math

from pingala_analysis import AnalysisContext, Building, Street
from pingala_schema.factories import fid
from shapely.geometry import LineString, Polygon, box

GRID_LINES = (0.0, 110.0, 220.0, 330.0)
GRID_TILE_AREA = 340.0 * 340.0
GRID_FLOORS_BY_COLUMN = (3, 4, 5)
GRID_SUBJECT = fid("test:grid")


def grid_streets(width: float = 10.0, estimated: bool = False) -> list[Street]:
    streets = []
    for c in GRID_LINES:
        streets.append(Street(LineString([(c, 0), (c, 330)]), width, estimated, "local"))
        streets.append(Street(LineString([(0, c), (330, c)]), width, estimated, "local"))
    return streets


def grid_blocks() -> list[Polygon]:
    return [
        box(5 + 110 * i, 5 + 110 * j, 105 + 110 * i, 105 + 110 * j)
        for i in range(3)
        for j in range(3)
    ]


def grid_buildings(height_estimated: bool = False, with_floors: bool = True) -> list[Building]:
    out = []
    for i in range(3):
        for j in range(3):
            floors = GRID_FLOORS_BY_COLUMN[i]
            out.append(
                Building(
                    footprint=box(15 + 110 * i, 15 + 110 * j, 95 + 110 * i, 95 + 110 * j),
                    height_m=3.0 * floors,
                    height_estimated=height_estimated,
                    floors=floors if with_floors else None,
                )
            )
    return out


def grid_context(**building_kwargs: bool) -> AnalysisContext:
    return AnalysisContext(
        subject_id=GRID_SUBJECT,
        tile=box(-5, -5, 335, 335),
        crs="EPSG:32643",
        streets=tuple(grid_streets()),
        blocks=tuple(grid_blocks()),
        buildings=tuple(grid_buildings(**building_kwargs)),
        open_space=(box(20, 120, 60, 160),),
    )


# L-shaped block: 60 x 20 arm + 20 x 40 arm. Area 2000 m2, perimeter 240 m.
L_BLOCK = Polygon([(0, 0), (60, 0), (60, 20), (20, 20), (20, 60), (0, 60)])


def radial_streets(n_spokes: int, length: float = 100.0) -> list[LineString]:
    """``n_spokes`` spokes from the origin at bearings 0, 360/n, ... degrees."""
    lines = []
    for k in range(n_spokes):
        theta = math.radians(k * 360.0 / n_spokes)
        lines.append(LineString([(0, 0), (length * math.sin(theta), length * math.cos(theta))]))
    return lines
