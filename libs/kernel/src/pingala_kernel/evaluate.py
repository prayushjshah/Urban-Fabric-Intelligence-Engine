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

from pingala_kernel import breathing, codecheck, heightpolicy, validation
from pingala_kernel import openspace as osp
from pingala_kernel.core import Ctx, Limits, pval, r3
from pingala_kernel.stages import context_net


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
    exempt = sum(b.gross_area for b in buildings if not b.counts_in_fsi)
    blocks = ctx.state["blocks"]
    out: dict[str, Any] = {
        "fsi_achieved": r3(built / ctx.site_area),
        "built_area_m2": round(built, 1),
        "built_area_by_use": {k: round(v, 1) for k, v in sorted(by_use.items())},
        # RFC-0007: floor area left out of FSI (parking podiums), so the total stays visible
        "fsi_exempt_area_m2": round(exempt, 1),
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
            # RFC-0021: where the intent's grain or its pedestrian share could not be delivered,
            # what stopped it is named rather than left as a silent shortfall
            **(
                {"block_size_cap": dict(ctx.state["block_size_cap"])}
                if ctx.state.get("block_size_cap")
                else {}
            ),
            **(
                {"pedestrian_cap": dict(ctx.state["pedestrian_cap"])}
                if ctx.state.get("pedestrian_cap")
                else {}
            ),
            "ground_coverage": r3(sum(b.footprint.area for b in buildings) / ctx.site_area),
            "walking_network_m": round(ctx.state["nmt_length_m"], 1),
            "character_match_method": "parameter-adherence-proxy",
            # stage 7 planting (UPS has no tree layer yet; positions are in R-OS-TREES)
            "tree_count": len(ctx.state.get("trees", [])),
            "tree_cover_ratio": r3(ctx.state.get("tree_cover_ratio", 0.0)),
            # share of large parks left open (lawns, clearings, paths), not under a crown
            "park_open_ratio": r3(ctx.state.get("park_open_ratio", 0.0)),
            "central_park_m2": round(ctx.state.get("central_park_m2", 0.0), 1),
            **_height_limit(ctx),
            **street_continuity(ctx),
            **typology_notes(ctx),
            **data_notes(ctx),
            **form_notes(ctx),
        },
    }
    buildable = breathing.buildable_metrics(ctx)
    if buildable is not None:  # RFC-0013: plot vs buildable area, light and air
        out["buildable"] = buildable
        ctx.state["metrics_buildable"] = buildable  # the R-MAS-LIGHT guideline quotes it
    return out


def public_spaces(ctx: Ctx) -> list[Any]:
    """Open spaces a person reaches from a street: squares, parks and pockets that front one."""
    return [
        s
        for s in ctx.state.get("open_spaces", [])
        if getattr(s, "public", True)
        and s.kind in osp.PUBLIC_KINDS
        and osp.touches_street(ctx, s.geom)
    ]


def data_notes(ctx: Ctx) -> dict[str, Any]:
    """W2b (kernel 0.7.0): uses, open space by catchment, water, parking and courtyard blocks,
    each with where its numbers came from (``block_metrics``)."""
    out: dict[str, Any] = {}
    if ctx.state.get("uses_achieved"):
        out["uses"] = ctx.state["uses_achieved"]
    spaces = ctx.state.get("open_spaces", [])
    courts = sum(s.geom.area for s in spaces if getattr(s, "court", False))
    public = public_spaces(ctx)
    homes = [
        (b.footprint, b.gross_area)
        for b in ctx.state["buildings"]
        if b.counts_in_fsi and b.use in ("residential", "mixed")
    ]
    served = osp.served_share(ctx, homes, [s.geom for s in public])
    plan = ctx.state.get("open_space_plan") or {}
    water = ctx.state.get("water")
    out["open_space"] = {
        "public_share": r3(sum(s.geom.area for s in public) / ctx.site_area),
        "court_share": r3(courts / ctx.site_area),
        "catchment_m": plan.get("catchment_m", osp.catchment_m(ctx)),
        "catchment_source": plan.get("catchment_source", osp.catchment_source(ctx)),
        "homes_within_catchment": r3(served) if served is not None else None,
        "catchment_parks": plan.get("catchment_parks", 0),
        "fill_parks": plan.get("fill_parks", 0),
        "water": water.to_json() if water is not None else None,
    }
    if ctx.state.get("parking_detail"):
        out["parking"] = ctx.state["parking_detail"]
    if ctx.state.get("courtyard_blocks"):
        out["courtyard_blocks"] = ctx.state["courtyard_blocks"]
    return out


def form_notes(ctx: Ctx) -> dict[str, Any]:
    """RFC-0020: the block form the intent asked for and the design built (chamfered corners,
    superblocks) and, for a stated FSI, that the data's suggested caps yielded to it."""
    from pingala_kernel import stated

    out: dict[str, Any] = {}
    cut = ctx.state.get("corner_chamfer_m")
    if cut:
        out["corner_chamfer_m"] = r3(float(cut))
    sb = ctx.state.get("superblock")
    if sb:
        out["superblock"] = dict(sb)
    if stated.fsi_stated(ctx):
        out["stated_fsi"] = {
            "binds": True,
            "height_cap_m": r3(stated.height_cap_m(ctx)),
            "note": "You stated the FSI: the data's suggested caps (the precedents' upper height, "
            "the street envelope, the context gradient, the typology's character height and "
            "climate gaps) yield to it; only the safety floors, your own limits and, in Comply "
            "mode, the code bind.",
        }
    return out


def typology_notes(ctx: Ctx) -> dict[str, Any]:
    """RFC-0013 notes for "asked vs delivered": the district's typology and why, floors added
    to reach the FSI target, and what the typologies still leave short of it."""
    sel = ctx.state.get("typology")
    if sel is None:
        return {}
    out: dict[str, Any] = {
        "typology": sel.district,
        "typology_reason": sel.summary(),
        "climate_group": sel.climate.group,
    }
    short = ctx.state.get("fsi_shortfall")
    if short:
        out["fsi_shortfall"] = short
    used = {b.design.typology for b in ctx.state["blocks"] if b.design is not None}
    adapted = {t: note for t, note in getattr(sel, "adapted", {}).items() if t in used}
    if adapted:  # W2a: brief-named typologies built in the code's form, for the brief gap
        out["typology_adapted"] = dict(sorted(adapted.items()))
    trade = ctx.state.get("tower_trade")
    if trade:  # W2a: staggered tower plates (kernel 0.8.0: plate area kept)
        out["tower_trade"] = trade
    if ctx.state.get("volume"):  # kernel 0.8.0: volume conservation (the invariant)
        out["volume"] = ctx.state["volume"]
    policy = ctx.state.get("height_policy")
    if policy is not None:  # kernel 0.8.0: the data-backed height policy (#16)
        out["height_policy"] = heightpolicy.summary(ctx, policy)
    return out


def street_continuity(ctx: Ctx) -> dict[str, Any]:
    """Context fit (RFC-0012): share of the surrounding streets reaching the site that the design
    continues (``street_continuity``, the vector form of the RFC-0010 spike metric), with the
    counts. Empty when the site carries no context streets reaching its boundary."""
    stubs = ctx.state.get("context_stubs") or []
    if not stubs:
        return {}
    c = context_net.street_continuity(stubs, [e.geom for e in ctx.state["edges"]])
    return {
        "street_continuity": c["continuity"],
        "context_stubs": c["stubs"],
        "context_stubs_continued": c["continued"],
    }


def _height_limit(ctx: Ctx) -> dict[str, Any]:
    """Why buildings stayed below the height the intent asked for (for "asked vs delivered").

    ``height_limited_buildings`` counts buildings given fewer floors than the height field asked
    for, because of design-dependent code rules (``height_limit_clause`` is the most frequent);
    ``street_needed_m`` is the access street the pack asks for at the intent's maximum height and
    ``widest_street_m`` the widest street inside the site. Empty when nothing held heights back.
    """
    clauses = (ctx.state.get("code_massing") or {}).get("height_clauses") or {}
    if not clauses:
        return {}
    top = max(clauses.items(), key=lambda kv: (kv[1], kv[0]))[0]
    out: dict[str, Any] = {
        "height_limited_buildings": int(sum(clauses.values())),
        "height_limit_clause": top,
    }
    code = codecheck.for_ctx(ctx)
    hmax = float(pval(ctx.intent["massing"].get("height_max"), 0.0))
    need = code.min_access_width(hmax) if code is not None and hmax > 0 else None
    if need is not None and need.clause == top:
        out["street_needed_m"] = r3(need.value)
    if ctx.state["edges"]:
        out["widest_street_m"] = r3(max(e.row_width for e in ctx.state["edges"]))
    return out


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


#: kernel limit attribute -> (UPS ConstraintKind, ConstraintUnit) of its violation (RFC-0006)
LIMIT_KINDS: dict[str, tuple[str, str]] = {
    "fsi_max": ("fsi_max", "ratio"),
    "height_max_m": ("height_max", "m"),
    "coverage_max": ("coverage_max", "share"),
    "road_width_min_m": ("road_width_min", "m"),
    # actual and limit are numbers of spaces (the norm is per 100 m2 of built area)
    "parking_min_per_100m2": ("parking_min", "none"),
    "open_space_min": ("open_space_min", "share"),
}
#: HardConstraint provenance source -> violation source
SOURCES = {"code": "code", "user": "user"}


def limit_labels(ctx: Ctx, attr: str) -> dict[str, Any]:
    """``kind``, ``unit``, ``source``, ``code_ref`` and ``review_status`` of a site-wide limit,
    taken from the hard constraint that won strictest-wins (``source: site`` for the buildable
    envelope, site geometry, or a constraint without code or user provenance)."""
    kind, unit = LIMIT_KINDS[attr]
    out: dict[str, Any] = {"kind": kind, "unit": unit}
    hc = ctx.limits.constraints.get(attr)
    prov = (hc or {}).get("provenance") or {}
    out["source"] = SOURCES.get(prov.get("source", ""), "site")
    ref = prov.get("code_ref")
    pack = (ctx.site.get("code_pack") or {}).get("id")
    if out["source"] == "code":
        if ref and ref.get("pack") == pack:
            out["code_ref"] = {k: ref[k] for k in ("pack", "clause", "rule_id") if k in ref}
        else:  # a code value from another pack cannot be cited against this site's pack
            out["source"] = "site"
    if hc and hc.get("review_status") and "code_ref" in out:
        out["review_status"] = hc["review_status"]
    return out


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
                    "outcome": "above_max" if over else "below_min",
                    **limit_labels(ctx, attr),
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
    violations.extend(user_setbacks(ctx))
    # kernel 0.6.0: Pingala's own spacing floor and street workability, never silent
    violations.extend(validation.violations(ctx))
    report: dict[str, Any] = {"passed": not violations, "violations": violations}
    # rules a missing site input kept from running: reported as not checked, never counted as
    # broken and never silent (RFC-0015, UPS 1.7.0)
    unchecked = code.unchecked_report() if code is not None else []
    if unchecked:
        report["unchecked"] = unchecked
    return report


def baseline_report(ctx: Ctx, m: dict[str, Any], site: dict[str, Any]) -> dict[str, Any] | None:
    """RFC-0018, Explore mode: the design (made on ``binding_site``) measured against the
    statutory code it was not held to. Every code rule it goes beyond is listed with the delta;
    ``None`` when the site has no code pack. Never a compliance claim."""
    from dataclasses import replace

    from pingala_codepacks.baseline import baseline_fsi, baseline_text, pack_label

    pack = (site.get("code_pack") or {}).get("id")
    if not pack or pack == "generic":
        return None
    state = dict(ctx.state)
    state.pop("codecheck", None)
    full = replace(ctx, site=site, limits=Limits.from_site(site), state=state)
    report = constraint_report(full, m)
    base = baseline_fsi(site)
    items: list[dict[str, Any]] = []
    for v in report["violations"]:
        if v.get("source") != "code":
            continue  # safety floors and the user's limits are the design's own report
        item = {
            k: v[k]
            for k in (
                "constraint_id",
                "message",
                "actual",
                "limit",
                "element_ids",
                "kind",
                "outcome",
                "unit",
                "code_ref",
                "review_status",
            )
            if k in v
        }
        if v.get("kind") == "fsi_max" and base is not None:
            # the code's FSI only through the pack's evaluation (the RFC-0018 seam)
            item["limit"] = r3(float(base["value"]))
            item["message"] = (
                f"FSI {r3(float(v['actual']))} · {baseline_text(base)} · "
                f"{(float(v['actual']) / float(base['value']) - 1) * 100:+.0f}%."
            )
        delta = float(item["actual"]) - float(item["limit"])
        item["delta"] = r3(delta)
        if float(item["limit"]) != 0:
            item["delta_share"] = r3(delta / float(item["limit"]))
        items.append(item)
    out: dict[str, Any] = {
        "pack": pack,
        "label": pack_label(pack),
        "status": "exceeds" if items else "within",
        "items": items,
    }
    unchecked = [
        {k: u[k] for k in u if k != "source"}
        for u in report.get("unchecked", [])
        if u.get("source", "code") == "code"
    ]
    if unchecked:
        out["unchecked"] = unchecked
    if base is not None:
        out["fsi_permissible"] = r3(float(base["value"]))
    return out


SETBACK_LIMITS = (
    ("setback_front_m", "setback_front", "front", "corridors"),
    ("setback_side_m", "setback_side", "side", "side_lines"),
    ("setback_rear_m", "setback_rear", "rear", "rear_lines"),
)


def user_setbacks(ctx: Ctx) -> list[dict[str, Any]]:
    """Site-wide set-backs (user limits or site constraints) measured building by building, with
    or without a code pack (kernel <= 0.5.0 applied the side and rear ones only with a pack)."""
    lim = ctx.limits
    index = codecheck.plot_index(ctx)
    parcels = {p.id: p for p in ctx.state["parcels"]}
    out = []
    for attr, kind, word, lines_attr in SETBACK_LIMITS:
        need = getattr(lim, attr)
        if need <= 0:
            continue
        bad: list[tuple[float, str]] = []
        for b in ctx.state["buildings"]:
            parcel = parcels.get(b.parcel_id)
            if parcel is None:
                continue
            target = getattr(index.plot(parcel), lines_attr)
            if target.is_empty:
                continue
            d = float(b.footprint.distance(target))
            if d < need - 0.01:
                bad.append((d, b.id))
        if not bad:
            continue
        worst = min(bad)
        hc = lim.constraints.get(attr) or {}
        prov = hc.get("provenance") or {}
        source = prov.get("source") if prov.get("source") in ("code", "user") else "site"
        v: dict[str, Any] = {
            "constraint_id": lim.ids.get(attr) or fid(f"constraint:{ctx.site['id']}:{attr}"),
            "message": (
                f"{len(bad)} building{'s' if len(bad) != 1 else ''} stand closer than "
                f"{need:g} m to a {word} plot boundary: {worst[1]} is {worst[0]:.1f} m from it."
            ),
            "actual": r3(worst[0]),
            "limit": r3(need),
            "element_ids": sorted(i for _, i in bad),
            "kind": kind,
            "outcome": "below_min",
            "unit": "m",
            "source": source,
        }
        ref = prov.get("code_ref")
        if source == "code" and ref:
            v["code_ref"] = {k: ref[k] for k in ("pack", "clause", "rule_id") if k in ref}
        out.append(v)
    return out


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
    out = {
        k: r3(v)
        for k, v in {
            "yield": yield_,
            "walkability": walk,
            "character_match": character,
            "daylight_proxy": daylight,
            "overall": overall,
        }.items()
    }
    if "buildable" in m:  # RFC-0013: light and air (the generator weighs it into overall)
        out["breathability"] = r3(m["buildable"]["breathability"])
    return out


__all__ = ["LIMIT_KINDS", "constraint_report", "limit_labels", "metrics", "scores", "shape"]
