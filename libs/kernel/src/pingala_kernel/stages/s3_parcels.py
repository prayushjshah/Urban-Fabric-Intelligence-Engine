"""Stage 3 — blocks, reserved open space and parcel subdivision.

Blocks are the site minus the road corridors. When the intent's open-space ``hierarchy`` starts with
``green`` (a central park, e.g. "big central park" in the brief), the blocks nearest the site's
centre become one green first. Plaza attractors claim the block they sit in (or a square around them
in large blocks); pocket spaces are then added from the smallest blocks until the open-space target
is met. Remaining block area is subdivided into perimeter parcels of the intended
frontage and depth, with an optional courtyard or deep lots in the middle.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from shapely.geometry import Polygon, box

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
#: share of the open-space target given to the central park when the intent asks for one
CENTRAL_PARK_SHARE = 0.6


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

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "geometry": polygon_json(self.geom), "kind": self.kind}


def _blocks(ctx: Ctx) -> list[Block]:
    min_area = float(pval(ctx.intent["blocks"].get("size_min"), 800.0)) * 0.25
    raw = [snap(p) for p in polygons(overlay("difference", ctx.boundary, ctx.state["road_union"]))]
    raw = [p for g in raw for p in polygons(g) if p.area >= min_area and p.is_valid]
    raw.sort(key=geom_key)
    return [Block(f"b-{i:03d}", p) for i, p in enumerate(raw)]


def central_park_blocks(ctx: Ctx, blocks: list[Block], area_goal: float) -> list[Block]:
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
        if chosen and area + b.geom.area > area_goal * 1.5:
            continue
        chosen.append(b)
        area += b.geom.area
    return chosen


def _reserve_open_space(ctx: Ctx, blocks: list[Block]) -> list[OpenSpace]:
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
    # holding CENTRAL_PARK_SHARE of the open-space target; squares and pockets follow.
    park: set[str] = set()
    if hierarchy and hierarchy[0] == "green" and blocks:
        for b in central_park_blocks(ctx, blocks, target * CENTRAL_PARK_SHARE):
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
    selection = typology.select(ctx, geoms)
    ctx.state["typology"] = selection
    for i, b in enumerate(blocks):
        assigned = selection.blocks.get(b.id)
        if assigned is not None:
            b.design = typology.design_for(ctx, assigned.typology, i, selection.climate.group)


def run(ctx: Ctx) -> None:
    rng = stage_rng(ctx.seed, STAGE)
    blocks = _blocks(ctx)
    spaces = _reserve_open_space(ctx, blocks)
    if ctx.options.typology:
        assign_typologies(ctx, blocks)
    counter = [0]
    parcels = [p for b in blocks for p in _subdivide(ctx, b, rng, counter)]
    ctx.state.update(blocks=blocks, open_spaces=spaces, parcels=parcels)
