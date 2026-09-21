"""Plot vs buildable area, measured on the design: set-backs, gaps, coverage, courts, light and air.

``metrics.buildable`` (UPS 1.5.0, RFC-0013) is measured the same way with typologies on or off, so
a before / after comparison is fair:

- **coverage**: building footprints over the area of the plots they stand on;
- **set-backs**: medians of the distance from each plot's buildings to its front (street
  corridors), side and rear lines (:class:`pingala_kernel.codecheck.PlotIndex`);
- **gaps**: each plot's buildings (a tower and its podium are one) to the nearest other plot's
  buildings; closer than :data:`ATTACHED_M` = a party wall;
- **frontage continuity**: share of the blocks' street edges within :data:`WALL_TOL_M` of a
  building (the typology dataset's definition, ``pingala_typology.extract``);
- **courtyard share**: courts and light wells inside footprints over their outer area;
- **gap to height**: for every building, the clear distance to the nearest building it does not
  share a wall with (across a street, yard, court or gap) over the taller one's height, against the
  least ratio the site's climate asks for (:data:`pingala_kernel.typology.GAP_TO_HEIGHT`);
- **light wells**: attached buildings deeper than 15 m from their street or covering more than 85%
  of their plot, and courtyard houses, need a court of at least :data:`LIGHT_OK_SHARE` of their
  footprint (CEPT: old-city infill with light wells of 1-5% is a known failure);
- **spacing**: pairs of plots breaking the global spacing floor after massing, and how many
  massing repaired (:mod:`pingala_kernel.validation`), with street and height issues;
- **breathability** (0-1) = 0.4 x floor-area share of buildings meeting the gap-to-height ratio
  + 0.25 x share of buildings that need a light well and have one + 0.15 x coverage comfort
  (1 up to 70% plot coverage, 0 at 100%) + 0.2 x share of plots clear of spacing violations.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Any

from shapely import STRtree, affinity, union_all
from shapely.geometry import MultiLineString, Polygon
from shapely.geometry.base import BaseGeometry

from pingala_kernel import codecheck
from pingala_kernel import typology as typ
from pingala_kernel.core import Ctx, lines, overlay, polygons, r3

ATTACHED_M = 0.3
WALL_TOL_M = 3.0
#: a court / light well counts when it is at least this share of the footprint's outer area
LIGHT_OK_SHARE = 0.05
#: search radius for the next building (m)
REACH_M = 120.0


@dataclass
class Ground:
    """One plot's buildings as they meet the ground."""

    parcel_id: str
    shape: Polygon
    outer: float
    holes: float
    height: float
    floor_area: float
    typology: str | None


def _grounds(ctx: Ctx) -> list[Ground]:
    by_parcel: dict[str, list[Any]] = {}
    for b in ctx.state["buildings"]:
        by_parcel.setdefault(b.parcel_id, []).append(b)
    out = []
    for pid in sorted(by_parcel):
        group = by_parcel[pid]
        merged = union_all([b.footprint for b in group])
        parts = polygons(merged)
        if not parts:
            continue
        shape = max(parts, key=lambda p: p.area)
        outer = sum(Polygon(p.exterior).area for p in parts)
        holes = sum(Polygon(h).area for p in parts for h in p.interiors)
        out.append(
            Ground(
                pid,
                shape,
                outer,
                holes,
                max(b.height for b in group),
                sum(b.gross_area for b in group if b.counts_in_fsi),
                next((b.typology for b in group if b.typology), None),
            )
        )
    return out


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _p10(values: list[float]) -> float | None:
    if not values:
        return None
    v = sorted(values)
    return v[max(0, math.ceil(0.1 * len(v)) - 1)]


def _continuity(ctx: Ctx, union: BaseGeometry, front: float) -> float | None:
    """Share of the blocks' street edges with a building within ``WALL_TOL_M`` of the building
    line (the street edge moved in by the median front set-back ``front``)."""
    roads = ctx.state.get("road_union")
    if roads is None or roads.is_empty:
        return None
    zone = roads.buffer(0.5)
    edges: list[Any] = []
    for blk in ctx.state["blocks"]:
        if blk.design is None and not blk.buildable:
            continue
        edges += lines(overlay("intersection", blk.geom.exterior, zone))
    if not edges:
        return None
    edge = MultiLineString([list(e.coords) for e in edges if e.length > 0])
    total = edge.length
    if total <= 0:
        return None
    walled = overlay("intersection", edge, union.buffer(WALL_TOL_M + front, quad_segs=2)).length
    return float(min(1.0, walled / total))


def _depth(g: Ground, plot: codecheck.Plot) -> float:
    if plot.front_angle is None:
        return 0.0
    local = affinity.rotate(g.shape, -math.degrees(plot.front_angle), origin=(0, 0))
    _, miny, _, maxy = local.bounds
    return float(maxy - miny)


def climate_group(ctx: Ctx) -> str:
    sel = ctx.state.get("typology")
    return sel.climate.group if sel is not None else typ.site_climate(ctx.site).group


def buildable_metrics(ctx: Ctx) -> dict[str, Any] | None:
    grounds = _grounds(ctx)
    if not grounds:
        return None
    index = codecheck.plot_index(ctx)
    parcels = {p.id: p for p in ctx.state["parcels"]}
    shapes = [g.shape for g in grounds]
    tree = STRtree(shapes)
    k = typ.GAP_TO_HEIGHT.get(climate_group(ctx), typ.GAP_TO_HEIGHT["unknown"])

    plot_area = 0.0
    front: list[float] = []
    side: list[float] = []
    rear: list[float] = []
    nearest: list[float] = []
    ratios: list[float] = []
    ok_area = all_area = 0.0
    attached = 0
    needed = missing = 0
    need_outer = need_holes = 0.0
    for i, g in enumerate(grounds):
        parcel = parcels.get(g.parcel_id)
        plot = index.plot(parcel) if parcel is not None else None
        if plot is not None:
            plot_area += plot.geom.area
            for target, bucket in (
                (plot.corridors, front),
                (plot.side_lines, side),
                (plot.rear_lines, rear),
            ):
                if not target.is_empty:
                    bucket.append(float(g.shape.distance(target)))
        near = [j for j in tree.query(g.shape.buffer(REACH_M)) if j != i]
        dists = sorted((float(g.shape.distance(shapes[j])), j) for j in near)
        touching = any(d <= ATTACHED_M for d, _ in dists)
        attached += touching
        if dists:
            nearest.append(dists[0][0])
        clear = [(d, j) for d, j in dists if d > ATTACHED_M]
        all_area += g.floor_area
        if clear:
            d, j = clear[0]
            ratio = d / max(g.height, grounds[j].height, 1e-6)
            ratios.append(ratio)
            ok_area += g.floor_area if ratio >= k - 1e-9 else 0.0
        else:
            ok_area += g.floor_area  # nothing within reach: open all round
        # light wells for deep or fully built attached buildings, and courtyard houses
        cover = g.outer / plot.geom.area if plot is not None and plot.geom.area > 0 else 0.0
        deep = plot is not None and _depth(g, plot) > typ.DEEP_M
        if g.typology == "courtyard_house" or (touching and (deep or cover > typ.FULLY_BUILT)):
            needed += 1
            need_outer += g.outer
            need_holes += g.holes
            if g.holes < LIGHT_OK_SHARE * g.outer:
                missing += 1
    footprint = sum(g.shape.area for g in grounds)
    coverage = min(1.0, footprint / plot_area) if plot_area > 0 else 0.0
    gh_ok = ok_area / all_area if all_area > 0 else 1.0
    light_ok = 1 - missing / needed if needed else 1.0
    comfort = max(0.0, min(1.0, 1 - max(0.0, coverage - 0.7) / 0.3))
    report = ctx.state.get("validation")
    bad = {i for p in report.spacing for i in (p.a, p.b)} if report is not None else set()
    spacing_ok = 1 - len(bad) / len(grounds)
    breath = 0.4 * gh_ok + 0.25 * light_ok + 0.15 * comfort + 0.2 * spacing_ok
    outer_all = sum(g.outer for g in grounds)
    out: dict[str, Any] = {
        "coverage": r3(coverage),
        "gap_median_m": r3(_median(nearest) or 0.0),
        "gap_p10_m": r3(_p10(nearest) or 0.0),
        "attached_share": r3(attached / len(grounds)),
        "courtyard_share": r3(sum(g.holes for g in grounds) / outer_all if outer_all else 0.0),
        "gap_to_height_min": k,
        "gap_to_height_ok_share": r3(gh_ok),
        "light_well_needed": needed,
        "light_well_missing": missing,
        "light_well_share": r3(need_holes / need_outer if need_outer else 0.0),
        "climate": climate_group(ctx),
        "breathability": r3(breath),
    }
    if "open_plots" in ctx.state:  # typology mode: plots left open, plots given a fallback
        out["plots_open"] = int(sum(ctx.state["open_plots"].values()))
        out["plots_fallback"] = int(sum(ctx.state.get("plot_fallbacks", {}).values()))
        if ctx.state.get("plots_merged"):  # UPS 1.7.0 (RFC-0015)
            out["plots_merged"] = int(ctx.state["plots_merged"])
    if report is not None:
        out.update(
            spacing_violations=len(report.spacing),
            spacing_repaired=report.repaired_pairs,
            street_issues=len(report.streets),
            heights_estimated=report.heights_estimated,
        )
    for key, values in (
        ("setback_front_m", front),
        ("setback_side_m", side),
        ("setback_rear_m", rear),
        ("gap_to_height_median", ratios),
    ):
        m = _median(values)
        if m is not None:
            out[key] = r3(m)
    cont = _continuity(ctx, union_all(shapes), _median(front) or 0.0)
    if cont is not None:
        out["frontage_continuity"] = r3(cont)
    sel = ctx.state.get("typology")
    if sel is not None:
        areas = {b.id: b.geom.area for b in ctx.state["blocks"]}
        out["typology_mix"] = sel.mix(areas)
    return dict(sorted(out.items()))


__all__ = ["ATTACHED_M", "LIGHT_OK_SHARE", "WALL_TOL_M", "buildable_metrics"]
