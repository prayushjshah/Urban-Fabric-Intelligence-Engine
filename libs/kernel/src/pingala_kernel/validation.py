"""Validation after massing (kernel 0.6.0): spacing between buildings, workable streets, heights.

Global rules, independent of typology, city and code pack (Pingala defaults; a code pack's own,
stricter rules are checked building by building in :mod:`pingala_kernel.codecheck`):

**Spacing floor** (:func:`required_gap`): the clear distance between two buildings of different
plots, measured anywhere (across a side gap, a rear yard or a street), is at least

- ``max(3 m, 0.25 x H)`` when the taller one (``H``) is up to 15 m,
- ``max(6 m, 0.3 x H)`` above 15 m (6 m is also the fire-access minimum around a building taller
  than 15 m), and
- ``max(12 m, 0.3 x H)`` above 24 m (owner decision 2026-09-22: two buildings taller than 24 m
  stand at least 12 m apart).

Basis: DCPR 2034 Reg. 41 Table A-style marginal open spaces (about H/5 per side, i.e. ~0.4 x H
between two buildings of a pair of plots) and common international fire and daylight practice
(NBC 2016 Part 4 fire-tender access around buildings above 15 m; a 25-30 degree obstruction
angle ~ 0.3-0.5 x H between facing walls). Where no code pack applies these are the Pingala
default. Buildings sharing a wall (closer than :data:`ATTACHED_M`) are exempt along that wall at
any height: there is no general fire-separation height limit on party walls (owner decision
2026-09-22; the earlier 24 m cap was an unfounded assumption). Code-specific fire provisions, such
as Mumbai's refuge areas above 24 m, belong to the code pack.

**Streets** (:data:`MIN_CARRIAGEWAY_M`, :data:`MIN_FOOTPATH_M`, :data:`MIN_STREET_LENGTH_M`): every
street class has a least carriageway and footpath (IRC / street-design practice: two lanes on
arterials and collectors, a two-way local street 5.5 m or a one-way 3.5 m, a shared lane 3 m, a
pedestrian street 3 m); stage 1 builds streets to them and drops street pieces shorter than a
workable length. Whatever still falls short (a locked road, a width the designer set) is flagged.

**Heights**: every building has a height (floors x 3.2 m above its base); a building without
floors gets one floor and is counted as estimated.

Massing resolves spacing by reshaping (typology mode, kernel 0.8.0, :mod:`pingala_kernel.volume`):
the plot of the pair with the smaller allocation is solved again around its neighbours with the
same built-up area (a smaller plate and more floors, or the plate moved); floors are never simply
removed. What still cannot be resolved is a hard warning in ``constraint_report``
(``source: default``), never silent. This module only checks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pingala_schema.factories import fid
from shapely import STRtree, union_all

from pingala_kernel.core import Ctx, r3

ATTACHED_M = 0.3
LOW_RISE_M = 15.0
FIRE_ACCESS_M = 6.0
#: above this height two buildings stand at least HIGH_RISE_MIN_GAP_M apart (owner, 2026-09-22)
HIGH_RISE_M = 24.0
HIGH_RISE_MIN_GAP_M = 12.0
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
    if h <= HIGH_RISE_M:
        return max(FIRE_ACCESS_M, 0.3 * h)
    return max(HIGH_RISE_MIN_GAP_M, 0.3 * h)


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
    #: plots reshaped for spacing (kernel 0.8.0; no floors are removed)
    repaired_pairs: int = 0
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
            if attached or d >= need - 0.01:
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


def run(ctx: Ctx) -> Report:
    """Scan the massing (spacing was resolved by reshaping in stage 4); the report goes to
    ``ctx.state``."""
    buildings = ctx.state["buildings"]
    report = Report(heights_estimated=fix_heights(buildings))
    report.repaired_pairs = int((ctx.state.get("volume") or {}).get("reshaped_for_spacing", 0))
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
        what = f"stand {worst.distance:.1f} m apart but need {worst.required:.1f} m"
        out.append(
            {
                "constraint_id": fid(f"constraint:{site}:spacing"),
                "message": (
                    f"{n} pair{'s' if n != 1 else ''} of buildings stand too close for light, "
                    f"air and fire access (Pingala spacing floor: at least 3 m, 0.25 x height up "
                    f"to 15 m, 6 m and 0.3 x height above, 12 m above 24 m): the closest {what}."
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
    "HIGH_RISE_M",
    "HIGH_RISE_MIN_GAP_M",
    "MIN_CARRIAGEWAY_M",
    "MIN_FOOTPATH_M",
    "MIN_STREET_LENGTH_M",
    "Report",
    "required_gap",
    "run",
    "spacing_pairs",
    "street_issues",
    "violations",
    "workable",
]
