"""Stage 1 — access points and road hierarchy.

Approach: a street grid in the site's own frame (aligned with its minimum rotated rectangle), spaced
from intersection spacing / block size / block perimeter, bent by ``organicness`` with smooth seeded
noise, clipped to the boundary. Lines nearest the access points become collectors; a seeded share of
the rest become pedestrian-only lanes. Locked roads are inserted verbatim and suppress nearby
grid lines.

With surrounding streets in ``SiteContext.context.streets`` (RFC-0012, methodology v1 step 1,
``stages/context_net.py``) the network is connected to the city first: stubs that line up with a
grid axis anchor grid lines (bent through their gates, class and width inherited), stubs facing
each other across the site become through streets, the rest are extended to the first street they
meet, long boundary gaps get connectors, and the grid is cleared where it would run parallel and
close to those streets. Without context streets the network is exactly the one described above.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from shapely import union_all
from shapely.geometry import LineString, Point, shape

from pingala_kernel import codecheck, stated, validation
from pingala_kernel.core import (
    FLOOR_HEIGHT_M,
    MIN_EDGE_LENGTH_M,
    Ctx,
    geom_key,
    line_json,
    lines,
    overlay,
    pval,
    r3,
    snap,
    stage_rng,
)
from pingala_kernel.stages import context_net

STAGE = 1
#: guideline rule of the streets that continue the surrounding streets (RFC-0012)
CONTEXT_RULE = "R-NET-CONTEXT"
CLASS_RANK = {"arterial": 0, "collector": 1, "local": 2, "lane": 3, "pedestrian": 4}
DEFAULT_ROW = {"arterial": 24.0, "collector": 15.0, "local": 9.0, "lane": 5.0, "pedestrian": 4.0}
DEFAULT_CARRIAGE = {
    "arterial": 0.65,
    "collector": 0.6,
    "local": 0.5,
    "lane": 0.3,
    "pedestrian": 0.0,
}


@dataclass
class Edge:
    geom: LineString
    cls: str
    row_width: float
    carriageway: float
    one_way: bool
    locked: bool
    rule: str
    id: str = ""
    #: how a street continues the surroundings (RFC-0012): through | extension | connector
    context: str = ""

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "geometry": line_json(self.geom),
            "class": self.cls,
            "row_width_m": r3(self.row_width),
            "carriageway_m": r3(self.carriageway),
            "footpath_m": r3(max(0.0, (self.row_width - self.carriageway) / 2)),
            "one_way": self.one_way,
            "locked": self.locked,
            "rule_refs": [self.rule, CONTEXT_RULE] if self.context else [self.rule],
        }


def spacing(ctx: Ctx) -> tuple[float, float]:
    net, blocks = ctx.intent["network"], ctx.intent["blocks"]
    inter = float(pval(net.get("intersection_spacing"), 80.0))
    avg_block = (
        float(pval(blocks.get("size_min"), 1500)) + float(pval(blocks.get("size_max"), 4500))
    ) / 2
    side_from_perimeter = float(pval(net.get("block_perimeter_max"), 400.0)) / 4
    # kernel 0.9.0: the intent's block size is the block itself (face to face, as the library
    # measures it); grid lines are street centrelines, so a local street's width is added
    street = float(pval(net.get("row_width_by_level", {}).get("local"), DEFAULT_ROW["local"]))
    base = min(max(inter, math.sqrt(avg_block) + street), side_from_perimeter * 1.25 + street)
    base = max(base, 30.0)
    if stated.fsi_stated(ctx):
        # a stated FSI: the data's block size yields where it is too small for a lot that holds
        # the FSI at the safety floor (``stated.lot_side_m``)
        base = max(base, stated.lot_side_m(ctx, 0.0, 1.0) + street)
    return base * 1.3, base  # blocks slightly elongated along the long site axis


def _noise_offsets(rng: np.random.Generator, n: int, amplitude: float) -> np.ndarray:
    t = np.linspace(0.0, 1.0, n)
    phases = rng.uniform(0, 2 * math.pi, size=2)
    freqs = rng.uniform(0.6, 1.6, size=2)
    wave = 0.65 * np.sin(2 * math.pi * freqs[0] * t + phases[0]) + 0.35 * np.sin(
        2 * math.pi * freqs[1] * 2 * t + phases[1]
    )
    offsets: np.ndarray = amplitude * wave
    return offsets


def _grid_lines(ctx: Ctx, rng: np.random.Generator) -> list[tuple[str, LineString]]:
    local = ctx.frame.to_local(ctx.boundary)
    minx, miny, maxx, maxy = local.bounds
    sx, sy = spacing(ctx)
    organic = float(pval(ctx.intent["network"].get("organicness"), 0.0))
    out: list[tuple[str, LineString]] = []
    for axis, s, lo, hi, a_lo, a_hi in (
        ("v", sx, minx, maxx, miny, maxy),
        ("h", sy, miny, maxy, minx, maxx),
    ):
        phase = float(rng.uniform(0.35, 0.65)) * s
        pos = lo + phase
        pad = 20.0
        n = max(2, int((a_hi - a_lo + 2 * pad) / 15.0))
        along = np.linspace(a_lo - pad, a_hi + pad, n)
        while pos < hi - s * 0.3:
            offs = _noise_offsets(rng, n, organic * 0.18 * s)
            if axis == "v":
                coords = [(pos + float(o), float(a)) for a, o in zip(along, offs, strict=True)]
            else:
                coords = [(float(a), pos + float(o)) for a, o in zip(along, offs, strict=True)]
            out.append((axis, LineString(coords)))
            pos += s
    return [(axis, ctx.frame.to_world(ln)) for axis, ln in out]


def _code_min_width(ctx: Ctx) -> float:
    """Street width the code pack asks for the governing building height (kernel 0.6.0: the
    tallest the intent allows; with typologies off, the lowest, as kernel 0.5.0 did).

    Every street may give access to plots, so streets narrower than the Reg. 19-style minimum for an
    ordinary building are widened (Constitution V); taller buildings are capped per plot in stage 4.
    """
    code = codecheck.for_ctx(ctx)
    if code is None:
        ctx.state["code_street_min"] = None
        return 0.0
    lowest = float(pval(ctx.intent["massing"].get("height_min"), 6.0))
    governing = min(lowest, codecheck.HIGH_RISE_M)
    if ctx.options.typology:
        # kernel 0.6.0: streets are sized for the tallest building they may serve (the intent's
        # maximum within the height limit), not the lowest
        tallest = float(pval(ctx.intent["massing"].get("height_max"), lowest))
        governing = min(tallest, ctx.limits.height_max_m)
    req = code.min_access_width(max(FLOOR_HEIGHT_M, governing))
    ctx.state["code_street_min"] = req
    return req.value if req else 0.0


#: a stub whose bearing is within this of a grid axis anchors a grid line (RFC-0012)
ALIGN_DEG = context_net.ALIGN_DEG

Candidate = tuple[str, LineString, tuple[int, ...]]  # axis, line, stubs it continues


Anchor = tuple[float, float, int]  # perpendicular position, along position, stub index


def _anchor_groups(
    ctx: Ctx, stubs: list[context_net.Stub], sx: float, sy: float
) -> dict[str, list[tuple[float, list[Anchor]]]]:
    """Stubs that line up with a grid axis, in the site frame, as (line position, anchors).

    ``v`` lines run along the local y axis, ``h`` lines along x. Two aligned stubs that face each
    other across the site (``pair_stubs``) share one line bent through both gates."""
    aligned: dict[int, tuple[str, float, float]] = {}
    for k, s in enumerate(stubs):
        p = ctx.frame.to_local(s.gate)
        ang = (math.degrees(math.atan2(s.bearing[1], s.bearing[0])) - ctx.frame.angle_deg) % 180.0
        if abs(ang - 90.0) <= ALIGN_DEG:
            aligned[k] = ("v", p.x, p.y)
        elif min(ang, 180.0 - ang) <= ALIGN_DEG:
            aligned[k] = ("h", p.y, p.x)
    groups: dict[str, list[tuple[float, list[Anchor]]]] = {"v": [], "h": []}
    used: set[int] = set()
    for i, j in context_net.pair_stubs(stubs, ctx.boundary, context_net.barriers(ctx.site)):
        if i not in aligned or j not in aligned or aligned[i][0] != aligned[j][0]:
            continue
        axis, pi, ai = aligned[i]
        _, pj, aj = aligned[j]
        if abs(pi - pj) > 0.35 * (sx if axis == "v" else sy):
            continue
        groups[axis].append(((pi + pj) / 2, [(pi, ai, i), (pj, aj, j)]))
        used.update((i, j))
    for k in sorted(aligned):
        if k not in used:
            axis, pk, ak = aligned[k]
            groups[axis].append((pk, [(pk, ak, k)]))
    return groups


def _anchored_positions(
    lo: float,
    hi: float,
    s: float,
    groups: list[tuple[float, list[Anchor]]],
    stubs: list[context_net.Stub],
) -> list[tuple[float, list[Anchor]]]:
    """Grid line positions through the anchor groups, filled at about ``s`` between them.

    Groups closer than half a block share one line (the pair, else the most major stub); single
    stubs within CONTINUED_TOL_M of it bend the line through their gate too."""

    def major(g: tuple[float, list[Anchor]]) -> tuple[int, int, float, int]:
        top = min(g[1], key=lambda a: (context_net.RANK[stubs[a[2]].cls], -stubs[a[2]].width))
        return (-len(g[1]), context_net.RANK[stubs[top[2]].cls], -stubs[top[2]].width, top[2])

    ordered = sorted(groups, key=lambda g: (g[0], g[1][0][2]))
    clusters: list[list[tuple[float, list[Anchor]]]] = []
    for g in ordered:
        if clusters and g[0] - clusters[-1][-1][0] <= 0.5 * s:
            clusters[-1].append(g)
        else:
            clusters.append([g])
    keys: list[tuple[float, list[Anchor]]] = []
    for cl in clusters:
        rep = min(cl, key=major)
        members = list(rep[1])
        for g in cl:
            if (
                g is not rep
                and len(g[1]) == 1
                and abs(g[0] - rep[0]) <= context_net.CONTINUED_TOL_M
            ):
                members.extend(g[1])
        keys.append((rep[0], members))
    out: list[tuple[float, list[Anchor]]] = []
    first = keys[0][0]
    k = 1
    while first - k * s > lo + s * 0.3:
        out.append((first - k * s, []))
        k += 1
    out.reverse()
    for i, (pos, members) in enumerate(keys):
        out.append((pos, members))
        if i + 1 < len(keys):
            gap = keys[i + 1][0] - pos
            n = max(0, round(gap / s) - 1)
            out.extend((pos + gap * j / (n + 1), []) for j in range(1, n + 1))
    last = keys[-1][0]
    k = 1
    while last + k * s < hi - s * 0.3:
        out.append((last + k * s, []))
        k += 1
    return out


def _anchored_grid_lines(
    ctx: Ctx, rng: np.random.Generator, stubs: list[context_net.Stub]
) -> list[Candidate]:
    """The stage 1 grid laid through the context stubs that line up with its axes (RFC-0012).

    Same frame, spacing and organic noise as ``_grid_lines``; the lines are positioned so that one
    passes through each aligned stub (its noise corrected to hit the gate exactly) and the rest
    are spread at about the usual spacing between them."""
    local = ctx.frame.to_local(ctx.boundary)
    minx, miny, maxx, maxy = local.bounds
    sx, sy = spacing(ctx)
    organic = float(pval(ctx.intent["network"].get("organicness"), 0.0))
    anchors = _anchor_groups(ctx, stubs, sx, sy)
    out: list[Candidate] = []
    for axis, s, lo, hi, a_lo, a_hi in (
        ("v", sx, minx, maxx, miny, maxy),
        ("h", sy, miny, maxy, minx, maxx),
    ):
        phase = float(rng.uniform(0.35, 0.65)) * s
        if anchors[axis]:
            positions = _anchored_positions(lo, hi, s, anchors[axis], stubs)
        else:
            positions = []
            pos = lo + phase
            while pos < hi - s * 0.3:
                positions.append((pos, []))
                pos += s
        pad = 20.0
        n = max(2, int((a_hi - a_lo + 2 * pad) / 15.0))
        along = np.linspace(a_lo - pad, a_hi + pad, n)
        for pos, members in positions:
            offs = _noise_offsets(rng, n, organic * 0.18 * s)
            if members:
                pts = sorted(
                    (a[1], a[0] - pos - float(np.interp(a[1], along, offs))) for a in members
                )
                offs = offs + np.interp(along, [p[0] for p in pts], [p[1] for p in pts])
            if axis == "v":
                coords = [(pos + float(o), float(a)) for a, o in zip(along, offs, strict=True)]
            else:
                coords = [(float(a), pos + float(o)) for a, o in zip(along, offs, strict=True)]
            out.append((axis, ctx.frame.to_world(LineString(coords)), tuple(a[2] for a in members)))
    return out


def _clear(grid: list[Candidate], fixed: list[LineString], zone: float) -> list[Candidate]:
    """Infill lines minus their stretches running parallel and close to the fixed streets."""
    if not fixed:
        return grid
    out: list[Candidate] = []
    for axis, part, members in grid:
        if members:  # a grid line continuing a context street is a continuation itself
            out.append((axis, part, members))
            continue
        for piece in context_net.clear_parallel(part, fixed, zone):
            if piece.length >= MIN_EDGE_LENGTH_M:
                out.append((axis, snap(piece), members))
    return out


def _connect_context(
    ctx: Ctx,
    stubs: list[context_net.Stub],
    grid: list[Candidate],
    locked_edges: list[Edge],
    access: list[Point],
    spacing_min: float,
) -> tuple[list[Candidate], list[context_net.ContextLine]]:
    """Methodology v1 step 1 (RFC-0012) for the stubs the grid does not already continue: through
    streets for pairs facing each other, extensions for the rest, connectors for long boundary
    gaps. Returns the infill grid cleared around them, and the new streets."""
    boundary = ctx.boundary
    barrier = context_net.barriers(ctx.site)
    crng = stage_rng(ctx.seed, context_net.CONTEXT_STREAM)
    organic = float(pval(ctx.intent["network"].get("organicness"), 0.0))
    zone = spacing_min * 0.45
    fixed = [e.geom for e in locked_edges]
    served = {k for _, _, members in grid for k in members}
    anchored = [g for _, g, members in grid if members]
    through = context_net.through_streets(
        boundary, stubs, organic, crng, barrier, skip=served, avoid=anchored, spacing=zone
    )
    grid = _clear(grid, [c.geom for c in through], zone)
    ext = context_net.extensions(
        boundary,
        stubs,
        through,
        barrier,
        fixed,
        [g for _, g, _ in grid],
        zone,
        skip=served,
    )
    grid = _clear(grid, [c.geom for c in ext], zone)
    placed = [*through, *ext]
    network = [*fixed, *(c.geom for c in placed), *(g for _, g, _ in grid)]
    conn = context_net.connectors(boundary, stubs, access, network, barrier)
    return grid, [*placed, *conn]


def superblock_lines(
    ctx: Ctx, candidates: list[Candidate], n: int, spacing_min: float
) -> tuple[set[int], set[int]]:
    """``(interior, boundary)`` candidate indices for superblocks of ``n`` blocks per side
    (RFC-0020): the grid lines of each axis are ranked by position (pieces of one clipped line
    share a rank); every ``n``-th line bounds a superblock, the others are its interior streets.
    Lines that continue the city's streets are boundaries (they carry through traffic). A site too
    small for one superblock boundary is one superblock: every grid line is interior."""
    ranks: dict[int, int] = {}
    for axis in ("v", "h"):
        pos = []
        for i, (a, geom, _members) in enumerate(candidates):
            if a != axis:
                continue
            c = ctx.frame.to_local(geom).centroid
            pos.append((c.x if axis == "v" else c.y, i))
        pos.sort()
        rank, last = -1, None
        for p, i in pos:
            if last is None or p - last > 0.3 * spacing_min:
                rank += 1
            last = p
            ranks[i] = rank
    interior: set[int] = set()
    boundary: set[int] = set()
    for i, (_a, _g, members) in enumerate(candidates):
        if members or (ranks.get(i, 0) + 1) % n == 0:
            boundary.add(i)
        else:
            interior.add(i)
    return interior, boundary


def _pedestrian_pick(
    candidates: Sequence[Candidate], pool: Sequence[int], target: float, rng: Any,
    network_m: float | None = None,
) -> set[int]:
    """Which candidate streets become pedestrian-only so that the *length* share of the **whole
    network** lands on ``target``.

    Three things this gets right that a rounded count did not:

    - the intent states a share of street **length**, which is what the design is measured on, so
      taking ``round(target x count)`` streets misses it whenever the streets differ in length, and
      on a small site, where the whole network is three or four streets, it rounds a stated 9% or
      19% down to nothing;
    - the share is of *all* the streets, not of the ones we are free to convert: measuring the pick
      against the pool alone delivers less than the ask wherever collectors and the streets that
      continue the city take part of the length (``network_m`` is that whole length);
    - streets are taken in the seeded order, so the same seed gives the same design.

    A street is taken while doing so brings the running share closer to the target than stopping
    would, which leaves the subset whose share of the network is nearest the ask."""
    if not pool or target <= 0:
        return set()
    order = [int(i) for i in rng.permutation(list(pool)).tolist()]
    length = {i: float(candidates[i][1].length) for i in pool}
    total = network_m if network_m and network_m > 0 else sum(length.values())
    if total <= 0:
        return set()
    chosen: set[int] = set()
    got = 0.0
    for i in order:
        after = (got + length[i]) / total
        if abs(after - target) < abs(got / total - target):
            chosen.add(i)
            got += length[i]
    return chosen


#: grid lines the block-size pass may take out: our own, not the city's and not a lock
_PRUNABLE = ("local", "lane", "pedestrian")
#: most grid lines one pass may take out (a guard, not a target)
MAX_PRUNE = 8


def _mean_block_m2(ctx: Ctx, edges: Sequence[Edge]) -> tuple[float, float]:
    """``(mean, largest)`` area of the blocks these streets leave inside the boundary."""
    road = union_all([e.geom.buffer(e.row_width / 2) for e in edges])
    land = overlay("difference", ctx.boundary, road)
    areas = sorted(
        p.area for p in getattr(land, "geoms", [land]) if p.geom_type == "Polygon" and p.area > 1.0
    )
    if not areas:
        return 0.0, 0.0
    return sum(areas) / len(areas), areas[-1]


def _deliver_block_size(ctx: Ctx, edges: list[Edge]) -> list[Edge]:
    """Take out our own grid lines until the blocks are the size the intent asks for.

    The grid is spaced for the intent's block size, but the streets that continue the surrounding
    city (RFC-0012) and any locked roads cut across it, so the blocks that come out can be half the
    size the intent states — the design then reads as a much finer grain than the brief asked for.
    This pass removes generated lines, one at a time and only while each removal brings the mean
    block area *closer* to the intent's block size, so the delivered grain matches the ask. It
    never touches a locked road, a street that continues the city, a collector reaching an access
    point, or the last line on an axis, and it stops before a block grows past the intent's largest
    block or past its longest block perimeter. What stopped it is recorded in
    ``state["block_size_cap"]`` so the design can say so.

    A **stated** amount of floor area comes first (RFC-0018): fewer, larger blocks hold fewer plots,
    and with the tower plates and the spacing floor unchanged that can cost the design the FSI the
    brief states. Where a stated FSI binds, the grain the data suggests yields to it and the pass
    does nothing, saying so."""
    if stated.fsi_stated(ctx):
        ctx.state["block_size_cap"] = {"stopped_by": "stated_fsi", "lines_removed": 0}
        return edges
    blocks_p = ctx.intent["blocks"]
    lo = float(pval(blocks_p.get("size_min"), 0.0))
    hi = float(pval(blocks_p.get("size_max"), 0.0))
    if lo <= 0 or hi <= 0:
        return edges
    target = (lo + hi) / 2.0
    perim_max = float(pval(ctx.intent["network"].get("block_perimeter_max"), 0.0))
    # a block of the intent's largest size, as a square, bounds how long a perimeter may get
    perim_cap = perim_max if perim_max > 0 else float("inf")
    mean, _ = _mean_block_m2(ctx, edges)
    if mean <= 0 or mean >= target:
        return edges
    kept = list(edges)
    removed: list[str] = []
    cap = ""
    for _ in range(MAX_PRUNE):
        options: list[tuple[float, float, str, Edge]] = []
        prunable = [
            e
            for e in kept
            if not e.locked and not e.context and e.cls in _PRUNABLE and not e.one_way
        ]
        for e in prunable:
            rest = [x for x in kept if x is not e]
            if not any(x.cls in _PRUNABLE or x.cls == "collector" for x in rest):
                continue  # never leave the site without an interior street
            m, big = _mean_block_m2(ctx, rest)
            if m <= 0 or abs(m - target) >= abs(mean - target):
                continue  # no closer to the ask
            if big > hi * 1.5 or 4.0 * math.sqrt(big) > perim_cap:
                cap = cap or "block_perimeter_max"
                continue
            options.append((abs(m - target), m, geom_key(e.geom), e))
        if not options:
            cap = cap or ("no_prunable_line" if not prunable else cap or "closest_reached")
            break
        options.sort(key=lambda o: (o[0], o[2]))
        _, mean, _, chosen = options[0]
        kept = [x for x in kept if x is not chosen]
        removed.append(chosen.cls)
    if removed or cap:
        ctx.state["block_size_cap"] = {
            "target_m2": round(target, 1),
            "mean_m2": round(mean, 1),
            "delivered": mean >= lo,
            "lines_removed": len(removed),
            "stopped_by": cap or "",
        }
    return kept


def run(ctx: Ctx) -> None:
    rng = stage_rng(ctx.seed, STAGE)
    net, mob = ctx.intent["network"], ctx.intent["mobility"]
    rows = net.get("row_width_by_level", {})
    splits = net.get("carriageway_split", {})
    sx, sy = spacing(ctx)
    code_min = _code_min_width(ctx)

    def width(cls: str) -> float:
        return max(
            float(pval(rows.get(cls), DEFAULT_ROW[cls])), ctx.limits.road_width_min_m, code_min
        )

    def carriage(cls: str, w: float) -> float:
        if cls == "pedestrian":
            return 0.0
        return w * float(pval(splits.get(cls), DEFAULT_CARRIAGE[cls]))

    def street(cls: str, w: float, one_way: bool = False) -> tuple[float, float]:
        """(row width, carriageway) of a new street, raised to the class minimums (kernel
        0.6.0: least carriageway and footpaths, :mod:`pingala_kernel.validation`)."""
        return validation.workable(cls, w, carriage(cls, w), one_way)

    car_level = pval(mob.get("car_access_level"), "full")
    widest = width("arterial")

    def inherited(context_cls: str, context_width: float) -> tuple[str, float]:
        """Class and width of a street continuing a context street: the context's, never below
        the code/brief minimum for the class, never wider than the brief's widest street."""
        cls = context_cls if car_level != "none" or context_cls == "pedestrian" else "lane"
        floor = width(cls)
        return cls, max(floor, min(context_width, max(floor, widest)))

    locked_edges: list[Edge] = []
    for lk in ctx.locks("road"):
        geom = shape(lk["geometry"])
        cls = lk.get("values", {}).get("class", "local")
        w = float(lk.get("values", {}).get("row_width_m", width(cls)))
        locked_edges.append(Edge(geom, cls, w, carriage(cls, w), False, True, f"R-NET-{cls}"))
    locked_zone = [e.geom.buffer(min(sx, sy) * 0.45) for e in locked_edges]

    stubs = (
        context_net.context_stubs(ctx.boundary, ctx.site)
        if context_net.has_context(ctx.site)
        else []
    )
    ctx.state["context_stubs"] = stubs
    raw: list[Candidate] = (
        _anchored_grid_lines(ctx, rng, stubs)
        if stubs
        else [(axis, ln, ()) for axis, ln in _grid_lines(ctx, rng)]
    )
    candidates: list[Candidate] = []
    for axis, ln, members in raw:
        for part in lines(overlay("intersection", ln, ctx.boundary)):
            if part.length < max(MIN_EDGE_LENGTH_M, validation.MIN_STREET_LENGTH_M):
                continue  # too short to work as a street
            if any(z.intersection(part).length > 0.5 * part.length for z in locked_zone):
                continue
            near = tuple(
                k for k in members if part.distance(stubs[k].gate) <= context_net.CONTINUED_TOL_M
            )
            candidates.append((axis, snap(part), near))

    access = [shape(p) for p in ctx.site["context"].get("access_points", [])]
    context_lines: list[context_net.ContextLine] = []
    if stubs:
        candidates, context_lines = _connect_context(
            ctx, stubs, candidates, locked_edges, access, min(sx, sy)
        )
    candidates.sort(key=lambda c: (c[0], geom_key(c[1])))
    # RFC-0020 superblocks: every n-th grid line bounds a superblock and carries the traffic; the
    # lines between are its calmed interior streets (pedestrian priority, no through traffic)
    blocks_per_side = round(float(pval(net.get("superblock"), 0.0)))
    interior, boundary = (
        superblock_lines(ctx, candidates, blocks_per_side, min(sx, sy))
        if blocks_per_side >= 2
        else (set(), set())
    )
    collectors: set[int] = set()
    if car_level != "none":
        pool = sorted(boundary) or list(range(len(candidates)))
        for pt in access:
            if candidates:
                collectors.add(min(pool, key=lambda i: (candidates[i][1].distance(pt), i)))
    ped_share = float(pval(mob.get("pedestrian_only_share"), 0.0))
    one_way_ratio = float(pval(mob.get("one_way_ratio"), 0.0))
    levels = int(pval(net.get("hierarchy_levels"), 3))

    edges: list[Edge] = list(locked_edges)
    for c in context_lines:
        if c.kind == "connector":
            cls = "local" if car_level != "none" else "lane"
            w = width(cls)
        else:
            cls, w = inherited(c.cls, c.width)
        w, cw = street(cls, w)
        edges.append(Edge(snap(c.geom), cls, w, cw, False, False, f"R-NET-{cls}", "", c.kind))
    # what the pedestrian share is measured against: every street the design will have
    network_m = sum(c[1].length for c in candidates) + sum(
        e.geom.length for e in edges
    )
    # a street that continues one of the city's *carrying* streets keeps that class (below), so
    # choosing it as pedestrian would be undone; it is left out of the choice rather than wasted.
    # A local street or lane continued into the site can be calmed, so it stays in.
    def calmable(i: int) -> bool:
        members = candidates[i][2]
        if not members:
            return True
        top = min((stubs[k] for k in members), key=lambda s: (context_net.RANK[s.cls], -s.width))
        return inherited(top.cls, top.width)[0] not in ("arterial", "collector")

    rest = [i for i in range(len(candidates)) if i not in collectors]
    free = [i for i in rest if calmable(i)]
    ped = _pedestrian_pick(candidates, free, ped_share, rng, network_m)
    if ped_share > 0 and not free and rest:
        # every interior street continues one of the city's: the share cannot be delivered here,
        # and the design says so rather than quietly reporting none
        ctx.state["pedestrian_cap"] = {
            "asked": round(ped_share, 4),
            "delivered": 0.0,
            "stopped_by": "streets_continue_the_city",
        }
    elif ped_share > 0:
        got = sum(candidates[i][1].length for i in ped) / network_m if network_m > 0 else 0.0
        if got < ped_share - 0.02:
            ctx.state["pedestrian_cap"] = {
                "asked": round(ped_share, 4),
                "delivered": round(got, 4),
                "stopped_by": "collectors_and_city_streets_take_the_rest",
            }
    # a four-level hierarchy needs lanes as well as local streets; they come out of the streets
    # that were *not* chosen as pedestrian, so the share the intent states is delivered whole
    # (it used to turn every other pedestrian street into a lane, halving the stated share)
    lanes: set[int] = set()
    if levels >= 4 and car_level != "none":
        spare = [i for i in rest if i not in ped and calmable(i)]
        lanes = {i for n, i in enumerate(sorted(spare)) if n % 2 == 0}
    for i, (_, geom, members) in enumerate(candidates):
        if car_level == "none":
            cls = "pedestrian" if i in ped else "lane"
        elif i in collectors:
            cls = "collector"
        elif i in ped:
            cls = "pedestrian"
        elif i in lanes:
            cls = "lane"
        else:
            cls = "local"
        w = width(cls)
        one_way = cls == "local" and bool(rng.random() < one_way_ratio)
        if i in interior and i not in collectors and not members:
            # a superblock's interior street: calmed, pedestrian priority, as wide as a local
            # street (the block grid keeps its size)
            cls, one_way = "pedestrian", False
            w = max(width("pedestrian"), width("local"))
        kind = ""
        if members:  # a grid line continuing a context street keeps its class and width
            top = min(
                (stubs[k] for k in members), key=lambda s: (context_net.RANK[s.cls], -s.width)
            )
            ctx_cls, ctx_w = inherited(top.cls, top.width)
            # a street the city uses to carry traffic is continued as it is; a local street or lane
            # continued into the site may be calmed where the design asks for pedestrian streets
            # (this is what calming an existing residential street means, as Barcelona's superilles
            # do), and it keeps the space it has rather than narrowing to a walkway's width
            calmable = ctx_cls not in ("arterial", "collector")
            if CLASS_RANK[ctx_cls] < CLASS_RANK[cls] and not (cls == "pedestrian" and calmable):
                cls, one_way = ctx_cls, False
            if cls == "pedestrian" and ctx_cls != "pedestrian":
                w, one_way = max(width("pedestrian"), ctx_w), False
            else:
                w = max(width(cls), ctx_w) if cls == ctx_cls else width(cls)
            kind = "aligned"
        w, cw = street(cls, w, one_way)
        edges.append(Edge(geom, cls, w, cw, one_way, False, f"R-NET-{cls}", "", kind))

    if blocks_per_side >= 2:
        ctx.state["superblock"] = {
            "blocks_per_side": blocks_per_side,
            "interior_streets": sum(1 for i in interior if i not in collectors),
            "boundary_streets": len(boundary),
        }
    edges = _deliver_block_size(ctx, edges)
    ctx.state["context_lines"] = {
        kind: sum(1 for e in edges if e.context == kind)
        for kind in ("aligned", "through", "extension", "connector")
    }
    edges.sort(key=lambda e: (not e.locked, CLASS_RANK[e.cls], geom_key(e.geom)))
    for i, e in enumerate(edges):
        e.id = f"e-{e.cls}-{i:03d}"
    ctx.state["edges"] = edges
    ctx.state["access_points"] = [Point(p.x, p.y) for p in access]
    ctx.state["road_union"] = snap(union_all([e.geom.buffer(e.row_width / 2) for e in edges]))
