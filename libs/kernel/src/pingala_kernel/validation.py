"""Validation after massing (kernel 0.6.0): spacing between buildings, workable streets, heights.

Global rules, independent of typology, city and code pack (Pingala defaults; a code pack's own,
stricter rules are checked building by building in :mod:`pingala_kernel.codecheck`):

**Spacing floor** (:func:`required_gap`): the clear distance between two buildings of different
plots, measured anywhere (across a side gap, a rear yard or a street), is at least

- ``max(3 m, 0.25 x H)`` when the taller one (``H``) is up to 15 m, and
- ``max(6 m, 0.3 x H)`` above 15 m (6 m is also the fire-access minimum around a building taller
  than 15 m).

Basis: DCPR 2034 Reg. 41 Table A-style marginal open spaces (about H/5 per side, i.e. ~0.4 x H
between two buildings of a pair of plots) and common international fire and daylight practice
(NBC 2016 Part 4 fire-tender access around buildings above 15 m; a 25-30 degree obstruction
angle ~ 0.3-0.5 x H between facing walls). Where no code pack applies these are the Pingala
default. Buildings sharing a wall (closer than :data:`ATTACHED_M`) are exempt along that wall
only while the taller one is at most :data:`PARTY_WALL_MAX_M` high (about 7 floors; above that a
party wall needs fire separation the kernel does not model).

**Streets** (:data:`MIN_CARRIAGEWAY_M`, :data:`MIN_FOOTPATH_M`, :data:`MIN_STREET_LENGTH_M`): every
street class has a least carriageway and footpath (IRC / street-design practice: two lanes on
arterials and collectors, a two-way local street 5.5 m or a one-way 3.5 m, a shared lane 3 m, a
pedestrian street 3 m); stage 1 builds streets to them and drops street pieces shorter than a
workable length. Whatever still falls short (a locked road, a width the designer set) is flagged.

**Heights**: every building has a height (floors x 3.2 m above its base); a building without
floors gets one floor and is counted as estimated.

Massing repairs spacing (typology mode): the taller building of a pair loses floors until the pair
meets the floor; two party-wall buildings (rows, perimeter blocks, courtyard houses, informal
fabric) a sliver apart are joined across the gap; any other pair too close has the smaller
footprint cut back; what cannot
be repaired is a hard warning in ``constraint_report`` (``source: default``), never silent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pingala_schema.factories import fid
from shapely import STRtree, union_all
from shapely.geometry import Polygon

from pingala_kernel.core import Ctx, overlay, polygons, r3, snap

ATTACHED_M = 0.3
PARTY_WALL_MAX_M = 24.0
LOW_RISE_M = 15.0
FIRE_ACCESS_M = 6.0
REPAIR_PASSES = 4
MIN_FOOTPRINT_M2 = 25.0
#: least carriageway / footpath (m) by street class (pedestrian: the whole right of way)
MIN_CARRIAGEWAY_M = {
    "arterial": 7.0,
    "collector": 6.0,
    "local": 5.5,
    "lane": 3.0,
    "pedestrian": 0.0,
}
MIN_ONE_WAY_CARRIAGEWAY_M = 3.5
MIN_FOOTPATH_M = {"arterial": 2.0, "collector": 1.8, "local": 1.5, "lane": 0.0, "pedestrian": 3.0}
#: street pieces shorter than this are not laid (stage 1)
MIN_STREET_LENGTH_M = 20.0


def required_gap(h_a: float, h_b: float) -> float:
    """Least clear distance (m) between two buildings of heights ``h_a`` and ``h_b``."""
    h = max(h_a, h_b)
    if h <= LOW_RISE_M:
        return max(3.0, 0.25 * h)
    return max(FIRE_ACCESS_M, 0.3 * h)


def street_minimums(cls: str, one_way: bool = False) -> tuple[float, float]:
    """(least carriageway, least footpath) for a street class."""
    carriage = MIN_CARRIAGEWAY_M[cls]
    if cls == "local" and one_way:
        carriage = MIN_ONE_WAY_CARRIAGEWAY_M
    return carriage, MIN_FOOTPATH_M[cls]


def workable(cls: str, row: float, carriage: float, one_way: bool) -> tuple[float, float]:
    """(row width, carriageway) raised to the class minimums (stage 1)."""
    need_c, need_f = street_minimums(cls, one_way)
    if cls == "pedestrian":
        return max(row, need_f), 0.0
    carriage = max(carriage, need_c)
    return max(row, carriage + 2 * need_f), carriage


@dataclass
class Ground:
    """The buildings of one plot as one shape (a tower and its podium are one)."""

    parcel_id: str
    buildings: list[Any]

    @property
    def shape(self) -> Any:
        return union_all([b.footprint for b in self.buildings])

    @property
    def height(self) -> float:
        return float(max(b.height for b in self.buildings))


@dataclass
class Pair:
    a: str  # parcel ids
    b: str
    distance: float
    required: float
    attached: bool
    building_ids: tuple[str, ...]


@dataclass
class Report:
    spacing: list[Pair] = field(default_factory=list)
    streets: list[tuple[str, str]] = field(default_factory=list)  # (edge id, what is short)
    heights_estimated: int = 0
    repaired_pairs: int = 0
    floors_removed: int = 0
    footprints_cut: int = 0
    footprints_merged: int = 0
    buildings_removed: int = 0
    pairs_checked: int = 0

    def to_json(self) -> dict[str, Any]:
        return {
            "spacing_violations": len(self.spacing),
            "spacing_pairs_checked": self.pairs_checked,
            "spacing_repaired": self.repaired_pairs,
            "street_issues": len(self.streets),
            "heights_estimated": self.heights_estimated,
        }


def _grounds(buildings: list[Any]) -> list[Ground]:
    by: dict[str, list[Any]] = {}
    for b in buildings:
        by.setdefault(b.parcel_id, []).append(b)
    return [Ground(pid, sorted(by[pid], key=lambda b: b.id)) for pid in sorted(by)]


def spacing_pairs(buildings: list[Any]) -> tuple[list[Pair], int]:
    """Pairs of plots whose buildings break the spacing floor, and the number of pairs checked."""
    grounds = _grounds(buildings)
    shapes = [g.shape for g in grounds]
    heights = [g.height for g in grounds]
    tree = STRtree(shapes)
    reach = max((required_gap(h, h) for h in heights), default=0.0)
    out: list[Pair] = []
    checked = 0
    for i, g in enumerate(grounds):
        for j in sorted(int(j) for j in tree.query(shapes[i].buffer(reach))):
            if j <= i:
                continue
            checked += 1
            d = float(shapes[i].distance(shapes[j]))
            need = required_gap(heights[i], heights[j])
            attached = d <= ATTACHED_M
            if attached and max(heights[i], heights[j]) <= PARTY_WALL_MAX_M + 1e-9:
                continue
            if d >= need - 0.01 and not attached:
                continue
            ids = tuple(sorted(b.id for b in [*g.buildings, *grounds[j].buildings]))
            out.append(Pair(g.parcel_id, grounds[j].parcel_id, d, need, attached, ids))
    return out, checked


def street_issues(edges: list[Any]) -> list[tuple[str, str]]:
    out = []
    for e in edges:
        need_c, need_f = street_minimums(e.cls, e.one_way)
        foot = max(0.0, (e.row_width - e.carriageway) / 2)
        if e.cls == "pedestrian":
            if e.row_width < need_f - 1e-6:
                out.append((e.id, f"{e.row_width:.1f} m wide, needs {need_f:g} m"))
            continue
        if e.carriageway < need_c - 1e-6:
            out.append((e.id, f"carriageway {e.carriageway:.1f} m, needs {need_c:g} m"))
        elif foot < need_f - 1e-6:
            out.append((e.id, f"footpaths {foot:.1f} m, need {need_f:g} m"))
        elif e.geom.length < MIN_STREET_LENGTH_M and not e.locked:
            out.append((e.id, f"{e.geom.length:.0f} m long, needs {MIN_STREET_LENGTH_M:g} m"))
    return out


def fix_heights(buildings: list[Any]) -> int:
    n = 0
    for b in buildings:
        if b.floors < 1:
            b.floors = 1
            b.height_estimated = True
            n += 1
    return n


def repair(ctx: Ctx, buildings: list[Any], least: dict[str, int], report: Report) -> None:
    """Lower the taller building of each pair until the pair meets the spacing floor (not below
    the typology's least floors), else cut the smaller footprint back; drop what vanishes."""
    for _ in range(REPAIR_PASSES):
        pairs, _checked = spacing_pairs(buildings)
        if not pairs:
            return
        by_parcel: dict[str, list[Any]] = {}
        for b in buildings:
            by_parcel.setdefault(b.parcel_id, []).append(b)
        for p in sorted(pairs, key=lambda p: (p.distance - p.required, p.a, p.b)):
            ga, gb = by_parcel.get(p.a), by_parcel.get(p.b)
            if not ga or not gb:
                continue
            fixed = _lower(ga, gb, least, report, p)
            if not fixed:
                fixed = _merge(ga, gb, report)
            if not fixed:
                fixed = _cut(ga, gb, buildings, by_parcel, report)
            if fixed:
                report.repaired_pairs += 1


def _tallest(group: list[Any]) -> Any:
    tall = [b for b in group if b.structure == "building"]
    return max(tall, key=lambda b: (b.height, b.id), default=None)


def _lower(ga: list[Any], gb: list[Any], least: dict[str, int], report: Report, p: Pair) -> bool:
    d = min(a.footprint.distance(b.footprint) for a in ga for b in gb)
    while True:
        ha = max(b.height for b in ga)
        hb = max(b.height for b in gb)
        attached = d <= ATTACHED_M
        ok = (
            max(ha, hb) <= PARTY_WALL_MAX_M + 1e-9 if attached else d >= required_gap(ha, hb) - 0.01
        )
        if ok:
            return True
        if not attached and d < 3.0 - 0.01:
            return False  # too close at any height
        top = _tallest(ga if ha >= hb else gb)
        if top is None or top.floors <= max(1, least.get(top.id, 1)):
            return False
        top.floors -= 1
        report.floors_removed += 1


#: gaps narrower than this between party-wall buildings are closed (joined) rather than widened
MERGE_BELOW_M = 3.0


def _joinable(group: list[Any]) -> bool:
    from pingala_kernel.typology import SPECS

    return all(
        b.structure == "building"
        and b.typology in SPECS
        and SPECS[b.typology].party_walls > 0
        and b.height <= PARTY_WALL_MAX_M + 1e-9
        for b in group
    )


def _merge(ga: list[Any], gb: list[Any], r: Report) -> bool:
    """Close a sliver gap between two row / perimeter / courtyard buildings (typologies built on
    party walls, both at most :data:`PARTY_WALL_MAX_M` high): the smaller one is extended across
    the gap to share a wall, instead of losing floor area to widen it."""
    if len(ga) != 1 or len(gb) != 1 or not (_joinable(ga) and _joinable(gb)):
        return False
    a, b = ga[0], gb[0]
    d = float(a.footprint.distance(b.footprint))
    if d <= ATTACHED_M or d >= MERGE_BELOW_M:
        return False
    small, big = (a, b) if (a.footprint.area, a.id) <= (b.footprint.area, b.id) else (b, a)
    reach = d + 0.02
    bridge = overlay(
        "intersection",
        small.footprint.buffer(reach, join_style="mitre"),
        big.footprint.buffer(reach, join_style="mitre"),
    )
    bridge = overlay("difference", bridge, big.footprint.buffer(0.05, join_style="mitre"))
    joined = snap(overlay("union", small.footprint, bridge))
    part = max(polygons(joined), key=lambda q: (q.area, q.centroid.x, q.centroid.y), default=None)
    if part is None or not part.is_valid or part.distance(big.footprint) > ATTACHED_M:
        return False
    small.footprint = part
    r.footprints_merged += 1
    return True


def _cut(
    ga: list[Any], gb: list[Any], buildings: list[Any], by_parcel: dict[str, list[Any]], r: Report
) -> bool:
    """Cut the smaller plot's buildings back from the other's by the gap the pair needs."""
    area_a = sum(b.footprint.area for b in ga)
    area_b = sum(b.footprint.area for b in gb)
    small, big = (ga, gb) if (area_a, ga[0].id) <= (area_b, gb[0].id) else (gb, ga)
    other = union_all([b.footprint for b in big])
    need = required_gap(max(b.height for b in small), max(b.height for b in big))
    keep = []
    for b in small:
        cut = snap(overlay("difference", b.footprint, other.buffer(need + 0.1, quad_segs=16)))
        part = max(polygons(cut), key=lambda q: (q.area, q.centroid.x, q.centroid.y), default=None)
        if part is None or part.area < MIN_FOOTPRINT_M2 or not isinstance(part, Polygon):
            buildings.remove(b)
            r.buildings_removed += 1
            continue
        b.footprint = part
        keep.append(b)
        r.footprints_cut += 1
    by_parcel[small[0].parcel_id] = keep
    return True


def run(ctx: Ctx, repair_spacing: bool) -> Report:
    """Scan (and in typology mode repair) the massing; the report goes to ``ctx.state``."""
    buildings = ctx.state["buildings"]
    report = Report(heights_estimated=fix_heights(buildings))
    if repair_spacing:
        plan_of = ctx.state.get("plan_of") or {}
        least = {bid: getattr(plan, "min_floors", 1) for bid, plan in plan_of.items()}
        repair(ctx, buildings, least, report)
    report.spacing, report.pairs_checked = spacing_pairs(buildings)
    report.streets = street_issues(ctx.state["edges"])
    ctx.state["validation"] = report
    return report


def violations(ctx: Ctx) -> list[dict[str, Any]]:
    """Hard warnings for ``constraint_report`` (source ``default``: Pingala's own rules)."""
    report: Report | None = ctx.state.get("validation")
    if report is None:
        return []
    out: list[dict[str, Any]] = []
    site = ctx.site["id"]
    if report.spacing:
        worst = min(report.spacing, key=lambda p: (p.distance - p.required, p.a, p.b))
        ids = sorted({i for p in report.spacing for i in p.building_ids})
        n = len(report.spacing)
        what = (
            f"share a wall above {PARTY_WALL_MAX_M:g} m"
            if worst.attached
            else f"stand {worst.distance:.1f} m apart but need {worst.required:.1f} m"
        )
        out.append(
            {
                "constraint_id": fid(f"constraint:{site}:spacing"),
                "message": (
                    f"{n} pair{'s' if n != 1 else ''} of buildings stand too close for light, "
                    f"air and fire access (Pingala spacing floor: at least 3 m, 0.25 x height up "
                    f"to 15 m, 6 m and 0.3 x height above): the closest {what}."
                ),
                "actual": r3(worst.distance),
                "limit": r3(worst.required),
                "element_ids": ids,
                "kind": "setback_side",
                "outcome": "below_min",
                "unit": "m",
                "source": "default",
            }
        )
    if report.streets:
        ids = sorted(e for e, _ in report.streets)
        first = sorted(report.streets)[0]
        out.append(
            {
                "constraint_id": fid(f"constraint:{site}:street-workability"),
                "message": (
                    f"{len(ids)} street{'s' if len(ids) != 1 else ''} can't work as drawn "
                    f"(least carriageway, footpath and length by class): {first[0]} {first[1]}."
                ),
                "actual": 0.0,
                "limit": 0.0,
                "element_ids": ids,
                "kind": "road_width_min",
                "outcome": "below_min",
                "unit": "m",
                "source": "default",
            }
        )
    return out


__all__ = [
    "FIRE_ACCESS_M",
    "MIN_CARRIAGEWAY_M",
    "MIN_FOOTPATH_M",
    "MIN_STREET_LENGTH_M",
    "PARTY_WALL_MAX_M",
    "Report",
    "required_gap",
    "run",
    "spacing_pairs",
    "street_issues",
    "violations",
    "workable",
]
