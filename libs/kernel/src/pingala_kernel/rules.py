"""Guideline rules with provenance (Constitution III). Every rule cites the intent parameter it came
from, or the code clause / user limit that overrode it."""

from __future__ import annotations

import copy
import statistics
from typing import Any

from pingala_kernel import codecheck, heightpolicy, typology
from pingala_kernel import openspace as osp
from pingala_kernel.core import FLOOR_HEIGHT_M, Ctx, pval, r3
from pingala_kernel.stages import context_net
from pingala_kernel.stages.s1_network import CONTEXT_RULE, DEFAULT_ROW

DEFAULT_PROV = {"source": "default", "note": "Pingala default"}
#: Appended to every rule's provenance note when the site's local data has not been through
#: Pingala's own two-person review (feature 002, RFC-0002, FR-022). The owner's attestation of
#: 2026-09-25 (``docs/data/validation-attestation.md``) records the collected datasets as
#: validated for use, so the note says that and says what it is not: it is a recorded decision,
#: not a per-item review in this workflow.
LOCAL_DATA_NOTE = (
    "Based on local data validated for use, not through our two-person review; "
    "its source and date are on request."
)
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
        if LOCAL_DATA_NOTE not in note:
            prov["note"] = f"{note} {LOCAL_DATA_NOTE}".strip()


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


def _field_used(ctx: Ctx) -> str:
    """The height field stage 4 actually used (an attractor field without attractors is even)."""
    field = str(pval(ctx.intent["massing"].get("height_field_type"), "attractor"))
    if field == "attractor" and not ctx.state.get("attractors"):
        return "uniform"
    # stage 4 has no painted zones yet: a painted field is even (said so, not claimed otherwise)
    return field if field in ("attractor", "gradient") else "uniform"


def _field_statement(field: str) -> str:
    """How heights vary, in the words of the height field actually used (stage 4)."""
    return {
        "attractor": "rising towards the main square",
        "gradient": "rising steadily across the site",
        "painted": "following the painted height zones",
    }.get(field, "about even across the site")


def _field_rationale(field: str) -> str:
    return {
        "attractor": "Height follows the square's pull, so the tallest walls frame the most important public space.",
        "gradient": "Heights rise steadily from one side of the site to the other.",
        "painted": "Heights follow the zones painted on the plan.",
    }.get(field, "An even height field keeps a calm, consistent skyline; heights differ only by a small seeded variation, the code and each typology's limits.")


def _designs(ctx: Ctx) -> list[Any]:
    return [b.design for b in ctx.state["blocks"] if b.design is not None]


def _span(values: list[float], unit: str) -> str:
    lo, hi = min(values), max(values)
    if abs(hi - lo) < 0.05 * max(abs(hi), 1.0):
        return f"{_fmt(lo)}{unit}"
    return f"{_fmt(lo)}–{_fmt(hi)}{unit}"


def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


def _policy_prov(ctx: Ctx, policy: Any) -> dict[str, Any]:
    """Provenance of the height policy: the measured profile or street envelope it rests on."""
    snap_ = heightpolicy.snapshot()
    ds = [{
        "kind": "height_context",
        "id": f"{snap_.get('dataset', 'pingala-height-context')}:{snap_.get('extraction_version', '0')}",
    }]
    applied = policy.applied()
    if applied:
        g = applied[0]
        return {
            "source": "data",
            "note": g.text(),
            "data_ref": {
                "level": g.level,
                "statistic": "median",
                "n": g.n_places,
                "median": round(float(g.factor(0.0)), 3),
                "datasets": ds,
            },
        }
    envs = [e for pp in policy.plots.values() for _, _, e, _ in pp.envelopes if e.source == "data"]
    if envs and not policy.explicit:
        e = min(envs, key=lambda e: (e.ratio, e.group, e.cls))
        level = "local" if e.group.startswith("city:") else (
            "global" if e.group == "all" else "region"
        )
        ref: dict[str, Any] = {
            "level": level,
            "statistic": "quantile",
            "quantile": 0.75,
            "n": e.n,
            "datasets": ds,
        }
        if e.q is not None:
            ref.update(q25=e.q[0], median=e.q[1], q75=e.q[2])
        return {"source": "data", "note": f"Street envelope: {e.note}.", "data_ref": ref}
    return {
        "source": "default",
        "note": "Not considered: no measured height profile or street envelope applies here.",
    }


def height_policy_rules(ctx: Ctx, policy: Any) -> list[dict[str, Any]]:
    """R-MAS-HEIGHT-POLICY and R-MAS-VOLUME (kernel 0.8.0, RFC-0019)."""
    head, why = heightpolicy.statement(ctx, policy)
    out: list[dict[str, Any]] = [
        {
            "id": "R-MAS-HEIGHT-POLICY",
            "group": "massing",
            "statement": head,
            "rationale": "A model-suggested height policy (not a statutory limit), measured on real "
            "places with official building heights. " + why,
            "provenance": _policy_prov(ctx, policy),
        }
    ]
    vol = ctx.state.get("volume")
    m = ctx.intent["massing"]
    if vol:
        goal, built, short = vol["goal_m2"], vol["built_m2"], vol["shortfall_m2"]
        fsi_goal = goal / ctx.site_area if ctx.site_area else 0.0
        statement = (
            f"The design holds {built:,.0f} m2 of floor area (FSI {built / ctx.site_area:.2f}) "
            f"of the {goal:,.0f} m2 the site is to hold (FSI {fsi_goal:.2f}), shared over "
            f"{vol['plots']} plots; on each plot floor plate x floors = its share."
        )
        if short > 0:
            caps = ", ".join(
                f"{k.replace('_', ' ')} on {n}" for k, n in sorted(vol["plots_at_cap"].items())
            )
            statement += f" {short:,.0f} m2 cannot be placed: the height caps bind ({caps})."
        if vol.get("above_character_height"):
            statement += (
                f" {vol['above_character_height']} buildings rise above their typology's "
                "character height to hold it."
            )
        out.append(
            {
                "id": "R-MAS-VOLUME",
                "group": "massing",
                "statement": statement,
                "rationale": (
                    "Built-up area is a volume that is always used: where spacing, set-backs or "
                    "courts shrink a floor plate the building rises, where a height is lowered "
                    "the plate grows or the floor area moves to plots with room. Floor area is "
                    "left unbuilt only where every plot that could take it is at its height cap. "
                    f"{vol['reshaped_for_spacing']} plots were reshaped to keep the spacing "
                    f"floor, losing {vol['lost_to_spacing_m2']:,.0f} m2."
                ),
                "provenance": _prov(m.get("fsi_target")),
            }
        )
    return out


def typology_rules(ctx: Ctx) -> list[dict[str, Any]]:
    """R-BLK-TYPOLOGY, R-MAS-BUILDABLE and R-MAS-LIGHT (RFC-0013): which block typologies the
    design uses and why, the buildable area they leave on each plot, and light and air."""
    sel = ctx.state.get("typology")
    blocks = [b for b in ctx.state["blocks"] if b.design is not None]
    if sel is None or not blocks:
        return []
    by_typ: dict[str, list[Any]] = {}
    for b in blocks:
        by_typ.setdefault(b.design.typology, []).append(b)
    order = sorted(by_typ, key=lambda t: (-len(by_typ[t]), t))
    parts = [f"{typology.LABELS[t]} ({_count(len(by_typ[t]), 'block', 'blocks')})" for t in order]
    notes = [f"Chosen from {sel.summary()}", f"{sel.climate.text()}"]
    if sel.context is not None and sel.context.typology is not None:
        notes.append(
            f"the {sel.context.buildings} surrounding buildings read as "
            f"{typology.LABELS[sel.context.typology]}"
        )
    fallbacks = sorted({a.reason for a in sel.blocks.values() if a.source == "fallback"})
    notes += fallbacks
    adapted = getattr(sel, "adapted", {})
    notes += [adapted[t] for t in sorted(adapted) if t in by_typ]
    if sel.code and sel.district not in sel.code:
        notes.append("rows and courts were set aside: " + sel.code[sorted(sel.code)[0]])
    elif sel.district in sel.code and sel.district not in adapted:
        notes.append(sel.code[sel.district])
    notes += [sel.excluded[t] for t in sorted(sel.excluded)][:2]
    blocks_intent = ctx.intent.get("blocks") or {}
    if sel.preference in typology.TYPOLOGIES or sel.preference == "mixed":
        prov = _prov(blocks_intent.get("typology"))
    elif blocks_intent.get("typology_mix"):
        prov = _prov(blocks_intent.get("typology_mix"))
    else:
        prov = {"source": "default", "note": typology.provenance_note()}
    rules: list[dict[str, Any]] = [
        {
            "id": "R-BLK-TYPOLOGY",
            "group": "blocks",
            "statement": "Blocks are laid out as " + ", ".join(parts) + ".",
            "rationale": (
                "; ".join(notes)
                + ". Each typology's set-backs, gaps, coverage and courts come from measured "
                "blocks of that typology in this climate."
            ),
            "provenance": prov,
            "applies_to": sorted(b.id for b in blocks),
        }
    ]
    lines = []
    for t in order:
        ds = [b.design for b in by_typ[t]]
        spec = ds[0].spec  # the code form where the code rules party walls out (W2a)
        side = "party walls" if spec.party_walls == 2 else f"side {_span([d.side_m for d in ds], ' m')}"
        if spec.party_walls == 1:
            side += " (joined in pairs)" if spec.run == 2 else f" (joined in runs of {spec.run})"
        court = ""
        if spec.courtyard == "house":
            court = ", a chowk in every house"
        elif spec.courtyard == "block":
            court = ", the block's middle left open"
        if spec.plate_m is not None:
            court += f", plates about {_fmt(statistics.median(d.plate_m or 0 for d in ds))} m"
        lines.append(
            f"{typology.LABELS[t].capitalize()}: front {_span([d.front_m for d in ds], ' m')}, "
            f"{side}, rear {_span([d.rear_m for d in ds], ' m')}, cover up to "
            f"{_span([d.coverage * 100 for d in ds], '%')}{court}"
        )
    code = codecheck.for_ctx(ctx)
    summary = ctx.state.get("code_massing")
    code_note = ""
    code_prov = None
    if code is not None:
        code_note = (
            " Where the code asks for more open space around a building (it grows with height), "
            "the code's value is kept: party walls become side open spaces."
        )
        if summary and summary.get("open_space_clause"):
            code_prov = _clause_prov(
                ctx, summary["open_space_clause"], "Code open spaces are hard minimums."
            )
    fell = ctx.state.get("plot_fallbacks") or {}
    if fell:
        lines.append(
            "plots too small for their block's typology take its lower fallback ("
            + ", ".join(f"{n} as {typology.LABELS[t]}" for t, n in sorted(fell.items()))
            + ")"
        )
    joined = int(ctx.state.get("plots_merged") or 0)
    if joined:
        lines.append(
            f"{_count(joined, 'plot too small for a building of its own was', 'plots too small for a building of their own were')}"
            " joined to a neighbouring plot"
        )
    left = ctx.state.get("open_plots") or {}
    if left.get("too_small"):
        lines.append(
            f"{_count(left['too_small'], 'plot is', 'plots are')} too small for any building "
            "with the open space it needs, even joined to a neighbour, and become pocket open "
            "spaces"
        )
    if left.get("no_room"):
        lines.append(
            f"{_count(left['no_room'], 'plot lost its building', 'plots lost their buildings')}"
            " to the spacing floor, the code check or the FSI cap and "
            + ("becomes a pocket open space" if left["no_room"] == 1 else "become pocket open spaces")
        )
    if left.get("no_street"):
        lines.append(
            f"{_count(left['no_street'], 'plot has', 'plots have')} no street to reach "
            "it and could not be joined to one that has, so it is left as open space"
        )
    rules.append(
        {
            "id": "R-MAS-BUILDABLE",
            "group": "massing",
            "statement": "The plot is not the building. " + "; ".join(lines) + ".",
            "rationale": (
                "Each plot keeps the open space its block typology needs on each side; side gaps "
                "and rear yards of free-standing buildings grow with height." + code_note
            ),
            "provenance": code_prov or {"source": "default", "note": typology.provenance_note()},
        }
    )
    bm = (ctx.state.get("metrics_buildable") or {})
    k = typology.GAP_TO_HEIGHT.get(sel.climate.group, typology.GAP_TO_HEIGHT["unknown"])
    statement = (
        f"Buildings keep at least {_fmt(k)} x their height to the next building they don't share "
        "a wall with"
    )
    if bm:
        statement += f" ({_pct(bm.get('gap_to_height_ok_share', 0.0))} of floor area does)"
        needed, missing = bm.get("light_well_needed", 0), bm.get("light_well_missing", 0)
        if needed:
            statement += (
                f"; {_count(needed, 'deep or courtyard building needs', 'deep or courtyard buildings need')}"
                " a court or light well"
                + (f", {missing} without one" if missing else ", and each has one")
            )
    statement += "."
    rules.append(
        {
            "id": "R-MAS-LIGHT",
            "group": "massing",
            "statement": statement,
            "rationale": (
                f"Light and air for a {sel.climate.group.replace('_', '-')} climate: gaps and yards "
                "grow with height; deep attached buildings get a light well of at least "
                f"{round(typology.LIGHT_WELL_SHARE * 100)}% of the footprint (dense infill with light "
                "wells of 1-5% of the plot is a known failure). Shortfalls are reported, not hidden."
            ),
            "provenance": {"source": "default", "note": typology.provenance_note()},
        }
    )
    return rules


def _served(ctx: Ctx) -> float | None:
    """Share of the homes' floor area within the walking catchment of a public open space."""
    from pingala_kernel.evaluate import public_spaces  # late: evaluate imports this module

    homes = [
        (b.footprint, b.gross_area)
        for b in ctx.state["buildings"]
        if b.counts_in_fsi and b.use in ("residential", "mixed")
    ]
    return osp.served_share(ctx, homes, [s.geom for s in public_spaces(ctx)])


USE_WORDS = {
    "mixed": "homes over active ground floors (shops, services)",
    "commercial": "commercial buildings",
    "civic": "civic buildings",
    "residential": "homes",
}


def _use_rule(ctx: Ctx) -> dict[str, Any] | None:
    """R-USE-ALLOC: how much of each use there is, where it went and why (W2b)."""
    got = ctx.state.get("uses_achieved")
    plan = ctx.state.get("use_plan")
    if not got or not plan:
        return None
    shares = got.get("floor_area_share") or {}
    parts = [
        f"{round(v * 100)}% {USE_WORDS.get(k, k)}"
        for k, v in sorted(shares.items(), key=lambda kv: (-kv[1], kv[0]))
        if v > 0
    ]
    node = ctx.intent.get("uses") or {}
    active = node.get("active_frontage") or {}
    measured = []
    for cls in ("arterial", "collector", "local", "lane", "pedestrian"):
        if cls in active:
            ref = (active[cls].get("provenance") or {}).get("data_ref") or {}
            count = f" (n={ref['n']})" if ref.get("n") else ""
            measured.append(f"{round(float(pval(active[cls], 0.0)) * 100)}% on {cls}s{count}")
    corner = node.get("corner_active")
    corner_text = (
        f", {round(float(pval(corner, 0.0)) * 100)}% at corners" if corner is not None else ""
    )
    rationale = (
        f"{round(plan['targets']['active_ground_floors'] * 100)}% of the plots on a street get "
        "an active ground floor, the street classes and corners where comparable places have "
        f"most of them first ({', '.join(measured) or 'no frontage data'}{corner_text})."
    )
    if plan.get("civic_note"):
        rationale += " " + plan["civic_note"]
    return {
        "id": "R-USE-ALLOC",
        "group": "massing",
        "statement": "Floor area: " + ", ".join(parts) + ".",
        "rationale": rationale,
        "provenance": _prov(ctx.intent.get("street_edge", {}).get("active_frontage_share")),
        "applies_to": sorted(b.id for b in ctx.state["buildings"] if b.use != "residential"),
    }


def _parking_rule(ctx: Ctx) -> dict[str, Any]:
    """R-MOB-PARKING: spaces by where they are (W2b: podiums as built, the rest underground)."""
    i = ctx.intent
    d = ctx.state.get("parking_detail") or {}
    park = ctx.state["parking"]
    statement = f"{ctx.state['parking_required']} parking spaces, mostly underground or in podiums."
    rationale = "Keeps streets for people while meeting the parking norm."
    if d:
        where = [
            f"{park['on_street']} on the street" if park["on_street"] else "none on the street",
            f"{park['podium']} in podiums",
            f"{park['basement']} underground"
            + (
                f" ({_count(d['basement_levels'], 'basement level', 'basement levels')})"
                if d["basement_levels"]
                else ""
            ),
        ]
        statement = f"{d['required']} parking spaces: " + ", ".join(where) + "."
        rationale = (
            f"Podium spaces are the podiums actually built ({_fmt(d['podium_floor_area_m2'])} m² "
            f"at {d['space_basis']}); the rest goes underground."
        )
        if d.get("car_free"):
            rationale = (
                "The brief keeps cars out, so no space is on the street; the parking the code "
                "still requires is underground or in podiums. " + rationale
            )
    ratio = i["mobility"].get("parking", {}).get("ratio_per_100m2")
    code = _code_prov(ctx, "parking_min_per_100m2")
    by_code = code is not None and ctx.limits.parking_min_per_100m2 >= float(pval(ratio, 0.0))
    return {
        "id": "R-MOB-PARKING",
        "group": "mobility",
        "statement": statement,
        "rationale": rationale,
        "provenance": code if by_code and code is not None else _prov(ratio),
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
    policy = ctx.state.get("height_policy")
    if buildings:
        lo = min(b.floors for b in buildings)
        hi = max(b.floors for b in buildings)
        capped = ctx.limits.height_max_m < float(pval(m.get("height_max"), 0.0))
        field_text = _field_statement(_field_used(ctx))
        rationale = (
            _field_rationale(_field_used(ctx))
            + (" Capped by the height limit." if capped else "")
        )
        if policy is not None:  # kernel 0.8.0: the data-backed height policy (#16)
            head, _why = heightpolicy.statement(ctx, policy)
            field_text = head[0].lower() + head[1:].rstrip(".")
            rationale = (
                "Heights come from the height policy (R-MAS-HEIGHT-POLICY) and the built-up area "
                "the site is to hold (R-MAS-VOLUME)."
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
                "statement": f"Buildings are {lo} to {hi} floors ({_fmt(lo * FLOOR_HEIGHT_M)}–{_fmt(hi * FLOOR_HEIGHT_M)} m), {field_text}.",
                "rationale": rationale,
                "provenance": (_code_prov(ctx, "height_max_m") if capped else None)
                or height_code_prov
                or _prov(m.get("height_max")),
            }
        )
        cov = min(float(pval(m.get("ground_coverage"), 0.5)), ctx.limits.coverage_max)
        designs = _designs(ctx)
        cov_statement = f"Buildings cover at most {round(cov * 100)}% of each plot and are no deeper than {_fmt(float(pval(m.get('building_depth'), 15)))} m from the street edge."
        if designs:
            covs = [d.coverage for d in designs]
            depths = [d.depth_m for d in designs]
            cov_statement = f"Buildings cover at most {_span([c * 100 for c in covs], '%')} of their plots and rows are no deeper than {_span(depths, ' m')} from the street edge, by block typology."
        rules.append(
            {
                "id": "R-MAS-COVERAGE",
                "group": "massing",
                "statement": cov_statement,
                "rationale": "Keeps rear yards and courtyards open for light and air.",
                "provenance": _prov(m.get("ground_coverage")),
            }
        )
        if policy is not None:
            rules += height_policy_rules(ctx, policy)
        rules += typology_rules(ctx)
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
        front_statement = f"Building fronts sit {_fmt(setback)} m back from the street boundary."
        front_rationale = "Meets the front setback while keeping a continuous street wall."
        if designs:
            fronts = [max(setback, d.front_m) for d in designs]
            front_statement = f"Building fronts sit {_span(fronts, ' m')} back from the street boundary."
            front_rationale = "Front set-backs follow each block's typology (a continuous wall for rows and perimeter blocks, front gardens and forecourts for detached buildings and towers); where the code asks for more, the code's set-back is kept."
        rules.append(
            {
                "id": "R-EDGE-SETBACK",
                "group": "street_edge",
                "statement": front_statement,
                "rationale": front_rationale,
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
        public = [s for s in ctx.state["open_spaces"] if getattr(s, "public", True)]
        plan = ctx.state.get("open_space_plan") or {}
        reach = plan.get("catchment_m", osp.catchment_m(ctx))
        served = _served(ctx)
        reach_text = (
            f" {round(served * 100)}% of the homes' floor area is within {_fmt(reach)} m of one."
            if served is not None
            else ""
        )
        rules.append(
            {
                "id": "R-OS-RATIO",
                "group": "open_space",
                "statement": f"{round(ctx.state['open_space_ratio'] * 100)}% of the site is public open space, {anchor}.{reach_text}",
                "rationale": (
                    "Parks and squares go where homes would otherwise be out of walking reach "
                    f"({_fmt(reach)} m: {plan.get('catchment_source', osp.catchment_source(ctx))}), "
                    "then spread out until the open-space share is met."
                ),
                "provenance": _prov(i["open_space"].get("ratio")),
                "applies_to": [s.id for s in public],
            }
        )
        courts = [s for s in ctx.state["open_spaces"] if getattr(s, "court", False)]
        if courts:
            rules.append(
                {
                    "id": "R-OS-COURTS",
                    "group": "open_space",
                    "statement": (
                        f"{_count(len(courts), 'shared green court', 'shared green courts')} "
                        f"({_fmt(sum(s.geom.area for s in courts) / 10_000)} ha) inside the blocks."
                    ),
                    "rationale": (
                        "Block land no plot covers is planted as a court for the block's "
                        "residents; courts are not counted as public open space."
                    ),
                    "provenance": _prov(i["blocks"].get("courtyard_presence")),
                    "applies_to": [s.id for s in courts],
                }
            )
    water = ctx.state.get("water")
    if water is not None:
        rules.append(
            {
                "id": "R-OS-WATER",
                "group": "open_space",
                "statement": water.note(),
                "rationale": (
                    "Mapped water stays open and out of the buildable blocks; flooding and "
                    "drainage need hydrology data Pingala does not have yet."
                ),
                # the water bodies are the site's own mapped context; flood has no data at all
                "provenance": {"source": "default", "note": "Not considered: no data. " + osp.FLOOD_NOTE},
                "applies_to": [s.id for s in ctx.state["open_spaces"] if s.kind == "water"],
            }
        )
    use_rule = _use_rule(ctx)
    if use_rule is not None:
        rules.append(use_rule)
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
                "rationale": (
                    "Trees along the footpaths and in the parks give shade and a greener street "
                    "scene. Planting is made denser until the crowns cover the target share, "
                    "which follows the measured green ground of comparable places; tree crowns "
                    "themselves are not mapped in our data, so canopy is not measured."
                ),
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
    rules.append(_parking_rule(ctx))
    if local_data_is_provisional(ctx.site):
        _mark_provisional(rules)
    return rules
