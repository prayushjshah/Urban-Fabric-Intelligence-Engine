"""Guideline rules with provenance (Constitution III). Every rule cites the intent parameter it came
from, or the code clause / user limit that overrode it."""

from __future__ import annotations

import copy
from typing import Any

from pingala_kernel import codecheck
from pingala_kernel.core import FLOOR_HEIGHT_M, Ctx, pval, r3
from pingala_kernel.stages import context_net
from pingala_kernel.stages.s1_network import CONTEXT_RULE, DEFAULT_ROW

DEFAULT_PROV = {"source": "default", "note": "Pingala default"}
#: Appended to every rule's provenance note when the site's local data isn't professionally
#: checked yet (feature 002, RFC-0002, FR-022).
PROVISIONAL_DATA_NOTE = "Based on provisional local data (not yet checked by a professional)."
PROVISIONAL_STATUSES = frozenset({"collecting", "provisional", "returned_to_review"})


def local_data_is_provisional(site: dict[str, Any]) -> bool:
    local = site.get("local_data")
    return isinstance(local, dict) and local.get("status") in PROVISIONAL_STATUSES


def data_versions(site: dict[str, Any]) -> list[dict[str, str]]:
    """``VersionStamp.data_versions`` from ``SiteContext.local_data.cells`` (sorted, copied)."""
    cells = (site.get("local_data") or {}).get("cells") or []
    return [
        {"cell_key": c["cell_key"], "version_id": c["version_id"]}
        for c in sorted(cells, key=lambda c: c["cell_key"])
    ]


def _mark_provisional(rules: list[dict[str, Any]]) -> None:
    for rule in rules:
        prov = rule["provenance"]
        note = prov.get("note", "")
        if PROVISIONAL_DATA_NOTE not in note:
            prov["note"] = f"{note} {PROVISIONAL_DATA_NOTE}".strip()


def _prov(node: dict[str, Any] | None) -> dict[str, Any]:
    return (
        copy.deepcopy(node["provenance"]) if node and "provenance" in node else dict(DEFAULT_PROV)
    )


def _code_prov(ctx: Ctx, attr: str) -> dict[str, Any] | None:
    hc_id = ctx.limits.ids.get(attr)
    for hc in ctx.site.get("hard_constraints", []):
        if hc["id"] == hc_id:
            prov: dict[str, Any] = copy.deepcopy(hc["provenance"])
            return prov
    return None


def _clause_prov(ctx: Ctx, clause: str, note: str) -> dict[str, Any] | None:
    """Provenance for a guideline shaped by a design-dependent code check (T204)."""
    code = codecheck.for_ctx(ctx)
    if code is None or not clause:
        return None
    return {"source": "code", "code_ref": {"pack": code.pack, "clause": clause}, "note": note}


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _fmt(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".")


def _context_rule(ctx: Ctx) -> dict[str, Any] | None:
    """R-NET-CONTEXT (RFC-0012): the streets that continue the surrounding streets."""
    continued = [e for e in ctx.state["edges"] if e.context]
    if not continued:
        return None
    c = context_net.street_continuity(
        ctx.state.get("context_stubs") or [], [e.geom for e in ctx.state["edges"]]
    )
    return {
        "id": CONTEXT_RULE,
        "group": "network",
        "statement": (
            f"{_count(len(continued), 'street continues', 'streets continue')} the surrounding "
            f"streets into the site; {c['continued']} of {c['stubs']} street ends around the site "
            "are joined."
        ),
        "rationale": (
            "The surrounding streets are carried into the site first and keep their class and "
            "width (within the code minimum and the brief's widest street), so the new district "
            "joins the city's network; the rest of the streets fill in around them."
        ),
        "provenance": {
            "source": "default",
            "note": "Surrounding streets from the site's context data (RFC-0012).",
        },
        "applies_to": sorted(e.id for e in continued),
    }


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
        # the class's own width (continued context streets keep theirs, see R-NET-CONTEXT)
        e = min(
            (x for x in ctx.state["edges"] if x.cls == cls),
            key=lambda x: (bool(x.context), ctx.state["edges"].index(x)),
        )
        widened = ctx.limits.road_width_min_m > float(pval(rows.get(cls), 0.0))
        street_min = ctx.state.get("code_street_min")
        code_widened = street_min is not None and street_min.value > max(
            float(pval(rows.get(cls), DEFAULT_ROW[cls])), ctx.limits.road_width_min_m
        )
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
        if widened or code_widened:
            rationale += " Widened to meet the minimum road width required by code."
        code_prov = (
            _clause_prov(
                ctx,
                street_min.clause,
                f"Every plot needs a street at least {_fmt(street_min.value)} m wide.",
            )
            if code_widened and street_min is not None
            else None
        )
        rules.append(
            {
                "id": f"R-NET-{cls}",
                "group": "network",
                "statement": statement,
                "rationale": rationale,
                "provenance": code_prov
                or (_code_prov(ctx, "road_width_min_m") if widened else None)
                or _prov(rows.get(cls)),
                "applies_to": sorted(x.id for x in ctx.state["edges"] if x.cls == cls),
            }
        )

    context_rule = _context_rule(ctx)
    if context_rule is not None:
        rules.append(context_rule)

    everything = ctx.state["buildings"]
    buildings = [b for b in everything if b.counts_in_fsi]  # parking podiums are listed apart
    summary = ctx.state.get("code_massing")
    if buildings:
        lo = min(b.floors for b in buildings)
        hi = max(b.floors for b in buildings)
        capped = ctx.limits.height_max_m < float(pval(m.get("height_max"), 0.0))
        rationale = (
            "Height follows the square's pull, so the tallest walls frame the most important public space."
            + (" Capped by the height limit." if capped else "")
        )
        height_code_prov = None
        clauses = summary["height_clauses"] if summary else {}
        if clauses:
            names = sorted(clauses)
            rationale += (
                f" {_count(sum(clauses.values()), 'building is', 'buildings are')} lower than the "
                "height field suggests, "
                f"to meet {'; '.join(names)}."
            )
            top = max(clauses.items(), key=lambda kv: (kv[1], kv[0]))[0]
            height_code_prov = _clause_prov(
                ctx, top, "Building heights limited by design-dependent code checks."
            )
        rules.append(
            {
                "id": "R-MAS-HEIGHT",
                "group": "massing",
                "statement": f"Buildings are {lo} to {hi} floors ({_fmt(lo * FLOOR_HEIGHT_M)}–{_fmt(hi * FLOOR_HEIGHT_M)} m), rising towards the main square.",
                "rationale": rationale,
                "provenance": (_code_prov(ctx, "height_max_m") if capped else None)
                or height_code_prov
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
        front_prov = None
        if summary and summary["front_m"] > setback + 1e-9:
            setback = summary["front_m"]
            front_prov = _clause_prov(
                ctx, summary["front_clause"], f"Front set-back of {_fmt(setback)} m."
            )
        rules.append(
            {
                "id": "R-EDGE-SETBACK",
                "group": "street_edge",
                "statement": f"Building fronts sit {_fmt(setback)} m back from the street boundary.",
                "rationale": "Meets the front setback while keeping a continuous street wall.",
                "provenance": front_prov
                or (_code_prov(ctx, "setback_front_m") if code_setback else None)
                or _prov(edge.get("setback")),
            }
        )
        if summary and summary["open_space_m"]:
            lo_m, hi_m = summary["open_space_m"]
            span = _fmt(lo_m) if abs(hi_m - lo_m) < 0.05 else f"{_fmt(lo_m)}–{_fmt(hi_m)}"
            rules.append(
                {
                    "id": "R-MAS-OPEN-SPACES",
                    "group": "massing",
                    "statement": f"Buildings keep {span} m open to their side and rear plot boundaries, on plots combined to about {_fmt(summary['plot_width_m'])} m wide.",
                    "rationale": "Open space for light and air grows with building height, so narrow plots are combined and buildings stand free instead of sharing walls.",
                    "provenance": _clause_prov(
                        ctx,
                        summary["open_space_clause"],
                        "Side and rear marginal open spaces by building height.",
                    )
                    or dict(DEFAULT_PROV),
                }
            )
        podiums = [b for b in everything if b.structure == "podium"]
        if podiums:
            clause = "; ".join(ctx.state.get("podium_clauses") or [])
            rules.append(
                {
                    "id": "R-MAS-PODIUM",
                    "group": "massing",
                    "statement": (
                        f"{_count(len(podiums), 'tower stands', 'towers stand')} on a "
                        f"{_fmt(podiums[0].height)} m parking podium that reaches closer to the side "
                        "and rear boundaries than the tower above."
                    ),
                    "rationale": (
                        "Parking goes above ground where the plot is large enough for a podium; "
                        "towers keep every floor and the open spaces their full height needs. "
                        "Podium parking floors are not counted in FSI."
                    ),
                    "provenance": _clause_prov(
                        ctx, clause, "Podium on plots of 1000 sq m or more, up to 32 m high."
                    )
                    or dict(DEFAULT_PROV),
                    "applies_to": sorted(
                        {b.id for b in podiums} | {b.id for b in buildings if b.base_m > 0}
                    ),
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

    if summary and summary["unbuilt_no_street"]:
        street_min = ctx.state.get("code_street_min")
        rules.append(
            {
                "id": "R-BLK-ACCESS",
                "group": "blocks",
                "statement": _count(
                    summary["unbuilt_no_street"],
                    "plot without a street is left unbuilt.",
                    "plots without a street are left unbuilt.",
                ),
                "rationale": "A building needs a street wide enough for access and fire engines"
                + (f" (at least {_fmt(street_min.value)} m)." if street_min else "."),
                "provenance": (
                    _clause_prov(ctx, street_min.clause, "Access street for every building.")
                    if street_min
                    else None
                )
                or dict(DEFAULT_PROV),
            }
        )
    if ctx.state["open_spaces"]:
        park = ctx.state.get("central_park_m2", 0.0)
        anchor = (
            f"anchored by a {_fmt(park / 10_000)} ha central park"
            if park > 0
            else "anchored by the main square"
        )
        rules.append(
            {
                "id": "R-OS-RATIO",
                "group": "open_space",
                "statement": f"{round(ctx.state['open_space_ratio'] * 100)}% of the site is public open space, {anchor}.",
                "rationale": "Squares and pocket spaces give the district places to gather and rest.",
                "provenance": _prov(i["open_space"].get("ratio")),
                "applies_to": [s.id for s in ctx.state["open_spaces"]],
            }
        )
    trees = ctx.state.get("trees") or []
    if trees:
        street = sum(1 for t in trees if t.kind == "street")
        cover = round(ctx.state.get("tree_cover_ratio", 0.0) * 100)
        rules.append(
            {
                "id": "R-OS-TREES",
                "group": "open_space",
                "statement": (
                    f"{_count(street, 'street tree', 'street trees')} and "
                    f"{_count(len(trees) - street, 'park tree', 'park trees')} shade about "
                    f"{cover}% of the site."
                ),
                "rationale": "Trees along the footpaths and in the parks give shade and a greener street scene.",
                "provenance": _prov(i["open_space"].get("tree_cover_target")),
                # UPS has no tree layer yet: positions and crown radii travel with this guideline
                "diagram_spec": {
                    "layer": "trees",
                    "columns": ["x", "y", "canopy_m"],
                    "trees": [t.to_json() for t in trees],
                    # footpaths kept clear through the large parks (site metres)
                    "paths": [
                        [[r3(x), r3(y)] for x, y in p.coords]
                        for p in ctx.state.get("park_paths", [])
                    ],
                },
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
    if local_data_is_provisional(ctx.site):
        _mark_provisional(rules)
    return rules
