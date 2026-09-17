"""Guideline rules with provenance (Constitution III). Every rule cites the intent parameter it came
from, or the code clause / user limit that overrode it."""

from __future__ import annotations

import copy
from typing import Any

from pingala_kernel.core import FLOOR_HEIGHT_M, Ctx, pval

DEFAULT_PROV = {"source": "default", "note": "Pingala default"}


def _prov(node: dict[str, Any] | None) -> dict[str, Any]:
    return (
        copy.deepcopy(node["provenance"]) if node and "provenance" in node else dict(DEFAULT_PROV)
    )


def _code_prov(ctx: Ctx, attr: str) -> dict[str, Any] | None:
    hc_id = ctx.limits.ids.get(attr)
    for hc in ctx.site.get("hard_constraints", []):
        if hc["id"] == hc_id:
            return copy.deepcopy(hc["provenance"])
    return None


def _fmt(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".")


def build(ctx: Ctx) -> list[dict[str, Any]]:
    i = ctx.intent
    net, m, edge, fac = i["network"], i["massing"], i["street_edge"], i["facade"]
    rows = net.get("row_width_by_level", {})
    rules: list[dict[str, Any]] = []
    classes = sorted(
        {e.cls for e in ctx.state["edges"]},
        key=lambda c: ["arterial", "collector", "local", "lane", "pedestrian"].index(c),
    )
    for cls in classes:
        e = next(x for x in ctx.state["edges"] if x.cls == cls)
        widened = ctx.limits.road_width_min_m > float(pval(rows.get(cls), 0.0))
        noun = {"lane": "Lanes", "pedestrian": "Pedestrian streets"}.get(
            cls, f"{cls.capitalize()} streets"
        )
        statement = f"{noun} are {_fmt(e.row_width)} m wide" + (
            f", with {_fmt(e.carriageway)} m for vehicles."
            if e.carriageway > 0
            else ", for people only."
        )
        rationale = {
            "collector": "Carries cars from the site's access points without sending traffic through the inner streets.",
            "local": "Gives every block vehicle access while keeping streets narrow enough to feel enclosed.",
            "lane": "Narrow service lanes keep the fine grain and human scale of the precedents.",
            "pedestrian": "Car-free streets create the quiet, walkable core the brief asks for.",
            "arterial": "Handles through traffic on the edge of the district.",
        }[cls]
        if widened:
            rationale += " Widened to meet the minimum road width required by code."
        rules.append(
            {
                "id": f"R-NET-{cls}",
                "group": "network",
                "statement": statement,
                "rationale": rationale,
                "provenance": (_code_prov(ctx, "road_width_min_m") if widened else None)
                or _prov(rows.get(cls)),
                "applies_to": sorted(x.id for x in ctx.state["edges"] if x.cls == cls),
            }
        )

    buildings = ctx.state["buildings"]
    if buildings:
        lo = min(b.floors for b in buildings)
        hi = max(b.floors for b in buildings)
        capped = ctx.limits.height_max_m < float(pval(m.get("height_max"), 0.0))
        rules.append(
            {
                "id": "R-MAS-HEIGHT",
                "group": "massing",
                "statement": f"Buildings are {lo} to {hi} floors ({_fmt(lo * FLOOR_HEIGHT_M)}–{_fmt(hi * FLOOR_HEIGHT_M)} m), rising towards the main square.",
                "rationale": "Height follows the square's pull, so the tallest walls frame the most important public space."
                + (" Capped by the height limit." if capped else ""),
                "provenance": (_code_prov(ctx, "height_max_m") if capped else None)
                or _prov(m.get("height_max")),
            }
        )
        cov = min(float(pval(m.get("ground_coverage"), 0.5)), ctx.limits.coverage_max)
        rules.append(
            {
                "id": "R-MAS-COVERAGE",
                "group": "massing",
                "statement": f"Buildings cover at most {round(cov * 100)}% of each plot and are no deeper than {_fmt(float(pval(m.get('building_depth'), 15)))} m from the street edge.",
                "rationale": "Keeps rear yards and courtyards open for light and air.",
                "provenance": _prov(m.get("ground_coverage")),
            }
        )
        setback = max(ctx.limits.setback_front_m, float(pval(edge.get("setback"), 0.0)))
        code_setback = (
            ctx.limits.setback_front_m >= float(pval(edge.get("setback"), 0.0))
            and "setback_front_m" in ctx.limits.ids
        )
        rules.append(
            {
                "id": "R-EDGE-SETBACK",
                "group": "street_edge",
                "statement": f"Building fronts sit {_fmt(setback)} m back from the street boundary.",
                "rationale": "Meets the front setback while keeping a continuous street wall.",
                "provenance": (_code_prov(ctx, "setback_front_m") if code_setback else None)
                or _prov(edge.get("setback")),
            }
        )
        if any(b.arcade for b in buildings):
            rules.append(
                {
                    "id": "R-EDGE-ARCADE",
                    "group": "street_edge",
                    "statement": "Buildings on the main streets have a covered arcade at ground level.",
                    "rationale": "Shade and shelter along the busiest shopfronts.",
                    "provenance": _prov(edge.get("arcade")),
                }
            )
        rules.append(
            {
                "id": "R-FAC-WWR",
                "group": "facade",
                "statement": (
                    f"Ground floors are {round(float(pval(fac.get('wwr_ground'), 0.4)) * 100)}% glazed, "
                    f"middle floors {round(float(pval(fac.get('wwr_middle'), 0.3)) * 100)}%, "
                    f"bays {_fmt(float(pval(fac.get('bay_width'), 5)))} m wide."
                ),
                "rationale": "An open, active street level under calmer, more solid upper walls.",
                "provenance": _prov(fac.get("wwr_ground")),
            }
        )

    if ctx.state["open_spaces"]:
        rules.append(
            {
                "id": "R-OS-RATIO",
                "group": "open_space",
                "statement": f"{round(ctx.state['open_space_ratio'] * 100)}% of the site is public open space, anchored by the main square.",
                "rationale": "Squares and pocket spaces give the district places to gather and rest.",
                "provenance": _prov(i["open_space"].get("ratio")),
                "applies_to": [s.id for s in ctx.state["open_spaces"]],
            }
        )
    rules.append(
        {
            "id": "R-MOB-PARKING",
            "group": "mobility",
            "statement": f"{ctx.state['parking_required']} parking spaces, mostly underground or in podiums.",
            "rationale": "Keeps streets for people while meeting the parking norm.",
            "provenance": _prov(i["mobility"].get("parking", {}).get("ratio_per_100m2")),
        }
    )
    return rules
