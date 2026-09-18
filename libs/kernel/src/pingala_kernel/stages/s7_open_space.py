"""Stage 7 — open space, trees and the non-motorised (walking/cycling) network.

Open space was reserved in stage 3 so parcels avoid it; this stage measures the result, plants
trees and records the walking network (pedestrian edges plus the footpaths of every street).

Trees (deterministic, no randomness): street trees stand along the footpaths of every street
(a pedestrian street gets one or two rows), and park trees stand on a staggered grid inside green
spaces, pockets and squares (sparser on plazas). Spacing follows the intent's
``open_space.tree_cover_target``: the planting is made denser, step by step, until the canopy
(tree crowns as discs, clipped to the site) reaches the target or the tightest spacing is used.
No tree stands on a building. Canopy share and tree count are reported in
``metrics.block_metrics``; the trees themselves are listed in the ``R-OS-TREES`` guideline's
``diagram_spec`` (UPS has no tree layer yet).
"""

from __future__ import annotations

from dataclasses import dataclass

from shapely import STRtree, union_all
from shapely.geometry import LineString, Point, Polygon
from shapely.prepared import prep

from pingala_kernel.core import Ctx, overlay, pval, r3

STAGE = 7
STREET_CANOPY_M = 3.5
PARK_CANOPY_M = 4.5
#: (street spacing, park spacing) in metres, sparsest first; the first plan whose canopy meets the
#: target is used
SPACINGS: tuple[tuple[float, float], ...] = (
    (16.0, 18.0),
    (12.0, 13.0),
    (10.0, 10.5),
    (8.0, 9.0),
)
#: kinds of open space planted as parks; plazas get a sparser grid
PARK_KINDS = ("green", "pocket", "square")
PLAZA_SPACING_FACTOR = 1.8
BUILDING_CLEARANCE_M = 2.0
MIN_TREE_TARGET = 0.02


@dataclass(frozen=True)
class Tree:
    x: float
    y: float
    canopy_m: float
    kind: str  # "street" | "park"

    def to_json(self) -> list[float]:
        return [r3(self.x), r3(self.y), r3(self.canopy_m)]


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


def _grid_points(ctx: Ctx, area: Polygon, spacing: float) -> list[Point]:
    """Staggered grid in the site frame, inset from the space's edge."""
    inner = area.buffer(-min(spacing / 2, 3.0))
    if inner.is_empty:
        return []
    local = ctx.frame.to_local(inner)
    minx, miny, maxx, maxy = local.bounds
    inside = prep(local)
    out: list[Point] = []
    row = 0
    y = miny + spacing / 2
    while y < maxy:
        x = minx + (spacing / 2 if row % 2 else spacing / 4)
        while x < maxx:
            pt = Point(x, y)
            if inside.contains(pt):
                out.append(pt)
            x += spacing
        y += spacing * 0.866
        row += 1
    return [ctx.frame.to_world(p) for p in out]


def _plant(ctx: Ctx, street_spacing: float, park_spacing: float) -> list[Tree]:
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
    for space in ctx.state["open_spaces"]:
        park = space.kind in PARK_KINDS
        spacing = park_spacing if park else park_spacing * PLAZA_SPACING_FACTOR
        for pt in _grid_points(ctx, space.geom, spacing):
            if clear(pt):
                trees.append(Tree(pt.x, pt.y, PARK_CANOPY_M, "park"))
    # one tree per millimetre position, in a canonical order
    unique = {(r3(t.x), r3(t.y)): t for t in trees}
    return [unique[k] for k in sorted(unique)]


def canopy_ratio(ctx: Ctx, trees: list[Tree]) -> float:
    if not trees:
        return 0.0
    crowns = union_all([Point(t.x, t.y).buffer(t.canopy_m, quad_segs=6) for t in trees])
    clipped = overlay("intersection", crowns, ctx.boundary)
    return min(1.0, float(clipped.area) / ctx.site_area)


def plant_trees(ctx: Ctx) -> tuple[list[Tree], float]:
    target = float(pval(ctx.intent.get("open_space", {}).get("tree_cover_target"), 0.15))
    if target < MIN_TREE_TARGET:
        return [], 0.0
    trees: list[Tree] = []
    cover = 0.0
    for street_spacing, park_spacing in SPACINGS:
        trees = _plant(ctx, street_spacing, park_spacing)
        cover = canopy_ratio(ctx, trees)
        if cover >= target:
            break
    return trees, cover


def run(ctx: Ctx) -> None:
    spaces = ctx.state["open_spaces"]
    ctx.state["open_space_ratio"] = min(1.0, sum(s.geom.area for s in spaces) / ctx.site_area)
    edges = ctx.state["edges"]
    ctx.state["nmt_length_m"] = sum(
        e.geom.length * (1 if e.cls == "pedestrian" else 2)
        for e in edges
        if e.cls == "pedestrian" or e.row_width - e.carriageway >= 3.0
    )
    trees, cover = plant_trees(ctx)
    ctx.state["trees"] = trees
    ctx.state["tree_cover_ratio"] = cover


__all__ = ["STAGE", "Tree", "canopy_ratio", "plant_trees", "run"]
