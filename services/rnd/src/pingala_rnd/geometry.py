"""Site cutting and context geometry (local UTM metres; deterministic given a seeded RNG).

- :func:`cut_site`: a 2-15 ha development site cut from a collected area, either assembled from
  whole street blocks (``blocks``: the kind of site a redevelopment scheme gets) or a drawn
  parcel (``parcel``: a rotated, slightly irregular quadrilateral; ``lshape``).
- :func:`site_roads` / :func:`site_neighbours`: the SiteContext ``adjacent_roads`` and
  ``neighbours`` from the area's layers, the same way ``pingala_site.localdata`` fills them from
  the Data Hub (streets along the boundary, closest first; buildings within the surroundings).
- :func:`region_metrics`: Urban OpenGen's six conditioning metrics (coverage, green, street,
  mean height, FAR with 3 m floors, equivalent building side 4A/P), computed on vectors instead
  of rasters (``services/opengen`` needs torch-free raster tooling that is not in this env).
- :func:`street_stubs` / :func:`street_continuity`: context streets that reach the site edge and
  whether the design's network carries them on (vector version of
  ``pingala_opengen.metrics.street_continuity``).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box, mapping
from shapely.geometry.base import BaseGeometry

from pingala_rnd.areas import Area

MIN_HA = 2.0
MAX_HA = 15.0
RING_M = 60.0
#: the site keeps at least this much of the area around it (context ring may be clipped beyond)
EDGE_MARGIN_M = 30.0
ROAD_SEARCH_M = 20.0
MIN_ROAD_LENGTH_M = 10.0
MAX_ROADS = 8
MAX_NEIGHBOURS = 300
STUB_MERGE_M = 12.0
CONTINUE_M = 15.0
OPENGEN_FLOOR_M = 3.0
#: corpus SDs of the six metrics (Urban OpenGen ``fit_error`` defaults)
METRIC_SCALE = {
    "coverage": 0.2246,
    "green": 0.2550,
    "street": 0.0842,
    "height_m": 5.740,
    "far": 0.9652,
    "bsize_m": 21.53,
}
REGION_METRICS = tuple(METRIC_SCALE)
ROAD_CLASSES = {
    "motorway": "arterial",
    "trunk": "arterial",
    "primary": "arterial",
    "secondary": "collector",
    "tertiary": "collector",
    "unclassified": "local",
    "residential": "local",
    "road": "local",
    "busway": "collector",
    "living_street": "lane",
    "service": "lane",
    "pedestrian": "pedestrian",
    "footway": "pedestrian",
}


def polygons(geom: BaseGeometry | None) -> list[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    return [g for g in getattr(geom, "geoms", []) for g in polygons(g)]


def lines(geom: BaseGeometry | None) -> list[LineString]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    return [g for g in getattr(geom, "geoms", []) for g in lines(g)]


def round_polygon(poly: Polygon, digits: int = 2) -> Polygon:
    poly = shapely.set_precision(poly, 10.0**-digits)
    parts = polygons(poly)
    return max(parts, key=lambda p: p.area) if parts else poly


def largest(geom: BaseGeometry) -> Polygon | None:
    parts = polygons(geom)
    return max(parts, key=lambda p: (p.area, p.bounds)) if parts else None


def compactness(poly: Polygon) -> float:
    """Polsby-Popper: 1 for a circle, ~0.79 for a square."""
    return 4 * math.pi * poly.area / max(poly.length**2, 1e-9)


# ------------------------------------------------------------------------------ site cutting


def street_bearing(area: Area) -> float:
    """Length-weighted dominant street bearing (degrees, mod 90) of the area."""
    weights = np.zeros(18)
    for s in area.streets:
        coords = list(s.geometry.coords)
        for (x0, y0), (x1, y1) in pairwise(coords):
            length = math.hypot(x1 - x0, y1 - y0)
            if length <= 0:
                continue
            angle = math.degrees(math.atan2(y1 - y0, x1 - x0)) % 90.0
            weights[int(angle // 5) % 18] += length
    return float(np.argmax(weights) * 5 + 2.5) if weights.sum() > 0 else 0.0


def _inner(area: Area) -> Polygon | None:
    return largest(area.tile.buffer(-EDGE_MARGIN_M, join_style="mitre"))


def _parcel(
    area: Area, rng: np.random.Generator, target_m2: float, kind: str
) -> Polygon | None:
    inner = _inner(area)
    if inner is None:
        return None
    aspect = float(rng.uniform(1.0, 2.2))
    w = math.sqrt(target_m2 * aspect)
    h = target_m2 / w
    if kind == "lshape":
        w, h = w * 1.2, h * 1.2
    shape_ = box(-w / 2, -h / 2, w / 2, h / 2)
    if kind == "lshape":
        cut = box(w / 2 - w * 0.45, h / 2 - h * 0.45, w / 2, h / 2)
        shape_ = shape_.difference(cut)
    else:  # jitter corners by up to 8% for an irregular quadrilateral
        pts = []
        for x, y in list(shape_.exterior.coords)[:4]:
            pts.append((x + rng.uniform(-0.08, 0.08) * w, y + rng.uniform(-0.08, 0.08) * h))
        shape_ = Polygon(pts)
    angle = street_bearing(area) + float(rng.uniform(-6, 6))
    shape_ = affinity.rotate(shape_, angle, origin=(0, 0))
    room = largest(inner.buffer(-math.sqrt(target_m2) / 3))
    region = room if room is not None and room.area > 0 else inner
    minx, miny, maxx, maxy = region.bounds
    for _ in range(20):
        cx, cy = rng.uniform(minx, maxx), rng.uniform(miny, maxy)
        if region.contains(Point(cx, cy)):
            placed = affinity.translate(shape_, cx, cy)
            return largest(placed.intersection(inner))
    return None


def _blocks(area: Area, rng: np.random.Generator, target_m2: float) -> Polygon | None:
    inner = _inner(area)
    if inner is None:
        return None
    usable = sorted(
        (b for b in area.blocks if b.area >= 300 and inner.buffer(15).contains(b)),
        key=lambda b: (round(b.centroid.x, 1), round(b.centroid.y, 1)),
    )
    if not usable:
        return None
    seed = usable[int(rng.integers(len(usable)))]
    chosen = [seed]
    total = seed.area
    remaining = [b for b in usable if b is not seed]
    close_m = 12.0
    while total < target_m2 * 0.82 and remaining:
        union = shapely.union_all(chosen)
        near = [b for b in remaining if b.distance(union) <= 2 * close_m]
        if not near:
            break
        c = union.centroid
        pick = min(near, key=lambda b: (b.centroid.distance(c), b.bounds))
        chosen.append(pick)
        remaining.remove(pick)
        total += pick.area
    merged = shapely.union_all([b.buffer(close_m, join_style="mitre") for b in chosen])
    site = largest(merged.buffer(-close_m, join_style="mitre").intersection(inner))
    return site.simplify(0.5) if site is not None else None


def cut_site(
    area: Area, rng: np.random.Generator, target_ha: float, kind: str
) -> Polygon | None:
    """A site of about ``target_ha`` (clamped to 2-15 ha after cutting), or ``None``."""
    target_m2 = target_ha * 10_000
    if kind == "blocks":
        site = _blocks(area, rng, target_m2)
    else:
        site = _parcel(area, rng, target_m2, kind)
    if site is None or site.is_empty:
        return None
    site = round_polygon(site.buffer(0))
    if not site.is_valid or not MIN_HA * 10_000 <= site.area <= MAX_HA * 10_000:
        return None
    if compactness(site) < 0.25:
        return None
    return site


# ------------------------------------------------------------------------------ context


def ring_of(site: Polygon, tile: Polygon, width_m: float = RING_M) -> tuple[BaseGeometry, float]:
    """The surroundings band and the share of it that falls inside the collected tile."""
    full = site.buffer(width_m).difference(site)
    clipped = full.intersection(tile)
    return clipped, (clipped.area / full.area if full.area > 0 else 0.0)


def site_roads(area: Area, site: Polygon) -> list[dict[str, Any]]:
    """``RoadInput``-shaped dicts (site CRS) for streets that run along or end at the site."""
    ring = site.exterior
    outside = site.buffer(RING_M).difference(site)
    found: list[tuple[float, int, dict[str, Any]]] = []
    for index, s in enumerate(area.streets):
        cls = s.street_class.removesuffix("_link")
        if cls not in ROAD_CLASSES or not 0 < s.width_m <= 200:
            continue
        distance = s.geometry.distance(ring)
        if distance > max(ROAD_SEARCH_M, s.width_m / 2 + 10.0):
            continue
        parts = lines(s.geometry.intersection(outside))
        if not parts:
            continue
        part = max(parts, key=lambda g: (g.length, g.bounds))
        if part.length < MIN_ROAD_LENGTH_M or part.distance(site) > 50.0:
            continue
        part = shapely.set_precision(part, 0.001)
        found.append(
            (
                distance,
                index,
                {
                    "width_m": round(float(s.width_m), 2),
                    "geometry": mapping(part),
                    "class": ROAD_CLASSES[cls],
                    "width_estimated": True,
                },
            )
        )
    found.sort(key=lambda t: (t[0], t[1]))
    return [r for _, _, r in found[:MAX_ROADS]]


CONTEXT_BAND_M = 300.0
MAX_CONTEXT_STREETS = 2000


def context_streets(area: Area, site: Polygon) -> list[dict[str, Any]]:
    """UPS 1.4.0 ``SiteContext.context.streets`` (RFC-0012): surrounding street centrelines
    outside the site within the 300 m band, so the kernel can continue them into the site."""
    band = site.buffer(CONTEXT_BAND_M).difference(site)
    out: list[tuple[float, int, int, dict[str, Any]]] = []
    for index, s in enumerate(area.streets):
        cls = s.street_class.removesuffix("_link")
        if cls not in ROAD_CLASSES or not 0 < s.width_m <= 200:
            continue
        for k, part in enumerate(lines(s.geometry.intersection(band))):
            part = shapely.set_precision(part, 0.001)
            if part.is_empty or not isinstance(part, LineString) or part.length < 5.0:
                continue
            record = {
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[round(x, 3), round(y, 3)] for x, y, *_ in part.coords],
                },
                "class": ROAD_CLASSES[cls],
                "width_m": round(float(s.width_m), 2),
                "width_estimated": True,
                "source": "osm_overpass",
            }
            out.append((part.distance(site), index, k, record))
    out.sort(key=lambda t: (t[0], t[1], t[2]))
    return [r for *_, r in out[:MAX_CONTEXT_STREETS]]


def site_neighbours(area: Area, site: Polygon) -> list[dict[str, Any]]:
    near = site.buffer(RING_M)
    out: list[tuple[float, int, dict[str, Any]]] = []
    for index, b in enumerate(area.buildings):
        fp = b.footprint
        if not fp.intersects(near) or fp.intersection(site).area > 1.0:
            continue
        poly = round_polygon(fp, 3)
        if not poly.is_valid or poly.area < 4.0:
            continue
        record = {
            "footprint": _polygon_json(poly),
            "height_m": round(float(b.height_m), 2),
            "height_estimated": bool(b.height_estimated),
        }
        out.append((fp.distance(site), index, record))
    out.sort(key=lambda t: (t[0], t[1]))
    return [r for _, _, r in out[:MAX_NEIGHBOURS]]


def _polygon_json(poly: Polygon) -> dict[str, Any]:
    ext = [[round(x, 3), round(y, 3)] for x, y, *_ in poly.exterior.coords]
    holes = [[[round(x, 3), round(y, 3)] for x, y, *_ in h.coords] for h in poly.interiors]
    return {"type": "Polygon", "coordinates": [ext, *holes]}


# ------------------------------------------------------------------------------ metrics


@dataclass(frozen=True)
class Massing:
    """Footprints with heights, open space and street strips of one region."""

    footprints: Sequence[tuple[Polygon, float]]
    green: Sequence[Polygon]
    streets: Sequence[tuple[LineString, float]]


def region_metrics(massing: Massing, region: BaseGeometry) -> dict[str, float]:
    """The six OpenGen metrics over ``region`` (vector definitions, same units)."""
    area = region.area
    if area <= 0:
        return dict.fromkeys(REGION_METRICS, 0.0)
    fp_area = 0.0
    perimeter = 0.0
    h_sum = 0.0
    for poly, height in massing.footprints:
        part = poly.intersection(region)
        a = part.area
        if a <= 0:
            continue
        fp_area += a
        perimeter += part.length
        h_sum += a * height
    green = shapely.union_all([g for g in massing.green]) if massing.green else None
    green_area = green.intersection(region).area if green is not None else 0.0
    strips = [
        line.buffer(max(width, 2.0) / 2, cap_style="flat")
        for line, width in massing.streets
        if width > 0
    ]
    street_area = shapely.union_all(strips).intersection(region).area if strips else 0.0
    return {
        "coverage": fp_area / area,
        "green": green_area / area,
        "street": street_area / area,
        "height_m": h_sum / fp_area if fp_area else 0.0,
        "far": h_sum / OPENGEN_FLOOR_M / area,
        "bsize_m": 4.0 * fp_area / perimeter if perimeter else 0.0,
    }


def area_massing(area: Area, window: BaseGeometry) -> Massing:
    fps = [(b.footprint, b.height_m) for b in area.buildings if b.footprint.intersects(window)]
    green = [g for g in area.open_space if g.intersects(window)]
    streets = [(s.geometry, s.width_m) for s in area.streets if s.geometry.intersects(window)]
    return Massing(fps, green, streets)


def variant_massing(variant: dict[str, Any]) -> Massing:
    from shapely.geometry import shape

    fps = [
        (poly, float(b["height_m"]))
        for b in variant["buildings"]
        for poly in polygons(shape(b["footprint"]))
    ]
    green = [p for o in variant["open_spaces"] for p in polygons(shape(o["geometry"]))]
    streets = [
        (line, float(e["row_width_m"]))
        for e in variant["network"]["edges"]
        for line in lines(shape(e["geometry"]))
    ]
    return Massing(fps, green, streets)


def fit_error(design: dict[str, float], context: dict[str, float]) -> float:
    return float(
        np.mean([abs(design[k] - context[k]) / METRIC_SCALE[k] for k in REGION_METRICS])
    )


def street_stubs(area: Area, site: Polygon) -> list[Point]:
    """Points where context streets (outside the site for >= 10 m) reach the site edge."""
    edge = site.exterior
    outside = site.buffer(RING_M).difference(site)
    points: list[Point] = []
    for s in area.streets:
        if s.street_class in ("footway", "path", "steps", "cycleway", "track"):
            continue
        if not s.geometry.intersects(site.buffer(3.0)):
            continue
        out = [g for g in lines(s.geometry.intersection(outside)) if g.length >= 10.0]
        for g in out:
            for end in (Point(g.coords[0]), Point(g.coords[-1])):
                if end.distance(edge) <= 3.0:
                    points.append(end)
    kept: list[Point] = []
    for p in sorted(points, key=lambda p: (round(p.x, 2), round(p.y, 2))):
        if all(p.distance(k) > STUB_MERGE_M for k in kept):
            kept.append(p)
    return kept


def street_continuity(stubs: Iterable[Point], edges: Sequence[LineString]) -> dict[str, float]:
    stubs = list(stubs)
    if not stubs:
        return {"stubs": 0, "continued": 0, "continuity": float("nan")}
    continued = sum(1 for p in stubs if any(e.distance(p) <= CONTINUE_M for e in edges))
    return {"stubs": len(stubs), "continued": continued, "continuity": continued / len(stubs)}


def as_multipolygon(polys: Sequence[Polygon]) -> MultiPolygon:
    return MultiPolygon([p for p in polys if not p.is_empty])


__all__ = [
    "MAX_HA",
    "METRIC_SCALE",
    "MIN_HA",
    "REGION_METRICS",
    "RING_M",
    "Massing",
    "area_massing",
    "compactness",
    "context_streets",
    "cut_site",
    "fit_error",
    "region_metrics",
    "ring_of",
    "site_neighbours",
    "site_roads",
    "street_bearing",
    "street_continuity",
    "street_stubs",
    "variant_massing",
]
