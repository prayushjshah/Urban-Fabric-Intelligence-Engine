"""Deterministic conflict detection (Constitution V): hard limits win and every clash is reported.

Never delegated to the language model. Limits come from the site's hard constraints (code packs such
as DCPR 2034, or user limits already merged by the site service) plus any limits sent with the brief.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from functools import cache
from typing import Any

from pingala_codepacks import evaluate, load_pack, packs
from pingala_codepacks.evaluator import PackError
from pingala_schema.factories import fid

FLOOR_M = 3.2
#: DCPR Reg. 2(75): a high-rise building is more than 32 m tall (same threshold as the kernel)
HIGH_RISE_M = 32.0

#: UPS ``ConstraintKind`` values a conflict's ``rule_kind`` can take
RULE_KINDS = frozenset(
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


@dataclass(frozen=True)
class Limit:
    kind: str
    value: float
    provenance: dict[str, Any]
    constraint_id: str | None

    @property
    def conflict_kind(self) -> str:
        source = self.provenance.get("source")
        if source == "user":
            return "brief_vs_user_limit"
        # the buildable envelope's own height cap (no code or user limit): a site limit
        return "brief_vs_site" if source == "default" else "brief_vs_code"

    def source_text(self) -> str:
        source = self.provenance.get("source")
        if source == "user":
            return "your limit"
        if source == "default":
            return "the site's height cap"
        ref = self.provenance.get("code_ref", {})
        return f"{ref.get('pack', 'local').upper()} {ref.get('clause', 'code')}".strip()


def collect_limits(
    site: dict[str, Any] | None, user_limits: dict[str, Any] | None, user_id: str
) -> list[Limit]:
    limits: list[Limit] = []
    for hc in (site or {}).get("hard_constraints", []):
        if hc.get("depends_on_design"):
            continue  # resolved per building once the design exists (RFC-0006), not site-wide
        limits.append(Limit(hc["kind"], float(hc["value"]), hc["provenance"], hc["id"]))
    user_prov = {"source": "user", "user_ref": {"user_id": user_id}}
    for key, kind in (
        ("height_max_m", "height_max"),
        ("fsi_max", "fsi_max"),
        ("ground_coverage_max", "coverage_max"),
    ):
        if user_limits and user_limits.get(key) is not None:
            limits.append(Limit(kind, float(user_limits[key]), user_prov, None))
    return limits


def _conflict(
    intent: dict[str, Any], limit: Limit, message: str, params: list[str]
) -> dict[str, Any]:
    conflict: dict[str, Any] = {
        "id": fid(f"conflict:{intent['id']}:{limit.kind}:{limit.value}:{limit.constraint_id}"),
        "kind": limit.conflict_kind,
        "message": message,
        "affected_params": params,
        "resolution": "auto_resolved_by_constraint",
    }
    if limit.constraint_id:
        conflict["constraint_ref"] = limit.constraint_id
    # RFC-0006: name the rule a brief-vs-code conflict comes from
    if limit.kind in RULE_KINDS:
        conflict["rule_kind"] = limit.kind
    ref = limit.provenance.get("code_ref")
    if limit.provenance.get("source") == "code" and ref and ref.get("pack") and ref.get("clause"):
        conflict["code_ref"] = {k: ref[k] for k in ("pack", "clause", "rule_id") if k in ref}
    return conflict


def capped(limit: Limit, param: dict[str, Any], unit: str = "") -> dict[str, Any]:
    """The limit's provenance for a value it overrode. When data had set the value, its
    ``data_ref`` and note stay on the record (RFC-0014), so "Why?" can say both what the data
    suggested and which rule capped it."""
    prov = copy.deepcopy(limit.provenance)
    before = param.get("provenance") or {}
    if before.get("data_ref"):
        prov["data_ref"] = copy.deepcopy(before["data_ref"])
        was = param.get("value")
        suggested = f"{was:g}{(' ' + unit) if unit else ''}" if isinstance(was, int | float) else ""
        note = str(before.get("note") or "").strip()
        head = f"Data suggested {suggested}.".replace(" .", ".")
        prov["note"] = " ".join(
            x for x in (str(limit.provenance.get("note") or ""), head, note) if x
        )
    return prov


def apply_limits(intent: dict[str, Any], limits: list[Limit]) -> None:
    m, net, os_ = intent["massing"], intent["network"], intent["open_space"]
    for lim in sorted(limits, key=lambda x: (x.kind, x.value, x.constraint_id or "")):
        if lim.kind == "height_max" and m["height_max"]["value"] > lim.value:
            was = m["height_max"]["value"]
            intent["conflicts"].append(
                _conflict(
                    intent,
                    lim,
                    f"The brief suggests buildings up to {was:g} m, but {lim.source_text()} allows at most "
                    f"{lim.value:g} m. Heights will stop at {lim.value:g} m.",
                    ["/massing/height_max", "/massing/height_mean"],
                )
            )
            m["height_max"].update(value=lim.value, provenance=capped(lim, m["height_max"], "m"))
            # the cap stands for the upper heights (mean + 1 std): the mean keeps the ratio the
            # data measured (height_variance is the measured spread)
            mean, spread = m["height_mean"]["value"], m["height_variance"]["value"]
            ratio = mean / (mean + spread) if mean + spread > 0 else 1.0
            m["height_mean"]["value"] = round(min(mean, lim.value * ratio), 1)
            m["height_min"]["value"] = round(
                min(m["height_min"]["value"], m["height_mean"]["value"]), 1
            )
        elif lim.kind == "fsi_max" and m["fsi_target"]["value"] > lim.value:
            was = m["fsi_target"]["value"]
            intent["conflicts"].append(
                _conflict(
                    intent,
                    lim,
                    f"The brief aims for a built intensity of FSI {was:g}, but {lim.source_text()} permits "
                    f"FSI {lim.value:g} on this plot. The design will stay within FSI {lim.value:g}.",
                    ["/massing/fsi_target"],
                )
            )
            m["fsi_target"].update(value=lim.value, provenance=capped(lim, m["fsi_target"]))
        elif lim.kind == "coverage_max" and m["ground_coverage"]["value"] > lim.value:
            intent["conflicts"].append(
                _conflict(
                    intent,
                    lim,
                    f"Buildings would cover {round(m['ground_coverage']['value'] * 100)}% of each plot, but "
                    f"{lim.source_text()} allows {round(lim.value * 100)}%. Coverage will be reduced.",
                    ["/massing/ground_coverage"],
                )
            )
            m["ground_coverage"].update(
                value=lim.value, provenance=capped(lim, m["ground_coverage"])
            )
        elif lim.kind == "road_width_min":
            narrow = [
                lv for lv, p in sorted(net["row_width_by_level"].items()) if p["value"] < lim.value
            ]
            if narrow:
                names = ", ".join("lanes" if lv == "lane" else f"{lv} streets" for lv in narrow)
                intent["conflicts"].append(
                    _conflict(
                        intent,
                        lim,
                        f"The precedents suggest narrower {names} than {lim.source_text()} allows "
                        f"(minimum {lim.value:g} m). They will be {lim.value:g} m wide.",
                        [f"/network/row_width_by_level/{lv}" for lv in narrow],
                    )
                )
                for lv in narrow:
                    net["row_width_by_level"][lv].update(
                        value=lim.value,
                        provenance=capped(lim, net["row_width_by_level"][lv], "m"),
                    )
        elif lim.kind == "open_space_min" and os_["ratio"]["value"] < lim.value:
            intent["conflicts"].append(
                _conflict(
                    intent,
                    lim,
                    f"The design keeps {round(os_['ratio']['value'] * 100)}% open space, but "
                    f"{lim.source_text()} requires at least {round(lim.value * 100)}%. Open space will be increased.",
                    ["/open_space/ratio"],
                )
            )
            os_["ratio"].update(value=lim.value, provenance=capped(lim, os_["ratio"]))
        elif lim.kind == "setback_front" and intent["street_edge"]["setback"]["value"] < lim.value:
            edge = intent["street_edge"]
            intent["conflicts"].append(
                _conflict(
                    intent,
                    lim,
                    f"The precedents build right up to the street, but {lim.source_text()} requires a "
                    f"{lim.value:g} m front setback. Fronts will sit {lim.value:g} m back.",
                    ["/street_edge/setback"],
                )
            )
            edge["setback"].update(value=lim.value, provenance=capped(lim, edge["setback"], "m"))


# ---------------------------------------------------------------------------------------------
# Brief-vs-code conflicts from rules that depend on the design (RFC-0006)
#
# Site-wide limits are applied above. Some code rules only bite once the design exists (street width
# by building height, parking for homes): the kernel resolves them building by building, but the
# designer should hear about them before generating (Constitution V: surfaced, never silent).


def short_clause(clause: str) -> str:
    """The first clause of a compound citation, for prose ("Reg. 19(2), Table No 6; Reg.
    19(3)(b)(i)" -> "Reg. 19(2), Table No 6"); the full clause stays in ``code_ref``."""
    return clause.split(";", 1)[0].strip()


def _pack_of(site: dict[str, Any] | None) -> tuple[str, dict[str, Any]] | None:
    code_pack = (site or {}).get("code_pack") or {}
    pack = code_pack.get("id")
    if not pack or pack not in packs():
        return None
    return pack, dict(code_pack.get("inputs") or {})


def street_needed(pack: str, inputs: dict[str, Any], height: float) -> dict[str, Any] | None:
    """The strictest access-street width the pack asks of a residential building of ``height``
    (a UPS ``HardConstraint`` dict), or ``None`` when the pack has no such rule for it."""
    values = {
        **inputs,
        "building_height_m": round(height, 2),
        "building_type": "high_rise" if height > HIGH_RISE_M + 1e-9 else "ordinary",
        "use": "residential",
    }
    try:
        found = evaluate(pack, values, kinds={"road_width_min"}).hard_constraints
    except (PackError, KeyError, ValueError, TypeError):
        return None
    return max(found, key=lambda hc: (float(hc["value"]), hc["id"]), default=None)


def tallest_on_street(pack: str, inputs: dict[str, Any], street_m: float, height: float) -> int:
    """Most whole floors (up to ``height``) a building may have on a street ``street_m`` wide."""
    lo, hi = 0, max(1, int(height // FLOOR_M))
    while lo < hi:  # requirements only grow with height
        mid = (lo + hi + 1) // 2
        req = street_needed(pack, inputs, mid * FLOOR_M)
        if req is None or float(req["value"]) <= street_m + 0.01:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _street_conflict(
    intent: dict[str, Any], site: dict[str, Any], pack: str, inputs: dict[str, Any]
) -> None:
    height = float(intent["massing"]["height_max"]["value"])
    need = street_needed(pack, inputs, height)
    if need is None:
        return
    car_free = intent["mobility"]["car_access_level"]["value"] == "none"
    level = "lane" if car_free else "local"
    # the kernel widens every street to the code's minimum for ordinary buildings (stage 1)
    widest_min = max(
        (
            float(hc["value"])
            for hc in site.get("hard_constraints", [])
            if hc["kind"] == "road_width_min"
        ),
        default=0.0,
    )
    street = max(float(intent["network"]["row_width_by_level"][level]["value"]), widest_min)
    if float(need["value"]) <= street + 0.01:
        return
    ok = tallest_on_street(pack, inputs, street, height)
    ref = need["provenance"]["code_ref"]
    streets = "car-free lanes" if car_free else "local streets"
    stop = (
        f"so most buildings will stop at about {ok * FLOOR_M:g} m ({ok} floors)."
        if ok > 0
        else "so most plots cannot take buildings that tall."
    )
    conflict: dict[str, Any] = {
        "id": fid(f"conflict:{intent['id']}:street-for-height:{height}:{street}"),
        "kind": "brief_vs_code",
        "message": (
            f"Buildings of {height:g} m ({round(height / FLOOR_M)} floors) need an access street "
            f"at least {float(need['value']):g} m wide ({pack.upper()} {short_clause(ref['clause'])}). The "
            f"{streets} planned here are about {street:g} m wide, {stop} Wider streets would let "
            "them rise."
        ),
        "affected_params": ["/massing/height_max", f"/network/row_width_by_level/{level}"],
        "resolution": "auto_resolved_by_constraint",
        "rule_kind": "road_width_min",
        "code_ref": {k: ref[k] for k in ("pack", "clause", "rule_id") if k in ref},
    }
    same = [
        hc["id"]
        for hc in sorted(site.get("hard_constraints", []), key=lambda h: h["id"])
        if (hc.get("provenance", {}).get("code_ref") or {}).get("rule_id") == ref.get("rule_id")
    ]
    if same:
        conflict["constraint_ref"] = same[0]
    intent["conflicts"].append(conflict)


@cache
def parking_rule(pack: str) -> dict[str, Any] | None:
    """The pack's general parking rule for homes: among the residential rules of the table that
    holds a ``parking_min`` rule (its clause up to the last comma, e.g. "Reg. 44(2), Table No
    21"), the one with the shortest clause (DCPR: Reg. 44(2), Table No 21, Sr. 1(i)). ``None``
    when the pack has no parking rules."""
    try:
        docs = load_pack(pack)
    except (PackError, OSError, KeyError, ValueError):
        return None
    for doc in docs:
        rules = doc.get("rules", [])
        tables = {r["clause"].rsplit(",", 1)[0] for r in rules if r.get("kind") == "parking_min"}
        homes = [
            r
            for r in rules
            if (r.get("applies_to") or {}).get("use") == "residential"
            and any(r["clause"].startswith(t) for t in tables)
        ]
        if homes:
            best = min(homes, key=lambda r: (len(r["clause"]), r["id"]))
            return {
                "clause": best["clause"],
                "rule_id": best["id"],
                "review_status": (best.get("review") or {}).get("status"),
            }
    return None


def _parking_conflict(intent: dict[str, Any], pack: str) -> None:
    if intent["mobility"]["car_access_level"]["value"] != "none":
        return
    rule = parking_rule(pack)
    if rule is None:
        return
    intent["conflicts"].append(
        {
            "id": fid(f"conflict:{intent['id']}:parking-for-homes:{rule['rule_id']}"),
            "kind": "brief_vs_code",
            "message": (
                f"The brief asks for no cars. {pack.upper()} {rule['clause']} still requires "
                "parking for new homes, so the design keeps it underground and in podiums at the "
                "edges; the streets stay car-free."
            ),
            "affected_params": ["/mobility/car_access_level", "/mobility/parking/type_mix"],
            "resolution": "auto_resolved_by_constraint",
            "rule_kind": "parking_min",
            "code_ref": {"pack": pack, "clause": rule["clause"], "rule_id": rule["rule_id"]},
        }
    )


def add_code_conflicts(intent: dict[str, Any], site: dict[str, Any] | None) -> None:
    """Brief-vs-code conflicts for design-dependent rules of the site's code pack: tall buildings
    that need wider access streets than the brief's streets give, and a car-free brief on a site
    whose code still requires parking for homes. Values are never changed here (the kernel resolves
    these rules per building); this only tells the designer before generating."""
    found = _pack_of(site)
    if found is None or site is None:
        return
    pack, inputs = found
    _street_conflict(intent, site, pack, inputs)
    _parking_conflict(intent, pack)
