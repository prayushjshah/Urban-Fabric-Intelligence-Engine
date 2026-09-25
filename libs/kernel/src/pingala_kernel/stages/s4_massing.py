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

Plot vs buildable area (kernel 0.6.0, RFC-0013; ``blocks.typology`` not ``off``): each plot's
buildable area follows its block's typology (:class:`pingala_kernel.typology.Design`):

- front set-back = max(intent, typology, code); a corner plot keeps the larger of its front and
  side set-back from its other streets; side open space on free sides (none on party walls of rows,
  perimeter blocks, courtyard houses and informal fabric; one party wall per pair or run for
  semi-detached and open perimeter blocks) and rear open space grow with height where the typology
  breathes outward (gap between buildings >= k x height, ``k`` by climate); with a code pack every
  side is ``max(code, typology)``, so the code's marginal open spaces are hard minimums;
- rows keep the typology's building depth and coverage; towers and point blocks are compact plates
  in the middle of large lots; slabs are bars along the street with rear spacing >= 1.5 k x height;
- courtyard houses get a chowk (3-6 m) and attached buildings deeper than 15 m or covering more
  than 85% of their plot a light well (>= 8% of the footprint), or are reported without one;
- heights stay within the typology's character (e.g. courtyard houses <= 4 floors, towers >= 8);
  when the FSI target is not met, floors are added where the typology allows (taller first, up to
  the character allowance except for tall typologies), and what is still missing is reported.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from shapely import affinity, clip_by_rect, union_all
from shapely.geometry import Point, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points

from pingala_kernel import codecheck, heightpolicy, stated, uses, validation
from pingala_kernel import typology as typ
from pingala_kernel import volume as vol
from pingala_kernel.codecheck import HIGH_RISE_M, CodeCheck, Plot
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
from pingala_kernel.typology import Design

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
    #: block typology the building belongs to (RFC-0013); None = typology off
    typology: str | None = None
    #: the height was derived (a building without floors got one), see :mod:`validation`
    height_estimated: bool = False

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
        if self.typology is not None:
            out["typology"] = self.typology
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
            # the stated or the code's height caps; the data's upper height yields to a stated
            # FSI (owner's rule, :mod:`pingala_kernel.stated`)
            cap_floors=max(1, math.floor(stated.height_cap_m(ctx) / FLOOR_HEIGHT_M + 1e-9)),
            continuity=min(0.95, max(0.0, float(pval(edge.get("wall_continuity"), 0.8)))),
        )

    def floors(self, plan: PlotPlan, low: float) -> int:
        h = low + (self.hmax - low) * plan.field + plan.noise
        return int(min(plan.cap_floors, max(plan.min_floors, round(h / FLOOR_HEIGHT_M))))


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
    poly: Polygon,
    roads: Any,
    setback: float,
    max_depth: float,
    max_area: float,
    iterations: int = 10,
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
    for _ in range(iterations):  # 10: ~1.4 cm depth precision over a 14 m range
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


def _roads(ctx: Ctx, code: CodeCheck | None, every: bool = False) -> BaseGeometry:
    """Street corridors footprints keep their front set-back from (with a code pack or a block
    typology, adjacent site roads count too: set-backs are measured from every street a plot
    faces)."""
    if code is None and not every:
        roads: BaseGeometry = ctx.state["road_union"]
        return roads
    if "massing_roads" not in ctx.state:
        streets = codecheck.plot_index(ctx).streets()
        corridors = [ctx.state["road_union"], *(s.corridor for s in streets)]
        ctx.state["massing_roads"] = snap(union_all(corridors))
    roads = ctx.state["massing_roads"]
    return roads


# ------------------------------------------------------------------------------ plot plans


Zones = dict[tuple[float, float, bool], tuple[BaseGeometry, BaseGeometry]]


class PlotPlan:
    """One plot's buildable base footprint and the best building for a given number of floors.

    With a block typology (``design``) the buildable area follows its rules (module doc); without
    one (``blocks.typology: off``) the plot is filled to the intent's coverage and depth, exactly
    as kernel 0.5.0 did."""

    def __init__(
        self,
        ctx: Ctx,
        code: CodeCheck | None,
        parcel: Parcel,
        params: Params,
        base: Polygon,
        fclass: str | None,
        front: float,
        design: Design | None = None,
        party: BaseGeometry | None = None,
    ) -> None:
        self.ctx, self.code, self.parcel, self.params = ctx, code, parcel, params
        self.base, self.fclass, self.front = base, fclass, front
        self.use = plot_use(ctx, parcel, fclass)
        #: a courtyard block (one building around a shared court on the whole block, W2b)
        self.ring = ring_plot(parcel) and design is not None and design.ring_depth_m is not None
        self.plot = code.plot(parcel) if code is not None else None
        self.design = design
        self.party = party
        self.geo: Plot | None = None
        self.cap_floors = params.cap_floors
        #: the typology's character height (floors); kernel 0.8.0: the suggested height, not a cap
        self.character_floors = params.cap_floors
        self.min_floors = params.min_floors
        self.depth = params.depth
        self.coverage = params.coverage
        if design is not None:
            self.geo = codecheck.plot_index(ctx).plot(parcel)
            self.cap_floors = design.floors_cap(params.cap_floors)
            self.character_floors = self.cap_floors
            self.min_floors = min(self.cap_floors, max(params.min_floors, design.spec.min_floors))
            self.depth = design.depth_m
            self.coverage = min(design.coverage, ctx.limits.coverage_max)
            if self.ring and design.ring_coverage is not None:
                self.coverage = min(design.ring_coverage, ctx.limits.coverage_max)
        self.field = 0.0
        self.noise = 0.0
        self.margin_scale = 1.0
        #: where the tower plate stands in its lot (None = the middle), see :func:`stagger`
        self.anchor: tuple[float, float] | None = None
        #: floors -> light for the footprint fitted at that height (chowk / light well / missing)
        self.light: dict[int, str | None] = {}
        self._fits: dict[int, Polygon | None] = {}
        self._insets: dict[tuple[float, ...], Polygon | None] = {}
        self._regions: dict[tuple[float, ...], Polygon | None] = {}
        self._shaped: dict[tuple[int, float, bool], Polygon | None] = {}
        self._bound: float | None = None

    @classmethod
    def create(
        cls,
        ctx: Ctx,
        code: CodeCheck | None,
        parcel: Parcel,
        params: Params,
        zones: Zones | None = None,
        design: Design | None = None,
        party: BaseGeometry | None = None,
    ) -> PlotPlan | None:
        fclass = _frontage_class(ctx, parcel.geom)
        use = plot_use(ctx, parcel, fclass)
        front = params.setback
        depth = params.depth
        if design is not None:
            front = max(front, design.front_m)
            depth = design.depth_m
        if code is not None:
            plot = code.plot(parcel)
            if plot.access_width_m <= 0:
                return None  # no street: left unbuilt (reported in the rules)
            ref_height = min(params.cap_floors * FLOOR_HEIGHT_M, HIGH_RISE_M)
            front = max(front, code.rules(plot, use, ref_height).front)
        zones = {} if zones is None else zones
        key = (front, depth, design is not None)
        if key not in zones:
            roads = _roads(ctx, code, design is not None)
            pad = _margin(front) if code is not None else 0.0
            zones[key] = (
                snap(roads.buffer(front + pad)),
                snap(roads.buffer(front + depth)),
            )
        front_zone, depth_zone = zones[key]
        geom = snap(parcel.geom.buffer(-WALL_GAP_M, join_style="mitre"))
        geom = snap(overlay("difference", geom, front_zone))
        plate = design is not None and (design.plate_m is not None or ring_plot(parcel))
        if fclass is not None and not plate:  # towers and courtyard blocks stand free
            geom = snap(overlay("intersection", geom, depth_zone))
        part = _largest(geom)
        if part is None or part.area < MIN_FOOTPRINT_M2:
            return None
        return cls(ctx, code, parcel, params, part, fclass, front, design, party)

    # -------------------------------------------------------------------------- fitting

    def relax(self, scale: float) -> None:
        """Re-fit with larger geometric margins (repair loop)."""
        self.margin_scale = scale
        self._fits.clear()
        self._insets.clear()
        self._regions.clear()
        self._shaped.clear()
        self._bound = None

    def footprint(self, floors: int) -> Polygon | None:
        if floors not in self._fits:
            self._fits[floors] = self._fit(floors)
        return self._fits[floors]

    def best(self, floors: int) -> tuple[int, Polygon] | None:
        """The floor count (at most ``floors``) and footprint with the most floor area. A tall
        typology (towers: at least 8 floors) keeps to its least floors; only a code that caps the
        height there lets it go lower (without a code, a lot too small for a tower stays open)."""
        tall = self.design is not None and self.design.spec.min_floors > 1
        if tall and floors >= self.min_floors:
            found = self._best(floors, self.min_floors)
            if found is not None or self.code is None:
                return found
        return self._best(floors, 1)

    def _best(self, floors: int, lowest: int) -> tuple[int, Polygon] | None:
        best: tuple[int, Polygon] | None = None
        best_gross = 0.0
        for f in range(floors, lowest - 1, -1):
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
        if self.design is not None:
            return self._fit_design(floors)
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

    # -------------------------------------------------------------------------- typology

    def open_spaces(
        self, floors: int
    ) -> tuple[float, float, float, float, float, float] | None:
        """(free side, party side, rear, extra front, corner street side, hard rear) at
        ``floors``, each the larger of the code or user limit (a hard minimum on every side and
        rear line, party walls included) and the typology; None when the code rules the height
        out."""
        d, geo = self.design, self.geo
        assert d is not None and geo is not None
        height = floors * FLOOR_HEIGHT_M
        lim = self.ctx.limits
        code_side, code_rear, extra_front = lim.setback_side_m, lim.setback_rear_m, 0.0
        if self.code is not None and self.plot is not None:
            if self.code.blocking(self.plot, self.use, height):
                return None
            rules = self.code.rules(self.plot, self.use, height)
            code_side = max(code_side, rules.side)
            code_rear = max(code_rear, rules.rear)
            extra_front = rules.front if rules.front > self.front else 0.0
        free = 0.0 if d.spec.party_walls == 2 else d.side_at(height)
        side_free = max(code_side, free)
        rear = max(code_rear, d.rear_at(height))
        if (d.spec.gh_side or d.safety_gaps) and geo.access_width_m > 0:
            # free-standing buildings keep k x height to the buildings across the street too;
            # sized for a stated goal (``stated.sized_for_goal``), every building steps back from
            # a street narrower than the safety floor at its height (half of it on each side)
            need = (
                validation.required_gap(height, height)
                if d.safety_gaps
                else d.gap_to_height * height
            )
            across = (need - geo.access_width_m) / 2
            if across > max(self.front, extra_front) + 1e-9:
                extra_front = across
        street_side = max(self.front, extra_front, side_free) if geo.corner else 0.0
        return side_free, code_side, rear, extra_front, street_side, code_rear

    def attached(self, floors: int) -> bool:
        """Built to a side plot line (a party wall) at this height."""
        spaces = self.open_spaces(floors)
        return (
            self.design is not None
            and self.design.spec.party_walls > 0
            and spaces is not None
            and spaces[1] <= 0.0
        )

    def _fit_design(self, floors: int) -> Polygon | None:
        spaces = self.open_spaces(floors)
        if spaces is None:
            return None
        key = (*(round(x, 2) for x in spaces), float(floors if self._carves() else 0))
        if key not in self._insets:
            self._insets[key] = self._inset_design(floors, *spaces)
        return self._insets[key]

    def _carves(self) -> bool:
        """Whether the footprint may depend on height through its court (chowk / light well)."""
        d = self.design
        return d is not None and (
            d.spec.courtyard == "house" or d.spec.party_walls > 0 or self.ring
        )

    def _side_lines(self) -> tuple[BaseGeometry, BaseGeometry, BaseGeometry]:
        """(free side lines, party lines, rear lines) of the plot. Party lines are the boundary
        shared with the neighbours it is joined to (a corner plot's line to the row behind it
        may read as a rear line; it is a party wall too)."""
        d, geo = self.design, self.geo
        assert d is not None and geo is not None
        side, rear = geo.side_lines, geo.rear_lines
        if d.spec.party_walls == 0:
            return side, codecheck.EMPTY, rear
        zone = self.party
        if zone is None:
            if d.spec.party_walls == 2:
                return codecheck.EMPTY, side, rear
            return side, codecheck.EMPTY, rear
        rear_party = overlay("intersection", rear, zone) if not rear.is_empty else codecheck.EMPTY
        rear_free = overlay("difference", rear, zone) if not rear.is_empty else codecheck.EMPTY
        if d.spec.party_walls == 2:
            return codecheck.EMPTY, union_all([side, rear_party]), rear_free
        party = overlay("intersection", side, zone) if not side.is_empty else codecheck.EMPTY
        free = overlay("difference", side, zone) if not side.is_empty else codecheck.EMPTY
        return free, union_all([party, rear_party]), rear_free

    def _inset_design(
        self,
        floors: int,
        side_free: float,
        side_party: float,
        rear: float,
        extra_front: float,
        street_side: float,
        hard_rear: float,
    ) -> Polygon | None:
        poly = self._inset_lines(side_free, side_party, rear, extra_front, street_side, hard_rear)
        return self._finish_design(_largest(poly), floors)

    def _inset_lines(
        self,
        side_free: float,
        side_party: float,
        rear: float,
        extra_front: float,
        street_side: float,
        hard_rear: float,
    ) -> BaseGeometry:
        geo = self.geo
        assert geo is not None
        free, party, rear_lines = self._side_lines()
        poly: BaseGeometry = self.base
        for boundary, dist in (
            (free, side_free),
            (party, side_party),
            (rear_lines, rear),
            (geo.corridors, extra_front),
            (geo.other_corridors, street_side),
            # code / user limits hold on every side and rear line, party walls included
            (geo.side_lines, side_party),
            (geo.rear_lines, hard_rear),
        ):
            if dist > 0 and not boundary.is_empty:
                pad = _margin(dist) * self.margin_scale
                poly = overlay("difference", poly, boundary.buffer(dist + pad, quad_segs=8))
        return poly

    def _finish_design(
        self,
        part: Polygon | None,
        floors: int,
        cap: float | None = None,
        free: bool = False,
    ) -> Polygon | None:
        """The footprint in ``part`` (the buildable region) at ``floors``: at most ``cap`` m2
        (default: the typology's coverage of the plot). ``free`` (kernel 0.8.0, the "max
        footprint" preview and a plot at its height cap): the plate fills the buildable region
        after its margins, up to the code's coverage limit, instead of the typology's coverage,
        depth and tower plate."""
        d = self.design
        assert d is not None
        if part is None:
            return None
        full = self.free_cap() if free else self.coverage * self.parcel.geom.area
        cap = full if cap is None else min(cap, full)
        if self.ring:
            return self._ring(part, floors, cap)
        if free:
            fp = _shrink_to(part, cap)
        elif d.plate_m is not None:
            fp = self._plate(part, min(cap, d.plate_m**2))
        elif self.fclass is not None:
            fp = _trim_rear(
                part, _roads(self.ctx, self.code, True), self.front, self.depth, cap, 13
            )
        else:
            fp = _shrink_to(part, cap)
        if fp is None or fp.area < MIN_FOOTPRINT_M2 or not fp.is_valid:
            return None
        least = MIN_BUILDING_WIDTH_M if self.code is not None else MIN_TYPOLOGY_WIDTH_M
        if self.code is None and d.typology == "informal_organic":
            least = MIN_INFORMAL_WIDTH_M  # CEPT: informal units of 16-25 m2, 3-4 m wide
        if d.plate_m is not None:
            least = max(least, MIN_PLATE_WIDTH_M)  # a sliver is not a tower: the fallback takes it
        if _short_side(fp) < least:
            return None
        fp = self._court(fp, floors)
        out = snap(fp)
        return out if isinstance(out, Polygon) and out.is_valid and not out.is_empty else None

    def _ring(self, part: Polygon, floors: int, cap: float) -> Polygon | None:
        """A courtyard block's building: a ring of rooms along the buildable edge around one
        shared court (W2b). The ring is as deep as the typology's measured upper building depth
        allows while the court keeps at least ``max(6 m, k x height)`` across and the typology's
        measured interior open share of the plot, and the ring covers at most the typology's
        measured upper block coverage."""
        d = self.design
        assert d is not None and d.ring_depth_m is not None
        height = floors * FLOOR_HEIGHT_M
        court_min = max(typ.COURT_SIDE_M[1], d.gap_to_height * height)
        court_area = d.ring_court_share * self.parcel.geom.area
        least = MIN_BUILDING_WIDTH_M if self.code is not None else MIN_TYPOLOGY_WIDTH_M

        def ring_at(depth: float) -> Polygon | None:
            inner = part.buffer(-depth, join_style="mitre")
            courts = [g for g in polygons(inner) if _short_side(g) >= court_min]
            if not courts or sum(g.area for g in courts) < court_area:
                return None
            out = snap(overlay("difference", part, union_all(courts)))
            if not isinstance(out, Polygon) or not out.is_valid or out.is_empty:
                return None
            return out if out.area <= cap else None

        fp = ring_at(d.ring_depth_m)
        if fp is None:  # the deepest ring that keeps the court and the coverage
            lo, hi = least, d.ring_depth_m
            for _ in range(14):
                mid = (lo + hi) / 2
                got = ring_at(mid)
                if got is None:
                    hi = mid
                else:
                    fp, lo = got, mid
        if fp is None or fp.area < MIN_FOOTPRINT_M2:
            return None
        self.light[floors] = "court"
        return fp

    # -------------------------------------------------------------------------- volume (0.8.0)

    def free_cap(self) -> float:
        """Largest footprint (m2) the plot may take when the plate fills its buildable region:
        the code's (or user's) coverage limit, else the whole plot."""
        return min(1.0, self.ctx.limits.coverage_max) * float(self.parcel.geom.area)

    def region(self, floors: int) -> Polygon | None:
        """The buildable region at ``floors`` (typology mode): the plot after the set-backs,
        side and rear open spaces and gaps that height needs, before coverage shaping."""
        spaces = self.open_spaces(floors)
        if spaces is None:
            return None
        key = tuple(round(x, 2) for x in spaces)
        if key not in self._regions:
            part = _largest(self._inset_lines(*spaces))
            self._regions[key] = (
                part if part is not None and part.area >= MIN_FOOTPRINT_M2 else None
            )
        return self._regions[key]

    def shaped(
        self,
        floors: int,
        target: float,
        exclude: BaseGeometry | None = None,
        free: bool = False,
    ) -> Polygon | None:
        """A footprint at ``floors`` of about ``target`` m2 (never more), inside the buildable
        region minus ``exclude`` (the spacing other buildings need), shaped by the typology
        (rows keep their frontage, plates stay compact, courts are carved). ``target`` = inf
        gives the fullest footprint. Court carving takes area, so the ask is grown until the
        built footprint reaches ``target`` or the coverage allows no more. Without ``exclude``
        the result is cached (the same plot is shaped again by each mode)."""
        if exclude is None or exclude.is_empty:
            key = (floors, round(target, 1) if math.isfinite(target) else -1.0, free)
            if key not in self._shaped:
                self._shaped[key] = self._shape(floors, target, None, free)
            return self._shaped[key]
        return self._shape(floors, target, exclude, free)

    def _shape(
        self, floors: int, target: float, exclude: BaseGeometry | None, free: bool
    ) -> Polygon | None:
        part: BaseGeometry | None = self.region(floors)
        if part is None:
            return None
        if exclude is not None and not exclude.is_empty:
            part = _largest(overlay("difference", part, exclude))
            if part is None or part.area < MIN_FOOTPRINT_M2:
                return None
        assert isinstance(part, Polygon)
        full = self.free_cap() if free else self.coverage * self.parcel.geom.area
        want = min(target, full)
        ask = want
        fp = self._finish_design(part, floors, ask, free)
        for _ in range(4):
            if fp is None or fp.area >= want * (1 - SHAPE_TOL) or ask >= full - 1e-6:
                break
            ask = min(full, ask * want / max(fp.area, 1e-6))
            grown = self._finish_design(part, floors, ask, free)
            if grown is None or grown.area <= fp.area:
                break
            fp = grown
        return fp

    def _angle(self) -> float:
        geo = self.geo
        if geo is not None and geo.front_angle is not None:
            return math.degrees(geo.front_angle)
        return self.ctx.frame.angle_deg

    def _square(self, centre: Any, side: float) -> Polygon:
        sq = box(centre.x - side / 2, centre.y - side / 2, centre.x + side / 2, centre.y + side / 2)
        rotated: Polygon = affinity.rotate(sq, self._angle(), origin=centre)
        return rotated

    def _plate(self, part: Polygon, area: float) -> Polygon | None:
        """A compact tower plate of about ``area`` in the middle of the buildable area, or as near
        its :attr:`anchor` as the buildable area allows (staggered plates, W2a)."""
        side = math.sqrt(max(area, 0.0))
        for _ in range(6):
            inner = part.buffer(-side / 2)
            if not inner.is_empty:
                c = inner.centroid
                if not inner.contains(c):
                    c = inner.representative_point()
                if self.anchor is not None:
                    target = Point(self.anchor)
                    c = target if inner.contains(target) else nearest_points(inner, target)[0]
                return _largest(overlay("intersection", self._square(c, side), part))
            side *= 0.85
        return _shrink_to(part, area)

    def set_anchor(self, anchor: tuple[float, float] | None) -> None:
        """Place the tower plate as near ``anchor`` as its buildable area allows (None = the
        middle); footprints are fitted again."""
        self.anchor = anchor
        self._fits.clear()
        self._insets.clear()
        self._shaped.clear()

    def plate_region(self, floors: int, side: float) -> BaseGeometry | None:
        """Where a plate of ``side`` metres can stand at ``floors`` (its centre's area)."""
        spaces = self.open_spaces(floors)
        if spaces is None:
            return None
        part = _largest(self._inset_lines(*spaces))
        if part is None:
            return None
        inner = part.buffer(-side / 2)
        return None if inner.is_empty else inner

    def _court(self, fp: Polygon, floors: int) -> Polygon:
        """Carve the typology's chowk, or a light well into a deep / fully built attached
        building; record which (or that none fits) for the light and air report."""
        d = self.design
        assert d is not None
        self.light[floors] = None
        if d.spec.courtyard == "house":
            kind, area = "chowk", d.court_share * self.parcel.geom.area
            side = min(max(math.sqrt(area), typ.COURT_SIDE_M[0]), typ.COURT_SIDE_M[1])
        elif self.attached(floors) and (
            self._depth_of(fp) > typ.DEEP_M
            or fp.area / max(self.parcel.geom.area, 1.0) > typ.FULLY_BUILT
        ):
            kind, area = "light_well", typ.LIGHT_WELL_SHARE * fp.area
            side = max(math.sqrt(area), typ.COURT_SIDE_M[0])
        else:
            return fp
        inner = fp.buffer(-(side / 2 + COURT_RING_M), join_style="mitre")
        if inner.is_empty and kind == "chowk":  # a narrow house: a tighter ring of rooms
            inner = fp.buffer(-(side / 2 + COURT_RING_MIN_M), join_style="mitre")
        if inner.is_empty and kind == "light_well" and self.fclass is not None:
            # too narrow for a well: keep the building shallow enough to light from both faces
            roads = _roads(self.ctx, self.code, True)
            minx, miny, maxx, maxy = fp.bounds
            reach = self.front + typ.DEEP_M + 1.0
            local = clip_by_rect(roads, minx - reach, miny - reach, maxx + reach, maxy + reach)
            zone = local.buffer(self.front + typ.DEEP_M - 0.5, quad_segs=4)
            shallow = _largest(overlay("intersection", fp, zone))
            if (
                shallow is not None
                and shallow.area >= MIN_FOOTPRINT_M2
                and self._depth_of(shallow) <= typ.DEEP_M
                and shallow.area / max(self.parcel.geom.area, 1.0) <= typ.FULLY_BUILT
            ):
                self.light[floors] = "shallow"
                return shallow
        if inner.is_empty:
            self.light[floors] = "missing"
            return fp
        c = inner.centroid if inner.contains(inner.centroid) else inner.representative_point()
        carved = overlay("difference", fp, self._square(c, side))
        if not isinstance(carved, Polygon) or not carved.is_valid or len(carved.interiors) != 1:
            self.light[floors] = "missing"
            return fp
        self.light[floors] = kind
        return carved

    def podium_slab(self) -> Polygon | None:
        """A one-level podium's footprint: the buildable area at podium height within the
        typology's coverage (the tower plate above is much smaller)."""
        if self.design is None:
            return None
        spaces = self.open_spaces(PODIUM_FLOORS)
        if spaces is None:
            return None
        part = _largest(self._inset_lines(*spaces))
        if part is None:
            return None
        return _shrink_to(part, self.coverage * self.parcel.geom.area)

    def _depth_of(self, fp: Polygon) -> float:
        """Depth of the footprint away from its street (extent across the front's bearing)."""
        geo = self.geo
        if geo is None or geo.front_angle is None:
            return 0.0
        local = affinity.rotate(fp, -math.degrees(geo.front_angle), origin=(0, 0))
        _, miny, _, maxy = local.bounds
        return float(maxy - miny)


#: generic mode, with a typology: narrower footprints are not usable buildings
MIN_TYPOLOGY_WIDTH_M = 4.5
#: a shaped footprint within this share of its target counts as reaching it (geometric precision)
SHAPE_TOL = 0.005
MIN_INFORMAL_WIDTH_M = 3.0
#: towers and point blocks: least plate width (m), with a core and flats on two sides
MIN_PLATE_WIDTH_M = 12.0
#: rooms around a chowk / light well are at least this deep (a narrow courtyard house: 1.5 m)
COURT_RING_M = 2.5
COURT_RING_MIN_M = 1.5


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


def _enforce_fsi_cap(ctx: Ctx, buildings: list[Building]) -> int:
    """A hard FSI cap (a code's in Comply, or a user limit) is never exceeded, not even by the
    part of a floor that whole-floor placement rounds over.

    The volume solver aims at ``min(fsi_target, fsi_max)`` and places whole floors, so the total
    could land a fraction of a floor above the cap (a 12 ha site at a cap of 0.8 came out at
    0.801). Floors come off the tallest buildings first, deterministically by id, and only floor
    area that counts in FSI is counted. Returns the floors removed."""
    cap = ctx.limits.fsi_max
    if cap is None or cap == float("inf") or ctx.site_area <= 0:
        return 0
    limit = cap * ctx.site_area
    counted = [b for b in buildings if b.counts_in_fsi]
    total = sum(b.gross_area for b in counted)
    removed = 0
    while total > limit and any(b.floors > 1 for b in counted):
        tallest = min((b for b in counted if b.floors > 1), key=lambda b: (-b.floors, b.id))
        tallest.floors -= 1
        total -= tallest.footprint.area
        removed += 1
    return removed


def _cap_fsi(
    ctx: Ctx, buildings: list[Building], p: Params, least: dict[str, int] | None = None
) -> None:
    """Remove floors from the tallest buildings first (deterministic tie-break by id). With
    ``least`` (typology mode) no building goes below its typology's least floors (a tower stays a
    tower); when none can lose a floor, the smallest buildings are dropped instead."""
    fsi_cap = min(ctx.limits.fsi_max, p.fsi_target * 1.1)
    total = sum(b.gross_area for b in buildings)
    limit = fsi_cap * ctx.site_area
    if total <= limit:
        return
    if least is not None:
        while total > limit:
            free = [b for b in buildings if b.floors > max(1, least.get(b.id, 1))]
            if not free:
                break
            tallest = min(free, key=lambda b: (-b.floors, b.id))
            tallest.floors -= 1
            total -= tallest.footprint.area
        for b in sorted(buildings, key=lambda b: (b.footprint.area, b.id)):
            if total <= limit:
                break
            buildings.remove(b)
            total -= b.gross_area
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


# ------------------------------------------------------------------------------ typology


def _fallback_plan(
    ctx: Ctx,
    code: CodeCheck | None,
    parcel: Parcel,
    p: Params,
    zones: Zones,
    designs: dict[str, Design | None],
    party: dict[str, BaseGeometry],
) -> tuple[PlotPlan | None, str | None]:
    """The first typology down the plot's fallback chain (towers -> slabs -> open perimeter ...)
    whose buildable area holds a building; ``(None, None)`` when none does."""
    design = designs.get(parcel.block_id)
    sel = ctx.state.get("typology")
    climate = sel.climate.group if sel is not None else "unknown"
    index = int(parcel.block_id.rsplit("-", 1)[-1]) if parcel.block_id[-1:].isdigit() else 0
    seen: set[str] = set()
    while design is not None and design.spec.fallback and design.spec.fallback not in seen:
        name = design.spec.fallback
        seen.add(name)
        design = typ.design_for(ctx, name, index, climate)
        plan = PlotPlan.create(ctx, code, parcel, p, zones, design, party.get(parcel.id))
        if plan is not None and plan.best(plan.cap_floors) is not None:
            return plan, name
    return None, None


#: plots closer than this (m) are neighbours that can be joined
TOUCH_M = 0.05


def _joined(a: Polygon, b: Polygon) -> Polygon | None:
    """``a`` and ``b`` as one plot (a single valid polygon), or None."""
    union = snap(overlay("union", a, b))
    if not isinstance(union, Polygon):
        union = _largest(snap(overlay("union", a.buffer(TOUCH_M), b.buffer(TOUCH_M))))
        if union is None:
            return None
        union = snap(union.buffer(-TOUCH_M, join_style="mitre"))
    return union if isinstance(union, Polygon) and union.is_valid and not union.is_empty else None


def merge_small_plots(
    ctx: Ctx,
    code: CodeCheck | None,
    plans: list[PlotPlan],
    left: dict[str, str],
    p: Params,
    zones: Zones,
    designs: dict[str, Design | None],
) -> tuple[list[PlotPlan], int]:
    """Join each plot without a building (``left``: id -> reason) to a touching plot of its
    block, longest shared edge first, when the joined plot takes a building (its block's typology
    or the typology's fallback). Joined plots keep the neighbour's id; ``left`` keeps only what
    still has no building. Deterministic (plots by id). Returns the plans and how many plots were
    joined."""
    parcels: list[Parcel] = list(ctx.state["parcels"])
    by_id = {q.id: q for q in parcels}
    plan_of = {pl.parcel.id: pl for pl in plans}
    merged = 0
    for pid in sorted(left):
        if pid not in left or pid not in by_id:
            continue
        small = by_id[pid]
        near = [
            q
            for q in parcels
            if q.id != pid
            and q.id in by_id
            and q.block_id == small.block_id
            and q.geom.distance(small.geom) < TOUCH_M
        ]

        def shared(q: Parcel, small: Parcel = small) -> float:
            return float(q.geom.buffer(TOUCH_M).intersection(small.geom.exterior).length)

        # plots with a building first (they gain room), then longest shared edge
        near.sort(key=lambda q: (q.id not in plan_of, -round(shared(q), 2), q.id))
        for q in near:
            geom = _joined(q.geom, small.geom)
            if geom is None:
                continue
            frontage = max(q.frontage, small.frontage)
            joined = Parcel(q.id, q.block_id, geom, frontage, max(q.depth, small.depth), q.row)
            if code is not None and code.plot(joined).access_width_m <= 0:
                continue
            plan = PlotPlan.create(ctx, code, joined, p, zones, designs.get(q.block_id))
            if plan is None or plan.best(plan.cap_floors) is None:
                plan, _ = _fallback_plan(ctx, code, joined, p, zones, designs, {})
            if plan is None:
                continue
            by_id.pop(pid)
            by_id[q.id] = joined
            parcels = [joined if x.id == q.id else x for x in parcels if x.id != pid]
            plan_of.pop(q.id, None)
            plan_of[q.id] = plan
            left.pop(pid)
            left.pop(q.id, None)
            merged += 1
            break
    ctx.state["parcels"] = sorted(parcels, key=lambda q: q.id)
    return [plan_of[k] for k in sorted(plan_of)], merged


def to_open_space(ctx: Ctx, parcel_ids: list[str]) -> None:
    """Plots that can take no building even joined to a neighbour become pocket open spaces
    (counted in ``plots_open`` with their reason), never silently empty land."""
    from pingala_kernel.stages.s3_parcels import OpenSpace

    by_id = {q.id: q for q in ctx.state["parcels"]}
    spaces = list(ctx.state["open_spaces"])
    for pid in parcel_ids:
        q = by_id.get(pid)
        if q is not None and q.geom.area > 0:
            spaces.append(OpenSpace(f"os-pocket-plot-{pid}", q.geom, "pocket"))
    ctx.state["open_spaces"] = spaces


def _end_row(parcel: Parcel) -> bool:
    return parcel.row.endswith((":3", ":4"))


def party_zones(
    parcels: list[Parcel], designs: dict[str, Design | None]
) -> dict[str, BaseGeometry]:
    """The zone around the boundary a plot shares with the neighbours it is joined to (built as
    party walls): every touching plot of the block for rows, perimeter blocks, courtyard houses and
    informal fabric (so a corner plot joins the row behind it), the run partners for semi-detached
    pairs and open perimeter runs."""
    rows: dict[str, list[Parcel]] = {}
    by_block: dict[str, list[Parcel]] = {}
    for parcel in parcels:
        rows.setdefault(parcel.row or parcel.id, []).append(parcel)
        by_block.setdefault(parcel.block_id, []).append(parcel)
    out: dict[str, BaseGeometry] = {}
    for key in sorted(rows):
        members = sorted(rows[key], key=lambda q: q.id)
        design = designs.get(members[0].block_id)
        if design is None or design.spec.party_walls == 0:
            continue
        run_len = design.spec.run
        for k, parcel in enumerate(members):
            if design.spec.party_walls == 2:
                # the row, and the plots closing a perimeter block's ends (rows 3 and 4)
                group = [
                    q
                    for q in by_block[parcel.block_id]
                    if q is not parcel
                    and (q.row == parcel.row or _end_row(q) or _end_row(parcel))
                ]
            else:
                group = [
                    q
                    for j, q in enumerate(members)
                    if j // run_len == k // run_len and q is not parcel
                ]
            touching = [q.geom for q in group if q.geom.distance(parcel.geom) < 0.05]
            if touching:
                out[parcel.id] = union_all([g.buffer(0.3) for g in touching])
    return out


#: search radius (m) for the neighbours a tower plate keeps its distance from
STAGGER_REACH_M = 150.0
#: candidate plate positions per tower (points along the edge of where its centre may stand)
STAGGER_POINTS = 16
#: a moved plate keeps at least this share of its floor plate (FSI is not traded for air)
STAGGER_KEEP_AREA = 0.97


def _clear_ratio(fp: Polygon, height: float, others: list[tuple[Polygon, float]]) -> float:
    """Least clear distance to the other buildings over the taller one's height."""
    best = math.inf
    for g, h in others:
        d = float(fp.distance(g))
        best = min(best, d / max(height, h, 1e-6))
    return best


def stagger(
    ctx: Ctx,
    buildings: list[Building],
    plan_of: dict[str, PlotPlan],
    fit: Any = None,
) -> dict[str, int]:
    """Stagger tower plates inside their lots (W2a): towers and point blocks stand where the
    buildable area leaves the most air to the buildings around them (gap >= k x height), using the
    whole depth of the lot instead of its middle. Tallest first, two rounds; a plate moves only
    when it gains clear distance per height and keeps its floor area and floors. Deterministic.
    ``fit(plan, floors, area)`` re-fits a plate at its new anchor (kernel 0.8.0: the same plate
    area, conserving the plot's volume); default: the plan's full footprint."""
    sel = ctx.state.get("typology")
    k = typ.GAP_TO_HEIGHT.get(sel.climate.group if sel else "unknown", typ.GAP_TO_HEIGHT["unknown"])
    towers = [
        b
        for b in buildings
        if b.structure == "building"
        and plan_of[b.id].design is not None
        and plan_of[b.id].design.plate_m is not None  # type: ignore[union-attr]
    ]
    if len(towers) < 2:
        return {"moved": 0}
    moved: set[str] = set()
    for _ in range(2):
        for b in sorted(towers, key=lambda b: (-b.height, b.id)):
            plan = plan_of[b.id]
            reach = b.footprint.buffer(STAGGER_REACH_M)
            others = [
                (o.footprint, o.height)
                for o in buildings
                if o.parcel_id != b.parcel_id and o.footprint.intersects(reach)
            ]
            if not others:
                continue
            now = _clear_ratio(b.footprint, b.height, others)
            if now >= k - 1e-9:
                continue
            side = math.sqrt(b.footprint.area)
            region = plan.plate_region(b.floors, side)
            if region is None:
                continue
            ring = region.boundary if not region.boundary.is_empty else None
            points = [region.centroid]
            if ring is not None and ring.length > 0:
                points += [
                    ring.interpolate(i / STAGGER_POINTS, normalized=True)
                    for i in range(STAGGER_POINTS)
                ]
            old_anchor = plan.anchor
            best: tuple[float, Polygon, tuple[float, float]] | None = None
            for pt in points:
                anchor = (round(pt.x, 2), round(pt.y, 2))
                plan.set_anchor(anchor)
                fp = (
                    plan.footprint(b.floors)
                    if fit is None
                    else fit(plan, b.floors, float(b.footprint.area))
                )
                if fp is None or fp.area < STAGGER_KEEP_AREA * b.footprint.area:
                    continue
                r = _clear_ratio(fp, b.height, others)
                if best is None or r > best[0] + 1e-6:
                    best = (r, fp, anchor)
            if best is not None and best[0] > now + 0.01:
                plan.set_anchor(best[2])
                b.footprint = best[1]
                moved.add(b.id)
            else:
                plan.set_anchor(old_anchor)
    return {"moved": len(moved)}


def _drop_podiums_over_cap(buildings: list[Building], cap_m: float) -> list[Building]:
    """A tower that grew past the height cap after its podium was placed loses the podium.

    A podium is only refused up front (:func:`typology_podiums`, :func:`add_podiums`) at the
    height the tower had then; a later top-up can still add floors, and the podium's own height
    would push the building past a cap the brief stated. Dropping the podium costs above-ground
    parking, never floor area: podium floors are parking and never counted in FSI.
    """
    if not math.isfinite(cap_m):
        return buildings
    over = {
        b.parcel_id
        for b in buildings
        if b.structure == "building" and b.base_m > 0 and b.height > cap_m + 1e-9
    }
    if not over:
        return buildings
    for b in buildings:
        if b.structure == "building" and b.parcel_id in over:
            b.base_m = 0.0
    return [b for b in buildings if not (b.structure == "podium" and b.parcel_id in over)]


def typology_podiums(
    buildings: list[Building], plan_of: dict[str, PlotPlan], cap_m: float = math.inf
) -> list[Building]:
    """Point blocks on podiums without a code pack: a one-level parking podium around each
    tower plate where the lot holds one (podium floors are parking, not FSI).

    A podium lifts the tower it stands under, so a tower that would pass ``cap_m`` once lifted
    gets none: a height the brief states caps the whole building, podium included (the same
    guard :func:`add_podiums` applies under a code pack)."""
    out: list[Building] = []
    base_m = PODIUM_FLOORS * FLOOR_HEIGHT_M
    for b in sorted(buildings, key=lambda b: b.id):
        plan = plan_of[b.id]
        if plan.design is None or not plan.design.spec.podium or b.base_m > 0:
            continue
        if b.height + base_m > cap_m + 1e-9:
            continue
        slab = plan.podium_slab()
        if slab is None or not slab.buffer(0.01).contains(b.footprint):
            continue
        ring = snap(overlay("difference", slab, b.footprint))
        if not isinstance(ring, Polygon) or not ring.is_valid or ring.area < MIN_PODIUM_PARKING_M2:
            continue
        b.base_m = base_m
        podium = Building(
            f"{b.id}-podium",
            b.parcel_id,
            ring,
            PODIUM_FLOORS,
            "parking",
            plan.fclass,
            structure="podium",
            code_use=b.use,
            typology=b.typology,
        )
        plan_of[podium.id] = plan
        out.append(podium)
    return out


def fsi_shortfall(ctx: Ctx, buildings: list[Building], p: Params) -> dict[str, Any] | None:
    """Why the FSI target is not met (for the asked-vs-delivered report). Kernel 0.8.0: the
    built-up area is conserved, so a shortfall means the height caps bind on every plot that
    could take more; the caps are named with numbers."""
    goal_fsi = min(p.fsi_target, ctx.limits.fsi_max)
    built = sum(b.gross_area for b in buildings if b.counts_in_fsi) / ctx.site_area
    report = ctx.state.get("volume") or {}
    if goal_fsi <= 0 or built >= goal_fsi * (1 - vol.TOL) or not report.get("shortfall_m2"):
        return None
    designs = {b.design.typology: b.design for b in ctx.state["blocks"] if b.design is not None}
    at_cap = report.get("plots_at_cap") or {}
    capped = sorted(
        {
            b.typology
            for b in buildings
            if b.typology is not None
            and b.typology in designs
            and designs[b.typology].floors_cap(10**6) < 10**6
        }
    ) if at_cap.get("typology_character") else []
    reasons = ", ".join(
        f"{CAP_LABELS.get(k, k)} on {n} plot{'s' if n != 1 else ''}"
        for k, n in sorted(at_cap.items(), key=lambda kv: (-kv[1], kv[0]))
    )
    if capped:
        caps = ", ".join(
            f"{typ.LABELS[t]} up to {designs[t].floors_cap(p.cap_floors)} floors"
            + (f" ({designs[t].floors_basis})" if designs[t].floors_basis else "")
            for t in capped
        )
        text = (
            f"The height caps bind ({reasons}; {caps}), so {report['shortfall_m2']:,.0f} m2 of "
            f"floor area cannot be placed: the design reaches FSI {built:.2f} of {goal_fsi:.2f}."
        )
    else:
        text = (
            f"The height caps bind ({reasons or 'every plot is full'}), so "
            f"{report['shortfall_m2']:,.0f} m2 of floor area cannot be placed: FSI "
            f"{built:.2f} of {goal_fsi:.2f}."
        )
    no_room = int((ctx.state.get("open_plots") or {}).get("no_room", 0))
    if no_room:
        text += (
            f" {no_room} plot{'s are' if no_room != 1 else ' is'} left open: the safety spacing "
            "floor (max(3 m, 0.25 H) up to 15 m tall, max(6 m, 0.3 H) above, max(12 m, 0.3 H) "
            "next to a building above 24 m) leaves no room there beside the taller buildings."
        )
    if stated.fsi_stated(ctx):
        text = (
            f"You stated FSI {p.fsi_target:g}; only the safety floors, your own limits"
            + (" and the code" if ctx.limits.fsi_max < 1e9 else "")
            + f" bind it. {text}"
        )
    # W2b: the arithmetic behind it (land -> plots -> footprints -> floors)
    site = ctx.site_area
    fsi_buildings = [b for b in buildings if b.counts_in_fsi]
    held = {b.parcel_id for b in fsi_buildings}
    plots = sum(q.geom.area for q in ctx.state["parcels"] if q.id in held)
    footprint = sum(b.footprint.area for b in fsi_buildings)
    streets = float(overlay("intersection", ctx.state["road_union"], ctx.boundary).area)
    public = sum(
        s.geom.area for s in ctx.state["open_spaces"] if getattr(s, "public", True)
    )
    numbers: dict[str, float] = {}
    if plots > 0 and footprint > 0:
        floors = built * site / footprint
        numbers = {
            "streets_share": r3(streets / site),
            "public_open_share": r3(public / site),
            "built_plots_share": r3(plots / site),
            "plot_coverage": r3(footprint / plots),
            "mean_floors": round(floors, 1),
            "floors_needed": round(goal_fsi * site / footprint, 1),
        }
        code_min = ctx.limits.open_space_min
        text += (
            f" Streets take {streets / site:.0%} of the site and public open space "
            f"{public / site:.0%}"
            + (f" (the code asks for at least {code_min:.0%})" if code_min > 0 else "")
            + f"; built plots are {plots / site:.0%}, their buildings cover "
            f"{footprint / plots:.0%} "
            f"of them at {floors:.1f} floors on average (FSI {plots / site:.2f} x "
            f"{footprint / plots:.2f} x {floors:.1f} = {built:.2f}). The same footprints would "
            f"need {goal_fsi * site / footprint:.1f} floors to reach {goal_fsi:.2f}."
        )
    return {
        "goal_fsi": r3(goal_fsi),
        "achieved_fsi": r3(built),
        "typologies": capped,
        "text": text,
        **numbers,
    }


# ------------------------------------------------------------------------------ uses (W2b)


def plot_use(ctx: Ctx, parcel: Parcel, fclass: str | None) -> str:
    """The plot's use: the allocation from the intent's uses (:mod:`pingala_kernel.uses`) once
    it has run, else the street-class rule (mixed on main streets)."""
    plan = ctx.state.get("plot_use")
    if plan is not None and parcel.id in plan:
        use: str = plan[parcel.id]
        return use
    return uses.legacy_use(fclass)


def allocate_uses(ctx: Ctx, code: CodeCheck | None, p: Params) -> None:
    """Uses per plot from the intent (UPS 1.8.0); intents without ``uses`` keep the old rule."""
    if not uses.has_uses(ctx):
        return
    parcels = ctx.state["parcels"]
    by_id = {q.id: q for q in parcels}
    infos = [
        uses.PlotInfo(q.id, q.geom, _frontage_class(ctx, q.geom), uses.corner_of(ctx, q))
        for q in parcels
    ]
    civic_ok = None
    if code is not None:
        designs = {b.id: b.design for b in ctx.state["blocks"]}

        def civic_ok(info: uses.PlotInfo) -> bool:
            """The code has rules for a civic building at a height the plot's typology uses."""
            q = by_id[info.id]
            plot = code.plot(q)
            if plot.access_width_m <= 0:
                return False
            d = designs.get(q.block_id)
            top = d.floors_cap(p.cap_floors) if d is not None else p.cap_floors
            low = min(top, max(p.min_floors, d.spec.min_floors if d is not None else 1))
            return any(
                not code.blocking(plot, "civic", f * FLOOR_HEIGHT_M)
                for f in range(low, top + 1)
            )

    ctx.state["plot_use"] = uses.allocate(ctx, infos, civic_ok)


# ------------------------------------------------------------------------------ courtyard blocks


#: a courtyard block replaces its row plots when it holds this much more floor area
RING_MIN_GAIN = 0.02


def amalgamate_free(
    ctx: Ctx, p: Params, plan_for: Any, designs: dict[str, Design | None]
) -> list[Parcel]:
    """Plot amalgamation without a code pack (kernel 0.8.0, Explore mode and sites without a
    code): the same through-plot / deepened-row alternatives as the code-aware amalgamation
    (:mod:`pingala_kernel.stages.amalgamate`), kept where they hold more floor area at the
    typology's character height (the plot plan's own height cap), with plot widths from the
    typology's own side gaps. No minimum plot size applies (no code)."""
    from pingala_kernel.stages.amalgamate import MinPlot

    raw: list[Parcel] = ctx.state["parcels"]
    ref_h = reference_floors(p) * FLOOR_HEIGHT_M

    def score(parcel: Parcel) -> float:
        plan = plan_for(parcel)
        found = plan.best(plan.cap_floors) if plan is not None else None
        return found[0] * float(found[1].area) if found is not None else 0.0

    def width(parcel: Parcel) -> tuple[float, float]:
        d = designs.get(parcel.block_id)
        side = d.side_at(ref_h) if d is not None and d.spec.party_walls == 0 else 0.0
        return _plot_widths(side, p)[1], 2 * side + MAX_AMALGAMATED_BUILDING_LENGTH_M

    def free(q: Parcel) -> bool:  # rows sharing party walls have no side gaps to recover
        d = designs.get(q.block_id)
        return d is not None and d.spec.party_walls == 0

    loose = [q for q in raw if free(q)]
    if not loose:
        return raw
    rows, decisions = amalgamate(ctx, loose, loose, score, width, MinPlot())
    ctx.state["amalgamation"] = decisions
    return sorted([*rows, *(q for q in raw if not free(q))], key=lambda q: q.id)


def ring_plot(parcel: Parcel) -> bool:
    return parcel.row.endswith(":ring")


def _split_piece(ctx: Ctx, piece: Polygon, most: float) -> list[Polygon]:
    """``piece`` cut across its long side into equal parts of at most ``most`` m2."""
    n = max(1, math.ceil(piece.area / max(most, 1.0) - 1e-9))
    if n == 1:
        return [piece]
    local = ctx.frame.to_local(piece)
    minx, miny, maxx, maxy = local.bounds
    along_x = (maxx - minx) >= (maxy - miny)
    parts: list[Polygon] = []
    for k in range(n):
        if along_x:
            x0, x1 = minx + (maxx - minx) * k / n, minx + (maxx - minx) * (k + 1) / n
            cell = box(x0, miny - 1, x1, maxy + 1)
        else:
            y0, y1 = miny + (maxy - miny) * k / n, miny + (maxy - miny) * (k + 1) / n
            cell = box(minx - 1, y0, maxx + 1, y1)
        part = _largest(overlay("intersection", piece, ctx.frame.to_world(cell)))
        if part is not None and part.area > 0:
            parts.append(snap(part))
    return parts


def courtyard_blocks(
    ctx: Ctx,
    parcels: list[Parcel],
    p: Params,
    make_plan: Any,
) -> list[Parcel]:
    """FSI within the rules for typologies the code keeps from sharing walls (W2b).

    Where DCPR's side open spaces turn courtyard houses or fine-grain organic fabric into free-
    standing houses (their code form), each block piece may instead become one amalgamated plot
    with one building around a shared court: a courtyard block whose ring is inset from the plot
    edges by the code's open spaces, as deep as the typology's measured upper building depth,
    covering at most its measured upper block coverage, with a court at least ``k x height``
    across. Pieces larger than the typology's measured upper block area are cut into equal
    courtyard blocks. The courtyard block replaces the piece's plots only when it holds at least
    :data:`RING_MIN_GAIN` more floor area at the typology's height; decisions are recorded in
    ``ctx.state["courtyard_blocks"]``."""
    sel = ctx.state.get("typology")
    adapted = set(getattr(sel, "adapted", {}) or {})
    if not adapted:
        return parcels
    blocks = {b.id: b for b in ctx.state["blocks"]}
    pieces: dict[tuple[str, int], list[Parcel]] = {}
    for q in parcels:
        parts = q.row.split(":")
        if len(parts) < 3 or not parts[1].isdigit():
            continue
        pieces.setdefault((q.block_id, int(parts[1])), []).append(q)
    out = list(parcels)
    made = 0
    before = after = 0.0
    replaced: list[str] = []
    for (bid, piece_no), members in sorted(pieces.items()):
        b = blocks.get(bid)
        d = b.design if b is not None else None
        if b is None or d is None or d.typology not in adapted or d.ring_depth_m is None:
            continue
        if piece_no >= len(b.buildable):
            continue
        piece = b.buildable[piece_no]
        floors = d.floors_cap(p.cap_floors)

        def gross(plan: PlotPlan | None, floors: int = floors) -> float:
            found = plan.best(floors) if plan is not None else None
            return found[0] * float(found[1].area) if found is not None else 0.0

        old = sum(gross(make_plan(q)) for q in members)
        prof = typ.profile(d.typology, d.climate)
        q_area = prof.get("block_area_m2")
        most = q_area[2] if q_area else piece.area
        members = sorted(members, key=lambda q: q.id)
        rings: list[Parcel] = []
        for k, part in enumerate(_split_piece(ctx, piece, most)):
            pid = members[0].id if k == 0 else f"{members[0].id}r{k}"
            width, depth = codecheck.plot_dimensions(part)
            rings.append(Parcel(pid, bid, part, width, depth, f"{bid}:{piece_no}:ring"))
        new = sum(gross(make_plan(r)) for r in rings)
        if new <= old * (1 + RING_MIN_GAIN):
            continue
        gone = {q.id for q in members}
        out = [q for q in out if q.id not in gone] + rings
        replaced.append(f"{bid}:{piece_no}")
        made += len(rings)
        before += old
        after += new
        # the piece's middle is now the courtyard block's own court
        ctx.state["open_spaces"] = [
            s
            for s in ctx.state["open_spaces"]
            if not (getattr(s, "court", False) and s.block_id == bid and s.geom.intersects(piece))
        ]
    if made:
        ctx.state["courtyard_blocks"] = {
            "blocks": made,
            "pieces": replaced,
            "floor_area_rows_m2": round(before, 1),
            "floor_area_courtyard_blocks_m2": round(after, 1),
        }
    out.sort(key=lambda q: q.id)
    return out


def ring_courts(ctx: Ctx, buildings: list[Building], plan_of: dict[str, PlotPlan]) -> None:
    """The court inside each courtyard block is a shared green court (open space of its block)."""
    from pingala_kernel.stages.s3_parcels import OpenSpace

    spaces = list(ctx.state["open_spaces"])
    for b in sorted(buildings, key=lambda b: b.id):
        plan = plan_of.get(b.id)
        if plan is None or not plan.ring or b.structure != "building":
            continue
        for i, hole in enumerate(b.footprint.interiors):
            g = Polygon(hole)
            if g.area >= MIN_FOOTPRINT_M2 and g.is_valid:
                spaces.append(
                    OpenSpace(
                        f"os-court-{b.parcel_id}-{i}", snap(g), "green", court=True,
                        block_id=plan.parcel.block_id,
                    )
                )
    ctx.state["open_spaces"] = spaces


# ------------------------------------------------------------------------------ stage


def run(ctx: Ctx) -> None:
    rng = stage_rng(ctx.seed, STAGE)
    code = codecheck.for_ctx(ctx)
    p = Params.from_ctx(ctx)
    zones: Zones = {}
    cache: dict[tuple[str, str], PlotPlan | None] = {}
    designs = {b.id: b.design for b in ctx.state["blocks"]}

    def plan_for(parcel: Parcel, party: BaseGeometry | None = None) -> PlotPlan | None:
        design = designs.get(parcel.block_id)
        if party is not None:  # joined to its run partners: its own plan
            return PlotPlan.create(ctx, code, parcel, p, zones, design, party)
        key = (parcel.id, f"{parcel.geom.bounds}:{parcel.geom.area:.3f}")
        if key not in cache:
            cache[key] = PlotPlan.create(ctx, code, parcel, p, zones, design)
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
        if ctx.options.typology and ctx.options.amalgamate:
            rows = courtyard_blocks(ctx, rows, p, plan_for)
        ctx.state["parcels"] = rows
    elif ctx.options.typology and ctx.options.amalgamate:
        ctx.state["parcels"] = amalgamate_free(ctx, p, plan_for, designs)
    allocate_uses(ctx, code, p)
    cache.clear()  # plans made before the uses were known

    plans: list[PlotPlan] = []
    unbuilt = 0
    party = party_zones(ctx.state["parcels"], designs)
    open_plots: Counter[str] = Counter()
    fallbacks: Counter[str] = Counter()
    left: dict[str, str] = {}  # parcel id -> why it has no building yet
    for parcel in ctx.state["parcels"]:
        plan = plan_for(parcel, party.get(parcel.id))
        if code is not None and code.plot(parcel).access_width_m <= 0:
            left[parcel.id] = "no_street"
            continue
        if ctx.options.typology and (plan is None or plan.best(plan.cap_floors) is None):
            # a plot that can't take its typology gets the typology's lower fallback, with the
            # reason recorded; it is never left empty silently
            plan, used = _fallback_plan(ctx, code, parcel, p, zones, designs, party)
            if used:
                fallbacks[used] += 1
            if plan is None:
                left[parcel.id] = "too_small"
        if plan is not None:
            plans.append(plan)
    merged = 0
    if ctx.options.typology and left:
        # W2a: a plot with no building of its own joins a neighbouring plot of its block, so the
        # building there can use it; what still can't be built becomes a pocket open space
        plans, merged = merge_small_plots(ctx, code, plans, left, p, zones, designs)
        for why in left.values():
            open_plots[why] += 1
        if left:
            to_open_space(ctx, sorted(left))
    else:
        for why in left.values():
            open_plots[why] += 1
    unbuilt = open_plots["no_street"]
    ctx.state["open_plots"] = dict(open_plots)
    ctx.state["plot_fallbacks"] = dict(fallbacks)
    ctx.state["plots_merged"] = merged

    if ctx.options.typology:
        # kernel 0.8.0: data-backed height policy + volume conservation (module doc)
        buildings, plan_of = conserving_massing(ctx, code, plans, p, rng, unbuilt)
    else:
        buildings, plan_of = legacy_massing(ctx, code, plans, p, rng, unbuilt)
    buildings = _drop_podiums_over_cap(buildings, p.cap_floors * FLOOR_HEIGHT_M)
    # every building pair and street is checked (typology mode resolved spacing by reshaping)
    validation.run(ctx)
    ctx.state["buildings"] = buildings
    if ctx.options.typology:
        # W2a: a plot whose building the FSI cap, the code check or the spacing floor removed
        # is never silently empty: it becomes a pocket open space, counted with its reason
        built = {b.parcel_id for b in buildings}
        lost = sorted(q.id for q in ctx.state["parcels"] if q.id not in built and q.id not in left)
        if lost:
            open_plots["no_room"] += len(lost)
            ctx.state["open_plots"] = dict(open_plots)
            to_open_space(ctx, lost)
    for rule in ("R-MAS-HEIGHT", "R-MAS-COVERAGE", "R-EDGE-SETBACK"):
        for b in buildings:
            b.rules.append(rule)
    for b in buildings:
        if b.typology is not None:
            b.rules += ["R-BLK-TYPOLOGY", "R-MAS-BUILDABLE", "R-MAS-LIGHT"]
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
    ring_courts(ctx, buildings, plan_of)
    if uses.has_uses(ctx):
        ctx.state["uses_achieved"] = uses.achieved(
            ctx, buildings, {b.id: plan_of[b.id].fclass for b in buildings if b.id in plan_of}
        )
    if ctx.options.typology:
        ctx.state["fsi_shortfall"] = fsi_shortfall(ctx, buildings, p)


# ------------------------------------------------------------------------------ volume (0.8.0)


def _desired_floors(
    ctx: Ctx, plans: list[PlotPlan], p: Params, rng: np.random.Generator, pol: Any
) -> dict[str, int]:
    """Suggested floors per plot from the height policy (one seeded draw per plot, in plan
    order, as the old height field drew its noise)."""
    out: dict[str, int] = {}
    for plan in plans:
        noise = float(rng.normal(0.0, p.hvar * 0.35))
        h = heightpolicy.suggested_height(ctx, plan, p.hmean, noise, pol)
        plan.field = pol.plot(plan.parcel.id).factor
        plan.noise = noise
        n = min(round(h / FLOOR_HEIGHT_M), plan.character_floors)
        out[plan.parcel.id] = int(min(plan.cap_floors, max(plan.min_floors, n)))
    return out


def _fit_area(plan: PlotPlan, floors: int, area: float) -> Polygon | None:
    """A plate of about ``area`` at ``floors`` where the plan now anchors it (stagger)."""
    return plan.shaped(floors, area)


def _building(plan: PlotPlan, got: vol.Placed) -> Building:
    return Building(
        f"bl-{plan.parcel.id[2:]}",
        plan.parcel.id,
        got.footprint,
        got.floors,
        plan.use,
        plan.fclass,
        base_m=got.base_m,
        typology=plan.design.typology if plan.design is not None else None,
    )


def _sync(
    res: vol.Result, buildings: list[Building], plan_of: dict[str, PlotPlan] | None = None
) -> None:
    """The result follows the buildings (after stagger, the code repair, podiums). A building
    that grew past its allocation (the code repair re-fits full plates) is shaped back to it, so
    the goal, and with it the FSI cap, is never exceeded."""
    main = {b.parcel_id: b for b in buildings if b.structure == "building"}
    for pid in list(res.placed):
        b = main.get(pid)
        if b is None:
            res.placed.pop(pid)
            res.alloc[pid] = 0.0
            continue
        alloc = res.alloc.get(pid, 0.0)
        if plan_of is not None and b.gross_area > alloc * (1 + 1e-3) and b.id in plan_of:
            fp = plan_of[b.id].shaped(b.floors, alloc / b.floors)
            if fp is None or fp.area * b.floors > alloc * (1 + 1e-3):
                # shrink the (code-checked) footprint itself: it stays inside its open spaces
                fp = _shrink_to(b.footprint, alloc / b.floors)
            if fp is not None and fp.area * b.floors <= b.gross_area:
                b.footprint = snap(fp)
        res.placed[pid] = vol.Placed(b.floors, b.footprint, b.base_m)


def _apply(res: vol.Result, buildings: list[Building], plan_of: dict[str, PlotPlan],
           by_pid: dict[str, PlotPlan]) -> None:
    """The buildings follow the result (after a top-up or a reshape); podiums keep their slab
    around the tower's new plate (parking, not FSI)."""
    main = {b.parcel_id: b for b in buildings if b.structure == "building"}
    for pid, got in sorted(res.placed.items()):
        b = main.get(pid)
        if b is None:
            b = _building(by_pid[pid], got)
            buildings.append(b)
            plan_of[b.id] = by_pid[pid]
            main[pid] = b
            continue
        if b.floors == got.floors and b.footprint.equals(got.footprint):
            continue
        before = b.footprint
        b.floors, b.footprint, b.base_m = got.floors, got.footprint, got.base_m
        for pod in [x for x in buildings if x.parcel_id == pid and x.structure == "podium"]:
            ring = vol.podium_ring(pod.footprint, before, b.footprint)
            if ring is None:
                buildings.remove(pod)
                b.base_m = 0.0
                res.placed[pid] = vol.Placed(b.floors, b.footprint, 0.0)
            else:
                pod.footprint = ring
    for b in [b for b in buildings if b.parcel_id not in res.placed]:
        buildings.remove(b)


def _cap_reason(ctx: Ctx, p: Params, plan: PlotPlan, slot: vol.Slot, pol: Any) -> str:
    """Which cap keeps a plot at its capacity: the brief or intent height, the code, the
    typology's character, the context profile or the street envelope."""
    if slot.capacity_floors < plan.cap_floors:
        top = plan.cap_floors
        if plan.region(top) is None:
            if plan.code is not None and plan.plot is not None and plan.code.blocking(
                plan.plot, plan.use, top * FLOOR_HEIGHT_M
            ):
                return "code"
            return "plot_size"
        fp = plan.shaped(top, math.inf, None, True)
        if fp is not None and pol is not None and top * FLOOR_HEIGHT_M > pol.envelope_cap(
            plan.parcel.id, fp, float(plan.front)
        ) + 1e-6:
            return "street_envelope"
        return "plate_shrinks_with_height"
    pp = pol.plot(plan.parcel.id) if pol is not None else None
    if pp is not None and math.isfinite(pp.cap_m) and math.floor(
        pp.cap_m / FLOOR_HEIGHT_M + 1e-9
    ) <= plan.cap_floors:
        return "context_gradient"
    yields = stated.data_height_yields(ctx)
    if ctx.limits.height_max_m < (stated.MAX_HEIGHT_M if yields else p.hmax) - 1e-9:
        return "code_height_limit"
    if heightpolicy.explicit_height(ctx):
        return "brief_height"
    if yields:
        return "max_height"
    return "intent_height"


CAP_LABELS = {
    "brief_height": "the brief's maximum height",
    "intent_height": "the precedents' upper height",
    "max_height": "the tallest building Pingala models (300 m)",
    "code_height_limit": "the code's height limit",
    "code": "the code's rules at greater heights",
    "typology_character": "the typology's character height",
    "context_gradient": "the measured step near water or parks",
    "street_envelope": "the street envelope (daylight to the street)",
    "plate_shrinks_with_height": "open spaces that grow with height",
    "plot_size": "the plot's size (the safety gaps a taller building needs leave no floor plate)",
}


def conserving_massing(
    ctx: Ctx,
    code: CodeCheck | None,
    plans: list[PlotPlan],
    p: Params,
    rng: np.random.Generator,
    unbuilt: int,
) -> tuple[list[Building], dict[str, PlotPlan]]:
    """Typology mode, kernel 0.8.0 (:mod:`pingala_kernel.volume`): the height policy suggests
    and caps heights, the goal built-up area is allocated to the plots and consumed exactly;
    spacing is resolved by reshaping; the two previews consume the same allocation."""
    # kernel 0.8.0: a typology's character height is what the design suggests, not a cap: the
    # caps are the brief's or user's heights, the intent's upper height, the code (Comply), the
    # model-suggested height policy and the safety floors (spacing)
    for plan in plans:
        plan.cap_floors = max(plan.cap_floors, p.cap_floors)
    pol = heightpolicy.build(ctx, plans)
    ctx.state["height_policy_capped"] = heightpolicy.apply_caps(ctx, plans, pol)
    desired = _desired_floors(ctx, plans, p, rng, pol)
    goal = min(p.fsi_target, ctx.limits.fsi_max) * ctx.site_area
    plan_by = {plan.parcel.id: plan for plan in plans}
    volume = vol.Volume(ctx, plans, desired, pol, goal)
    volume.allocate()
    res = volume.solve("as_designed", {k: s.alloc for k, s in volume.slots.items()}, {})
    buildings: list[Building] = []
    plan_of: dict[str, PlotPlan] = {}
    limited: Counter[str] = Counter()
    for pid in sorted(res.placed):
        plan = plan_by[pid]
        b = _building(plan, res.placed[pid])
        if code is not None and plan.plot is not None and b.floors < desired[pid]:
            limited.update(_limiting_clauses(code, plan, desired[pid]))
        buildings.append(b)
        plan_of[b.id] = plan
    ctx.state["code_height_clauses"] = limited
    # W2a: tower plates staggered for air, keeping their plate area (volume conserved)
    moved = stagger(ctx, buildings, plan_of, _fit_area)["moved"]
    if moved:
        ctx.state["tower_trade"] = {"plates_moved": moved}
    _sync(res, buildings, plan_of)
    volume.top_up(res)
    _apply(res, buildings, plan_of, plan_by)
    ctx.state["buildings"] = buildings
    ctx.state["plan_of"] = plan_of

    if code is None:
        # a stated height caps the whole building, podium included
        buildings += typology_podiums(buildings, plan_of, p.cap_floors * FLOOR_HEIGHT_M)
    if code is not None:
        ctx.state["code_repair_passes"] = _repair(ctx, code, buildings, plan_of)
        _sync(res, buildings, plan_of)
        volume.top_up(res)
        _apply(res, buildings, plan_of, plan_by)
        ctx.state["code_massing"] = _code_summary(ctx, code, buildings, plan_of, unbuilt)
        if ctx.options.podium:
            podiums = add_podiums(ctx, code, buildings, plan_of, p)
            ctx.state["podium_clauses"] = sorted(
                {c for b in podiums for c in _podium_clauses(code, plan_of[b.id], b)}
            )
            buildings += podiums
    _sync(res, buildings)
    gross_before = sum(g.gross for g in res.placed.values())
    podiums_of = _podiums_by_plot(buildings)
    volume.fixed = podiums_of
    reshaped = _resolve_spacing(volume, res, buildings, plan_of, plan_by, "as_designed")
    if _trim_close(buildings, res):
        _sync(res, buildings)
    volume.top_up(res)
    _apply(res, buildings, plan_of, plan_by)
    if _trim_close(buildings, res):  # a top-up plate may land within centimetres again
        _sync(res, buildings)
    _enforce_fsi_cap(ctx, buildings)
    gross_after = sum(b.gross_area for b in buildings if b.counts_in_fsi)
    ctx.state["buildings"] = buildings
    ctx.state["volume"] = _volume_report(
        ctx, p, volume, res, buildings, pol, reshaped, max(0.0, gross_before - gross_after)
    )
    ctx.state["previews"] = _previews(ctx, volume, res, buildings, plan_of, plan_by)
    return buildings, plan_of


def _volume_report(
    ctx: Ctx,
    p: Params,
    volume: vol.Volume,
    res: vol.Result,
    buildings: list[Building],
    pol: Any,
    reshaped: int,
    lost_to_spacing: float,
) -> dict[str, Any]:
    """``metrics.block_metrics.volume``: the invariant and where the floor area went."""
    main = {b.parcel_id: b for b in buildings if b.structure == "building" and b.counts_in_fsi}
    built = sum(b.gross_area for b in main.values())
    dev = 0.0
    for pid, b in main.items():
        alloc = res.alloc.get(pid, 0.0)
        if alloc > 0:
            dev = max(dev, abs(b.gross_area - alloc) / alloc)
    short = max(0.0, volume.goal - built)
    if short <= volume.goal * vol.TOL:
        short = 0.0
    capped: Counter[str] = Counter()
    for pid, b in main.items():
        slot = volume.slots[pid]
        plan = slot.plan
        if b.floors >= plan.cap_floors or b.gross_area >= slot.capacity * (1 - vol.TOL):
            capped[_cap_reason(ctx, p, plan, slot, pol)] += 1
    moved = sum(
        abs(res.alloc.get(k, 0.0) - s.alloc_initial) for k, s in volume.slots.items()
    ) / 2
    above = sorted(
        {
            volume.slots[pid].plan.design.typology
            for pid, b in main.items()
            if volume.slots[pid].plan.design is not None
            and b.floors > volume.slots[pid].plan.character_floors
        }
    )
    n_above = sum(
        1 for pid, b in main.items() if b.floors > volume.slots[pid].plan.character_floors
    )
    return {
        "goal_m2": round(volume.goal, 1),
        "built_m2": round(built, 1),
        "allocated_m2": round(sum(res.alloc.get(k, 0.0) for k in main), 1),
        "shortfall_m2": round(short, 1),
        "plots": len(main),
        "max_plot_deviation": r3(dev),
        "tolerance": vol.TOL,
        "moved_between_plots_m2": round(moved, 1),
        "reshaped_for_spacing": reshaped,
        "lost_to_spacing_m2": round(lost_to_spacing, 1),
        "plots_at_cap": dict(sorted(capped.items())),
        # kernel 0.8.0: character heights are suggestions; buildings rise above them only to
        # hold the built-up area
        "above_character_height": n_above,
        "above_character_typologies": above,
        "method": (
            "Built-up area = FSI goal x site area, allocated to plots by the height policy's "
            "suggested floors x the typology's plate, each plot consuming its allocation "
            "(plate x floors); what a plot cannot hold goes to plots with room."
        ),
    }


def _preview_json(b: Building) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": b.id,
        "parcel_id": b.parcel_id,
        "footprint": polygon_json(b.footprint),
        "height_m": r3(b.height),
        "floors": b.floors,
    }
    if b.base_m > 0:
        out["base_m"] = r3(b.base_m)
    if b.structure != "building":
        out["structure"] = b.structure
    return out


def _previews(
    ctx: Ctx,
    volume: vol.Volume,
    res: vol.Result,
    buildings: list[Building],
    plan_of: dict[str, PlotPlan],
    plan_by: dict[str, PlotPlan],
) -> dict[str, Any]:
    """The design's three massings of the same built-up area (RFC-0019): as designed, max
    height and max footprint; each consumes the as-designed allocation per plot."""
    area = ctx.site_area
    main = {b.parcel_id: b for b in buildings if b.structure == "building" and b.counts_in_fsi}
    allocs = {pid: b.gross_area for pid, b in main.items()}
    bases = {pid: b.base_m for pid, b in main.items()}
    podiums = [b for b in buildings if b.structure == "podium"]
    fixed = _podiums_by_plot(buildings)
    out: dict[str, Any] = {
        "as_designed": vol.summary(ctx, res, buildings, volume.goal, area),
    }
    for mode in ("max_height", "max_footprint"):
        volume.fixed = fixed
        designed = {
            pid: vol.Placed(b.floors, b.footprint, b.base_m) for pid, b in main.items()
        }
        r = volume.solve(mode, allocs, bases, goal=sum(allocs.values()), fallbacks=designed)
        pb: list[Building] = []
        p_of: dict[str, PlotPlan] = {}
        for pid, got in sorted(r.placed.items()):
            src = main[pid]
            b = Building(
                src.id, pid, got.footprint, got.floors, src.use, src.frontage_class,
                base_m=got.base_m, typology=src.typology,
            )
            pb.append(b)
            p_of[b.id] = plan_by[pid]
        for pod in podiums:
            tower = main.get(pod.parcel_id)
            new = next((b for b in pb if b.parcel_id == pod.parcel_id), None)
            if tower is None or new is None:
                continue
            ring = vol.podium_ring(pod.footprint, tower.footprint, new.footprint)
            if ring is not None:
                pb.append(
                    Building(
                        pod.id, pod.parcel_id, ring, pod.floors, pod.use, pod.frontage_class,
                        structure="podium", code_use=pod.code_use, typology=pod.typology,
                    )
                )
        _resolve_spacing(volume, r, pb, p_of, plan_by, mode)
        volume.top_up(r, bases, goal=sum(allocs.values()))
        _apply(r, pb, p_of, plan_by)
        out[mode] = {
            "metrics": vol.summary(ctx, r, pb, volume.goal, area),
            "buildings": [_preview_json(b) for b in sorted(pb, key=lambda b: b.id)],
        }
    volume.fixed = fixed
    return out


def _podiums_by_plot(buildings: list[Building]) -> dict[str, list[tuple[Polygon, float]]]:
    """Podiums as fixed obstacles, at their plot's height (the spacing floor is checked plot
    against plot: a podium stands with its tower)."""
    tops: dict[str, float] = {}
    for b in buildings:
        tops[b.parcel_id] = max(tops.get(b.parcel_id, 0.0), b.height)
    out: dict[str, list[tuple[Polygon, float]]] = {}
    for b in buildings:
        if b.structure == "podium":
            out.setdefault(b.parcel_id, []).append((b.footprint, tops[b.parcel_id]))
    return out


def _resolve_spacing(
    volume: vol.Volume,
    res: vol.Result,
    buildings: list[Building],
    plan_of: dict[str, PlotPlan],
    plan_by: dict[str, PlotPlan],
    mode: str,
) -> int:
    """Spacing floor by reshaping (kernel 0.8.0): the plot with the smaller allocation of each
    pair too close is solved again around every other building at the same allocation (a
    smaller plate and more floors, or the plate moved); a podium too close is cut back (parking,
    not FSI); a plot that fits nowhere hands its allocation on."""

    def grounds() -> dict[str, list[Building]]:
        out: dict[str, list[Building]] = {}
        for b in buildings:
            out.setdefault(b.parcel_id, []).append(b)
        return out

    def reshape(pid: str) -> None:
        slot = volume.slots.get(pid)
        cur = res.placed.pop(pid, None)
        if slot is None or cur is None:
            return
        got = volume.solve_plot(res, slot, res.alloc.get(pid, cur.gross), mode, cur.base_m)
        if got is None:
            res.alloc[pid] = 0.0
        else:
            res.placed[pid] = got
            if got.gross < res.alloc.get(pid, 0.0) * (1 - vol.TOL):
                res.alloc[pid] = got.gross
        _apply(res, buildings, plan_of, plan_by)
        _cut_podiums(pid, buildings, res)
        volume.fixed = _podiums_by_plot(buildings)

    return volume.resolve_spacing(res, grounds, reshape)


#: a pair still closer than the spacing floor by at most this (m) after reshaping is trimmed
TRIM_M = 1.0


def _trim_close(buildings: list[Building], res: vol.Result) -> int:
    """The last centimetres of the spacing floor (geometric precision after reshaping): a pair
    still closer than the floor by at most :data:`TRIM_M` has the smaller plot's buildings cut
    back from the other plot (a few square metres of plate; the top-up hands them on)."""
    by_plot: dict[str, list[Building]] = {}
    for b in buildings:
        by_plot.setdefault(b.parcel_id, []).append(b)
    flat = [b for pid in sorted(by_plot) for b in by_plot[pid]]
    pairs, _ = validation.spacing_pairs(flat)
    trimmed = 0
    for p in pairs:
        if p.required - p.distance > TRIM_M:
            continue
        a, b = res.alloc.get(p.a, 0.0), res.alloc.get(p.b, 0.0)
        pid, other = (p.a, p.b) if (a, p.a) <= (b, p.b) else (p.b, p.a)
        # a buffer's arcs are chords: pad for their sagitta so the cut really keeps the floor
        keep_off = union_all([x.footprint for x in by_plot.get(other, [])]).buffer(
            p.required * 1.005 + 0.1, quad_segs=16
        )
        for x in by_plot.get(pid, []):
            piece = _largest(overlay("difference", x.footprint, keep_off))
            if piece is not None and piece.area >= 0.9 * x.footprint.area:
                x.footprint = snap(piece)
                trimmed += 1
    return trimmed


def _cut_podiums(pid: str, buildings: list[Building], res: vol.Result) -> None:
    """A podium closer to another plot than the spacing floor is cut back from it. The floor is
    checked plot against plot (a tower and its podium are one ground at the tower's height)."""
    tops: dict[str, float] = {}
    for b in buildings:
        tops[b.parcel_id] = max(tops.get(b.parcel_id, 0.0), b.height)
    others = [b for b in buildings if b.parcel_id != pid]
    for pod in [b for b in buildings if b.parcel_id == pid and b.structure == "podium"]:
        mine = tops.get(pid, pod.height)
        cuts = [
            o.footprint.buffer(
                validation.required_gap(mine, tops[o.parcel_id]) + 0.1, quad_segs=8
            )
            for o in others
            if o.footprint.distance(pod.footprint)
            < validation.required_gap(mine, tops[o.parcel_id]) - 0.01
        ]
        if not cuts:
            continue
        part = _largest(snap(overlay("difference", pod.footprint, union_all(cuts))))
        if part is None or part.area < MIN_PODIUM_PARKING_M2:
            buildings.remove(pod)
            for b in buildings:
                if b.parcel_id == pid and b.structure == "building":
                    b.base_m = 0.0
                    if pid in res.placed:
                        res.placed[pid] = vol.Placed(b.floors, b.footprint, 0.0)
        else:
            pod.footprint = part


def legacy_massing(
    ctx: Ctx,
    code: CodeCheck | None,
    plans: list[PlotPlan],
    p: Params,
    rng: np.random.Generator,
    unbuilt: int,
) -> tuple[list[Building], dict[str, PlotPlan]]:
    """``blocks.typology: off`` (kernel 0.5.0 massing, kept for comparison): the attractor height
    field, FSI met by raising the low height, floors removed above the FSI cap."""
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
            typology=plan.design.typology if plan.design is not None else None,
        )
        if code is not None and plan.plot is not None and floors < desired:
            limited.update(_limiting_clauses(code, plan, desired))
        buildings.append(b)
        plan_of[b.id] = plan
    ctx.state["code_height_clauses"] = limited
    _cap_fsi(ctx, buildings, p)
    ctx.state["buildings"] = buildings
    ctx.state["plan_of"] = plan_of
    if code is not None:
        ctx.state["code_repair_passes"] = _repair(ctx, code, buildings, plan_of)
        ctx.state["code_massing"] = _code_summary(ctx, code, buildings, plan_of, unbuilt)
        if ctx.options.podium:
            podiums = add_podiums(ctx, code, buildings, plan_of, p)
            ctx.state["podium_clauses"] = sorted(
                {c for b in podiums for c in _podium_clauses(code, plan_of[b.id], b)}
            )
            buildings += podiums

    return buildings, plan_of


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
            typology=b.typology,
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
