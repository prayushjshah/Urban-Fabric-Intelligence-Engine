"""Stage 1 — access points and road hierarchy.

Approach: a street grid in the site's own frame (aligned with its minimum rotated rectangle), spaced
from intersection spacing / block size / block perimeter, bent by ``organicness`` with smooth seeded
noise, clipped to the boundary. Lines nearest the access points become collectors; a seeded share of
the rest become pedestrian-only lanes. Locked roads are inserted verbatim and suppress nearby
grid lines.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from shapely import union_all
from shapely.geometry import LineString, Point, shape

from pingala_kernel import codecheck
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

STAGE = 1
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
            "rule_refs": [self.rule],
        }


def spacing(ctx: Ctx) -> tuple[float, float]:
    net, blocks = ctx.intent["network"], ctx.intent["blocks"]
    inter = float(pval(net.get("intersection_spacing"), 80.0))
    avg_block = (
        float(pval(blocks.get("size_min"), 1500)) + float(pval(blocks.get("size_max"), 4500))
    ) / 2
    side_from_perimeter = float(pval(net.get("block_perimeter_max"), 400.0)) / 4
    base = min(max(inter, math.sqrt(avg_block)), side_from_perimeter * 1.25)
    base = max(base, 30.0)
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
    """Street width the code pack asks for even the lowest building the intent allows.

    Every street may give access to plots, so streets narrower than the Reg. 19-style minimum for an
    ordinary building are widened (Constitution V); taller buildings are capped per plot in stage 4.
    """
    code = codecheck.for_ctx(ctx)
    if code is None:
        ctx.state["code_street_min"] = None
        return 0.0
    lowest = float(pval(ctx.intent["massing"].get("height_min"), 6.0))
    req = code.min_access_width(max(FLOOR_HEIGHT_M, min(lowest, codecheck.HIGH_RISE_M)))
    ctx.state["code_street_min"] = req
    return req.value if req else 0.0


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

    locked_edges: list[Edge] = []
    for lk in ctx.locks("road"):
        geom = shape(lk["geometry"])
        cls = lk.get("values", {}).get("class", "local")
        w = float(lk.get("values", {}).get("row_width_m", width(cls)))
        locked_edges.append(Edge(geom, cls, w, carriage(cls, w), False, True, f"R-NET-{cls}"))
    locked_zone = [e.geom.buffer(min(sx, sy) * 0.45) for e in locked_edges]

    candidates: list[tuple[str, LineString]] = []
    for axis, ln in _grid_lines(ctx, rng):
        for part in lines(overlay("intersection", ln, ctx.boundary)):
            if part.length < MIN_EDGE_LENGTH_M:
                continue
            if any(z.intersection(part).length > 0.5 * part.length for z in locked_zone):
                continue
            candidates.append((axis, snap(part)))
    candidates.sort(key=lambda c: (c[0], geom_key(c[1])))

    access = [shape(p) for p in ctx.site["context"].get("access_points", [])]
    car_level = pval(mob.get("car_access_level"), "full")
    collectors: set[int] = set()
    if car_level != "none":
        for pt in access:
            if candidates:
                collectors.add(
                    min(range(len(candidates)), key=lambda i: (candidates[i][1].distance(pt), i))
                )
    ped_share = float(pval(mob.get("pedestrian_only_share"), 0.0))
    one_way_ratio = float(pval(mob.get("one_way_ratio"), 0.0))
    levels = int(pval(net.get("hierarchy_levels"), 3))

    edges: list[Edge] = list(locked_edges)
    rest = [i for i in range(len(candidates)) if i not in collectors]
    n_ped = round(ped_share * len(rest))
    ped = set(rng.permutation(rest)[:n_ped].tolist()) if rest else set()
    for i, (_, geom) in enumerate(candidates):
        if car_level == "none":
            cls = "pedestrian" if i in ped else "lane"
        elif i in collectors:
            cls = "collector"
        elif i in ped:
            cls = "pedestrian" if (levels < 4 or i % 2 == 0) else "lane"
        else:
            cls = "local"
        w = width(cls)
        one_way = cls == "local" and bool(rng.random() < one_way_ratio)
        edges.append(Edge(geom, cls, w, carriage(cls, w), one_way, False, f"R-NET-{cls}"))

    edges.sort(key=lambda e: (not e.locked, CLASS_RANK[e.cls], geom_key(e.geom)))
    for i, e in enumerate(edges):
        e.id = f"e-{e.cls}-{i:03d}"
    ctx.state["edges"] = edges
    ctx.state["access_points"] = [Point(p.x, p.y) for p in access]
    ctx.state["road_union"] = snap(union_all([e.geom.buffer(e.row_width / 2) for e in edges]))
