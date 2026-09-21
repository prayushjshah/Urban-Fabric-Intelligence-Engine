"""Geometry helpers: footprint-Voronoi plot partition, plot edge classes and setbacks.

All geometry is in local metres (the Data Hub's UTM frame). Everything here is deterministic: inputs
are sorted by the caller, points are rounded to 1 cm before the Voronoi step and ties break on the
seed label.

Plot edge classes (see :func:`classify_edges`):

``front``  plot boundary on a street right-of-way edge (within ``STREET_TOL_M`` of a street
           buffer);
``rear``   non-front edge roughly parallel to the main front (angle <= ``REAR_MAX_ANGLE_DEG``)
           and at least ``REAR_MIN_DEPTH_SHARE`` of the plot depth away from it;
``side``   every other non-front edge, split into side A / side B by which side of the plot centre
           it lies along the front direction;
``cut``    boundary on the edge of the collected area (never measured: the plot continues outside).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Hashable, Sequence
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import linemerge

STREET_TOL_M = 0.75
CUT_TOL_M = 0.75
REAR_MAX_ANGLE_DEG = 35.0
REAR_MIN_DEPTH_SHARE = 0.66
EDGE_SIMPLIFY_M = 0.25
MIN_EDGE_M = 0.05
SEED_INSET_M = 0.3


def polygons(geom: BaseGeometry | None, min_area: float = 0.0) -> list[Polygon]:
    """Valid polygon parts of any geometry, largest first (ties: lower-left first)."""
    if geom is None or geom.is_empty:
        return []
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    if isinstance(geom, Polygon):
        parts = [geom]
    elif hasattr(geom, "geoms"):
        parts = [p for g in geom.geoms for p in polygons(g)]
    else:
        parts = []
    parts = [p for p in parts if isinstance(p, Polygon) and not p.is_empty and p.area > min_area]
    return sorted(parts, key=lambda p: (-round(p.area, 3), p.bounds))


def union(geoms: Sequence[BaseGeometry]) -> BaseGeometry:
    """Union snapped to a 1 cm grid, with fallbacks for GEOS topology failures."""
    geoms = [g for g in geoms if g is not None and not g.is_empty]
    if not geoms:
        return Polygon()
    try:
        return shapely.union_all(geoms, grid_size=0.01)
    except shapely.errors.GEOSException:
        pass
    try:
        return shapely.union_all(geoms)
    except shapely.errors.GEOSException:
        return shapely.union_all([shapely.make_valid(g).buffer(0.001) for g in geoms])


def as_area(parts: Sequence[Polygon]) -> BaseGeometry:
    if not parts:
        return Polygon()
    return parts[0] if len(parts) == 1 else MultiPolygon(list(parts))


def lines(geom: BaseGeometry | None) -> list[LineString]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    if hasattr(geom, "geoms"):
        return [ln for g in geom.geoms for ln in lines(g)]
    return []


def mrr(poly: BaseGeometry) -> tuple[float, float, float]:
    """Minimum rotated rectangle: ``(length, width, long-side orientation in [0, 180) deg)``."""
    rect = shapely.minimum_rotated_rectangle(poly)
    if not isinstance(rect, Polygon):
        return (0.0, 0.0, 0.0)
    c = list(rect.exterior.coords)
    e1 = (c[1][0] - c[0][0], c[1][1] - c[0][1])
    e2 = (c[2][0] - c[1][0], c[2][1] - c[1][1])
    l1, l2 = math.hypot(*e1), math.hypot(*e2)
    long_edge = e1 if l1 >= l2 else e2
    angle = math.degrees(math.atan2(long_edge[1], long_edge[0])) % 180.0
    return (max(l1, l2), min(l1, l2), angle)


def sample_points(geom: BaseGeometry, spacing: float) -> np.ndarray:
    """Points along a polygon's exterior(s) every ``spacing`` metres (a point stays a point)."""
    if isinstance(geom, Point):
        return np.array([[geom.x, geom.y]])
    pts = []
    for p in polygons(geom):
        # sample just inside the wall, so buildings sharing a party wall split exactly on it
        inner = polygons(p.buffer(-SEED_INSET_M, quad_segs=1))
        if not inner:
            rp = p.representative_point()
            pts.append(np.array([[rp.x, rp.y]]))
            continue
        for q in inner:
            ring = shapely.segmentize(q.exterior, spacing)
            pts.append(np.asarray(ring.coords)[:-1, :2])
    return np.vstack(pts) if pts else np.empty((0, 2))


def voronoi_partition(
    land: BaseGeometry,
    seeds: Sequence[tuple[Hashable, BaseGeometry]],
    spacing: float,
) -> dict[Hashable, BaseGeometry]:
    """Split ``land`` among ``seeds`` by nearest seed geometry (footprint boundary / point).

    Returns label -> area (possibly empty). One distinct label takes the whole land.
    """
    labels = sorted({lab for lab, _ in seeds}, key=str)
    if not labels or land.is_empty:
        return {}
    if len(labels) == 1:
        return {labels[0]: land}
    seen: dict[tuple[float, float], Hashable] = {}
    for lab, geom in sorted(seeds, key=lambda s: (str(s[0]), s[1].bounds)):
        for x, y in sample_points(geom, spacing):
            key = (round(float(x), 2), round(float(y), 2))
            seen.setdefault(key, lab)
    keys = sorted(seen)
    pts = shapely.points(np.array(keys))
    cells = shapely.voronoi_polygons(
        shapely.multipoints(pts), extend_to=land.envelope.buffer(10.0), ordered=True
    )
    groups: dict[Hashable, list[BaseGeometry]] = {lab: [] for lab in labels}
    for key, cell in zip(keys, cells.geoms, strict=True):
        groups[seen[key]].append(cell)
    out: dict[Hashable, BaseGeometry] = {}
    for lab in labels:
        if not groups[lab]:
            out[lab] = Polygon()
            continue
        region = union(groups[lab])
        out[lab] = as_area(polygons(region.intersection(land), 0.01))
    return out


@dataclass
class EdgeSet:
    front: list[LineString] = field(default_factory=list)
    side_a: list[LineString] = field(default_factory=list)
    side_b: list[LineString] = field(default_factory=list)
    rear: list[LineString] = field(default_factory=list)
    cut: list[LineString] = field(default_factory=list)
    other: list[LineString] = field(default_factory=list)  # non-front edges of a landlocked plot
    front_dir: tuple[float, float] | None = None
    front_runs: int = 0
    corner: bool = False
    depth_max: float | None = None

    @property
    def frontage_m(self) -> float:
        return sum(s.length for s in self.front)

    @property
    def cut_m(self) -> float:
        return sum(s.length for s in self.cut)


def _segments(poly: Polygon) -> list[LineString]:
    coords = np.asarray(poly.exterior.coords)[:, :2]
    segs = []
    for a, b in itertools.pairwise(coords):
        if math.hypot(b[0] - a[0], b[1] - a[1]) >= MIN_EDGE_M:
            segs.append(LineString([tuple(a), tuple(b)]))
    return segs


def _angle_between(u: tuple[float, float], seg: LineString) -> float:
    (x0, y0), (x1, y1) = seg.coords[0], seg.coords[-1]
    length = math.hypot(x1 - x0, y1 - y0) or 1.0
    cos = abs(u[0] * (x1 - x0) + u[1] * (y1 - y0)) / length
    return math.degrees(math.acos(min(1.0, cos)))


def classify_edges(
    plot: BaseGeometry, street_zone: BaseGeometry, cut_zone: BaseGeometry | None
) -> EdgeSet:
    """Front / side A / side B / rear / cut edges of a plot (largest part when multi-part)."""
    parts = polygons(plot)
    out = EdgeSet()
    if not parts:
        return out
    main = parts[0].simplify(EDGE_SIMPLIFY_M, preserve_topology=True)
    main = Polygon(main.exterior) if isinstance(main, Polygon) else parts[0]
    main = shapely.orient_polygons(main) if hasattr(shapely, "orient_polygons") else main
    segs = _segments(main)
    if not segs:
        return out
    mids = shapely.points([s.interpolate(0.5, normalized=True).coords[0] for s in segs])
    in_street = (
        shapely.intersects(street_zone, mids)
        if not street_zone.is_empty
        else np.zeros(len(segs), bool)
    )
    in_cut = (
        shapely.intersects(cut_zone, mids)
        if cut_zone is not None and not cut_zone.is_empty
        else np.zeros(len(segs), bool)
    )
    rest: list[LineString] = []
    for seg, st, ct in zip(segs, in_street, in_cut, strict=True):
        if ct:
            out.cut.append(seg)
        elif st:
            out.front.append(seg)
        else:
            rest.append(seg)
    if not out.front:
        out.other = rest
        return out
    merged = linemerge(MultiLineString(out.front))
    runs = sorted(lines(merged), key=lambda r: (-round(r.length, 3), r.bounds))
    runs = [r for r in runs if r.length >= 1.0] or runs[:1]
    out.front_runs = len(runs)
    main_run = runs[0]
    (x0, y0), (x1, y1) = main_run.coords[0], main_run.coords[-1]
    norm = math.hypot(x1 - x0, y1 - y0)
    if norm < 1e-6:
        out.other = rest
        return out
    u = ((x1 - x0) / norm, (y1 - y0) / norm)
    out.front_dir = u
    if len(runs) > 1:
        out.corner = any(_angle_between(u, r) > 45.0 for r in runs[1:] if r.length >= 3.0)
    front_ml = MultiLineString(out.front)
    verts = shapely.points(np.asarray(main.exterior.coords)[:, :2])
    out.depth_max = float(np.max(shapely.distance(front_ml, verts)))
    cx, cy = main.centroid.x, main.centroid.y
    for seg in rest:
        mid = seg.interpolate(0.5, normalized=True)
        d = front_ml.distance(mid)
        if (
            out.depth_max > 0
            and d >= REAR_MIN_DEPTH_SHARE * out.depth_max
            and _angle_between(u, seg) <= REAR_MAX_ANGLE_DEG
        ):
            out.rear.append(seg)
        elif (mid.x - cx) * u[0] + (mid.y - cy) * u[1] < 0:
            out.side_a.append(seg)
        else:
            out.side_b.append(seg)
    return out


def distance_to(geom: BaseGeometry, segs: Sequence[LineString]) -> float | None:
    if geom.is_empty or not segs:
        return None
    return float(geom.distance(MultiLineString(list(segs))))


@dataclass(frozen=True)
class Setbacks:
    front: float | None
    side_a: float | None
    side_b: float | None
    rear: float | None

    @property
    def side_min(self) -> float | None:
        vals = [v for v in (self.side_a, self.side_b) if v is not None]
        return min(vals) if vals else None

    @property
    def side_max(self) -> float | None:
        vals = [v for v in (self.side_a, self.side_b) if v is not None]
        return max(vals) if vals else None


def setbacks(footprint: BaseGeometry, edges: EdgeSet) -> Setbacks:
    """Minimum distance from the plot's buildings to each edge class (0 = built to the line)."""
    return Setbacks(
        distance_to(footprint, edges.front),
        distance_to(footprint, edges.side_a),
        distance_to(footprint, edges.side_b),
        distance_to(footprint, edges.rear),
    )


def extent_along(geom: BaseGeometry, u: tuple[float, float]) -> tuple[float, float]:
    """``(width along u, depth across u)`` of a geometry's vertices."""
    pts = np.vstack([np.asarray(p.exterior.coords)[:, :2] for p in polygons(geom)])
    along = pts @ np.array(u)
    across = pts @ np.array((-u[1], u[0]))
    return float(along.max() - along.min()), float(across.max() - across.min())


def holes(geom: BaseGeometry, min_area: float) -> list[Polygon]:
    out = []
    for p in polygons(geom):
        for ring in p.interiors:
            h = Polygon(ring)
            if h.area >= min_area:
                out.append(h)
    return out
