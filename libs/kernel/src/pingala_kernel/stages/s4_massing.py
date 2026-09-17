"""Stage 4 — building massing with attractor-driven height fields.

Footprint = parcel minus the front setback from road corridors, limited to the building depth behind
the street edge, shrunk to the ground-coverage target. Heights follow the attractor height field
(plus seeded variation), snap to whole floors, and are capped by the height limit; floors are then
removed from the tallest buildings until the FSI cap holds.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from shapely import clip_by_rect
from shapely.geometry import Polygon

from pingala_kernel.core import (
    FLOOR_HEIGHT_M,
    Ctx,
    overlay,
    polygon_json,
    polygons,
    pval,
    r3,
    snap,
    stage_rng,
)

STAGE = 4
MIN_FOOTPRINT_M2 = 25.0
WALL_GAP_M = 0.05


@dataclass
class Building:
    id: str
    parcel_id: str
    footprint: Polygon
    floors: int
    use: str
    frontage_class: str | None
    stepbacks: list[dict[str, float]] = field(default_factory=list)
    arcade: bool = False
    facade: dict[str, Any] = field(default_factory=dict)
    rules: list[str] = field(default_factory=list)

    @property
    def height(self) -> float:
        return self.floors * FLOOR_HEIGHT_M

    @property
    def gross_area(self) -> float:
        return self.footprint.area * self.floors

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "parcel_id": self.parcel_id,
            "footprint": polygon_json(self.footprint),
            "height_m": r3(self.height),
            "floors": self.floors,
            "use": self.use,
            "stepbacks": self.stepbacks,
            "arcade": self.arcade,
            "facade": self.facade,
            "rule_refs": sorted(set(self.rules)),
        }


def _shrink_to(poly: Polygon, max_area: float) -> Polygon | None:
    if poly.area <= max_area:
        return poly
    lo, hi = 0.0, math.sqrt(poly.area)
    best: Polygon | None = None
    for _ in range(18):
        mid = (lo + hi) / 2
        parts = polygons(poly.buffer(-mid, join_style="mitre"))
        cand = max(parts, key=lambda p: p.area, default=None)
        if cand is None:  # shrunk away entirely: back off
            hi = mid
        elif cand.area <= max_area:
            best, hi = cand, mid
        else:
            lo = mid
    return best


def _trim_rear(
    poly: Polygon, roads: Any, setback: float, max_depth: float, max_area: float
) -> Polygon | None:
    """Reduce depth behind the street edge (keeping the full frontage) until area <= max_area."""
    if poly.area <= max_area:
        return poly
    # Buffer only the road corridor near this plot: buffering the whole district's road union
    # per iteration made this stage ~20x slower.
    reach = setback + max_depth + 1.0
    minx, miny, maxx, maxy = poly.bounds
    local_roads = clip_by_rect(roads, minx - reach, miny - reach, maxx + reach, maxy + reach)
    lo, hi = 1.0, max_depth
    best: Polygon | None = None
    for _ in range(10):  # ~1.4 cm depth precision over a 14 m range
        mid = (lo + hi) / 2
        cand = max(
            polygons(overlay("intersection", poly, local_roads.buffer(setback + mid, quad_segs=4))),
            key=lambda p: p.area,
            default=None,
        )
        if cand is None:
            lo = mid
        elif cand.area <= max_area:
            best, lo = cand, mid
        else:
            hi = mid
    return best


def _frontage_class(ctx: Ctx, parcel: Polygon) -> str | None:
    best: tuple[float, int, str] | None = None
    rank = {"arterial": 0, "collector": 1, "local": 2, "lane": 3, "pedestrian": 4}
    for e in ctx.state["edges"]:
        d = parcel.distance(e.geom) - e.row_width / 2
        if d < 1.5:
            key = (rank[e.cls], 0, e.cls)
            if best is None or key < best:
                best = key
    return best[2] if best else None


def run(ctx: Ctx) -> None:
    rng = stage_rng(ctx.seed, STAGE)
    m, edge = ctx.intent["massing"], ctx.intent["street_edge"]
    setback = max(ctx.limits.setback_front_m, float(pval(edge.get("setback"), 0.0)))
    depth = float(pval(m.get("building_depth"), 15.0))
    coverage = min(float(pval(m.get("ground_coverage"), 0.5)), ctx.limits.coverage_max)
    roads = ctx.state["road_union"]
    front_zone = snap(roads.buffer(setback))
    depth_zone = snap(roads.buffer(setback + depth))

    buildings: list[Building] = []
    for parcel in ctx.state["parcels"]:
        geom = snap(parcel.geom.buffer(-WALL_GAP_M, join_style="mitre"))
        geom = snap(overlay("difference", geom, front_zone))
        fclass = _frontage_class(ctx, parcel.geom)
        if fclass is not None:
            geom = snap(overlay("intersection", geom, depth_zone))
        part = max(polygons(geom), key=lambda p: (p.area, p.centroid.x, p.centroid.y), default=None)
        if part is None or part.area < MIN_FOOTPRINT_M2:
            continue
        if fclass is not None:
            part = _trim_rear(part, roads, setback, depth, coverage * parcel.geom.area)
        else:
            part = _shrink_to(part, coverage * parcel.geom.area)
        if part is None or part.area < MIN_FOOTPRINT_M2 or not part.is_valid:
            continue
        buildings.append(
            Building(
                f"bl-{parcel.id[2:]}",
                parcel.id,
                snap(part),
                1,
                "mixed" if fclass in ("arterial", "collector") else "residential",
                fclass,
            )
        )

    # height field
    hmin, hmax = float(pval(m.get("height_min"), 6.0)), float(pval(m.get("height_max"), 18.0))
    hmean, hvar = (
        float(pval(m.get("height_mean"), (hmin + hmax) / 2)),
        float(pval(m.get("height_variance"), 0.0)),
    )
    field_type = pval(m.get("height_field_type"), "attractor")
    cap_floors = max(1, math.floor(min(hmax, ctx.limits.height_max_m) / FLOOR_HEIGHT_M + 1e-9))
    min_floors = max(1, round(hmin / FLOOR_HEIGHT_M))
    attractors = ctx.state["attractors"]
    for b in buildings:
        c = b.footprint.centroid
        if field_type == "attractor" and attractors:
            f = max(a.influence(c.distance(a.position)) for a in attractors)
            h = hmin + (hmax - hmin) * f
        elif field_type == "gradient":
            minx, _, maxx, _ = ctx.boundary.bounds
            h = hmin + (hmax - hmin) * (c.x - minx) / max(maxx - minx, 1.0)
        else:
            h = hmean
        h += float(rng.normal(0.0, hvar * 0.35))
        b.floors = int(min(cap_floors, max(min_floors, round(h / FLOOR_HEIGHT_M))))
        b.floors = min(b.floors, math.floor(ctx.limits.height_max_m / FLOOR_HEIGHT_M + 1e-9)) or 1

    # FSI cap: remove floors from the tallest buildings first (deterministic tie-break by id)
    target = float(pval(m.get("fsi_target"), 1.5))
    fsi_cap = min(ctx.limits.fsi_max, target * 1.1)
    total = sum(b.gross_area for b in buildings)
    limit = fsi_cap * ctx.site_area
    if total > limit:
        order = sorted(buildings, key=lambda b: (-b.floors, b.id))
        while total > limit and any(b.floors > 1 for b in buildings):
            order.sort(key=lambda b: (-b.floors, b.id))
            tallest = order[0]
            tallest.floors -= 1
            total -= tallest.footprint.area
        if total > limit:  # still over with single storeys: drop smallest buildings
            for b in sorted(buildings, key=lambda b: (b.footprint.area, b.id)):
                if total <= limit:
                    break
                buildings.remove(b)
                total -= b.gross_area

    for rule in ("R-MAS-HEIGHT", "R-MAS-COVERAGE", "R-EDGE-SETBACK"):
        for b in buildings:
            b.rules.append(rule)
    stepback_rules = m.get("stepback_rules", [])
    for b in buildings:
        b.stepbacks = [
            {"above_m": r3(s["above_m"]), "depth_m": r3(s["depth_m"])}
            for s in stepback_rules
            if b.height > s["above_m"]
        ]
    buildings.sort(key=lambda b: b.id)
    ctx.state["buildings"] = buildings
