"""Use per plot from the brief and measured land use (kernel 0.7.0, W2b; audit rows #17, #24).

The intent carries (UPS 1.8.0, RFC-0016):

- ``street_edge.active_frontage_share``: share of street-fronting ground floors that are active
  (shops, services, cafes) in comparable places, from the analysed library's POIs and building
  tags; the brief can raise it ("mixed-use", "markets on every corner");
- ``uses.active_frontage``: that share per street class, and ``uses.corner_active`` for plots at
  a junction: they rank *where* active ground floors go (main streets and corners first);
- ``uses.shares``: whole-building floor-area shares for ``commercial`` and ``civic`` (residential
  takes the rest), from the brief's uses and the measured land use.

Allocation (deterministic, no randomness): street-fronting plots are ranked by the measured
active share of their street class (a corner plot takes the larger of that and the corner share),
then by the pull of the nearest attractor, then by id; the first ``active_frontage_share`` of them
get an active ground floor (``mixed``). Among those, the best-ranked become whole ``commercial``
buildings until the commercial floor-area share is reached. ``civic`` plots are the plots next to
public open space (schools by parks), nearest the site's centre, until the civic share is
reached; with a code pack the plot must be buildable for a civic use under the pack (DCPR Table A
has no row for educational or assembly buildings up to 32 m, so civic plots are then reported as
not placed, never forced). Plot areas stand in for floor areas here; the achieved shares are
measured on the buildings and reported (``block_metrics.uses``).

Without ``uses`` in the intent (UPS < 1.8) the kernel keeps its old rule: ``mixed`` on plots
fronting arterials and collectors, ``residential`` elsewhere.
"""

from __future__ import annotations

import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from shapely.geometry import Polygon

from pingala_kernel.core import Ctx, pval

CLASSES = ("arterial", "collector", "local", "lane", "pedestrian")
MAIN_STREETS = ("arterial", "collector")
#: civic plots are only placed when the civic floor area is at least this share of a median plot
CIVIC_MIN_PLOTS = 0.5


@dataclass(frozen=True)
class PlotInfo:
    id: str
    geom: Polygon
    fclass: str | None
    corner: bool


def legacy_use(fclass: str | None) -> str:
    return "mixed" if fclass in MAIN_STREETS else "residential"


def has_uses(ctx: Ctx) -> bool:
    return bool(ctx.intent.get("uses"))


def targets(ctx: Ctx) -> dict[str, float]:
    """Whole-building floor-area shares (commercial, civic; residential the rest) and the
    active ground-floor share, from the intent."""
    node = ctx.intent.get("uses") or {}
    shares = node.get("shares") or {}
    commercial = max(0.0, float(pval(shares.get("commercial"), 0.0)))
    civic = max(0.0, float(pval(shares.get("civic"), 0.0)))
    total = commercial + civic
    if total > 0.9:  # homes keep at least a tenth: scale the others down
        commercial, civic = commercial * 0.9 / total, civic * 0.9 / total
    active = float(pval((ctx.intent.get("street_edge") or {}).get("active_frontage_share"), 0.0))
    return {
        "commercial": round(commercial, 4),
        "civic": round(civic, 4),
        "residential": round(1.0 - commercial - civic, 4),
        "active_ground_floors": round(max(0.0, min(1.0, active)), 4),
    }


def _class_share(ctx: Ctx, fclass: str | None) -> float:
    node = (ctx.intent.get("uses") or {}).get("active_frontage") or {}
    if fclass is None:
        return 0.0
    return float(pval(node.get(fclass), 0.0))


def _corner_share(ctx: Ctx) -> float:
    return float(pval((ctx.intent.get("uses") or {}).get("corner_active"), 0.0))


def allocate(
    ctx: Ctx,
    plots: Sequence[PlotInfo],
    civic_ok: Callable[[PlotInfo], bool] | None = None,
) -> dict[str, str]:
    """Use per plot id (module doc). Records the plan in ``ctx.state["use_plan"]``."""
    goal = targets(ctx)
    corner = _corner_share(ctx)
    attractors = ctx.state.get("attractors") or []

    def pull(p: PlotInfo) -> float:
        c = p.geom.centroid
        return max((a.influence(c.distance(a.position)) for a in attractors), default=0.0)

    def rank(p: PlotInfo) -> float:
        share = _class_share(ctx, p.fclass)
        return max(share, corner) if p.corner else share

    fronting = [p for p in plots if p.fclass is not None]
    order = sorted(fronting, key=lambda p: (-round(rank(p), 4), -round(pull(p), 4), p.id))
    n_active = round(goal["active_ground_floors"] * len(fronting))
    active = [p for p in order[:n_active] if rank(p) > 0]
    use: dict[str, str] = {p.id: "residential" for p in plots}
    for p in active:
        use[p.id] = "mixed"
    total = sum(p.geom.area for p in plots)
    commercial_goal = goal["commercial"] * total
    got = 0.0
    commercial: list[str] = []
    for p in order:  # whole commercial buildings on the best-ranked frontages
        if got >= commercial_goal - 1e-6 or commercial_goal <= 0:
            break
        if rank(p) <= 0:
            continue
        use[p.id] = "commercial"
        commercial.append(p.id)
        got += p.geom.area

    civic_goal = goal["civic"] * total
    median_plot = statistics.median([p.geom.area for p in plots]) if plots else 0.0
    civic: list[str] = []
    civic_note = ""
    if civic_goal > 0 and civic_goal >= CIVIC_MIN_PLOTS * median_plot:
        public = [s.geom for s in ctx.state.get("open_spaces", []) if getattr(s, "public", False)]
        centre = ctx.boundary.centroid
        if not centre.within(ctx.boundary):
            centre = ctx.boundary.representative_point()

        def near_park(p: PlotInfo) -> float:
            return min((p.geom.distance(g) for g in public), default=0.0)

        cands = sorted(
            (p for p in plots if use[p.id] == "residential"),
            key=lambda p: (
                round(near_park(p), 1), round(p.geom.centroid.distance(centre), 1), p.id
            ),
        )
        got_civic = 0.0
        blocked = 0
        for p in cands:
            if got_civic >= civic_goal - 1e-6:
                break
            if civic_ok is not None and not civic_ok(p):
                blocked += 1
                continue
            use[p.id] = "civic"
            civic.append(p.id)
            got_civic += p.geom.area
        if not civic and blocked:
            civic_note = (
                "Civic buildings not placed: the site's code pack has no open-space rule for "
                "civic (educational / assembly) buildings of this height encoded, so none can be "
                "checked; the civic share is reported, not forced."
            )
    elif civic_goal > 0:
        civic_note = "The civic share is less than half a typical plot: no civic building placed."
    ctx.state["use_plan"] = {
        "targets": goal,
        "fronting_plots": len(fronting),
        "active_plots": len(active),
        "commercial_plots": len(commercial),
        "civic_plots": len(civic),
        "civic_note": civic_note,
        "corner_active": round(corner, 3),
    }
    return use


def achieved(
    ctx: Ctx, buildings: Sequence[Any], fclass_of: dict[str, str | None]
) -> dict[str, Any]:
    """Floor-area shares per use and active ground floors per street class, measured on the
    buildings (``block_metrics.uses``)."""
    area: dict[str, float] = {}
    for b in buildings:
        if not b.counts_in_fsi:
            continue
        area[b.use] = area.get(b.use, 0.0) + b.gross_area
    total = sum(area.values())
    by_class: dict[str, list[int]] = {}
    for b in buildings:
        if not b.counts_in_fsi:
            continue
        c = fclass_of.get(b.id)
        if c is None:
            continue
        slot = by_class.setdefault(c, [0, 0])
        slot[1] += 1
        if b.use in ("mixed", "commercial"):
            slot[0] += 1
    plan = ctx.state.get("use_plan") or {}
    return {
        "floor_area_share": {
            k: round(v / total, 3) for k, v in sorted(area.items()) if total > 0
        },
        "active_share_by_class": {
            c: round(a / n, 3) for c, (a, n) in sorted(by_class.items()) if n
        },
        "targets": plan.get("targets"),
        "civic_note": plan.get("civic_note") or None,
    }


def corner_of(ctx: Ctx, parcel: Any) -> bool:
    """A plot at a junction: it fronts two streets that meet (the plot index's corner)."""
    from pingala_kernel import codecheck  # late: codecheck imports the stages

    return bool(codecheck.plot_index(ctx).plot(parcel).corner)


__all__ = ["PlotInfo", "achieved", "allocate", "corner_of", "has_uses", "legacy_use", "targets"]
