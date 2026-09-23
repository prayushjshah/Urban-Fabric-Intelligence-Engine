"""Stage 3 — blocks, reserved open space and parcel subdivision.

Blocks are the site minus the road corridors and mapped water (kept as ``water`` open space;
kernel 0.7.0). Open space follows :mod:`pingala_kernel.openspace`: squares the brief or its
attractors ask for, a central park when the brief asks for one, then parks where homes would be
beyond the walking catchment of every public open space, then parks spread out until the
open-space target (the intent's share, at least the code's minimum) is met. Remaining block area
is subdivided into perimeter parcels of the intended frontage and depth, with an optional
courtyard or deep lots in the middle; block land no plot covers becomes a shared green court.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from shapely import union_all
from shapely.geometry import Point, Polygon, box
from shapely.geometry.base import BaseGeometry

from pingala_kernel import openspace as osp
from pingala_kernel import typology
from pingala_kernel.core import (
    MIN_PARCEL_AREA_M2,
    Ctx,
    geom_key,
    overlay,
    polygon_json,
    polygons,
    pval,
    r3,
    snap,
    stage_rng,
)
from pingala_kernel.typology import Design

STAGE = 3
#: block land no plot covers becomes a court from this area (m2): smaller slivers are noise
COURT_MIN_M2 = 10.0
#: fill parks: a whole block is taken when it is at most this multiple of what is still needed
FILL_FIT = 1.25
#: typology off only (the kernel <= 0.6 layout): the central park's share of the target
LEGACY_CENTRAL_PARK_SHARE = 0.6


@dataclass
class Block:
    id: str
    geom: Polygon
    courtyard: bool = False
    buildable: list[Polygon] = field(default_factory=list)
    #: block typology and its buildable-area rules (kernel 0.6.0, RFC-0013); None = typology off
    design: Design | None = None

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "geometry": polygon_json(self.geom),
            "courtyard": self.courtyard,
        }
        if self.design is not None:
            out["typology"] = self.design.typology
        return out


@dataclass
class Parcel:
    id: str
    block_id: str
    geom: Polygon
    frontage: float
    depth: float
    #: subdivision row ("block:piece:row"); consecutive parcels of a row may be combined in stage 4
    row: str = ""

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "block_id": self.block_id,
            "geometry": polygon_json(self.geom),
            "frontage_m": r3(self.frontage),
            "depth_m": r3(self.depth),
        }


@dataclass
class OpenSpace:
    id: str
    geom: Polygon
    kind: str
    #: a block's shared court (not a public square: left out of the public share and catchment)
    court: bool = False
    block_id: str | None = None

    @property
    def public(self) -> bool:
        return not self.court and self.kind in osp.PUBLIC_KINDS

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "geometry": polygon_json(self.geom), "kind": self.kind}


def _blocks(ctx: Ctx, water: BaseGeometry | None = None) -> list[Block]:
    """Blocks: the site minus the road corridors and mapped water (kernel 0.7.0)."""
    min_area = float(pval(ctx.intent["blocks"].get("size_min"), 800.0)) * 0.25
    land = overlay("difference", ctx.boundary, ctx.state["road_union"])
    if water is not None and not water.is_empty:
        land = overlay("difference", land, water)
    raw = [snap(p) for p in polygons(land)]
    raw = [p for g in raw for p in polygons(g) if p.area >= min_area and p.is_valid]
    cut = float(pval(ctx.intent["blocks"].get("corner_chamfer_m"), 0.0))
    if cut > 0:
        streets = ctx.state["road_union"]
        raw = [chamfered(p, cut, streets) for p in raw]
        ctx.state["corner_chamfer_m"] = cut
    raw.sort(key=geom_key)
    return [Block(f"b-{i:03d}", p) for i, p in enumerate(raw)]


#: a block corner is cut when its interior angle is within this range (degrees)
CHAMFER_ANGLE = (60.0, 120.0)


def chamfered(block: Polygon, cut: float, streets: BaseGeometry | None = None) -> Polygon:
    """``block`` with each convex street corner of about a right angle cut at 45 degrees
    (RFC-0020 ``blocks.corner_chamfer_m``: the cut's length, e.g. the Eixample's 20 m): the two
    corner legs of ``cut / sqrt(2)`` are removed, never more than a third of either edge. The
    street space at the crossing grows accordingly (the Eixample's octagonal crossings). Only
    corners on a street (within 1.5 m of ``streets``) are cut."""
    from shapely.geometry.polygon import orient

    poly = orient(block, 1.0)
    ring = list(poly.exterior.coords)[:-1]
    n = len(ring)
    if n < 4:
        return block
    leg = cut / math.sqrt(2.0)
    out: list[tuple[float, float]] = []
    for i in range(n):
        a, b, c = ring[i - 1], ring[i], ring[(i + 1) % n]
        ab, bc = math.dist(a, b), math.dist(b, c)
        v1 = ((a[0] - b[0]) / ab, (a[1] - b[1]) / ab) if ab > 0 else (0.0, 0.0)
        v2 = ((c[0] - b[0]) / bc, (c[1] - b[1]) / bc) if bc > 0 else (0.0, 0.0)
        cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        angle = math.degrees(math.acos(max(-1.0, min(1.0, v1[0] * v2[0] + v1[1] * v2[1]))))
        d = min(leg, ab / 3.0, bc / 3.0)
        on_street = streets is None or Point(b).distance(streets) <= 1.5
        if cross > 0 and on_street and CHAMFER_ANGLE[0] <= angle <= CHAMFER_ANGLE[1] and d >= 1.0:
            out.append((b[0] + v1[0] * d, b[1] + v1[1] * d))
            out.append((b[0] + v2[0] * d, b[1] + v2[1] * d))
        else:
            out.append((b[0], b[1]))
    cutp = Polygon(out, [list(h.coords) for h in poly.interiors])
    if not cutp.is_valid or cutp.area < block.area * 0.8:
        return block
    return snap(cutp)


def central_park_blocks(
    ctx: Ctx, blocks: list[Block], area_goal: float, overshoot: float = 1.5
) -> list[Block]:
    """The blocks nearest the site's centre whose area first reaches ``area_goal``.

    Blocks are taken in order of their centroid's distance from the site's centre (ties by id),
    skipping one that would overshoot the goal by more than half once a first block is taken, so
    the park stays one compact green in the middle of the district.
    """
    centre = ctx.boundary.centroid
    if not centre.within(ctx.boundary):
        centre = ctx.boundary.representative_point()
    chosen: list[Block] = []
    area = 0.0
    for b in sorted(blocks, key=lambda b: (round(b.geom.centroid.distance(centre), 3), b.id)):
        if area >= area_goal:
            break
        if chosen and area + b.geom.area > area_goal * overshoot:
            continue
        chosen.append(b)
        area += b.geom.area
    return chosen


def _kind(hierarchy: list[str], area: float) -> str:
    kind = (
        "green"
        if "green" in hierarchy and area > 2500
        else ("pocket" if "pocket" in hierarchy or not hierarchy else hierarchy[0])
    )
    return kind if kind in ("plaza", "square", "pocket", "green") else "pocket"


def _reserve_open_space(ctx: Ctx, blocks: list[Block]) -> list[OpenSpace]:
    """Squares and parks (:mod:`pingala_kernel.openspace`): brief squares, a brief central park,
    then parks by walking catchment, then parks spread out to the open-space target."""
    os_intent = ctx.intent.get("open_space", {})
    target = (
        max(float(pval(os_intent.get("ratio"), 0.1)), ctx.limits.open_space_min) * ctx.site_area
    )
    cap = target * osp.BUDGET_CAP
    hierarchy = os_intent.get("hierarchy", ["pocket"])
    size_max = float(pval(ctx.intent["blocks"].get("size_max"), 5000.0))
    reach = osp.catchment_m(ctx)
    spaces: list[OpenSpace] = []
    for b in blocks:
        b.buildable = [b.geom]

    def achieved() -> float:
        return float(sum(s.geom.area for s in spaces))

    # 1a. squares the brief / attractors ask for
    for att in ctx.state["attractors"]:
        if att.type not in ("plaza", "water", "view_axis"):
            continue
        host = min(
            (b for b in blocks if b.buildable == [b.geom]),
            key=lambda b: (b.geom.distance(att.position), b.id),
            default=None,
        )
        if host is None:
            continue
        kind = "plaza" if att.type == "plaza" else "green"
        if host.geom.area <= size_max * 1.2:
            spaces.append(OpenSpace("", host.geom, kind))
            host.buildable = []
        else:
            side = math.sqrt(min(host.geom.area * 0.4, max(target, osp.MIN_CARVED_M2)))
            lp = ctx.frame.to_local(att.position)
            square = ctx.frame.to_world(
                box(lp.x - side / 2, lp.y - side / 2, lp.x + side / 2, lp.y + side / 2)
            )
            piece = max(
                polygons(snap(overlay("intersection", host.geom, square))),
                key=lambda p: p.area,
                default=None,
            )
            if piece is None or piece.area < MIN_PARCEL_AREA_M2:
                continue
            spaces.append(OpenSpace("", piece, kind))
            host.buildable = _minus(host.geom, piece)

    # 1b. a central park when the brief asks for one: the central blocks, up to the budget left
    park = 0.0
    if hierarchy and hierarchy[0] == "green" and blocks:
        free = [b for b in blocks if b.buildable == [b.geom]]
        # the park stays within the open-space budget (a block may overshoot it by a tenth)
        for b in central_park_blocks(ctx, free, max(0.0, target - achieved()), 1.1):
            spaces.append(OpenSpace("", b.geom, "green"))
            b.buildable = []
            park += b.geom.area
    ctx.state["central_park_m2"] = park

    # 2. walking catchment: a park where homes are beyond reach of every public open space
    def homes() -> np.ndarray:
        return osp.home_cells([p for b in blocks for p in b.buildable])

    cells = homes()
    served = osp.within(cells, [s.geom for s in spaces], reach)
    added_catchment = 0
    carved: set[str] = set()
    while len(cells) and not served.all() and achieved() < cap:
        todo = cells[~served]
        toward = Point(float(todo[:, 0].mean()), float(todo[:, 1].mean()))
        best: tuple[float, float, str] | None = None
        pick: tuple[Block, Polygon] | None = None
        for b in blocks:
            cand: Polygon | None
            if b.buildable == [b.geom] and b.geom.area <= size_max * 1.2:
                cand = b.geom
            elif b.buildable and b.id not in carved:
                piece = max(b.buildable, key=lambda p: (p.area, geom_key(p)))
                need = min(
                    piece.area * osp.MAX_CARVE_SHARE,
                    max(osp.MIN_CARVED_M2, target - achieved()),
                )
                cand = osp.carve_square(piece, toward, need)
            else:
                continue
            if cand is None or cand.area < MIN_PARCEL_AREA_M2 or achieved() + cand.area > cap:
                continue
            gain = float(osp.within(todo, [cand], reach).sum())
            key = (gain, -round(cand.area, 1), b.id)
            if gain > 0 and (best is None or key > best):
                best, pick = key, (b, cand)
        if pick is None:
            break
        _take(pick[0], pick[1], spaces, hierarchy, carved)
        added_catchment += 1
        cells = homes()
        served = osp.within(cells, [s.geom for s in spaces], reach)

    # 3. fill to the target, spreading parks: the block furthest from the open spaces first
    # (a whole block that fits what is still needed, else a square carved to size at the edge of
    # the furthest block, so the open space does not overshoot its share by a whole block)
    added_fill = 0
    while achieved() < target - 1.0:
        need = target - achieved()
        existing = [s.geom for s in spaces]
        options = []
        for b in blocks:
            if not b.buildable:
                continue
            far = min((b.geom.distance(g) for g in existing), default=0.0)
            if b.buildable == [b.geom] and b.geom.area <= need * FILL_FIT:
                options.append((0, -round(far, 1), round(b.geom.area, 1), b.id, b, b.geom))
            elif b.id not in carved:
                piece = max(b.buildable, key=lambda p: (p.area, geom_key(p)))
                # what is still needed, or as much of this piece as one carve may take: a need
                # larger than any single carve is met from several blocks instead of abandoned,
                # so a stated open-space share is delivered (conformance, 2026-09-23)
                area = min(max(need, osp.MIN_CARVED_M2), piece.area * osp.MAX_CARVE_SHARE)
                if area < MIN_PARCEL_AREA_M2:
                    continue
                toward = min(existing, key=lambda g: (g.distance(piece), geom_key(g)), default=None)
                far_pt = piece.centroid if toward is None else _away(piece, toward)
                sq = osp.carve_square(piece, far_pt, area)
                if sq is not None and sq.area >= MIN_PARCEL_AREA_M2:
                    options.append((1, -round(far, 1), round(sq.area, 1), b.id, b, sq))
        if not options:
            break
        fill = min(options, key=lambda o: o[:4])
        _take(fill[4], fill[5], spaces, hierarchy, carved)
        added_fill += 1

    cells = homes()
    served = osp.within(cells, [s.geom for s in spaces], reach)
    ctx.state["open_space_plan"] = {
        "catchment_m": reach,
        "catchment_source": osp.catchment_source(ctx),
        "target_m2": round(target, 1),
        "planned_m2": round(achieved(), 1),
        "catchment_parks": added_catchment,
        "fill_parks": added_fill,
        "planned_served_share": round(float(served.mean()), 3) if len(served) else None,
    }
    spaces.sort(key=lambda s: geom_key(s.geom))
    for i, s in enumerate(spaces):
        s.id = f"os-{s.kind}-{i:03d}"
    return spaces


def _away(piece: Polygon, other: BaseGeometry) -> Point:
    """The corner of ``piece`` furthest from ``other`` (a spread park sits away from the rest)."""
    pts = [Point(x, y) for x, y, *_ in piece.exterior.coords[:-1]]
    return max(pts, key=lambda q: (round(q.distance(other), 3), q.x, q.y))


def _minus(geom: Polygon, piece: Polygon) -> list[Polygon]:
    return [
        p
        for p in polygons(snap(overlay("difference", geom, piece.buffer(0.01))))
        if p.area >= MIN_PARCEL_AREA_M2
    ]


def _take(
    block: Block, geom: Polygon, spaces: list[OpenSpace], hierarchy: list[str], carved: set[str]
) -> None:
    spaces.append(OpenSpace("", geom, _kind(hierarchy, geom.area)))
    if geom is block.geom:
        block.buildable = []
        return
    carved.add(block.id)
    rest: list[Polygon] = []
    for p in block.buildable:
        rest += _minus(p, geom) if p.intersects(geom) else [p]
    block.buildable = rest


def _legacy_open_space(ctx: Ctx, blocks: list[Block]) -> list[OpenSpace]:
    """Kernel <= 0.6 placement, kept only for ``blocks.typology: off`` (the previous layout,
    exactly): a central park of :data:`LEGACY_LEGACY_CENTRAL_PARK_SHARE` of the target, the plaza
    blocks, then the smallest blocks as pockets."""
    os_intent = ctx.intent.get("open_space", {})
    target = (
        max(float(pval(os_intent.get("ratio"), 0.1)), ctx.limits.open_space_min) * ctx.site_area
    )
    hierarchy = os_intent.get("hierarchy", ["pocket"])
    size_max = float(pval(ctx.intent["blocks"].get("size_max"), 5000.0))
    spaces: list[OpenSpace] = []
    for b in blocks:
        b.buildable = [b.geom]

    # A hierarchy led by "green" asks for a central park: the central blocks become one green
    # holding LEGACY_CENTRAL_PARK_SHARE of the open-space target; squares and pockets follow.
    park: set[str] = set()
    if hierarchy and hierarchy[0] == "green" and blocks:
        for b in central_park_blocks(ctx, blocks, target * LEGACY_CENTRAL_PARK_SHARE):
            spaces.append(OpenSpace("", b.geom, "green"))
            b.buildable = []
            park.add(b.id)
    ctx.state["central_park_m2"] = sum(s.geom.area for s in spaces)

    for att in ctx.state["attractors"]:
        if att.type not in ("plaza", "water", "view_axis"):
            continue
        host = min(
            (b for b in blocks if b.id not in park),
            key=lambda b: (b.geom.distance(att.position), b.id),
            default=None,
        )
        if host is None:
            continue
        kind = "plaza" if att.type == "plaza" else "green"
        if host.geom.area <= size_max * 1.2:
            spaces.append(OpenSpace("", host.geom, kind))
            host.buildable = []
        else:
            side = math.sqrt(min(host.geom.area * 0.4, max(target, 900.0)))
            lp = ctx.frame.to_local(att.position)
            square = ctx.frame.to_world(
                box(lp.x - side / 2, lp.y - side / 2, lp.x + side / 2, lp.y + side / 2)
            )
            piece = max(
                polygons(snap(overlay("intersection", host.geom, square))),
                key=lambda p: p.area,
                default=None,
            )
            if piece is None or piece.area < MIN_PARCEL_AREA_M2:
                continue
            spaces.append(OpenSpace("", piece, kind))
            host.buildable = [
                p
                for p in polygons(snap(overlay("difference", host.geom, piece.buffer(0.5))))
                if p.area >= MIN_PARCEL_AREA_M2
            ]

    achieved = sum(s.geom.area for s in spaces)
    for b in sorted(blocks, key=lambda b: (b.geom.area, b.id)):
        if achieved >= target:
            break
        if not b.buildable or b.buildable != [b.geom]:
            continue
        if achieved + b.geom.area > target * 1.6:
            continue
        kind = (
            "green"
            if "green" in hierarchy and b.geom.area > 2500
            else ("pocket" if "pocket" in hierarchy or not hierarchy else hierarchy[0])
        )
        spaces.append(
            OpenSpace(
                "", b.geom, kind if kind in ("plaza", "square", "pocket", "green") else "pocket"
            )
        )
        b.buildable = []
        achieved += b.geom.area

    spaces.sort(key=lambda s: geom_key(s.geom))
    for i, s in enumerate(spaces):
        s.id = f"os-{s.kind}-{i:03d}"
    return spaces


def block_courts(ctx: Ctx, blocks: list[Block], parcels: list[Parcel]) -> list[OpenSpace]:
    """Block land no plot covers (the middle of a courtyard or perimeter block, the park between
    towers) is a shared green court, never bare ground (W2b). Courts belong to their block, not
    to the street: they are left out of the public open-space share and the catchment."""
    by_block: dict[str, list[Polygon]] = {}
    for q in parcels:
        by_block.setdefault(q.block_id, []).append(q.geom)
    out: list[OpenSpace] = []
    for b in blocks:
        if not b.buildable:
            continue
        taken = union_all(by_block[b.id]).buffer(0.01) if b.id in by_block else None
        for piece in b.buildable:
            rest = piece if taken is None else overlay("difference", piece, taken)
            for g in polygons(snap(rest)):
                if g.area < COURT_MIN_M2 or not g.is_valid:
                    continue
                out.append(OpenSpace("", g, "green", court=True, block_id=b.id))
    out.sort(key=lambda s: geom_key(s.geom))
    for i, s in enumerate(out):
        s.id = f"os-court-{i:03d}"
    return out


def _subdivide(ctx: Ctx, block: Block, rng: Any, counter: list[int]) -> list[Parcel]:
    """Rows of plots along the block's long sides (a middle row, or an open courtyard, between
    them). With a typology the frontage, depth and courtyard follow its design values: block
    courts stay open for perimeter blocks and towers in a park, large lots (towers, slabs,
    podiums) split the block in two, and informal fabric gets irregular narrow plots."""
    blocks_intent = ctx.intent["blocks"]
    design = block.design
    frontage = float(pval(blocks_intent.get("parcel_frontage"), 12.0))
    depth = float(pval(blocks_intent.get("parcel_depth"), 25.0))
    irregular = float(pval(blocks_intent.get("shape_irregularity"), 0.0))
    courtyard_p = float(pval(blocks_intent.get("courtyard_presence"), 0.0))
    if design is not None:
        frontage, depth = design.frontage_m, design.plot_depth_m
        irregular = max(irregular, design.spec.irregularity_min)
    parcels: list[Parcel] = []
    for piece_no, piece in enumerate(block.buildable):
        local = ctx.frame.to_local(piece)
        minx, miny, maxx, maxy = local.bounds
        height = maxy - miny
        cells: list[tuple[Polygon, float, float, int]] = []
        rows: list[tuple[float, float]] = []
        large = design is not None and design.spec.lots == "large"
        ends: tuple[float, float] | None = None
        if height <= depth * 1.3:
            rows.append((miny, maxy))
        elif large and height <= depth * 2.6:
            half = (miny + maxy) / 2  # two lots deep: each half of the block
            rows += [(miny, half), (half, maxy)]
        else:
            d = min(depth, height / 2)
            rows += [(miny, miny + d), (maxy - d, maxy)]
            middle = (miny + d, maxy - d)
            if middle[1] - middle[0] > 6.0:
                drawn = rng.random() < courtyard_p  # drawn in every mode: streams stay aligned
                if design is not None and design.spec.courtyard == "block":
                    block.courtyard = True  # the block's middle is the court / park
                    if design.spec.party_walls == 2 and _generic(ctx):
                        ends = middle  # a closed perimeter: plots close the block's ends
                elif (design is not None and large) or (
                    drawn and middle[1] - middle[0] < depth * 2.5
                ):
                    block.courtyard = True  # a park between towers / slabs, or a courtyard
                else:
                    rows.append(middle)
        for row_no, (y0, y1) in enumerate(rows):
            x = minx
            deep = (y1 - y0) > depth * 1.3
            while x < maxx - 1.0:
                w = (
                    frontage
                    * (2.0 if deep else 1.0)
                    * (1.0 + irregular * 0.4 * float(rng.uniform(-1, 1)))
                )
                w = max(4.0, w)
                x1 = maxx if maxx - (x + w) < frontage * 0.5 else x + w
                cells.append((box(x, y0, x1, y1), x1 - x, y1 - y0, row_no))
                x = x1
        if ends is not None:  # rows 3 and 4: the ends of a closed perimeter block
            w = min(depth, (maxx - minx) / 3)
            cells.append((box(minx, ends[0], minx + w, ends[1]), ends[1] - ends[0], w, 3))
            cells.append((box(maxx - w, ends[0], maxx, ends[1]), ends[1] - ends[0], w, 4))
        for cell, w, h, row_no in cells:
            for part in polygons(snap(overlay("intersection", ctx.frame.to_world(cell), piece))):
                if part.area < MIN_PARCEL_AREA_M2 or not part.is_valid:
                    continue
                row = f"{block.id}:{piece_no}:{row_no}"
                parcels.append(Parcel(f"p-{counter[0]:04d}", block.id, part, w, h, row))
                counter[0] += 1
    return parcels


def _generic(ctx: Ctx) -> bool:
    """No code pack the kernel checks (a code's side open spaces would open the ends anyway)."""
    from pingala_kernel import codecheck  # stage 4's module; imported late (no import cycle)

    return codecheck.for_ctx(ctx) is None


def assign_typologies(ctx: Ctx, blocks: list[Block]) -> None:
    """Choose each buildable block's typology and draw its design values (kernel 0.6.0)."""
    buildable = [b for b in blocks if b.buildable]
    if not buildable:
        return
    geoms = [(b.id, max(b.buildable, key=lambda p: (p.area, geom_key(p)))) for b in buildable]
    # the buildable area a stated FSI is built on (``stated.needed_height_m``)
    ctx.state["buildable_m2"] = sum(float(p.area) for b in buildable for p in b.buildable)
    selection = typology.select(ctx, geoms)
    ctx.state["typology"] = selection
    for i, b in enumerate(blocks):
        assigned = selection.blocks.get(b.id)
        if assigned is not None:
            b.design = typology.design_for(ctx, assigned.typology, i, selection.climate.group)


def run(ctx: Ctx) -> None:
    rng = stage_rng(ctx.seed, STAGE)
    water = osp.water(ctx)
    ctx.state["water"] = water
    blocks = _blocks(ctx, water.geom)
    if ctx.options.typology:
        spaces = _reserve_open_space(ctx, blocks)
    else:
        spaces = _legacy_open_space(ctx, blocks)
    if water.geom is not None:
        for i, g in enumerate(sorted(polygons(water.geom), key=geom_key)):
            spaces.append(OpenSpace(f"os-water-{i:03d}", g, "water"))
    if ctx.options.typology:
        assign_typologies(ctx, blocks)
    counter = [0]
    parcels = [p for b in blocks for p in _subdivide(ctx, b, rng, counter)]
    if ctx.options.typology:
        spaces += block_courts(ctx, blocks, parcels)
    ctx.state.update(blocks=blocks, open_spaces=spaces, parcels=parcels)
