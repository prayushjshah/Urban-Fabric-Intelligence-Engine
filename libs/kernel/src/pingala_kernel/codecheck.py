"""Design-dependent code checks per building (T205) and the limits massing must honour (T204).

The site service evaluates a code pack with what the *site* knows. Limits that depend on the
proposal — side/rear open spaces by building height (DCPR Reg. 41 Table A), front set-backs by
height (Table 18A) and street width by building type and height (Reg. 19 Table No 6) — can only be
checked against a generated design. This module evaluates the site's pack once per distinct
``(plot, use, height)`` combination, measures each building against its plot, and reports
violations in plain language with the clause they come from (Constitution V: never silent).

Plot conventions (documented simplifications):
- a *plot* is a kernel parcel; its width/depth are the short/long sides of its minimum rotated
  rectangle (as the site service does for the whole site);
- a plot *abuts* a street when it lies within :data:`ABUT_TOLERANCE_M` of the street corridor; the
  widest abutting street (internal network or adjacent site road) gives access and is the
  ``road_width_m`` for that plot;
- boundary parts near an abutting street are *front*; other boundary segments are *rear* when they
  run within 45 degrees of the main street edge, otherwise *side*;
- a building whose checked rule has no matching case (e.g. Table A has no value for a small plot
  above 70 m) cannot be approved as drawn, so massing treats it as infeasible.

Pure: no I/O beyond reading the packaged rule files; results are cached by input tuple.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import cache, lru_cache
from itertools import pairwise
from typing import Any, Protocol

from pingala_codepacks import evaluate, load_pack, packs
from pingala_schema.factories import fid
from shapely import union_all
from shapely.geometry import LineString, MultiLineString, Polygon, shape
from shapely.geometry.base import BaseGeometry

from pingala_kernel.core import FLOOR_HEIGHT_M, MIN_PARCEL_AREA_M2, Ctx, lines, overlay
from pingala_kernel.stages.amalgamate import MinPlot

CHECKED_KINDS = frozenset(
    {
        "setback_front",
        "setback_side",
        "setback_rear",
        "road_width_min",
        "height_max",
        "plot_area_min",
    }
)
#: checked kinds whose rules must not be skipped silently when a site input is missing (the
#: minimum plot size is read with its own inputs, see :meth:`CodeCheck.min_plot`)
UNCHECKED_KINDS = frozenset(
    {"setback_front", "setback_side", "setback_rear", "road_width_min", "height_max"}
)
#: kinds whose limit is a maximum (all others are minimums)
MAX_KINDS = frozenset({"height_max"})
#: rule kinds and units a UPS violation can name (``ConstraintKind`` / ``ConstraintUnit``); pack
#: kinds such as ``plot_area_min`` (unit m2) have no UPS value yet and are left out of the label
VIOLATION_KINDS = frozenset(
    {
        "fsi_max",
        "coverage_max",
        "height_max",
        "setback_front",
        "setback_side",
        "setback_rear",
        "road_width_min",
        "parking_min",
        "use_restriction",
        "open_space_min",
    }
)
VIOLATION_UNITS = frozenset({"ratio", "share", "m", "spaces_per_100m2", "none"})
HIGH_RISE_M = 32.0  # DCPR Reg. 2(75): a high-rise building is more than 32 m tall
ABUT_TOLERANCE_M = 1.5
TOLERANCE_M = 0.01
#: kernel building use -> pack ``use`` enum
USE_MAP = {"residential": "residential", "mixed": "mixed", "commercial": "commercial"}
EMPTY = MultiLineString()


class BuildingLike(Protocol):
    id: str
    parcel_id: str
    footprint: Polygon
    use: str
    #: "building", or "podium" for the parking podium under a tower (Reg. 37(31))
    structure: str
    #: occupancy the code rules are read for (a podium takes its tower's use); ``None`` = ``use``
    code_use: str | None

    @property
    def height(self) -> float: ...


class ParcelLike(Protocol):
    id: str
    geom: Polygon


@dataclass(frozen=True)
class Requirement:
    rule_id: str
    clause: str
    kind: str
    value: float


@dataclass(frozen=True)
class Rules:
    """What the pack says for one ``(plot, use, height)``: matched requirements and rule gaps."""

    requirements: tuple[Requirement, ...]
    unmatched: tuple[str, ...]
    #: (input name, rule ids) of checked rules that could not run: a site detail is missing
    missing: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def value(self, kind: str) -> float:
        return max((r.value for r in self.requirements if r.kind == kind), default=0.0)

    @property
    def front(self) -> float:
        return self.value("setback_front")

    @property
    def side(self) -> float:
        return self.value("setback_side")

    @property
    def rear(self) -> float:
        return self.value("setback_rear")

    @property
    def road_width(self) -> float:
        return self.value("road_width_min")


@dataclass(frozen=True)
class Street:
    line: BaseGeometry
    width: float
    corridor: Polygon
    zone: Polygon  # corridor grown by the abutment tolerance
    #: gives vehicle and fire access to plots (a pedestrian street does not, kernel 0.6.0)
    access: bool = True


@dataclass(frozen=True)
class Plot:
    parcel_id: str
    geom: Polygon
    area_m2: float
    width_m: float
    depth_m: float
    access_width_m: float
    corridors: BaseGeometry
    side_lines: BaseGeometry
    rear_lines: BaseGeometry
    #: corridors of the streets other than the access street (a corner plot's street sides)
    other_corridors: BaseGeometry = field(default_factory=Polygon)
    #: bearing (radians) of the longest boundary part facing a street (the plot's front)
    front_angle: float | None = None

    @property
    def corner(self) -> bool:
        return not self.other_corridors.is_empty


@dataclass(frozen=True)
class Finding:
    rule_id: str
    clause: str
    kind: str  # a checked kind, or "unmatched"
    building_id: str
    height: float
    actual: float
    limit: float

    @property
    def shortfall(self) -> float:
        return self.limit - self.actual


@dataclass
class PlotIndex:
    """Plot geometry for any site, with or without a code pack: which boundary parts of a plot
    face a street (front), its side and rear lines, the access street, and corner streets."""

    ctx: Ctx
    _plots: dict[tuple[str, str], Plot] = field(default_factory=dict)
    _streets: list[Street] | None = None
    _unions: dict[tuple[int, ...], tuple[BaseGeometry, BaseGeometry]] = field(default_factory=dict)

    def streets(self) -> list[Street]:
        if self._streets is None:
            walk_only = self.ctx.options.typology  # kernel 0.6.0: footpaths are not access
            found: list[tuple[BaseGeometry, float, bool]] = [
                (e.geom, float(e.row_width), not (walk_only and e.cls == "pedestrian"))
                for e in self.ctx.state["edges"]
            ]
            for road in sorted(
                self.ctx.site.get("context", {}).get("adjacent_roads", []),
                key=lambda r: (str(r["geometry"]["coordinates"]), r.get("width_m", 0.0)),
            ):
                if road.get("width_m"):
                    found.append((shape(road["geometry"]), float(road["width_m"]), True))
            self._streets = [
                Street(g, w, g.buffer(w / 2), g.buffer(w / 2 + ABUT_TOLERANCE_M, quad_segs=4), a)
                for g, w, a in found
            ]
        return self._streets

    def plot(self, parcel: ParcelLike) -> Plot:
        key = (parcel.id, f"{parcel.geom.bounds}:{parcel.geom.area:.3f}")
        if key not in self._plots:
            self._plots[key] = self._make_plot(parcel)
        return self._plots[key]

    def _make_plot(self, parcel: ParcelLike) -> Plot:
        geom = parcel.geom
        streets = self.streets()
        near_ids = tuple(
            i
            for i, s in enumerate(streets)
            if geom.distance(s.line) - s.width / 2 < ABUT_TOLERANCE_M
        )
        near = [streets[i] for i in near_ids]
        width, depth = plot_dimensions(geom)
        ring = LineString(geom.exterior.coords)
        if near:
            if near_ids not in self._unions:  # same streets, same union: computed once
                self._unions[near_ids] = (
                    union_all([s.zone for s in near]),
                    union_all([s.corridor for s in near]),
                )
            zone, corridors = self._unions[near_ids]
            front = lines(overlay("intersection", ring, zone))
            other = lines(overlay("difference", ring, zone))
        else:
            front, other, corridors = [], [ring], Polygon()
        side, rear = _split_side_rear(front, other)
        others, angle = _corner_streets(ring, near)
        return Plot(
            parcel_id=parcel.id,
            geom=geom,
            area_m2=round(geom.area, 1),
            width_m=width,
            depth_m=depth,
            access_width_m=max((s.width for s in near if s.access), default=0.0),
            corridors=corridors,
            side_lines=side,
            rear_lines=rear,
            other_corridors=union_all([s.corridor for s in others]) if others else Polygon(),
            front_angle=angle,
        )


def plot_index(ctx: Ctx) -> PlotIndex:
    """The generation's plot geometry index (shared by massing, the code check and metrics)."""
    if "plot_index" not in ctx.state:
        ctx.state["plot_index"] = PlotIndex(ctx)
    index: PlotIndex = ctx.state["plot_index"]
    return index


#: a street is a corner street when it meets the access street at more than this angle
CORNER_ANGLE_DEG = 20.0


def _bearing(seg: tuple[tuple[float, float], tuple[float, float]]) -> float:
    (ax, ay), (bx, by) = seg
    return math.atan2(by - ay, bx - ax) % math.pi


def _corner_streets(ring: LineString, near: list[Street]) -> tuple[list[Street], float | None]:
    """The streets other than the access street that meet the plot at an angle (a corner plot),
    and the bearing of the access street's frontage. The access street is the widest one the
    plot faces, then the one with the longest frontage."""
    found: list[tuple[float, float, int, float]] = []
    for i, s in enumerate(near):
        segs = _segments(lines(overlay("intersection", ring, s.zone)))
        if not segs:
            continue
        longest = max(segs, key=lambda sg: (math.dist(*sg), sg))
        length = sum(math.dist(*sg) for sg in segs)
        found.append((s.width, length, i, _bearing(longest)))
    if not found:
        return [], None
    primary = max(found, key=lambda f: (f[0], round(f[1], 3), -f[2]))
    others = []
    for _width, length, i, bearing in found:
        if i == primary[2] or length < 1.0:
            continue
        diff = abs(bearing - primary[3]) % math.pi
        diff = min(diff, math.pi - diff)
        if math.degrees(diff) > CORNER_ANGLE_DEG:
            others.append(near[i])
    return others, primary[3]


@dataclass
class CodeCheck:
    ctx: Ctx
    pack: str
    base_inputs: tuple[tuple[str, Any], ...]

    # -------------------------------------------------------------------------- plots

    @property
    def index(self) -> PlotIndex:
        return plot_index(self.ctx)

    def streets(self) -> list[Street]:
        return self.index.streets()

    def plot(self, parcel: ParcelLike) -> Plot:
        return self.index.plot(parcel)

    # -------------------------------------------------------------------------- rules

    def inputs(
        self, plot: Plot, use: str, height: float, structure: str = "building"
    ) -> tuple[tuple[str, Any], ...]:
        values = dict(self.base_inputs)
        values.update(
            plot_area_m2=plot.area_m2, plot_width_m=plot.width_m, plot_depth_m=plot.depth_m
        )
        if plot.access_width_m > 0:
            values["road_width_m"] = plot.access_width_m
        values.update(
            building_height_m=round(height, 2),
            building_type="high_rise" if height > HIGH_RISE_M + 1e-9 else "ordinary",
            use=USE_MAP.get(use, "other"),
            structure=structure,
        )
        return tuple(sorted(values.items()))

    def rules(self, plot: Plot, use: str, height: float, structure: str = "building") -> Rules:
        return _evaluate(self.pack, self.inputs(plot, use, height, structure))

    def blocking(self, plot: Plot, use: str, height: float) -> tuple[str, ...]:
        """Clauses that make ``height`` impossible on ``plot`` (empty when it can be built)."""
        rules = self.rules(plot, use, height)
        out = [_rule(self.pack, rid)["clause"] for rid in rules.unmatched]
        if rules.road_width > plot.access_width_m + TOLERANCE_M:
            out += [r.clause for r in rules.requirements if r.kind == "road_width_min"]
        return tuple(sorted(set(out)))

    def podium_rules(self, plot: Plot, use: str, height: float) -> Rules | None:
        """Rules for a podium of ``height`` on ``plot`` under a tower of ``use``; ``None`` when the
        pack has no podium rules (then the kernel builds no podiums)."""
        rules = self.rules(plot, use, height, "podium")
        if not any(r.rule_id in _podium_rule_ids(self.pack) for r in rules.requirements):
            return None
        return rules

    def min_access_width(self, height: float) -> Requirement | None:
        """Strictest street width the pack asks of a building of ``height`` (site inputs only)."""
        values = dict(self.base_inputs)
        values.update(
            building_height_m=round(height, 2),
            building_type="high_rise" if height > HIGH_RISE_M + 1e-9 else "ordinary",
            use="residential",
        )
        rules = _evaluate(self.pack, tuple(sorted(values.items())))
        found = [r for r in rules.requirements if r.kind == "road_width_min"]
        return max(found, key=lambda r: (r.value, r.rule_id), default=None)

    def nominal_rules(self, height: float, area_m2: float, width_m: float) -> Rules:
        """What the pack asks of a residential building of ``height`` on a nominal plot (site
        inputs plus the plot size), for choosing a block typology before plots exist."""
        values = dict(self.base_inputs)
        values.update(
            plot_area_m2=round(area_m2, 1),
            plot_width_m=round(width_m, 1),
            plot_depth_m=round(area_m2 / max(width_m, 1.0), 1),
            building_height_m=round(height, 2),
            building_type="high_rise" if height > HIGH_RISE_M + 1e-9 else "ordinary",
            use="residential",
            structure="building",
        )
        return _evaluate(self.pack, tuple(sorted(values.items())))

    def unchecked(self) -> list[tuple[str, tuple[str, ...]]]:
        """Rules the kernel could not check because a site input is missing (e.g. DCPR Table A
        needs the ``zone``): never skipped silently, reported in the constraint report."""
        found: dict[str, set[str]] = {}
        for height in (9.6, 24.0, 40.0):
            for name, ids in self.nominal_rules(height, 400.0, 16.0).missing:
                found.setdefault(name, set()).update(ids)
        return [(name, tuple(sorted(ids))) for name, ids in sorted(found.items())]

    def unchecked_report(self) -> list[dict[str, Any]]:
        """UPS 1.7.0 ``constraint_report.unchecked`` (RFC-0015): rules a missing site input kept
        from running. Reported, never counted as broken and never silent."""
        out = []
        for name, ids in self.unchecked():
            rule = _rule(self.pack, ids[0])
            clauses = sorted({_rule(self.pack, r)["clause"] for r in ids})
            v: dict[str, Any] = {
                "constraint_id": fid(f"constraint:{self.ctx.site['id']}:unchecked:{name}"),
                "message": (
                    f"{len(ids)} {self.pack.upper()} rule{'s' if len(ids) != 1 else ''} could not "
                    f"be checked because the site's '{name}' is not set ({'; '.join(clauses)}). "
                    "Set it on the site so the design can be checked against them."
                ),
                "needs": [name],
                "rule_count": len(ids),
                "source": "code",
                "code_ref": {"pack": self.pack, "clause": rule["clause"], "rule_id": ids[0]},
                "review_status": rule["review"]["status"],
            }
            if rule["kind"] in VIOLATION_KINDS:
                v["kind"] = rule["kind"]
            out.append(v)
        return out

    def min_plot(self) -> MinPlot:
        """Smallest detached residential/commercial plot the pack allows (e.g. DCPR Table No 10)."""
        return _min_plot(self.pack)

    # -------------------------------------------------------------------------- checks

    def findings(self, plot: Plot, building: BuildingLike) -> list[Finding]:
        h = float(building.height)
        use = getattr(building, "code_use", None) or building.use
        rules = self.rules(plot, use, h, getattr(building, "structure", "building"))
        out: list[Finding] = []
        for req in rules.requirements:
            actual = self._measure(plot, building.footprint, req.kind, h)
            if actual is None:
                continue
            broken = (
                actual > req.value + TOLERANCE_M
                if req.kind in MAX_KINDS
                else actual < req.value - TOLERANCE_M
            )
            if broken:
                out.append(
                    Finding(req.rule_id, req.clause, req.kind, building.id, h, actual, req.value)
                )
        for rid in rules.unmatched:
            out.append(
                Finding(
                    rid,
                    _rule(self.pack, rid)["clause"],
                    "unmatched",
                    building.id,
                    h,
                    h,
                    self._tallest_matched(plot, use, h, rid),
                )
            )
        return out

    def _measure(self, plot: Plot, footprint: Polygon, kind: str, height: float) -> float | None:
        if kind == "road_width_min":
            return plot.access_width_m
        if kind == "height_max":
            return round(height, 3)
        if kind == "plot_area_min":
            return plot.area_m2
        target = {
            "setback_front": plot.corridors,
            "setback_side": plot.side_lines,
            "setback_rear": plot.rear_lines,
        }[kind]
        if target.is_empty:
            return None
        return round(float(footprint.distance(target)), 3)

    def _tallest_matched(self, plot: Plot, use: str, height: float, rule_id: str) -> float:
        floors = math.floor(height / FLOOR_HEIGHT_M + 1e-9) - 1
        for f in range(floors, 0, -1):
            if rule_id not in self.rules(plot, use, f * FLOOR_HEIGHT_M).unmatched:
                return f * FLOOR_HEIGHT_M
        return 0.0

    def all_findings(self) -> list[Finding]:
        parcels = {p.id: p for p in self.ctx.state["parcels"]}
        out: list[Finding] = []
        for b in sorted(self.ctx.state["buildings"], key=lambda b: b.id):
            out += self.findings(self.plot(parcels[b.parcel_id]), b)
        return out

    def violations(self) -> list[dict[str, Any]]:
        """Findings grouped per rule as UPS ``constraint_report`` violations."""
        groups: dict[str, list[Finding]] = {}
        for finding in self.all_findings():
            groups.setdefault(finding.rule_id, []).append(finding)
        return [self._violation(rid, found) for rid, found in sorted(groups.items())]

    def constraint_id(self, rule_id: str) -> str:
        # Same id scheme as the site service's hard constraints for this rule (subject = site).
        return str(fid(f"hc:{self.ctx.site['id']}:{self.pack}:{rule_id}"))

    def _violation(self, rule_id: str, found: Sequence[Finding]) -> dict[str, Any]:
        worst = max(found, key=lambda f: (f.shortfall, f.building_id))
        ids = sorted({f.building_id for f in found})
        rule = _rule(self.pack, rule_id)
        out: dict[str, Any] = {
            "constraint_id": self.constraint_id(rule_id),
            "message": message(worst, len(ids)),
            "actual": round(worst.actual, 3),
            "limit": round(worst.limit, 3),
            "element_ids": ids,
        }
        # RFC-0006: what rule, how it was broken, and where it comes from. With no matching case,
        # actual is the building height and limit the tallest height the rule covers there.
        if rule["kind"] in VIOLATION_KINDS:
            out["kind"] = rule["kind"]
        if worst.kind == "unmatched":
            out["outcome"], out["unit"] = "no_matching_case", "m"
        else:
            out["outcome"] = "above_max" if worst.kind in MAX_KINDS else "below_min"
            if rule["unit"] in VIOLATION_UNITS:
                out["unit"] = rule["unit"]
        out["source"] = "code"
        out["code_ref"] = {"pack": self.pack, "clause": rule["clause"], "rule_id": rule_id}
        out["review_status"] = rule["review"]["status"]
        return out


# ------------------------------------------------------------------------------ helpers


def for_ctx(ctx: Ctx) -> CodeCheck | None:
    """The code check for this generation, or ``None`` for the generic pack or unknown packs."""
    if "codecheck" not in ctx.state:
        ref = ctx.site.get("code_pack") or {}
        pack = ref.get("id")
        code = None
        if pack and pack != "generic" and pack in _available_packs():
            base = {k: v for k, v in (ref.get("inputs") or {}).items() if _scalar(v)}
            if ref.get("zone"):
                base["zone"] = ref["zone"]
            code = CodeCheck(ctx, pack, tuple(sorted(base.items())))
        ctx.state["codecheck"] = code
    result: CodeCheck | None = ctx.state["codecheck"]
    return result


def _scalar(value: Any) -> bool:
    return value is not None and isinstance(value, str | int | float | bool)


@cache
def _available_packs() -> frozenset[str]:
    try:
        return frozenset(packs())
    except OSError:
        return frozenset()


@cache
def _rule_index(pack: str) -> dict[str, dict[str, Any]]:
    return {rule["id"]: rule for doc in load_pack(pack) for rule in doc.get("rules", [])}


def _rule(pack: str, rule_id: str) -> dict[str, Any]:
    return _rule_index(pack)[rule_id]


@cache
def _id_to_rule(pack: str) -> dict[str, str]:
    return {fid(f"hc:site:{pack}:{rid}"): rid for rid in _rule_index(pack)}


@cache
def _podium_rule_ids(pack: str) -> frozenset[str]:
    """Rules that only a podium can match (their only input is ``structure``)."""
    return frozenset(
        rid for rid, rule in _rule_index(pack).items() if rule["inputs"] == ["structure"]
    )


@cache
def _min_plot(pack: str) -> MinPlot:
    ev = evaluate(
        pack,
        {"plot_use_category": "residential_commercial_detached"},
        kinds={"plot_area_min", "advisory"},
    )
    area, dim = MIN_PARCEL_AREA_M2, 0.0
    clauses: list[str] = []
    for adv in ev.advisories:
        if adv.value is None:
            continue
        if adv.kind == "plot_area_min" and adv.unit == "m2":
            area, clauses = max(area, adv.value), [*clauses, adv.clause]
        elif adv.kind == "advisory" and adv.rule_id.endswith("min_plot_dimension"):
            dim, clauses = max(dim, adv.value), [*clauses, adv.clause]
    return MinPlot(area, dim, tuple(sorted(set(clauses))))


@lru_cache(maxsize=200_000)
def _evaluate(pack: str, inputs: tuple[tuple[str, Any], ...]) -> Rules:
    ev = evaluate(pack, dict(inputs), kinds=CHECKED_KINDS)
    by_id = _id_to_rule(pack)
    reqs = []
    for hc in ev.hard_constraints:
        rid = by_id[hc["id"]]
        reqs.append(Requirement(rid, _rule(pack, rid)["clause"], hc["kind"], float(hc["value"])))
    for adv in ev.advisories:  # plot_area_min is reported as an advisory kind by the evaluator
        if adv.kind == "plot_area_min" and adv.unit == "m2" and adv.value is not None:
            reqs.append(Requirement(adv.rule_id, adv.clause, adv.kind, float(adv.value)))
    reqs.sort(key=lambda r: (r.kind, r.rule_id))
    missing = []
    for m in ev.missing_inputs:
        ids = tuple(sorted(r for r in m.rule_ids if _rule(pack, r)["kind"] in UNCHECKED_KINDS))
        if ids:
            missing.append((m.name, ids))
    return Rules(tuple(reqs), tuple(sorted(ev.unmatched)), tuple(sorted(missing)))


def plot_dimensions(geom: Polygon) -> tuple[float, float]:
    """Average width and depth (short and long side of the minimum rotated rectangle), 0.1 m."""
    rect = geom.minimum_rotated_rectangle
    if not isinstance(rect, Polygon):
        return 0.0, 0.0
    xs = list(rect.exterior.coords)[:4]
    sides = sorted(round(math.dist(xs[i], xs[i - 1]), 1) for i in (1, 2))
    return sides[0], sides[1]


def _segments(geoms: Iterable[LineString]) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    out = []
    for ln in geoms:
        coords = [(float(x), float(y)) for x, y, *_ in ln.coords]
        out += [(a, b) for a, b in pairwise(coords) if math.dist(a, b) > 1e-6]
    return out


def _split_side_rear(
    front: list[LineString], other: list[LineString]
) -> tuple[BaseGeometry, BaseGeometry]:
    segs = _segments(other)
    if not segs:
        return EMPTY, EMPTY
    street = _segments(front)
    if not street:
        return MultiLineString([list(s) for s in segs]), EMPTY
    (ax, ay), (bx, by) = max(street, key=lambda s: (math.dist(*s), s))
    ux, uy = (bx - ax), (by - ay)
    norm = math.hypot(ux, uy)
    Seg = list[tuple[float, float]]
    side: list[Seg] = []
    rear: list[Seg] = []
    for a, b in segs:
        vx, vy = b[0] - a[0], b[1] - a[1]
        cos = abs(ux * vx + uy * vy) / (norm * math.hypot(vx, vy))
        (rear if cos >= math.sqrt(0.5) else side).append([a, b])
    return (MultiLineString(side) if side else EMPTY), (MultiLineString(rear) if rear else EMPTY)


def _who(n: int, verb_one: str, verb_many: str) -> str:
    return f"1 building {verb_one}" if n == 1 else f"{n} buildings {verb_many}"


def message(worst: Finding, n: int) -> str:
    """Plain-language violation text that cites the clause."""
    h, bid, clause = worst.height, worst.building_id, worst.clause
    if worst.kind in ("setback_side", "setback_rear"):
        edge = "side" if worst.kind == "setback_side" else "rear"
        return (
            f"{_who(n, 'stands', 'stand')} too close to a {edge} plot boundary under {clause}: "
            f"{bid} ({h:.0f} m tall) is {worst.actual:.1f} m from it but needs "
            f"{worst.limit:.1f} m of open space for light and air."
        )
    if worst.kind == "setback_front":
        return (
            f"{_who(n, 'stands', 'stand')} too close to the street under {clause}: {bid} is "
            f"{worst.actual:.1f} m back but the front set-back is {worst.limit:.1f} m."
        )
    if worst.kind == "height_max":
        return (
            f"{_who(n, 'has', 'have')} a podium taller than {clause} allows: {bid} is "
            f"{worst.actual:.1f} m high but a podium may be at most {worst.limit:g} m."
        )
    if worst.kind == "plot_area_min":
        return (
            f"{_who(n, 'stands', 'stand')} on a plot too small for it under {clause}: {bid} needs "
            f"a plot of at least {worst.limit:g} sq m but the plot is {worst.actual:g} sq m."
        )
    if worst.kind == "road_width_min":
        faces = (
            f"the widest street it faces is {worst.actual:g} m"
            if worst.actual > 0
            else "it doesn't face any street"
        )
        return (
            f"{_who(n, 'lacks', 'lack')} a wide enough street under {clause}: {bid} "
            f"({h:.0f} m tall) needs a street at least {worst.limit:g} m wide, but {faces}."
        )
    return (
        f"{_who(n, 'is', 'are')} taller than {clause} covers for a plot this size, so "
        f"{'it' if n == 1 else 'they'} can't be approved as drawn: {bid} is {h:.0f} m; the "
        f"tallest this rule covers there is {worst.limit:.0f} m."
    )


__all__ = [
    "CHECKED_KINDS",
    "HIGH_RISE_M",
    "CodeCheck",
    "Finding",
    "Plot",
    "PlotIndex",
    "Requirement",
    "Rules",
    "for_ctx",
    "message",
    "plot_dimensions",
    "plot_index",
]
