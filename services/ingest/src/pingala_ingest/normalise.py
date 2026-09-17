"""Normalise raw OSM (Overpass JSON) into projected, analysis-ready layers (M1).

Everything is projected to the local UTM zone (metres). Every modelled value carries a flag and a
``*_source`` string so estimates stay visible downstream (constitution III).

Street right-of-way width (``width_m``, metres)
    1. ``width`` tag = carriageway width (how it is mapped in practice, e.g. Barcelona), plus
       footpaths from ``sidewalk`` (both/separate -> 2 sides, left/right -> 1, no -> 0) at the
       class's footpath width. Not estimated when the sidewalk situation is tagged or the class
       has no footpaths; otherwise footpaths are assumed and the width is flagged estimated.
    2. ``lanes`` tag -> lanes x 3.25 m carriageway + footpaths as above (always estimated).
    3. Class default right-of-way (``STREET_CLASS_DEFAULT_ROW_M``; estimated).
    Refinement: where sidewalks are mapped as separate ``footway=sidewalk`` ways (common in
    European cities) and the street has no ``sidewalk`` tag, the right-of-way is measured from the
    street centreline to those sidewalks (plus half the sidewalk width, 2 m unless tagged), and
    replaces 1-3 when wider. Flagged estimated (``geometry:separate_sidewalks``).

Building height (``height_m``)
    1. ``height`` / ``building:height`` tag (measured).
    2. ``building:levels`` x 3.2 m (floors are recorded; not flagged estimated).
    3. Estimated: small ancillary classes (sheds, garages, kiosks...) use their class default;
       otherwise the median storey count of the tile's tagged buildings when at least
       ``TILE_MEDIAN_MIN_TAGGED`` exist AND they are at least ``TILE_MEDIAN_MIN_SHARE`` of all
       buildings (a handful of tagged sheds must not set a whole district's height), else the
       class default (``BUILDING_CLASS_DEFAULT_LEVELS``).

Streets used for analysis and blocks are public carriageways and pedestrian streets. Footways,
paths, steps, cycleways, platforms, corridors, driveways/parking aisles and tunnels are kept for
display only (they would cut blocks through courtyards and sidewalks).

Blocks = tile minus the union of analysis streets buffered by half their width. Blocks touching the
tile edge are flagged ``edge`` (they are cut by the tile, not by streets); traffic islands and
medians are flagged ``sliver``.
"""

from __future__ import annotations

import math
import re
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import shapely
from pyproj import Transformer
from shapely.geometry import (
    LineString,
    Point,
    Polygon,
    mapping,
)
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize

from pingala_ingest.adapters.base import Tile

STOREY_HEIGHT_M = 3.2
LANE_WIDTH_M = 3.25
TILE_MEDIAN_MIN_TAGGED = 5
TILE_MEDIAN_MIN_SHARE = 0.10
SIDEWALK_SEARCH_M = 20.0
SIDEWALK_MIN_COVER = 0.4
SIDEWALK_DEFAULT_WIDTH_M = 2.0
MAX_ROW_M = 60.0
MIN_BUILDING_AREA_M2 = 2.0
MIN_BLOCK_AREA_M2 = 50.0
#: Remainders narrower than this (2 x area / perimeter) or smaller than ``SLIVER_AREA_M2`` are
#: traffic islands or medians between carriageways, not blocks.
SLIVER_MEAN_WIDTH_M = 4.0
SLIVER_AREA_M2 = 200.0
EDGE_TOLERANCE_M = 0.5
COORD_DECIMALS = 2

#: Right-of-way (carriageway + footpaths) when neither width nor lanes are tagged.
STREET_CLASS_DEFAULT_ROW_M: dict[str, float] = {
    "motorway": 30.0,
    "trunk": 24.0,
    "primary": 20.0,
    "secondary": 16.0,
    "tertiary": 12.0,
    "unclassified": 8.0,
    "residential": 8.0,
    "road": 8.0,
    "living_street": 5.0,
    "pedestrian": 6.0,
    "service": 5.0,
    "track": 4.0,
    "busway": 8.0,
    "footway": 2.5,
    "path": 2.0,
    "steps": 2.0,
    "cycleway": 2.5,
    "bridleway": 2.5,
    "corridor": 2.0,
    "platform": 3.0,
}
#: Width of ONE footpath added to tagged carriageways, per class (0 = no footpaths expected).
STREET_CLASS_FOOTPATH_M: dict[str, float] = {
    "trunk": 2.5,
    "primary": 2.5,
    "secondary": 2.5,
    "tertiary": 2.0,
    "unclassified": 1.5,
    "residential": 1.5,
    "road": 1.5,
    "busway": 2.0,
}
ANALYSIS_STREET_CLASSES = frozenset(
    {
        "motorway",
        "trunk",
        "primary",
        "secondary",
        "tertiary",
        "unclassified",
        "residential",
        "road",
        "living_street",
        "pedestrian",
        "service",
        "busway",
    }
)
EXCLUDED_HIGHWAY_VALUES = frozenset(
    {"proposed", "construction", "abandoned", "disused", "razed", "elevator", "bus_stop"}
)
EXCLUDED_SERVICE_VALUES = frozenset(
    {"driveway", "parking_aisle", "drive-through", "emergency_access"}
)

BUILDING_CLASS_DEFAULT_LEVELS: dict[str, float] = {
    "house": 2,
    "detached": 2,
    "semidetached_house": 2,
    "terrace": 2,
    "bungalow": 1,
    "residential": 3,
    "apartments": 5,
    "commercial": 4,
    "retail": 3,
    "office": 5,
    "hotel": 5,
    "industrial": 2,
    "warehouse": 2,
    "school": 3,
    "college": 3,
    "university": 4,
    "hospital": 4,
    "public": 3,
    "civic": 3,
    "government": 3,
    "church": 3,
    "cathedral": 5,
    "temple": 2,
    "mosque": 3,
    "yes": 3,
}
#: Ancillary structures: always the class default (a tile median would overstate them).
ANCILLARY_CLASS_LEVELS: dict[str, float] = {
    "garage": 1,
    "garages": 1,
    "shed": 1,
    "hut": 1,
    "roof": 1,
    "carport": 1,
    "kiosk": 1,
    "toilets": 1,
    "ruins": 1,
    "container": 1,
    "shelter": 1,
    "service": 1,
    "transformer_tower": 1,
}
DEFAULT_LEVELS = 3.0

OPEN_SPACE_TAGS: dict[str, frozenset[str]] = {
    "leisure": frozenset(
        {
            "park",
            "garden",
            "playground",
            "pitch",
            "common",
            "recreation_ground",
            "nature_reserve",
            "dog_park",
            "sports_centre",
        }
    ),
    "landuse": frozenset(
        {"grass", "recreation_ground", "village_green", "forest", "meadow", "cemetery"}
    ),
    "natural": frozenset({"wood", "scrub", "grassland", "heath", "water"}),
    "place": frozenset({"square"}),
}
POI_KEYS = ("amenity", "shop", "tourism", "historic")


# ---------------------------------------------------------------------------------------------
# Tag parsing


_NUMBER = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def parse_length_m(value: str | None) -> float | None:
    """Parse OSM length values: ``"12"``, ``"12 m"``, ``"12,5"``, ``"40'"``, ``"40 ft"``,
    ``"12'6\\""``, ``"12;15"`` (first value). Returns metres or ``None`` when unusable."""
    if not value:
        return None
    text = value.strip().lower().split(";")[0]
    feet_inches = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*'\s*(?:(\d+(?:\.\d+)?)\s*\")?\s*", text)
    if feet_inches:
        metres = float(feet_inches.group(1)) * 0.3048
        if feet_inches.group(2):
            metres += float(feet_inches.group(2)) * 0.0254
    else:
        m = _NUMBER.search(text)
        if not m:
            return None
        number = float(m.group(0).replace(",", "."))
        unit = text[m.end() :].strip()
        if unit in ("", "m", "meter", "meters", "metre", "metres"):
            metres = number
        elif unit in ("ft", "feet", "foot"):
            metres = number * 0.3048
        elif unit in ("cm",):
            metres = number / 100
        else:
            return None
    if not math.isfinite(metres) or metres <= 0 or metres > 1000:
        return None
    return round(metres, 3)


def parse_levels(value: str | None) -> float | None:
    if not value:
        return None
    m = _NUMBER.search(value.split(";")[0])
    if not m:
        return None
    levels = float(m.group(0).replace(",", "."))
    return levels if 0 < levels <= 200 else None


def parse_int(value: str | None) -> int | None:
    levels = parse_levels(value)
    return round(levels) if levels is not None else None


@dataclass(frozen=True, slots=True)
class WidthEstimate:
    width_m: float
    estimated: bool
    source: str


def estimate_street_width(tags: Mapping[str, str]) -> WidthEstimate:
    """Right-of-way width from OSM tags (see module docstring for the rules)."""
    cls = str(tags.get("highway", "road")).removesuffix("_link")
    footpath = STREET_CLASS_FOOTPATH_M.get(cls, 0.0)
    sidewalk = tags.get("sidewalk") or tags.get("sidewalk:both")
    if sidewalk is None and ("sidewalk:left" in tags or "sidewalk:right" in tags):
        sides = sum(
            1 for k in ("sidewalk:left", "sidewalk:right") if tags.get(k) in ("yes", "separate")
        )
        footpaths, footpaths_known = sides * max(footpath, 1.5), True
    elif sidewalk in ("both", "separate", "yes"):
        footpaths, footpaths_known = 2 * max(footpath, 1.5), True
    elif sidewalk in ("left", "right"):
        footpaths, footpaths_known = max(footpath, 1.5), True
    elif sidewalk in ("no", "none"):
        footpaths, footpaths_known = 0.0, True
    else:
        footpaths, footpaths_known = 2 * footpath, footpath == 0.0

    carriageway = parse_length_m(tags.get("width")) or parse_length_m(tags.get("width:carriageway"))
    if carriageway is not None and carriageway >= 1.0:
        return WidthEstimate(
            round(carriageway + footpaths, 2),
            not footpaths_known,
            "tag:width" + ("" if footpaths_known else "+assumed_footpaths"),
        )
    lanes = parse_levels(tags.get("lanes"))
    if lanes is not None and lanes <= 16:
        return WidthEstimate(
            round(lanes * LANE_WIDTH_M + footpaths, 2), True, "tag:lanes x 3.25 m + footpaths"
        )
    default = STREET_CLASS_DEFAULT_ROW_M.get(cls, 8.0)
    return WidthEstimate(default, True, f"estimate:class_default:{cls}")


def is_analysis_street(tags: Mapping[str, str]) -> bool:
    hw = str(tags.get("highway", ""))
    cls = hw.removesuffix("_link")
    if cls not in ANALYSIS_STREET_CLASSES or tags.get("area") == "yes":
        return False
    if tags.get("tunnel") not in (None, "no"):
        return False
    return not (cls == "service" and tags.get("service") in EXCLUDED_SERVICE_VALUES)


@dataclass(frozen=True, slots=True)
class HeightEstimate:
    height_m: float
    floors: int | None
    estimated: bool
    source: str


def tagged_levels(tags: Mapping[str, str]) -> float | None:
    """Storeys implied by tags (levels, or height / 3.2 m), used for the tile median."""
    levels = parse_levels(tags.get("building:levels"))
    if levels is not None:
        return levels
    height = parse_length_m(tags.get("height")) or parse_length_m(tags.get("building:height"))
    return height / STOREY_HEIGHT_M if height is not None else None


def estimate_building_height(
    tags: Mapping[str, str], tile_median_levels: float | None = None
) -> HeightEstimate:
    levels_tag = parse_levels(tags.get("building:levels"))
    floors = max(1, round(levels_tag)) if levels_tag is not None else None
    height = parse_length_m(tags.get("height")) or parse_length_m(tags.get("building:height"))
    if height is not None and height >= 2.0:
        return HeightEstimate(height, floors, False, "tag:height")
    if levels_tag is not None:
        return HeightEstimate(
            round(max(1.0, levels_tag) * STOREY_HEIGHT_M, 2), floors, False, "tag:building:levels"
        )
    cls = str(tags.get("building", "yes"))
    if cls in ANCILLARY_CLASS_LEVELS:
        levels = ANCILLARY_CLASS_LEVELS[cls]
        return HeightEstimate(
            round(levels * STOREY_HEIGHT_M, 2), None, True, f"estimate:class_default:{cls}"
        )
    if tile_median_levels is not None:
        return HeightEstimate(
            round(tile_median_levels * STOREY_HEIGHT_M, 2), None, True, "estimate:tile_median"
        )
    levels = BUILDING_CLASS_DEFAULT_LEVELS.get(cls, DEFAULT_LEVELS)
    return HeightEstimate(
        round(levels * STOREY_HEIGHT_M, 2), None, True, f"estimate:class_default:{cls}"
    )


# ---------------------------------------------------------------------------------------------
# Projection


def utm_epsg(lon: float, lat: float) -> int:
    zone = min(60, max(1, math.floor((lon + 180.0) / 6.0) + 1))
    return (32600 if lat >= 0 else 32700) + zone


class Projector:
    def __init__(self, epsg: int) -> None:
        self.epsg = epsg
        self.crs = f"EPSG:{epsg}"
        self._fwd = Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)
        self._inv = Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True)

    def xy(self, lonlat: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
        if not lonlat:
            return []
        xs, ys = self._fwd.transform([p[0] for p in lonlat], [p[1] for p in lonlat])
        return list(zip(xs, ys, strict=True))

    def geometry(self, geom: BaseGeometry, inverse: bool = False) -> BaseGeometry:
        tr = self._inv if inverse else self._fwd

        def fn(coords: Any) -> Any:
            x, y = tr.transform(coords[:, 0], coords[:, 1])
            coords[:, 0], coords[:, 1] = x, y
            return coords

        return shapely.transform(geom, fn)


def _latlon(points: Iterable[Mapping[str, float] | None]) -> list[tuple[float, float]]:
    return [(p["lon"], p["lat"]) for p in points if p]


# ---------------------------------------------------------------------------------------------
# Layers


@dataclass(slots=True)
class StreetFeature:
    geometry: LineString
    street_class: str
    width_m: float
    width_estimated: bool
    width_source: str
    analysis: bool
    osm_id: int
    name: str | None = None
    lanes: int | None = None
    oneway: bool = False


@dataclass(slots=True)
class BuildingFeature:
    footprint: Polygon
    height_m: float
    height_estimated: bool
    height_source: str
    floors: int | None
    use: str
    osm_id: str


@dataclass(slots=True)
class AreaFeature:
    geometry: Polygon
    kind: str
    osm_id: str


@dataclass(slots=True)
class PointFeature:
    geometry: BaseGeometry  # Point (trees, POIs) or LineString (tree rows)
    kind: str
    osm_id: str
    name: str | None = None


@dataclass(slots=True)
class BlockFeature:
    geometry: Polygon
    edge: bool
    sliver: bool = False

    @property
    def area_m2(self) -> float:
        return float(self.geometry.area)


@dataclass(slots=True)
class NormalisedLayers:
    tile: Tile
    crs: str
    tile_local: Polygon
    streets: list[StreetFeature] = field(default_factory=list)
    buildings: list[BuildingFeature] = field(default_factory=list)
    blocks: list[BlockFeature] = field(default_factory=list)
    open_space: list[AreaFeature] = field(default_factory=list)
    land_use: list[AreaFeature] = field(default_factory=list)
    trees: list[PointFeature] = field(default_factory=list)
    pois: list[PointFeature] = field(default_factory=list)
    repairs: int = 0

    @property
    def area_ha(self) -> float:
        return float(self.tile_local.area / 10_000)

    def coverage(self) -> dict[str, Any]:
        """Height and width coverage statistics (share of buildings by count and by area)."""
        n = len(self.buildings)
        area = sum(b.footprint.area for b in self.buildings)
        measured = [b for b in self.buildings if not b.height_estimated]
        sources: dict[str, int] = {}
        for b in self.buildings:
            src = b.height_source
            if src.startswith("estimate:class_default"):
                src = "estimate:class_default"
            sources[src] = sources.get(src, 0) + 1
        analysis = [s for s in self.streets if s.analysis]
        length = sum(s.geometry.length for s in analysis)
        width_measured = sum(s.geometry.length for s in analysis if not s.width_estimated)
        return {
            "buildings": n,
            "height_pct": round(len(measured) / n, 4) if n else 0.0,
            "height_area_pct": round(sum(b.footprint.area for b in measured) / area, 4)
            if area
            else 0.0,
            "height_sources": dict(sorted(sources.items())),
            "streets": len(analysis),
            "street_length_m": round(length, 1),
            "width_measured_length_pct": round(width_measured / length, 4) if length else 0.0,
        }


def _valid_polygons(geom: BaseGeometry, min_area: float = 0.0) -> list[Polygon]:
    """Repair invalid polygons (make_valid) and return polygonal parts above ``min_area``."""
    if geom.is_empty:
        return []
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    parts: list[Polygon] = []
    stack = [geom]
    while stack:
        g = stack.pop()
        if isinstance(g, Polygon):
            if g.area > min_area:
                parts.append(g if g.is_valid else g.buffer(0))
        elif hasattr(g, "geoms"):
            stack.extend(g.geoms)
    return sorted(parts, key=lambda p: (-p.area, p.bounds))


def _way_polygon(el: Mapping[str, Any], proj: Projector) -> BaseGeometry | None:
    pts = _latlon(el.get("geometry") or [])
    if len(pts) < 4 or pts[0] != pts[-1]:
        return None
    return Polygon(proj.xy(pts))


def _relation_polygon(el: Mapping[str, Any], proj: Projector) -> BaseGeometry | None:
    outer: list[LineString] = []
    inner: list[LineString] = []
    for member in el.get("members", []):
        if member.get("type") != "way":
            continue
        pts = _latlon(member.get("geometry") or [])
        if len(pts) < 2:
            continue
        line = LineString(proj.xy(pts))
        (inner if member.get("role") == "inner" else outer).append(line)
    if not outer:
        return None
    outer_polys = list(polygonize(shapely.union_all(outer)))
    if not outer_polys:
        return None
    result: BaseGeometry = shapely.union_all(outer_polys)
    if inner:
        inner_polys = list(polygonize(shapely.union_all(inner)))
        if inner_polys:
            result = result.difference(shapely.union_all(inner_polys))
    return result


def _area_geometry(el: Mapping[str, Any], proj: Projector) -> BaseGeometry | None:
    if el["type"] == "way":
        return _way_polygon(el, proj)
    if el["type"] == "relation":
        return _relation_polygon(el, proj)
    return None


def _osm_ref(el: Mapping[str, Any]) -> str:
    return f"{el['type'][0]}{el['id']}"


def _open_space_kind(tags: Mapping[str, str]) -> str | None:
    for key, values in OPEN_SPACE_TAGS.items():
        if tags.get(key) in values:
            return f"{key}={tags[key]}"
    if tags.get("highway") == "pedestrian" and tags.get("area") == "yes":
        return "plaza"
    return None


def normalise(payload: Mapping[str, Any], tile: Tile) -> NormalisedLayers:
    """Build projected layers from merged Overpass JSON for ``tile``."""
    proj = Projector(utm_epsg(*tile.centre))
    tile_local = Polygon(
        proj.xy(
            [
                (tile.min_lon, tile.min_lat),
                (tile.max_lon, tile.min_lat),
                (tile.max_lon, tile.max_lat),
                (tile.min_lon, tile.max_lat),
            ]
        )
    )
    layers = NormalisedLayers(tile=tile, crs=proj.crs, tile_local=tile_local)
    near = tile_local.buffer(50.0)
    elements = sorted(payload.get("elements", []), key=lambda e: (e["type"], int(e["id"])))
    sidewalks: list[tuple[LineString, float | None, Mapping[str, str]]] = []
    street_tags: dict[int, Mapping[str, str]] = {}

    # Tile median storeys from tagged buildings (used for untagged, non-ancillary buildings).
    tagged = [
        lv
        for el in elements
        if "building" in el.get("tags", {}) and el["type"] in ("way", "relation")
        for lv in [tagged_levels(el["tags"])]
        if lv is not None
    ]
    median_levels = None
    n_buildings = sum(
        1 for el in elements if "building" in el.get("tags", {}) and el["type"] != "node"
    )
    enough = len(tagged) >= TILE_MEDIAN_MIN_TAGGED
    if enough and len(tagged) >= TILE_MEDIAN_MIN_SHARE * n_buildings:
        median_levels = max(1.0, round(statistics.median(tagged)))

    for el in elements:
        tags: dict[str, str] = el.get("tags", {})
        if not tags:
            continue
        etype = el["type"]

        highway = tags.get("highway")
        if etype == "way" and highway and highway not in EXCLUDED_HIGHWAY_VALUES:
            pts = _latlon(el.get("geometry") or [])
            if highway == "footway" and tags.get("footway") == "sidewalk" and len(pts) >= 2:
                sidewalks.append(
                    (LineString(proj.xy(pts)), parse_length_m(tags.get("width")), tags)
                )
            if tags.get("area") == "yes":
                kind = _open_space_kind(tags)
                geom = _way_polygon(el, proj)
                if kind and geom is not None:
                    for part in _valid_polygons(geom, 1.0):
                        layers.open_space.append(AreaFeature(part, kind, _osm_ref(el)))
            elif len(pts) >= 2:
                line = LineString(proj.xy(pts))
                if line.length > 0 and line.intersects(near):
                    w = estimate_street_width(tags)
                    layers.streets.append(
                        StreetFeature(
                            geometry=line,
                            street_class=highway,
                            width_m=w.width_m,
                            width_estimated=w.estimated,
                            width_source=w.source,
                            analysis=is_analysis_street(tags),
                            osm_id=int(el["id"]),
                            name=tags.get("name"),
                            lanes=parse_int(tags.get("lanes")),
                            oneway=tags.get("oneway") in ("yes", "1", "-1", "true"),
                        )
                    )
                    street_tags[int(el["id"])] = tags

        building = tags.get("building")
        if building and building != "no" and etype in ("way", "relation"):
            geom = _area_geometry(el, proj)
            if geom is not None:
                parts = _valid_polygons(geom, MIN_BUILDING_AREA_M2)
                layers.repairs += int(not geom.is_valid)
                h = estimate_building_height(tags, median_levels)
                for i, part in enumerate(parts):
                    if not part.intersects(tile_local):
                        continue
                    ref = _osm_ref(el) + (f"#{i}" if len(parts) > 1 else "")
                    layers.buildings.append(
                        BuildingFeature(
                            part, h.height_m, h.estimated, h.source, h.floors, building, ref
                        )
                    )

        if etype in ("way", "relation") and not building and not highway:
            kind = _open_space_kind(tags)
            landuse = tags.get("landuse")
            if kind or landuse:
                geom = _area_geometry(el, proj)
                if geom is not None:
                    for part in _valid_polygons(geom, 1.0):
                        clipped = part.intersection(tile_local)
                        for piece in _valid_polygons(clipped, 1.0):
                            if kind:
                                layers.open_space.append(AreaFeature(piece, kind, _osm_ref(el)))
                            if landuse:
                                layers.land_use.append(AreaFeature(piece, landuse, _osm_ref(el)))

        if etype == "node":
            (x, y) = proj.xy([(el["lon"], el["lat"])])[0]
            point = Point(x, y)
            if not tile_local.contains(point):
                continue
            if tags.get("natural") == "tree":
                layers.trees.append(PointFeature(point, "tree", _osm_ref(el)))
            for key in POI_KEYS:
                if key in tags:
                    layers.pois.append(
                        PointFeature(point, f"{key}={tags[key]}", _osm_ref(el), tags.get("name"))
                    )
                    break
        elif etype == "way" and tags.get("natural") == "tree_row":
            pts = _latlon(el.get("geometry") or [])
            if len(pts) >= 2:
                layers.trees.append(
                    PointFeature(LineString(proj.xy(pts)), "tree_row", _osm_ref(el))
                )
        elif etype == "way" and "amenity" in tags and not building:
            geom = _way_polygon(el, proj)
            if geom is not None and geom.is_valid and tile_local.contains(geom.centroid):
                layers.pois.append(
                    PointFeature(
                        geom.centroid, f"amenity={tags['amenity']}", _osm_ref(el), tags.get("name")
                    )
                )

    refine_widths_from_sidewalks(layers.streets, street_tags, sidewalks)
    layers.blocks = build_blocks(layers.streets, tile_local)
    return layers


def _side_edge_m(
    street: LineString,
    side: int,
    tree: shapely.STRtree,
    sidewalks: Sequence[tuple[LineString, float | None, Mapping[str, str]]],
) -> float | None:
    """Distance from the centreline to the outer edge of a separately mapped sidewalk on one side
    (``side`` +1 = left, -1 = right), or ``None`` when that side has no sidewalk along it."""
    zone = street.buffer(side * SIDEWALK_SEARCH_M, single_sided=True)
    distances: list[float] = []
    covered = 0.0
    for idx in tree.query(zone, predicate="intersects"):
        line, width, _ = sidewalks[int(idx)]
        piece = line.intersection(zone)
        if piece.is_empty or piece.length <= 0:
            continue
        covered += piece.length
        n = max(2, int(piece.length // 5) + 1)
        half = (width or SIDEWALK_DEFAULT_WIDTH_M) / 2.0
        for i in range(n):
            pt = piece.interpolate(i / (n - 1), normalized=True)
            distances.append(street.distance(pt) + half)
    if not distances or covered < SIDEWALK_MIN_COVER * street.length:
        return None
    return float(statistics.median(distances))


def refine_widths_from_sidewalks(
    streets: list[StreetFeature],
    street_tags: Mapping[int, Mapping[str, str]],
    sidewalks: Sequence[tuple[LineString, float | None, Mapping[str, str]]],
) -> int:
    """Measure right-of-way from separately mapped sidewalks (see module docstring). Returns the
    number of streets refined."""
    if not sidewalks:
        return 0
    tree = shapely.STRtree([s[0] for s in sidewalks])
    refined = 0
    for i, s in enumerate(streets):
        tags = street_tags.get(s.osm_id, {})
        if not s.analysis or tags.get("sidewalk") not in (None, "separate"):
            continue
        if s.geometry.length < 5.0:
            continue
        left = _side_edge_m(s.geometry, 1, tree, sidewalks)
        right = _side_edge_m(s.geometry, -1, tree, sidewalks)
        if left is None and right is None:
            continue
        row = (left or right or 0.0) + (right or left or 0.0)
        if s.width_m < row <= MAX_ROW_M:
            streets[i] = StreetFeature(
                s.geometry,
                s.street_class,
                round(row, 2),
                True,
                "geometry:separate_sidewalks",
                s.analysis,
                s.osm_id,
                s.name,
                s.lanes,
                s.oneway,
            )
            refined += 1
    return refined


def build_blocks(streets: Sequence[StreetFeature], tile_local: Polygon) -> list[BlockFeature]:
    """Tile minus analysis streets buffered by half their right-of-way width."""
    buffers = [
        s.geometry.buffer(s.width_m / 2.0, quad_segs=4)
        for s in streets
        if s.analysis and s.width_m > 0
    ]
    if not buffers:
        return [BlockFeature(tile_local, True)]
    remainder = tile_local.difference(shapely.union_all(buffers))
    boundary = tile_local.exterior
    blocks = []
    for part in _valid_polygons(remainder, MIN_BLOCK_AREA_M2):
        edge = part.distance(boundary) <= EDGE_TOLERANCE_M
        mean_width = 2.0 * part.area / part.exterior.length
        sliver = part.area < SLIVER_AREA_M2 or mean_width < SLIVER_MEAN_WIDTH_M
        blocks.append(BlockFeature(part, edge, sliver))
    return blocks


# ---------------------------------------------------------------------------------------------
# Serialisation (local metres, rounded to 1 cm)


def _round_geojson(g: dict[str, Any]) -> dict[str, Any]:
    def rnd(c: Any) -> Any:
        if isinstance(c, list | tuple) and c and isinstance(c[0], int | float):
            return [round(float(v), COORD_DECIMALS) for v in c]
        return [rnd(x) for x in c]

    return {"type": g["type"], "coordinates": rnd(g["coordinates"])}


def layers_to_json(layers: NormalisedLayers) -> dict[str, Any]:
    """Serialisable layer bundle (local CRS). Not a UPS object: an internal M1->M2 artefact."""

    def geo(g: BaseGeometry) -> dict[str, Any]:
        return _round_geojson(mapping(g))

    return {
        "format": "pingala-layers/0.1",
        "tile_key": layers.tile.key,
        "bbox_wgs84": list(layers.tile.bbox),
        "crs": layers.crs,
        "tile": geo(layers.tile_local),
        "area_ha": round(layers.area_ha, 4),
        "streets": [
            {
                "geometry": geo(s.geometry),
                "class": s.street_class,
                "width_m": s.width_m,
                "width_estimated": s.width_estimated,
                "width_source": s.width_source,
                "analysis": s.analysis,
                "osm_id": s.osm_id,
                "name": s.name,
                "lanes": s.lanes,
                "oneway": s.oneway,
            }
            for s in layers.streets
        ],
        "buildings": [
            {
                "geometry": geo(b.footprint),
                "height_m": b.height_m,
                "height_estimated": b.height_estimated,
                "height_source": b.height_source,
                "floors": b.floors,
                "use": b.use,
                "osm_id": b.osm_id,
            }
            for b in layers.buildings
        ],
        "blocks": [
            {
                "geometry": geo(b.geometry),
                "edge": b.edge,
                "sliver": b.sliver,
                "area_m2": round(b.area_m2, 1),
            }
            for b in layers.blocks
        ],
        "open_space": [
            {"geometry": geo(a.geometry), "kind": a.kind, "osm_id": a.osm_id}
            for a in layers.open_space
        ],
        "land_use": [
            {"geometry": geo(a.geometry), "kind": a.kind, "osm_id": a.osm_id}
            for a in layers.land_use
        ],
        "trees": [{"geometry": geo(t.geometry), "kind": t.kind} for t in layers.trees],
        "pois": [
            {"geometry": geo(p.geometry), "kind": p.kind, "name": p.name} for p in layers.pois
        ],
        "coverage": layers.coverage(),
        "repairs": layers.repairs,
    }
