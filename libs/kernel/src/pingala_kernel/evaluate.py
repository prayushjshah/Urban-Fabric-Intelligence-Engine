"""Metrics, constraint report (Constitution V) and first-pass scores.

``character_match`` here is a parameter-adherence proxy. The honest score — re-analysing the variant
with the same analysis catalogue used for the precedent library — replaces it in T131.
"""

from __future__ import annotations

import statistics
from typing import Any

from pingala_schema.factories import fid
from shapely import union_all
from shapely.geometry import Point, shape

from pingala_kernel import codecheck
from pingala_kernel.core import Ctx, pval, r3


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def metrics(ctx: Ctx) -> dict[str, Any]:
    buildings = ctx.state["buildings"]
    by_use: dict[str, float] = {}
    for b in buildings:
        by_use[b.use] = by_use.get(b.use, 0.0) + b.gross_area
    # Floor area counted in FSI: parking podium floors are free of FSI (DCPR Reg. 31(1)(iii)) and
    # are reported separately under built_area_by_use["parking"].
    built = sum(b.gross_area for b in buildings if b.counts_in_fsi)
    blocks = ctx.state["blocks"]
    return {
        "fsi_achieved": r3(built / ctx.site_area),
        "built_area_m2": round(built, 1),
        "built_area_by_use": {k: round(v, 1) for k, v in sorted(by_use.items())},
        "open_space_ratio": r3(ctx.state["open_space_ratio"]),
        "parking_provided": sum(ctx.state["parking"].values()),
        "block_metrics": {
            "blocks": len(blocks),
            "parcels": len(ctx.state["parcels"]),
            "buildings": len(buildings),
            "mean_block_area_m2": round(statistics.fmean(b.geom.area for b in blocks), 1)
            if blocks
            else 0.0,
            "mean_block_perimeter_m": round(statistics.fmean(b.geom.length for b in blocks), 1)
            if blocks
            else 0.0,
            "intersections_per_km2": round(_intersections(ctx) / (ctx.site_area / 1e6), 1),
            "ground_coverage": r3(sum(b.footprint.area for b in buildings) / ctx.site_area),
            "walking_network_m": round(ctx.state["nmt_length_m"], 1),
            "character_match_method": "parameter-adherence-proxy",
        },
    }


def _intersections(ctx: Ctx) -> int:
    geoms = [e.geom for e in ctx.state["edges"]]
    points: set[tuple[float, float]] = set()
    for i, a in enumerate(geoms):
        for b in geoms[i + 1 :]:
            inter = a.intersection(b)
            for g in getattr(inter, "geoms", [inter]):
                if isinstance(g, Point):
                    points.add((round(g.x, 1), round(g.y, 1)))
    return len(points)


def constraint_report(ctx: Ctx, m: dict[str, Any]) -> dict[str, Any]:
    lim, violations = ctx.limits, []

    def cid(attr: str) -> str:
        return lim.ids.get(attr) or fid(f"constraint:{ctx.site['id']}:{attr}")

    def check(attr: str, actual: float, limit: float, message: str, over: bool = True) -> None:
        bad = actual > limit + 1e-6 if over else actual < limit - 1e-6
        if bad:
            violations.append(
                {
                    "constraint_id": cid(attr),
                    "message": message,
                    "actual": r3(actual),
                    "limit": r3(limit),
                }
            )

    if lim.fsi_max != float("inf"):
        check(
            "fsi_max",
            m["fsi_achieved"],
            lim.fsi_max,
            f"Built intensity (FSI {m['fsi_achieved']}) is above the allowed {lim.fsi_max}.",
        )
    if lim.height_max_m != float("inf") and ctx.state["buildings"]:
        tallest = max(b.height for b in ctx.state["buildings"])
        check(
            "height_max_m",
            tallest,
            lim.height_max_m,
            f"The tallest building ({tallest:.1f} m) is above the {lim.height_max_m:.0f} m limit.",
        )
    check(
        "coverage_max",
        m["block_metrics"]["ground_coverage"],
        lim.coverage_max,
        "Buildings cover more of the site than allowed.",
    )
    if ctx.state["edges"]:
        narrowest = min(e.row_width for e in ctx.state["edges"])
        check(
            "road_width_min_m",
            narrowest,
            lim.road_width_min_m,
            f"A street ({narrowest:.1f} m) is narrower than the "
            f"{lim.road_width_min_m:.1f} m minimum.",
            over=False,
        )
    required_min = lim.parking_min_per_100m2 * m["built_area_m2"] / 100
    check(
        "parking_min_per_100m2",
        m["parking_provided"],
        required_min,
        "Fewer parking spaces than the norm requires.",
        over=False,
    )
    check(
        "open_space_min",
        m["open_space_ratio"],
        lim.open_space_min,
        "Less public open space than required.",
        over=False,
    )
    code = codecheck.for_ctx(ctx)
    if code is not None:  # T205: design-dependent limits checked building by building
        violations.extend(code.violations())
    return {"passed": not violations, "violations": violations}


def scores(ctx: Ctx, m: dict[str, Any]) -> dict[str, float]:
    i = ctx.intent
    mass = i["massing"]
    target_fsi = float(pval(mass.get("fsi_target"), 1.5))
    fsi_goal = min(target_fsi, ctx.limits.fsi_max)
    yield_ = _clamp(m["fsi_achieved"] / fsi_goal) if fsi_goal > 0 else 0.0

    bm = m["block_metrics"]
    walk = _clamp(
        0.5 * _clamp(1 - (bm["mean_block_perimeter_m"] - 200) / 600)
        + 0.5 * _clamp(bm["intersections_per_km2"] / 120)
    )

    roads = union_all([e.geom for e in ctx.state["edges"]]) if ctx.state["edges"] else None
    ratios = []
    for b in ctx.state["buildings"]:
        if b.frontage_class is None or roads is None or not b.counts_in_fsi:
            continue
        near = min(ctx.state["edges"], key=lambda e: (b.footprint.distance(e.geom), e.id))
        ratios.append(b.height / max(near.row_width, 1.0))
    hw = statistics.median(ratios) if ratios else 0.5
    daylight = _clamp(1 - (hw - 0.5) / 2.5)

    def adherence(actual: float, target: float) -> float:
        return _clamp(1 - abs(actual - target) / max(target, 1e-6))

    heights = [b.height for b in ctx.state["buildings"] if b.counts_in_fsi] or [0.0]
    parts = [
        adherence(m["fsi_achieved"], fsi_goal),
        adherence(m["open_space_ratio"], float(pval(i["open_space"].get("ratio"), 0.1))),
        adherence(statistics.fmean(heights), float(pval(mass.get("height_mean"), 12.0))),
        adherence(
            bm["ground_coverage"] / max(1e-6, 1 - m["open_space_ratio"]),
            float(pval(mass.get("ground_coverage"), 0.5)) * 0.7,
        ),
    ]
    character = statistics.fmean(parts)
    overall = 0.3 * yield_ + 0.3 * walk + 0.3 * character + 0.1 * daylight
    return {
        k: r3(v)
        for k, v in {
            "yield": yield_,
            "walkability": walk,
            "character_match": character,
            "daylight_proxy": daylight,
            "overall": overall,
        }.items()
    }


__all__ = ["constraint_report", "metrics", "scores", "shape"]
