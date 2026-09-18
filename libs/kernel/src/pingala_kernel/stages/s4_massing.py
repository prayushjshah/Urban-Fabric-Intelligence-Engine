"""Stage 4 — building massing with attractor-driven height fields, honouring code limits.

Footprint = parcel minus the front setback from road corridors, limited to the building depth behind
the street edge, shrunk to the ground-coverage target.

Heights follow the height field ``h = h_low + (h_max - h_low) * f`` (``f`` normalised so the
strongest pull reaches the intent's maximum height, plus seeded variation), snap to whole floors and
are capped by the height limit. ``h_low`` starts at the intent's minimum height; when the built area
falls short of the FSI target it is raised (bisection) until the target is met or the mean height
reaches ``height_mean + height_variance``, the tallest the precedents' character allows. Floors are
then removed from the tallest buildings until the FSI cap holds.

With a code pack (T204, Constitution V) massing honours per-building limits geometrically:
- consecutive narrow plots of a row are combined so side open spaces still leave a floor plate;
- unless ``massing.plot_amalgamation`` is ``off`` (RFC-0007), back-to-back rows are merged into
  through plots, or rows are deepened into the courtyard behind them, wherever that permits more
  floor area (:mod:`pingala_kernel.stages.amalgamate`);
- unless ``massing.podium`` is ``off``, a tower may stand on a parking podium where the pack
  permits it (Reg. 37(31)); the tower records the podium height in ``base_m``, the podium is its
  own ``structure: podium`` building, and podium floors are FSI-exempt;
- the front set-back is the stricter of the intent and the code (e.g. DCPR Table 18A);
- each footprint is inset from its side and rear plot boundaries by the open space its height needs
  (DCPR Table A), and each plot takes the floor count with the most floor area among the heights the
  code allows there (Reg. 19 street-width band, Table A);
- plots with no street are left unbuilt;
- a check ↔ repair loop (at most :data:`REPAIR_PASSES` passes) re-fits any building still reported.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from shapely import clip_by_rect, union_all
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from pingala_kernel import codecheck
from pingala_kernel.codecheck import HIGH_RISE_M, CodeCheck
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
from pingala_kernel.stages.amalgamate import amalgamate
from pingala_kernel.stages.s3_parcels import Parcel

STAGE = 4
MIN_FOOTPRINT_M2 = 25.0
WALL_GAP_M = 0.05
#: code mode: narrower footprints are not usable buildings
MIN_BUILDING_WIDTH_M = 6.0
#: code mode: combined plots aim for buildings between these lengths along the street
MIN_BUILDING_LENGTH_M = 9.0
MAX_BUILDING_LENGTH_M = 30.0
#: yield lift stops when the mean height reaches height_mean + this many height_variance
MEAN_HEIGHT_ALLOWANCE = 1.0
REPAIR_PASSES = 3
MAIN_STREETS = ("arterial", "collector")
#: code mode, amalgamated plots: longest building along the street (the row plots keep
#: MAX_BUILDING_LENGTH_M). A character knob like MEAN_HEIGHT_ALLOWANCE; see docs/dcpr-yield.md.
MAX_AMALGAMATED_BUILDING_LENGTH_M = 45.0
#: tower on podium: parking levels in a podium, and the least parking floor area worth a podium
PODIUM_FLOORS = 1
MIN_PODIUM_PARKING_M2 = 100.0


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
    #: height of the podium this tower stands on (0 for a building on the ground)
    base_m: float = 0.0
    #: "building", or "podium" for a parking podium (Reg. 37(31)); podium floors are not FSI
    structure: str = "building"
    #: occupancy code rules are read for (a podium takes its tower's use); None means ``use``
    code_use: str | None = None

    @property
    def height(self) -> float:
        """Height above ground (DCPR Reg. 2(73)): a tower's includes the podium below it."""
        return self.base_m + self.floors * FLOOR_HEIGHT_M

    @property
    def counts_in_fsi(self) -> bool:
        """Floors used exclusively for parking are free of FSI (DCPR Reg. 31(1)(iii))."""
        return self.use != "parking"

    @property
    def gross_area(self) -> float:
        return float(self.footprint.area) * self.floors

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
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
        # RFC-0007: written only when they differ from the UPS defaults (base 0, "building"), so
        # designs without podiums keep their content hash
        if self.base_m > 0:
            out["base_m"] = r3(self.base_m)
        if self.structure != "building":
            out["structure"] = self.structure
        return out


# ------------------------------------------------------------------------------ parameters


@dataclass(frozen=True)
class Params:
    setback: float
    depth: float
    coverage: float
    hmin: float
    hmax: float
    hmean: float
    hvar: float
    field_type: str
    fsi_target: float
    min_floors: int
    cap_floors: int
    continuity: float

    @classmethod
    def from_ctx(cls, ctx: Ctx) -> Params:
        m, edge = ctx.intent["massing"], ctx.intent["street_edge"]
        hmin, hmax = float(pval(m.get("height_min"), 6.0)), float(pval(m.get("height_max"), 18.0))
        return cls(
            setback=max(ctx.limits.setback_front_m, float(pval(edge.get("setback"), 0.0))),
            depth=float(pval(m.get("building_depth"), 15.0)),
            coverage=min(float(pval(m.get("ground_coverage"), 0.5)), ctx.limits.coverage_max),
            hmin=hmin,
            hmax=hmax,
            hmean=float(pval(m.get("height_mean"), (hmin + hmax) / 2)),
            hvar=float(pval(m.get("height_variance"), 0.0)),
            field_type=str(pval(m.get("height_field_type"), "attractor")),
            fsi_target=float(pval(m.get("fsi_target"), 1.5)),
            min_floors=max(1, round(hmin / FLOOR_HEIGHT_M)),
            cap_floors=max(
                1, math.floor(min(hmax, ctx.limits.height_max_m) / FLOOR_HEIGHT_M + 1e-9)
            ),
            continuity=min(0.95, max(0.0, float(pval(edge.get("wall_continuity"), 0.8)))),
        )

    def floors(self, plan: PlotPlan, low: float) -> int:
        h = low + (self.hmax - low) * plan.field + plan.noise
        return int(min(self.cap_floors, max(self.min_floors, round(h / FLOOR_HEIGHT_M))))


# ------------------------------------------------------------------------------ geometry helpers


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


def _largest(geom: BaseGeometry) -> Polygon | None:
    return max(polygons(geom), key=lambda p: (p.area, p.centroid.x, p.centroid.y), default=None)


def _short_side(poly: Polygon) -> float:
    rect = poly.minimum_rotated_rectangle
    if not isinstance(rect, Polygon):
        return 0.0
    xs = list(rect.exterior.coords)
    return min(math.dist(xs[0], xs[1]), math.dist(xs[1], xs[2]))


def _margin(distance: float) -> float:
    """Geometric safety margin so polygonal buffers never land inside a required distance."""
    return 0.05 + 0.005 * distance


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


def _roads(ctx: Ctx, code: CodeCheck | None) -> BaseGeometry:
    """Street corridors footprints keep their front set-back from (with a code pack, adjacent site
    roads count too, because set-backs are measured from every street a plot faces)."""
    if code is None:
        roads: BaseGeometry = ctx.state["road_union"]
        return roads
    if "massing_roads" not in ctx.state:
        corridors = [ctx.state["road_union"], *(s.corridor for s in code.streets())]
        ctx.state["massing_roads"] = snap(union_all(corridors))
    roads = ctx.state["massing_roads"]
    return roads


# ------------------------------------------------------------------------------ plot plans


class PlotPlan:
    """One plot's buildable base footprint and the best building for a given number of floors."""

    def __init__(
        self,
        ctx: Ctx,
        code: CodeCheck | None,
        parcel: Parcel,
        params: Params,
        base: Polygon,
        fclass: str | None,
        front: float,
    ) -> None:
        self.ctx, self.code, self.parcel, self.params = ctx, code, parcel, params
        self.base, self.fclass, self.front = base, fclass, front
        self.use = "mixed" if fclass in MAIN_STREETS else "residential"
        self.plot = code.plot(parcel) if code is not None else None
        self.field = 0.0
        self.noise = 0.0
        self.margin_scale = 1.0
        self._fits: dict[int, Polygon | None] = {}
        self._insets: dict[tuple[float, float, float], Polygon | None] = {}
        self._bound: float | None = None

    @classmethod
    def create(
        cls,
        ctx: Ctx,
        code: CodeCheck | None,
        parcel: Parcel,
        params: Params,
        zones: dict[float, tuple[BaseGeometry, BaseGeometry]] | None = None,
    ) -> PlotPlan | None:
        fclass = _frontage_class(ctx, parcel.geom)
        use = "mixed" if fclass in MAIN_STREETS else "residential"
        front = params.setback
        if code is not None:
            plot = code.plot(parcel)
            if plot.access_width_m <= 0:
                return None  # no street: left unbuilt (reported in the rules)
            ref_height = min(params.cap_floors * FLOOR_HEIGHT_M, HIGH_RISE_M)
            front = max(front, code.rules(plot, use, ref_height).front)
        zones = {} if zones is None else zones
        if front not in zones:
            roads = _roads(ctx, code)
            pad = _margin(front) if code is not None else 0.0
            zones[front] = (
                snap(roads.buffer(front + pad)),
                snap(roads.buffer(front + params.depth)),
            )
        front_zone, depth_zone = zones[front]
        geom = snap(parcel.geom.buffer(-WALL_GAP_M, join_style="mitre"))
        geom = snap(overlay("difference", geom, front_zone))
        if fclass is not None:
            geom = snap(overlay("intersection", geom, depth_zone))
        part = _largest(geom)
        if part is None or part.area < MIN_FOOTPRINT_M2:
            return None
        return cls(ctx, code, parcel, params, part, fclass, front)

    # -------------------------------------------------------------------------- fitting

    def relax(self, scale: float) -> None:
        """Re-fit with larger geometric margins (repair loop)."""
        self.margin_scale = scale
        self._fits.clear()
        self._insets.clear()
        self._bound = None

    def footprint(self, floors: int) -> Polygon | None:
        if floors not in self._fits:
            self._fits[floors] = self._fit(floors)
        return self._fits[floors]

    def best(self, floors: int) -> tuple[int, Polygon] | None:
        """The floor count (at most ``floors``) and footprint with the most floor area."""
        best: tuple[int, Polygon] | None = None
        best_gross = 0.0
        for f in range(floors, 0, -1):
            if best is not None and f * self._area_bound() <= best_gross + 1e-6:
                break
            fp = self.footprint(f)
            if fp is not None and f * fp.area > best_gross + 1e-6:
                best, best_gross = (f, fp), f * fp.area
        return best

    def _area_bound(self) -> float:
        if self._bound is None:
            self._bound = float(self.base.area)
        return self._bound

    def _fit(self, floors: int) -> Polygon | None:
        if self.code is None or self.plot is None:  # same footprint at every height
            if (0.0, 0.0, 0.0) not in self._insets:
                self._insets[(0.0, 0.0, 0.0)] = self._finish(self.base)
            return self._insets[(0.0, 0.0, 0.0)]
        height = floors * FLOOR_HEIGHT_M
        if self.code.blocking(self.plot, self.use, height):
            return None
        rules = self.code.rules(self.plot, self.use, height)
        lim = self.ctx.limits
        key = (
            max(rules.side, lim.setback_side_m),
            max(rules.rear, lim.setback_rear_m),
            rules.front if rules.front > self.front else 0.0,
        )
        if key not in self._insets:
            self._insets[key] = self._inset(*key)
        return self._insets[key]

    def _inset(self, side: float, rear: float, front: float) -> Polygon | None:
        assert self.plot is not None
        poly: BaseGeometry = self.base
        for boundary, dist in (
            (self.plot.side_lines, side),
            (self.plot.rear_lines, rear),
            (self.plot.corridors, front),
        ):
            if dist > 0 and not boundary.is_empty:
                pad = _margin(dist) * self.margin_scale
                poly = overlay("difference", poly, boundary.buffer(dist + pad, quad_segs=8))
        return self._finish(_largest(poly))

    def _finish(self, part: Polygon | None) -> Polygon | None:
        if part is None:
            return None
        p = self.params
        cap = p.coverage * self.parcel.geom.area
        if self.fclass is not None:
            part = _trim_rear(part, _roads(self.ctx, self.code), self.front, p.depth, cap)
        else:
            part = _shrink_to(part, cap)
        if part is None or part.area < MIN_FOOTPRINT_M2 or not part.is_valid:
            return None
        if self.code is not None and _short_side(part) < MIN_BUILDING_WIDTH_M:
            return None
        out = snap(part)
        return out if isinstance(out, Polygon) and out.is_valid and not out.is_empty else None


# ------------------------------------------------------------------------------ plot combining


def _local_width(ctx: Ctx, geom: Polygon) -> float:
    minx, _, maxx, _ = ctx.frame.to_local(geom).bounds
    return float(maxx - minx)


def _join(a: Polygon, b: Polygon) -> Polygon | None:
    if a.distance(b) > 0.01:
        return None
    union = snap(overlay("union", a, b))
    return union if isinstance(union, Polygon) and union.is_valid else None


def _row_open_space(ctx: Ctx, code: CodeCheck, parcel: Parcel, p: Params) -> float:
    """Side open space the tallest allowed building would need on this row's first plot."""
    plot = code.plot(parcel)
    use = "mixed" if _frontage_class(ctx, parcel.geom) in MAIN_STREETS else "residential"
    for floors in range(p.cap_floors, 0, -1):
        height = floors * FLOOR_HEIGHT_M
        if not code.blocking(plot, use, height):
            return max(code.rules(plot, use, height).side, ctx.limits.setback_side_m)
    return 0.0


def _plot_widths(side: float, p: Params) -> tuple[float, float]:
    """Least and target plot width along the street for a side open space of ``side`` metres."""
    least = 2 * side + MIN_BUILDING_LENGTH_M
    target = min(max(2 * side / (1 - p.continuity), least), 2 * side + MAX_BUILDING_LENGTH_M)
    return least, target


def reference_floors(p: Params) -> int:
    """Floors at which plot layouts are compared: the character's mean-height allowance."""
    bound = min(p.hmax, p.hmean + MEAN_HEIGHT_ALLOWANCE * p.hvar)
    return int(min(p.cap_floors, max(p.min_floors, round(bound / FLOOR_HEIGHT_M))))


def combine_plots(ctx: Ctx, code: CodeCheck, parcels: list[Parcel], p: Params) -> list[Parcel]:
    """Combine consecutive plots of each row until side open spaces leave a usable building.

    The target plot width keeps the street wall close to the intent's wall continuity
    (``building / plot = continuity``) within sensible building lengths; a short remainder at the
    end of a row joins the plot before it.
    """
    rows: dict[str, list[Parcel]] = {}
    for parcel in parcels:
        rows.setdefault(parcel.row or parcel.id, []).append(parcel)
    out: list[Parcel] = []
    for key in sorted(rows, key=lambda k: rows[k][0].id):
        members = rows[key]
        side = _row_open_space(ctx, code, members[0], p)
        if side <= 0:
            out += members
            continue
        least, target = _plot_widths(side, p)
        groups: list[list[Parcel]] = []
        shapes: list[Polygon] = []
        for parcel in members:
            if groups and _local_width(ctx, shapes[-1]) < target:
                joined = _join(shapes[-1], parcel.geom)
                if joined is not None:
                    groups[-1].append(parcel)
                    shapes[-1] = joined
                    continue
            groups.append([parcel])
            shapes.append(parcel.geom)
        if len(groups) > 1 and _local_width(ctx, shapes[-1]) < least:
            joined = _join(shapes[-2], shapes[-1])
            if joined is not None:
                tail = groups.pop()
                groups[-1] = groups[-1] + tail
                shapes.pop()
                shapes[-1] = joined
        for group, geom in zip(groups, shapes, strict=True):
            first = group[0]
            if len(group) == 1:
                out.append(first)
                continue
            width = _local_width(ctx, geom)
            depth = max(g.depth for g in group)
            out.append(Parcel(first.id, first.block_id, geom, width, depth, first.row))
    out.sort(key=lambda parcel: parcel.id)
    return out


# ------------------------------------------------------------------------------ heights


def _height_field(ctx: Ctx, plans: list[PlotPlan], p: Params, rng: np.random.Generator) -> None:
    attractors = ctx.state["attractors"]
    raw: list[float] = []
    for plan in plans:
        c = plan.base.centroid
        if p.field_type == "attractor" and attractors:
            raw.append(max(a.influence(c.distance(a.position)) for a in attractors))
        elif p.field_type == "gradient":
            minx, _, maxx, _ = ctx.boundary.bounds
            raw.append((c.x - minx) / max(maxx - minx, 1.0))
        else:
            span = max(p.hmax - p.hmin, 1e-9)
            raw.append(min(1.0, max(0.0, (p.hmean - p.hmin) / span)))
    top = max(raw, default=0.0)
    normalise = (p.field_type == "attractor" and attractors) or p.field_type == "gradient"
    for plan, value in zip(plans, raw, strict=True):
        plan.field = (value / top if top > 0 else 0.0) if normalise else value
        plan.noise = float(rng.normal(0.0, p.hvar * 0.35))


def _gross(plans: list[PlotPlan], p: Params, low: float) -> float:
    total = 0.0
    for plan in plans:
        found = plan.best(p.floors(plan, low))
        if found is not None:
            total += found[0] * found[1].area
    return total


def _mean_height(plans: list[PlotPlan], p: Params, low: float) -> float:
    return statistics.fmean(p.floors(plan, low) for plan in plans) * FLOOR_HEIGHT_M


def choose_low_height(ctx: Ctx, plans: list[PlotPlan], p: Params) -> float:
    """Lowest ``h_low`` meeting the FSI target, within the character's mean-height allowance."""
    low = p.hmin
    goal = min(p.fsi_target, ctx.limits.fsi_max) * ctx.site_area
    if not plans or p.hmax <= p.hmin or _gross(plans, p, low) >= goal:
        return low
    bound = p.hmean + MEAN_HEIGHT_ALLOWANCE * p.hvar
    if _mean_height(plans, p, low) >= bound:
        return low
    high = p.hmax
    if _mean_height(plans, p, high) > bound:
        a, b = low, high
        for _ in range(24):
            mid = (a + b) / 2
            if _mean_height(plans, p, mid) <= bound:
                a = mid
            else:
                b = mid
        high = a
    if _gross(plans, p, high) < goal:
        return high
    a, b = low, high
    for _ in range(12):
        mid = (a + b) / 2
        if _gross(plans, p, mid) >= goal:
            b = mid
        else:
            a = mid
    return b


def _cap_fsi(ctx: Ctx, buildings: list[Building], p: Params) -> None:
    """Remove floors from the tallest buildings first (deterministic tie-break by id)."""
    fsi_cap = min(ctx.limits.fsi_max, p.fsi_target * 1.1)
    total = sum(b.gross_area for b in buildings)
    limit = fsi_cap * ctx.site_area
    if total <= limit:
        return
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


# ------------------------------------------------------------------------------ code repair


def _repair(
    ctx: Ctx, code: CodeCheck, buildings: list[Building], plans: dict[str, PlotPlan]
) -> int:
    """Check ↔ re-fit loop; returns the number of passes that found problems."""
    passes = 0
    for attempt in range(REPAIR_PASSES):
        bad = sorted({f.building_id for f in code.all_findings()})
        if not bad:
            break
        passes += 1
        by_id = {b.id: b for b in buildings}
        for bid in bad:
            b, plan = by_id[bid], plans[bid]
            plan.relax(2.0 ** (attempt + 1))
            found = plan.best(b.floors)
            if found is None:
                buildings.remove(b)
            else:
                b.floors, b.footprint = found
    return passes


def _code_summary(
    ctx: Ctx, code: CodeCheck, buildings: list[Building], plans: dict[str, PlotPlan], unbuilt: int
) -> dict[str, Any]:
    open_space: list[float] = []
    side_clause = ""
    for b in buildings:
        plan = plans[b.id]
        assert plan.plot is not None
        rules = code.rules(plan.plot, b.use, b.height)
        open_space += [v for v in (rules.side, rules.rear) if v > 0]
        side_clause = side_clause or next(
            (r.clause for r in rules.requirements if r.kind == "setback_side"), ""
        )
    widths = sorted(p.frontage for p in ctx.state["parcels"])
    return {
        "unbuilt_no_street": unbuilt,
        "open_space_m": (min(open_space), max(open_space)) if open_space else None,
        "open_space_clause": side_clause,
        "plot_width_m": statistics.median(widths) if widths else 0.0,
        "front_m": max((plan.front for plan in plans.values()), default=0.0),
        "front_clause": _front_clause(code, plans),
        "height_clauses": ctx.state.get("code_height_clauses", Counter()),
    }


def _front_clause(code: CodeCheck, plans: dict[str, PlotPlan]) -> str:
    for plan in sorted(plans.values(), key=lambda pl: -pl.front):
        if plan.plot is None:
            continue
        ref = min(plan.params.cap_floors * FLOOR_HEIGHT_M, HIGH_RISE_M)
        for req in code.rules(plan.plot, plan.use, ref).requirements:
            if req.kind == "setback_front" and req.value >= plan.front - 1e-9:
                return req.clause
        return ""
    return ""


# ------------------------------------------------------------------------------ stage


def run(ctx: Ctx) -> None:
    rng = stage_rng(ctx.seed, STAGE)
    code = codecheck.for_ctx(ctx)
    p = Params.from_ctx(ctx)
    zones: dict[float, tuple[BaseGeometry, BaseGeometry]] = {}
    cache: dict[tuple[str, str], PlotPlan | None] = {}

    def plan_for(parcel: Parcel) -> PlotPlan | None:
        key = (parcel.id, f"{parcel.geom.bounds}:{parcel.geom.area:.3f}")
        if key not in cache:
            cache[key] = PlotPlan.create(ctx, code, parcel, p, zones)
        return cache[key]

    if code is not None:
        raw = ctx.state["parcels"]
        rows = combine_plots(ctx, code, raw, p)
        if ctx.options.amalgamate:
            ref = reference_floors(p)

            def score(parcel: Parcel) -> float:
                plan = plan_for(parcel)
                found = plan.best(ref) if plan is not None else None
                return found[0] * float(found[1].area) if found is not None else 0.0

            def width(parcel: Parcel) -> tuple[float, float]:
                side = _row_open_space(ctx, code, parcel, p)
                return _plot_widths(side, p)[1], 2 * side + MAX_AMALGAMATED_BUILDING_LENGTH_M

            rows, decisions = amalgamate(ctx, raw, rows, score, width, code.min_plot())
            ctx.state["amalgamation"] = decisions
        ctx.state["parcels"] = rows

    plans: list[PlotPlan] = []
    unbuilt = 0
    for parcel in ctx.state["parcels"]:
        plan = plan_for(parcel)
        if plan is not None:
            plans.append(plan)
        elif code is not None and code.plot(parcel).access_width_m <= 0:
            unbuilt += 1

    _height_field(ctx, plans, p, rng)
    low = choose_low_height(ctx, plans, p)
    buildings: list[Building] = []
    plan_of: dict[str, PlotPlan] = {}
    limited: Counter[str] = Counter()
    for plan in plans:
        desired = p.floors(plan, low)
        found = plan.best(desired)
        if found is None:
            continue
        floors, footprint = found
        b = Building(
            f"bl-{plan.parcel.id[2:]}",
            plan.parcel.id,
            footprint,
            floors,
            plan.use,
            plan.fclass,
        )
        if code is not None and plan.plot is not None and floors < desired:
            limited.update(_limiting_clauses(code, plan, desired))
        buildings.append(b)
        plan_of[b.id] = plan
    ctx.state["code_height_clauses"] = limited
    _cap_fsi(ctx, buildings, p)
    ctx.state["buildings"] = buildings

    if code is not None:
        ctx.state["code_repair_passes"] = _repair(ctx, code, buildings, plan_of)
        ctx.state["code_massing"] = _code_summary(ctx, code, buildings, plan_of, unbuilt)
        if ctx.options.podium:
            podiums = add_podiums(ctx, code, buildings, plan_of, p)
            ctx.state["podium_clauses"] = sorted(
                {c for b in podiums for c in _podium_clauses(code, plan_of[b.id], b)}
            )
            buildings += podiums

    for rule in ("R-MAS-HEIGHT", "R-MAS-COVERAGE", "R-EDGE-SETBACK"):
        for b in buildings:
            b.rules.append(rule)
    for b in buildings:
        if b.base_m > 0 or b.structure == "podium":
            b.rules.append("R-MAS-PODIUM")
    if code is not None and ctx.state["code_massing"]["open_space_m"]:
        for b in buildings:
            b.rules.append("R-MAS-OPEN-SPACES")
    stepback_rules = ctx.intent["massing"].get("stepback_rules", [])
    for b in buildings:
        b.stepbacks = [
            {"above_m": r3(s["above_m"]), "depth_m": r3(s["depth_m"])}
            for s in stepback_rules
            if b.height > s["above_m"]
        ]
    buildings.sort(key=lambda b: b.id)
    ctx.state["buildings"] = buildings


def add_podiums(
    ctx: Ctx,
    code: CodeCheck,
    buildings: list[Building],
    plans: dict[str, PlotPlan],
    p: Params,
) -> list[Building]:
    """Tower on podium, chosen plot by plot where the code permits it and it yields more.

    A podium of :data:`PODIUM_FLOORS` parking levels is added under a building (which becomes the
    tower, lifted by the podium height) only when all of these hold:

    - the pack has podium rules (DCPR Reg. 37(31)) and they are met: plot area and podium height;
    - the tower keeps every floor and its footprint, so FSI floor area is unchanged, and it still
      passes every per-building check at its new height (Table A open spaces, Reg. 19 street width);
    - the building stays within the intent's height cap, is not a high-rise (Reg. 47(1)(B) podium
      fire-access limits are not encoded), and the mean building height stays within the
      character allowance (``MEAN_HEIGHT_ALLOWANCE``);
    - the podium (inset like a building of its own height, within ground coverage and building
      depth) holds the tower and adds at least :data:`MIN_PODIUM_PARKING_M2` of parking floor.

    Parking floors are free of FSI (Reg. 31(1)(iii)), so a podium never raises FSI: it yields more
    total floor area and puts parking above ground instead of in basements. Returns the podiums (the
    ring of podium around each tower, use ``parking``); towers are updated in place.
    """
    towers = [b for b in buildings if b.structure == "building"]
    if not towers:
        return []
    bound = min(p.hmax, p.hmean + MEAN_HEIGHT_ALLOWANCE * p.hvar)
    base = PODIUM_FLOORS * FLOOR_HEIGHT_M
    total = sum(b.height for b in towers)
    podiums: list[Building] = []
    for b in sorted(towers, key=lambda b: b.id):
        plan = plans[b.id]
        if plan.plot is None or b.base_m > 0:
            continue
        if code.podium_rules(plan.plot, plan.use, base) is None:
            break  # the pack has no podium rules: no podiums anywhere
        if b.height + base > min(HIGH_RISE_M, p.cap_floors * FLOOR_HEIGHT_M) + 1e-9:
            continue
        if (total + base) / len(towers) > bound + 1e-9:
            break
        slab = plan.footprint(PODIUM_FLOORS)
        if slab is None or slab.area < b.footprint.area + MIN_PODIUM_PARKING_M2:
            continue
        if not slab.buffer(0.01).contains(b.footprint):
            continue
        ring = snap(overlay("difference", slab, b.footprint))
        if not isinstance(ring, Polygon) or not ring.is_valid or ring.area < MIN_PODIUM_PARKING_M2:
            continue
        podium = Building(
            f"{b.id}-podium",
            b.parcel_id,
            ring,
            PODIUM_FLOORS,
            "parking",
            plan.fclass,
            structure="podium",
            code_use=b.use,
        )
        b.base_m = base
        if code.findings(plan.plot, b) or code.findings(plan.plot, podium):
            b.base_m = 0.0
            continue
        plans[podium.id] = plan
        podiums.append(podium)
        total += base
    return podiums


def _podium_clauses(code: CodeCheck, plan: PlotPlan, podium: Building) -> list[str]:
    assert plan.plot is not None
    rules = code.podium_rules(plan.plot, plan.use, podium.height)
    if rules is None:
        return []
    return sorted(
        {r.clause for r in rules.requirements if r.kind in ("height_max", "plot_area_min")}
    )


def _limiting_clauses(code: CodeCheck, plan: PlotPlan, desired: int) -> list[str]:
    assert plan.plot is not None
    height = desired * FLOOR_HEIGHT_M
    blocking = code.blocking(plan.plot, plan.use, height)
    if blocking:
        return list(blocking)
    rules = code.rules(plan.plot, plan.use, height)
    return sorted(
        {r.clause for r in rules.requirements if r.kind in ("setback_side", "setback_rear")}
    )
