"""Stage 7 — open space, trees and the non-motorised (walking/cycling) network.

Open space was reserved in stage 3 so parcels avoid it; this stage measures the result, plants
trees and records the walking network (pedestrian edges plus the footpaths of every street).

Trees (deterministic per seed: one random stream per open space and density step):

- **Street trees** stand in rows along the footpaths of every street (a pedestrian street gets one
  or two rows): avenues are regular on purpose.
- **Large parks** (greens, pockets and squares of at least ``LARGE_PARK_M2``) are planted like a
  landscape, not an orchard: two or three footpaths cross the park from a hub near its middle and
  stay clear; a loose row of trees follows the park edge and both sides of every footpath; the
  rest is groves and open lawns. Grove trees are placed by Poisson-disc sampling (blue noise: a
  minimum spacing, no lattice) and kept only where a seeded grove field is strong, so they gather
  into clusters with clearings between them; about ``LAWN_SHARE`` of the park stays open lawn.
  Crown sizes vary from tree to tree, with a share of large specimen trees.
- **Small pockets and squares** get blue-noise planting throughout; **plazas** only an edge row,
  so their middle stays open.

Spacing follows the intent's ``open_space.tree_cover_target``: planting is made denser, step by
step, until the canopy (tree crowns as discs, clipped to the site) reaches the target, the
tightest spacing is used, or the next step would exceed ``MAX_TREES``. The park layout (paths,
groves, lawns) is the same at every step; only spacing changes. No tree stands on a building.
Canopy share, tree count and the open (lawn) share of large parks are reported in
``metrics.block_metrics``; the trees and park paths are listed in the ``R-OS-TREES``
guideline's ``diagram_spec`` (UPS has no tree layer yet).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from shapely import STRtree, contains_xy, union_all
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.prepared import prep

from pingala_kernel.core import Ctx, overlay, polygons, pval, r3

STAGE = 7
STREET_CANOPY_M = 3.5
#: crown radius ranges (m): park edge / footpath rows, grove trees, large specimen trees
ROW_CANOPY_M = (3.2, 4.8)
GROVE_CANOPY_M = (3.0, 5.5)
SPECIMEN_CANOPY_M = (5.5, 7.0)
SPECIMEN_SHARE = 0.25
#: (street spacing, park row spacing, grove minimum spacing) in metres, sparsest first
SPACINGS: tuple[tuple[float, float, float], ...] = (
    (16.0, 15.0, 12.0),
    (12.0, 12.0, 9.5),
    (10.0, 10.0, 8.0),
    (8.0, 8.5, 6.5),
    (7.0, 7.5, 5.5),
)
#: kinds of open space planted as parks; plazas keep an open middle with an edge row
PARK_KINDS = ("green", "pocket", "square")
PLAZA_SPACING_FACTOR = 1.4
LARGE_PARK_M2 = 3000.0
#: share of a large park left as open lawn (clearings between the groves)
LAWN_SHARE = 0.4
GROVE_AREA_M2 = 1600.0  # one grove centre per this much park
EDGE_INSET_M = 3.0
PATH_WIDTH_M = 3.0
PATH_CLEAR_M = PATH_WIDTH_M / 2 + 1.5  # trees keep this far from a path's centre line
PATH_ROW_OFFSET_M = 3.8
ROW_MIN_GAP_M = 4.0
BUILDING_CLEARANCE_M = 2.0
MIN_TREE_TARGET = 0.02
#: performance ceiling: a denser step is not taken when it would plant more trees than this
MAX_TREES = 4000
POISSON_TRIES = 24
FIELD_STEP_M = 4.0


@dataclass(frozen=True)
class Tree:
    x: float
    y: float
    canopy_m: float
    kind: str  # "street" | "park"

    def to_json(self) -> list[float]:
        return [r3(self.x), r3(self.y), r3(self.canopy_m)]


@dataclass(frozen=True)
class ParkLayout:
    """Seeded layout of one open space, shared by every density step."""

    index: int
    geom: Polygon
    kind: str
    large: bool
    paths: tuple[LineString, ...] = ()
    path_zone: BaseGeometry | None = None
    grove_centres: np.ndarray | None = None  # (n, 2)
    grove_sigma: float = 1.0
    lawn_threshold: float = 0.0


def _rng(seed: int, *keys: int) -> np.random.Generator:
    return np.random.default_rng(np.random.SeedSequence([seed & 0xFFFFFFFFFFFFFFFF, STAGE, *keys]))


# ------------------------------------------------------------------------------ street trees


def _street_points(line: LineString, offset: float, spacing: float) -> list[Point]:
    if line.length < spacing * 0.5:
        return []
    sides = [line] if offset == 0 else []
    if offset > 0:
        for side in (offset, -offset):
            shifted = line.offset_curve(side)
            if isinstance(shifted, LineString) and not shifted.is_empty:
                sides.append(shifted)
    out: list[Point] = []
    for side in sides:
        n = max(1, int(side.length // spacing))
        start = (side.length - (n - 1) * spacing) / 2 if n > 1 else side.length / 2
        out += [side.interpolate(start + i * spacing) for i in range(n)]
    return out


# ------------------------------------------------------------------------------ park layout


def _inside_point(geom: Polygon, x: float, y: float) -> Point:
    pt = Point(x, y)
    return pt if geom.contains(pt) else geom.representative_point()


def _park_paths(geom: Polygon, rng: np.random.Generator) -> tuple[LineString, ...]:
    """Two or three gently bent footpaths from a hub near the middle to the park's sides."""
    size = math.sqrt(geom.area)
    c = geom.centroid
    hub = _inside_point(
        geom,
        c.x + rng.uniform(-0.12, 0.12) * size,
        c.y + rng.uniform(-0.12, 0.12) * size,
    )
    rect = list(geom.minimum_rotated_rectangle.exterior.coords)[:4]
    sides = sorted(
        (
            round((rect[i][0] + rect[(i + 1) % 4][0]) / 2, 3),
            round((rect[i][1] + rect[(i + 1) % 4][1]) / 2, 3),
        )
        for i in range(4)
    )
    count = 2 if geom.area < 8000 else 3
    chosen = sorted(int(k) for k in rng.permutation(len(sides))[:count])
    paths: list[LineString] = []
    for i in chosen:
        ex, ey = sides[i]
        dx, dy = ex - hub.x, ey - hub.y
        length = math.hypot(dx, dy)
        if length < 5:
            continue
        bend = rng.uniform(-0.15, 0.15) * length
        mid = (hub.x + dx / 2 - dy / length * bend, hub.y + dy / 2 + dx / length * bend)
        # run a little past the side so the path reaches the park edge, then clip to the park
        end = (hub.x + dx * 1.15, hub.y + dy * 1.15)
        clipped = overlay("intersection", LineString([(hub.x, hub.y), mid, end]), geom)
        parts = [g for g in getattr(clipped, "geoms", [clipped]) if isinstance(g, LineString)]
        paths += [p for p in parts if p.length >= 5]
    return tuple(paths)


def _grove_density(layout: ParkLayout, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    centres = layout.grove_centres
    if centres is None or not len(centres):
        return np.ones_like(xs)
    d2 = (xs[:, None] - centres[None, :, 0]) ** 2 + (ys[:, None] - centres[None, :, 1]) ** 2
    out: np.ndarray = np.exp(-d2 / (2 * layout.grove_sigma**2)).max(axis=1)
    return out


def _grove_area(layout: ParkLayout) -> BaseGeometry:
    area: BaseGeometry = layout.geom.buffer(-(EDGE_INSET_M + 2.0))
    if layout.path_zone is not None and not area.is_empty:
        area = overlay("difference", area, layout.path_zone)
    return area


def _sample_grid(area: BaseGeometry) -> tuple[np.ndarray, np.ndarray]:
    if area.is_empty:
        return np.zeros(0), np.zeros(0)
    minx, miny, maxx, maxy = area.bounds
    gx, gy = np.meshgrid(
        np.arange(minx + FIELD_STEP_M / 2, maxx, FIELD_STEP_M),
        np.arange(miny + FIELD_STEP_M / 2, maxy, FIELD_STEP_M),
    )
    xs, ys = gx.ravel(), gy.ravel()
    keep = contains_xy(area, xs, ys)
    return xs[keep], ys[keep]


def _layout(ctx: Ctx, index: int, geom: Polygon, kind: str) -> ParkLayout:
    if kind not in PARK_KINDS or geom.area < LARGE_PARK_M2:
        return ParkLayout(index, geom, kind, False)
    rng = _rng(ctx.seed, index)
    paths = _park_paths(geom, rng)
    zone = union_all([p.buffer(PATH_CLEAR_M) for p in paths]) if paths else None
    n = max(2, round(geom.area / GROVE_AREA_M2))
    minx, miny, maxx, maxy = geom.bounds
    centres: list[tuple[float, float]] = []
    for _ in range(n * 30):
        if len(centres) == n:
            break
        x, y = float(rng.uniform(minx, maxx)), float(rng.uniform(miny, maxy))
        if geom.contains(Point(x, y)):
            centres.append((x, y))
    layout = ParkLayout(
        index,
        geom,
        kind,
        True,
        paths,
        zone,
        np.array(centres, dtype=float).reshape(-1, 2),
        math.sqrt(geom.area / n) * 0.42,
    )
    # Lawn threshold: the grove field's quantile that leaves LAWN_SHARE of the park open.
    interior = _grove_area(layout)
    xs, ys = _sample_grid(interior)
    if not len(xs):
        return layout
    q = min(0.9, LAWN_SHARE * geom.area / max(float(interior.area), 1.0))
    threshold = float(np.quantile(_grove_density(layout, xs, ys), q))
    return ParkLayout(
        index, geom, kind, True, paths, zone, layout.grove_centres, layout.grove_sigma, threshold
    )


# ------------------------------------------------------------------------------ park planting


def _row(line: BaseGeometry, spacing: float, rng: np.random.Generator) -> list[tuple[float, float]]:
    """Trees along a line at roughly ``spacing`` with a little irregularity (never a ruler)."""
    out: list[tuple[float, float]] = []
    for part in getattr(line, "geoms", [line]):
        if not isinstance(part, LineString) or part.length < spacing * 0.5:
            continue
        d = float(rng.uniform(0.2, 0.8)) * spacing
        while d < part.length:
            p = part.interpolate(d)
            out.append((p.x + float(rng.normal(0, 0.6)), p.y + float(rng.normal(0, 0.6))))
            d += spacing * float(rng.uniform(0.8, 1.25))
    return out


def _poisson(
    area: BaseGeometry,
    radius: float,
    rng: np.random.Generator,
    fixed: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Bridson Poisson-disc sampling inside ``area``: points at least ``radius`` apart (and from
    the ``fixed`` trees already planted), no lattice."""
    if area.is_empty:
        return []
    minx, miny, maxx, maxy = area.bounds
    # a spacing of zero, or a geometry whose bounds are not finite, would hand GEOS a NaN point
    # and take the process down with it (an access violation, not an exception). Nothing can be
    # planted in either case, so nothing is.
    if not (radius > 0) or not all(math.isfinite(v) for v in (minx, miny, maxx, maxy)):
        return []
    if maxx - minx <= 0 or maxy - miny <= 0:
        return []
    inside = prep(area)
    cell = radius / math.sqrt(2)
    grid: dict[tuple[int, int], list[tuple[float, float]]] = {}

    def key(x: float, y: float) -> tuple[int, int]:
        return int((x - minx) // cell), int((y - miny) // cell)

    def free(x: float, y: float) -> bool:
        gx, gy = key(x, y)
        for i in range(gx - 2, gx + 3):
            for j in range(gy - 2, gy + 3):
                for qx, qy in grid.get((i, j), ()):
                    if (qx - x) ** 2 + (qy - y) ** 2 < radius * radius:
                        return False
        return True

    def add(x: float, y: float) -> None:
        grid.setdefault(key(x, y), []).append((x, y))

    for p in fixed:
        add(*p)
    out: list[tuple[float, float]] = []
    active: list[tuple[float, float]] = []
    for _ in range(60):  # a few seeds scattered over the area (it may be in pieces)
        x, y = float(rng.uniform(minx, maxx)), float(rng.uniform(miny, maxy))
        if inside.contains(Point(x, y)) and free(x, y):
            add(x, y)
            out.append((x, y))
            active.append((x, y))
    while active:
        i = int(rng.integers(len(active)))
        ax, ay = active[i]
        for _ in range(POISSON_TRIES):
            ang = float(rng.uniform(0, 2 * math.pi))
            dist = float(rng.uniform(radius, 2 * radius))
            x, y = ax + dist * math.cos(ang), ay + dist * math.sin(ang)
            in_box = minx <= x <= maxx and miny <= y <= maxy
            if in_box and free(x, y) and inside.contains(Point(x, y)):
                add(x, y)
                out.append((x, y))
                active.append((x, y))
                break
        else:
            active.pop(i)
    return out


def _canopy(rng: np.random.Generator, lo_hi: tuple[float, float]) -> float:
    return float(rng.uniform(*lo_hi))


def _plant_space(
    ctx: Ctx, layout: ParkLayout, row_spacing: float, grove_spacing: float, step: int
) -> list[tuple[float, float, float]]:
    rng = _rng(ctx.seed, layout.index, step + 1)
    geom = layout.geom
    edge = geom.buffer(-EDGE_INSET_M)
    if edge.is_empty:
        return []
    rings = [p.exterior for p in polygons(edge)]
    if layout.kind not in PARK_KINDS:  # plaza: an edge row, open middle
        spacing = row_spacing * PLAZA_SPACING_FACTOR
        return [(x, y, _canopy(rng, ROW_CANOPY_M)) for r in rings for x, y in _row(r, spacing, rng)]
    if not layout.large:  # small pocket or square: blue noise throughout
        pts = _poisson(geom.buffer(-2.0), grove_spacing * 1.1, rng, [])
        return [(x, y, _canopy(rng, GROVE_CANOPY_M)) for x, y in pts]

    rows: list[tuple[float, float]] = []
    for ring in rings:
        rows += _row(ring, row_spacing, rng)
    for path in layout.paths:
        for side in (PATH_ROW_OFFSET_M, -PATH_ROW_OFFSET_M):
            rows += _row(path.offset_curve(side), row_spacing * 1.1, rng)
    zone = prep(layout.path_zone) if layout.path_zone is not None else None
    inner = prep(geom.buffer(-1.5))
    rows = [
        p
        for p in rows
        if inner.contains(Point(p)) and (zone is None or not zone.contains(Point(p)))
    ]
    # where rows meet (path ends at the edge row, paths at the hub) keep the first tree only
    kept: list[tuple[float, float]] = []
    for p in rows:
        if all(math.dist(p, q) >= ROW_MIN_GAP_M for q in kept):
            kept.append(p)
    rows = kept
    out = [(x, y, _canopy(rng, ROW_CANOPY_M)) for x, y in rows]

    candidates = _poisson(_grove_area(layout), grove_spacing, rng, rows)
    if candidates:
        xs = np.array([c[0] for c in candidates])
        ys = np.array([c[1] for c in candidates])
        density = _grove_density(layout, xs, ys)
        span = max(1e-9, 1.0 - layout.lawn_threshold)
        for (x, y), d in zip(candidates, density, strict=True):
            if d < layout.lawn_threshold:
                continue  # lawn
            # grove edges thin out: fewer trees where the grove field is weak
            keep = 0.45 + 0.55 * min(1.0, (float(d) - layout.lawn_threshold) / span * 2)
            if float(rng.uniform()) > keep:
                continue
            big = float(rng.uniform()) < SPECIMEN_SHARE
            out.append((x, y, _canopy(rng, SPECIMEN_CANOPY_M if big else GROVE_CANOPY_M)))
    return out


def _layouts(ctx: Ctx) -> list[ParkLayout]:
    return [
        _layout(ctx, i, s.geom, s.kind)
        for i, s in enumerate(ctx.state["open_spaces"])
        if s.kind != "water"
    ]


def _plant(ctx: Ctx, layouts: list[ParkLayout], step: int) -> list[Tree]:
    street_spacing, row_spacing, grove_spacing = SPACINGS[step]
    buildings = [b.footprint for b in ctx.state["buildings"]]
    tree_index = STRtree(buildings) if buildings else None
    site = prep(ctx.boundary)

    def clear(pt: Point) -> bool:
        if not site.contains(pt):
            return False
        if tree_index is None:
            return True
        near = tree_index.query(pt.buffer(BUILDING_CLEARANCE_M))
        return not any(buildings[i].distance(pt) < BUILDING_CLEARANCE_M for i in near)

    trees: list[Tree] = []
    for e in ctx.state["edges"]:
        footpath = max(0.0, (e.row_width - e.carriageway) / 2)
        if e.carriageway > 0:
            if footpath < 1.5:
                continue
            offset = e.carriageway / 2 + footpath / 2
        else:  # people-only street: one row down the middle, two rows when it is wide
            offset = e.row_width / 4 if e.row_width >= 6.0 else 0.0
        for pt in _street_points(e.geom, offset, street_spacing):
            if clear(pt):
                trees.append(Tree(pt.x, pt.y, STREET_CANOPY_M, "street"))
    for layout in layouts:
        for x, y, canopy in _plant_space(ctx, layout, row_spacing, grove_spacing, step):
            if clear(Point(x, y)):
                trees.append(Tree(x, y, canopy, "park"))
    # one tree per millimetre position, in a canonical order
    unique = {(r3(t.x), r3(t.y)): t for t in trees}
    return [unique[k] for k in sorted(unique)]


def canopy_ratio(ctx: Ctx, trees: list[Tree]) -> float:
    if not trees:
        return 0.0
    crowns = union_all([Point(t.x, t.y).buffer(t.canopy_m, quad_segs=6) for t in trees])
    clipped = overlay("intersection", crowns, ctx.boundary)
    return min(1.0, float(clipped.area) / ctx.site_area)


def park_open_ratio(layouts: list[ParkLayout], trees: list[Tree]) -> float:
    """Share of the large parks' area not under a tree crown (lawns, clearings and paths)."""
    parks = [lay.geom for lay in layouts if lay.large]
    if not parks:
        return 0.0
    park = union_all(parks)
    inside = prep(park.buffer(0.01))
    crowns = [
        Point(t.x, t.y).buffer(t.canopy_m, quad_segs=6)
        for t in trees
        if t.kind == "park" and inside.contains(Point(t.x, t.y))
    ]
    if not crowns:
        return 1.0
    covered = overlay("intersection", union_all(crowns), park).area
    return max(0.0, 1.0 - float(covered) / float(park.area))


def plant_trees(ctx: Ctx) -> tuple[list[Tree], float]:
    target = float(pval(ctx.intent.get("open_space", {}).get("tree_cover_target"), 0.15))
    ctx.state["park_layouts"] = []
    if target < MIN_TREE_TARGET:
        return [], 0.0
    layouts = _layouts(ctx)
    ctx.state["park_layouts"] = layouts
    trees: list[Tree] = []
    cover = 0.0
    for step in range(len(SPACINGS)):
        planted = _plant(ctx, layouts, step)
        if len(planted) > MAX_TREES:
            if not trees:  # even the sparsest plan is too big: keep an even subset
                every = math.ceil(len(planted) / MAX_TREES)
                trees = planted[::every]
                cover = canopy_ratio(ctx, trees)
            break
        trees, cover = planted, canopy_ratio(ctx, planted)
        if cover >= target:
            break
    return trees, cover


def run(ctx: Ctx) -> None:
    spaces = ctx.state["open_spaces"]
    # public open space (squares, parks, pockets); block courts and water are reported apart
    public = [s for s in spaces if getattr(s, "public", True)]
    ctx.state["open_space_ratio"] = min(1.0, sum(s.geom.area for s in public) / ctx.site_area)
    edges = ctx.state["edges"]
    ctx.state["nmt_length_m"] = sum(
        e.geom.length * (1 if e.cls == "pedestrian" else 2)
        for e in edges
        if e.cls == "pedestrian" or e.row_width - e.carriageway >= 3.0
    )
    trees, cover = plant_trees(ctx)
    ctx.state["trees"] = trees
    ctx.state["tree_cover_ratio"] = cover
    layouts: list[ParkLayout] = ctx.state["park_layouts"]
    ctx.state["park_open_ratio"] = park_open_ratio(layouts, trees) if trees else 0.0
    ctx.state["park_paths"] = [p for lay in layouts for p in lay.paths] if trees else []


__all__ = ["STAGE", "Tree", "canopy_ratio", "park_open_ratio", "plant_trees", "run"]
