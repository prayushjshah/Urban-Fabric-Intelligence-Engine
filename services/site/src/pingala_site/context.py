"""Site context (T065, offline part): adjacent roads and access points from what the designer gives.

This service makes no network calls. Surroundings from public data (streets, neighbours, trees)
arrive from M1 ingest later; until then context lists stay empty unless the designer supplies
adjacent roads, either as a line (in the site's CRS, or longitude/latitude when the site is placed
on the map) or simply as the side of the site the road runs along plus its width.

One access point is placed per road: the point on the boundary nearest to the middle of the road.
The widest road feeds the code-pack input ``road_width_m``.
"""

from __future__ import annotations

from typing import Any, Literal

from pingala_common.geometry import to_geojson
from pydantic import BaseModel, Field
from shapely.geometry import LineString, Point, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points

from pingala_site import georef
from pingala_site.georef import LocationBasis
from pingala_site.problems import invalid

RoadClass = Literal["arterial", "collector", "local", "lane", "pedestrian"]
Side = Literal["north", "south", "east", "west"]

#: A road further than this from the boundary is not "adjacent".
MAX_ROAD_DISTANCE_M = 50.0
SIDE_OVERHANG_M = 10.0


class RoadInput(BaseModel):
    width_m: float = Field(gt=0, le=200, description="Right-of-way width in metres")
    geometry: dict[str, Any] | None = Field(default=None, description="GeoJSON LineString")
    side: Side | None = None
    road_class: RoadClass | None = Field(default=None, alias="class")
    name: str | None = Field(default=None, max_length=200)
    width_estimated: bool = False

    model_config = {"populate_by_name": True}


def default_class(width_m: float) -> RoadClass:
    if width_m >= 24:
        return "arterial"
    if width_m >= 12:
        return "collector"
    if width_m >= 6:
        return "local"
    return "lane"


def _side_line(boundary: BaseGeometry, side: Side, width_m: float) -> LineString:
    minx, miny, maxx, maxy = boundary.bounds
    half, o = width_m / 2, SIDE_OVERHANG_M
    if side == "south":
        return LineString([(minx - o, miny - half), (maxx + o, miny - half)])
    if side == "north":
        return LineString([(minx - o, maxy + half), (maxx + o, maxy + half)])
    if side == "west":
        return LineString([(minx - half, miny - o), (minx - half, maxy + o)])
    return LineString([(maxx + half, miny - o), (maxx + half, maxy + o)])


def _road_line(
    road: RoadInput, index: int, boundary: BaseGeometry, crs: str, basis: LocationBasis
) -> LineString:
    if road.geometry is None:
        if road.side is None:
            raise invalid(
                f"Road {index + 1} needs either a line on the map or the side of the site it runs "
                "along (north, south, east or west)."
            )
        return _side_line(boundary, road.side, road.width_m)
    try:
        line = shape(road.geometry)
    except (AttributeError, KeyError, TypeError, ValueError, IndexError) as exc:
        raise invalid(f"Road {index + 1} isn't a valid line. Draw it again.", str(exc)) from exc
    if not isinstance(line, LineString) or line.is_empty or line.length == 0:
        raise invalid(f"Road {index + 1} must be a single line. Draw it again.")
    minx, miny, maxx, maxy = line.bounds
    lonlat = all(abs(v) <= 180 for v in (minx, maxx)) and all(abs(v) <= 90 for v in (miny, maxy))
    if lonlat and basis != "unknown":
        move = georef.point_transformer("EPSG:4326", crs)
        line = LineString([move(x, y) for x, y in line.coords])
    distance = line.distance(boundary)
    if distance > MAX_ROAD_DISTANCE_M:
        raise invalid(
            f"Road {index + 1} is {distance:,.0f} m away from the site. Add only roads that run "
            "along the site boundary."
        )
    return line


def build_context(
    boundary: BaseGeometry,
    crs: str,
    basis: LocationBasis,
    roads: list[RoadInput] | None = None,
) -> dict[str, Any]:
    adjacent: list[dict[str, Any]] = []
    access: list[dict[str, Any]] = []
    for index, road in enumerate(roads or []):
        line = _road_line(road, index, boundary, crs, basis)
        record: dict[str, Any] = {
            "geometry": to_geojson(line, ndigits=3),
            "width_m": round(float(road.width_m), 2),
            "width_estimated": road.width_estimated,
            "class": road.road_class or default_class(road.width_m),
        }
        if road.name:
            record["name"] = road.name
        adjacent.append(record)
        gate: Point = nearest_points(boundary.boundary, line.interpolate(0.5, normalized=True))[0]
        access.append(to_geojson(gate, ndigits=3))
    return {
        "adjacent_roads": adjacent,
        "access_points": access,
        "neighbours": [],
        "trees": [],
        "easements": [],
    }


def widest_road_m(context: dict[str, Any]) -> float | None:
    widths = [float(r["width_m"]) for r in context.get("adjacent_roads", [])]
    return max(widths) if widths else None
