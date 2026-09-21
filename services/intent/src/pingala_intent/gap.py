"""Asked vs delivered: what the brief asked for, what the design gives, and why (plain language).

After generation the designer should see, calmly, where the design falls short of the brief and
which rule or site condition holds it back (Constitution V: conflicts are surfaced, never silent;
III: traceable). Deterministic and pure: it reads the intent's recorded reading
(``brief_reading.signals``), the variant (buildings, metrics, parking, streets, the kernel's
``block_metrics`` notes) and the site's hard constraints. Reasons carry the RFC-0006 fields of the
rule that binds (``kind``, ``source``, ``code_ref``, ``review_status``).

Result (not a UPS object; served by ``GET /v1/variants/{id}/brief-gap``)::

    {"intent_id", "variant_id", "headline": str | None, "limited": int,
     "items": [{"topic", "asked", "delivered", "status": "met" | "limited", "text",
                "reason"?: {"kind", "source", "code_ref"?, "review_status"?, "constraint_id"?}}]}

``headline`` is the most important shortfall (height, then a building type the code adapted, then
cars, density, open space, trees),
``None`` when the design gives everything the brief asked for.
"""

from __future__ import annotations

import math
import re
from itertools import pairwise
from typing import Any

from pingala_intent.conflicts import FLOOR_M, parking_rule, short_clause

PRIORITY = ("height", "typology", "cars", "density", "open_space", "trees")
#: a tall ask is met when the design reaches this share of the asked floors
TALL_MET_SHARE = 0.9
#: an open-space or tree target is met at this share of the target
TARGET_MET_SHARE = 0.9
WORD_FLOORS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}


def _fmt(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".")


def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


def _pack_name(pack: str | None) -> str:
    return (pack or "local").upper()


def _code_hc(
    site: dict[str, Any] | None, *, clause: str | None = None, kind: str | None = None
) -> dict[str, Any] | None:
    """The site's hard constraint for ``clause`` (or ``kind``), design-dependent ones first."""
    found = []
    for hc in (site or {}).get("hard_constraints", []):
        ref = (hc.get("provenance") or {}).get("code_ref") or {}
        if clause is not None and ref.get("clause") != clause:
            continue
        if kind is not None and hc.get("kind") != kind:
            continue
        found.append(hc)
    found.sort(key=lambda hc: (not hc.get("depends_on_design"), hc["id"]))
    return found[0] if found else None


def _reason(hc: dict[str, Any] | None, **fallback: Any) -> dict[str, Any]:
    if hc is None:
        return {k: v for k, v in fallback.items() if v is not None}
    prov = hc.get("provenance") or {}
    out: dict[str, Any] = {
        "kind": hc["kind"],
        "source": prov.get("source", "site") if prov.get("source") in ("code", "user") else "site",
        "constraint_id": hc["id"],
    }
    ref = prov.get("code_ref")
    if ref and out["source"] == "code":
        out["code_ref"] = {k: ref[k] for k in ("pack", "clause", "rule_id") if k in ref}
        if hc.get("review_status"):
            out["review_status"] = hc["review_status"]
    return out


def _cite(reason: dict[str, Any]) -> str:
    """Short citation for prose, e.g. "DCPR Reg. 19(2), Table No 6" (full clause in code_ref)."""
    ref = reason.get("code_ref") or {}
    if not ref:
        return ""
    return f"{_pack_name(ref.get('pack'))} {short_clause(ref.get('clause', ''))}".strip()


def _a(number: str) -> str:
    """The article before a spoken number: "an 18 m street", "a 9 m street"."""
    return "an" if re.match(r"(8|11|18)(\D|$)|8\d", number) else "a"


def _item(
    topic: str,
    asked: str,
    delivered: str,
    met: bool,
    text: str,
    reason: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "topic": topic,
        "asked": asked,
        "delivered": delivered,
        "status": "met" if met else "limited",
        "text": text,
    }
    if reason:
        out["reason"] = reason
    return out


# ------------------------------------------------------------------------------------ topics


def _buildings(variant: dict[str, Any]) -> list[dict[str, Any]]:
    return [b for b in variant.get("buildings", []) if b.get("structure", "building") != "podium"]


def _height(
    intent: dict[str, Any], variant: dict[str, Any], site: dict[str, Any] | None, s: dict[str, Any]
) -> dict[str, Any] | None:
    storeys = s.get("storeys_max")
    level = s.get("height")
    tall = level == "high" or (storeys is not None and storeys >= 8 and level != "low")
    capped = storeys is not None and not tall
    if not (tall or capped or level == "low"):
        return None
    blds = _buildings(variant)
    if not blds:
        return None
    floors = max(int(b["floors"]) for b in blds)
    top = max(float(b["height_m"]) for b in blds)
    noun = "towers" if tall else "buildings"
    got = f"up to {floors} floors ({_fmt(top)} m)"
    if not tall:
        cap = storeys or 4
        asked = (
            f"{WORD_FLOORS.get(cap, str(cap)).capitalize()} floors at most"
            if storeys
            else "Low buildings"
        )
        met = floors <= cap
        text = (
            f"{asked}: buildings are {got}."
            if met
            else f"{asked}: some buildings reach {floors} floors."
        )
        return _item("height", asked, got, met, text)

    asked = f"{storeys}-storey {noun}" if storeys else "Tall buildings"
    goal = storeys * FLOOR_M if storeys else 40.0
    if (storeys and floors >= storeys * TALL_MET_SHARE) or (not storeys and top >= goal):
        return _item(
            "height", asked, got, True, f"{asked}: they rise to {floors} floors ({_fmt(top)} m)."
        )

    bm = (variant.get("metrics") or {}).get("block_metrics") or {}
    lead = f"You asked for {asked}." if storeys else "You asked for tall buildings."
    tail = f"So {noun} stop at {_fmt(top)} m."
    clause = bm.get("height_limit_clause")
    if clause:  # design-dependent code rule held floors back (kernel stage 4)
        hc = _code_hc(site, clause=clause)
        pack = ((site or {}).get("code_pack") or {}).get("id")
        reason = _reason(
            hc,
            kind=None,
            source="code",
            code_ref={"pack": pack, "clause": clause} if pack else None,
        )
        cite = _cite(reason) or clause
        if (
            reason.get("kind") == "road_width_min"
            and bm.get("street_needed_m")
            and bm.get("widest_street_m")
        ):
            car_free = (intent.get("mobility", {}).get("car_access_level") or {}).get(
                "value"
            ) == "none"
            streets = "car-free lanes" if car_free else "streets inside the site"
            need = _fmt(float(bm["street_needed_m"]))
            why = (
                f"{cite} asks for {_a(need)} {need} m access street for that height, and the "
                f"{streets} are {_fmt(float(bm['widest_street_m']))} m wide"
            )
        elif reason.get("kind") in ("setback_side", "setback_rear"):
            why = f"{cite} asks for more open space around taller buildings than these plots have"
        else:
            why = f"{cite} limits how tall buildings can be on these plots"
        text = f"{lead} Here the rules allow about {floors} floors: {why}. {tail}"
        return _item("height", asked, got, False, text, reason)

    for conflict in intent.get("conflicts", []):  # a site-wide height cap
        if conflict.get("rule_kind") == "height_max":
            hc = next(
                (
                    h
                    for h in (site or {}).get("hard_constraints", [])
                    if h["id"] == conflict.get("constraint_ref")
                ),
                None,
            )
            reason = _reason(hc, kind="height_max", source="site")
            cite = _cite(reason) or "the site's height limit"
            text = f"{lead} {cite} caps height here. {tail}"
            return _item("height", asked, got, False, text, reason)

    fsi = _fsi_cap(site, intent)
    achieved = float((variant.get("metrics") or {}).get("fsi_achieved", 0.0))
    if fsi is not None and achieved >= float(fsi["value"]) * 0.97:
        reason = _reason(fsi)
        text = (
            f"{lead} The floor area {_cite(reason) or 'the code'} permits here (FSI "
            f"{_fmt(float(fsi['value']))}) is used up at about {floors} floors. {tail}"
        )
        return _item("height", asked, got, False, text, reason)
    text = (
        f"{lead} The design keeps the character of the chosen places, so {noun} stop at "
        f"{_fmt(top)} m."
    )
    return _item("height", asked, got, False, text)


def _fsi_cap(
    site: dict[str, Any] | None, intent: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """The site-wide FSI cap that binds the design: in Explore mode (RFC-0018) only a user or
    site cap, never the code's (the code is the baseline, reported apart)."""
    explore = (intent or {}).get("mode") == "explore"
    caps = [
        hc
        for hc in (site or {}).get("hard_constraints", [])
        if hc["kind"] == "fsi_max"
        and not hc.get("depends_on_design")
        and not (explore and (hc.get("provenance") or {}).get("source") == "code")
    ]
    return min(caps, key=lambda hc: (float(hc["value"]), hc["id"]), default=None)


def _baseline_phrase(intent: dict[str, Any], site: dict[str, Any] | None) -> str:
    """Explore mode: " (DCPR 2034 allows FSI 2.4 here, base Table 12 only: ...; not applied)"."""
    if intent.get("mode") != "explore":
        return ""
    from pingala_codepacks.baseline import baseline_fsi, baseline_text

    base = baseline_fsi(site)
    return f" ({baseline_text(base)}; Explore mode: not applied)" if base else ""


def _density(
    intent: dict[str, Any],
    variant: dict[str, Any],
    site: dict[str, Any] | None,
    s: dict[str, Any],
    height_limited: bool,
) -> dict[str, Any] | None:
    asked_fsi = s.get("fsi_target")
    short = ((variant.get("metrics") or {}).get("block_metrics") or {}).get("fsi_shortfall")
    implied = None
    basis = (intent.get("massing") or {}).get("fsi_basis") or {}
    target = (intent.get("massing") or {}).get("fsi_target") or {}
    used: dict[str, Any] = next(
        (st for st in basis.get("chain", []) if st.get("status") == "used"), {}
    )
    # RFC-0018: a target the brief itself set (an amount, a named place, feel words)
    asked_by_brief = (
        basis.get("tier") in ("primary", "tertiary") or used.get("key") == "named_place"
    )
    if asked_fsi is None and s.get("density") != "high":
        if isinstance(short, dict) and short.get("text") and short.get("goal_fsi"):
            # W2b: the built intensity the brief implies (the intent's data target) is reported
            # when the design falls short of it, with the kernel's arithmetic
            implied = float(short["goal_fsi"])
        elif asked_by_brief and isinstance(target.get("value"), int | float):
            implied = float(target["value"])
        else:
            return None
    achieved = float((variant.get("metrics") or {}).get("fsi_achieved", 0.0))
    cap = _fsi_cap(site, intent)
    allowed = float(cap["value"]) if cap else None
    asked = f"FSI {_fmt(float(asked_fsi))}" if asked_fsi is not None else "A dense district"
    if implied is not None:
        where = {
            "primary": "The brief's amount",
            "tertiary": "The feel words' built intensity",
            "context": "The surroundings' built intensity",
        }.get(str(basis.get("tier")), "The precedents' built intensity")
        if used.get("key") == "named_place":
            where = "The named place's built intensity"
        asked = f"{where} (FSI {implied:.2f})"
        asked_fsi = implied
    got = f"FSI {_fmt(achieved)}"
    goal = float(asked_fsi) if asked_fsi is not None else (allowed or 2.5)
    goal = min(goal, allowed) if allowed is not None else goal
    reason = _reason(cap) if cap else None
    allows = (
        f" ({_cite(reason)} allows up to FSI {_fmt(allowed)} here)"
        if allowed is not None and reason
        else _baseline_phrase(intent, site)
    )
    if achieved >= goal * 0.9:
        over = asked_fsi is not None and allowed is not None and float(asked_fsi) > allowed + 1e-6
        text = f"{asked}: the design reaches {got}{allows}."
        return _item("density", asked, got, not over, text, reason if over else None)
    because = " It stays lower because heights are held back." if height_limited else ""
    if isinstance(short, dict) and short.get("text") and (not height_limited or implied):
        # RFC-0013: the block typologies' light-and-air open space holds the floor area back
        because = f" {short['text']}"
        reason = reason or {"kind": "typology", "source": "design"}
    text = f"{asked}: the design reaches {got}{allows}.{because}"
    return _item("density", asked, got, False, text, reason)


def _open_space(
    intent: dict[str, Any], variant: dict[str, Any], s: dict[str, Any]
) -> dict[str, Any] | None:
    keywords = set(s.get("style_keywords", []))
    park = "central-park" in keywords
    share = s.get("open_space_share")
    if not (park or share is not None or s.get("green")):
        return None
    m = variant.get("metrics") or {}
    ratio = float(m.get("open_space_ratio", 0.0))
    park_m2 = float((m.get("block_metrics") or {}).get("central_park_m2", 0.0) or 0.0)
    target = float((intent.get("open_space", {}).get("ratio") or {}).get("value", 0.0))
    asked = (
        "A big central park"
        if park
        else f"{_pct(float(share))} open space"
        if share is not None
        else "Green space"
    )
    got = f"{_pct(ratio)} open space" + (f", {_fmt(park_m2 / 10_000)} ha park" if park_m2 else "")
    met = ratio >= target * TARGET_MET_SHARE and (not park or park_m2 > 0)
    detail = f", with a {_fmt(park_m2 / 10_000)} ha park at the centre" if park_m2 else ""
    text = f"{asked}: {_pct(ratio)} of the site is open space{detail}."
    if not met:
        text = f"{asked}: the site has room for {_pct(ratio)} open space{detail}."
    return _item("open_space", asked, got, met, text)


def _trees(
    intent: dict[str, Any], variant: dict[str, Any], s: dict[str, Any]
) -> dict[str, Any] | None:
    keywords = set(s.get("style_keywords", []))
    if not ({"tree-lined", "shaded"} & keywords or s.get("green")):
        return None
    bm = (variant.get("metrics") or {}).get("block_metrics") or {}
    if "tree_cover_ratio" not in bm:
        return None
    cover, count = float(bm["tree_cover_ratio"]), int(bm.get("tree_count", 0))
    target = float((intent.get("open_space", {}).get("tree_cover_target") or {}).get("value", 0.0))
    asked = (
        "Lots of trees"
        if "tree-lined" in keywords
        else "Shade"
        if "shaded" in keywords
        else "Greenery"
    )
    got = f"{count:,} trees, {_pct(cover)} shade"
    met = cover >= target * TARGET_MET_SHARE
    text = f"{asked}: about {count:,} trees shade {_pct(cover)} of the site."
    if not met:
        text += f" The streets and parks have room for no more (the aim was {_pct(target)})."
    return _item("trees", asked, got, met, text)


def _length(edge: dict[str, Any]) -> float:
    pts = (edge.get("geometry") or {}).get("coordinates") or []
    return sum(math.dist(a[:2], b[:2]) for a, b in pairwise(pts))


def _cars(
    intent: dict[str, Any], variant: dict[str, Any], site: dict[str, Any] | None, s: dict[str, Any]
) -> dict[str, Any] | None:
    car = s.get("car_access")
    if car != "none" and not (car is None and s.get("pedestrian_priority")):
        return None
    edges = (variant.get("network") or {}).get("edges", [])
    total_m = sum(_length(e) for e in edges)
    share = (
        sum(_length(e) for e in edges if e.get("class") == "pedestrian") / total_m
        if total_m
        else 0.0
    )
    if car != "none":  # people first, cars still allowed
        asked = "Walkable streets"
        got = f"{_pct(share)} of streets for people only"
        return _item(
            "cars", asked, got, True, f"{asked}: {_pct(share)} of the streets are for people only."
        )
    parking = variant.get("parking") or {}
    total = int((variant.get("metrics") or {}).get("parking_provided", 0))
    on_street = int(parking.get("on_street", 0))
    asked = "No cars"
    got = (
        f"car-free streets, {total:,} parking spaces off-street"
        if not on_street
        else f"{on_street} spaces on streets"
    )
    if total == 0:
        return _item(
            "cars", asked, "car-free streets", True, "No cars: the streets inside are car-free."
        )
    pack = ((site or {}).get("code_pack") or {}).get("id")
    rule = parking_rule(pack) if pack else None
    hc = _code_hc(site, kind="parking_min")
    if hc is not None:
        reason = _reason(hc)
    elif rule is not None:
        reason = {
            "kind": "parking_min",
            "source": "code",
            "code_ref": {"pack": pack, "clause": rule["clause"], "rule_id": rule["rule_id"]},
            **({"review_status": rule["review_status"]} if rule.get("review_status") else {}),
        }
    else:
        reason = None
    where = (
        "underground and in podiums, none on the streets"
        if not on_street
        else f"off the streets except {on_street} on the edge roads"
    )
    if reason:
        text = (
            f"No cars: the streets inside are car-free. {_cite(reason)} still requires parking "
            f"for the homes, so {total:,} spaces sit {where}."
        )
    else:
        text = (
            f"No cars: the streets inside are car-free, and {total:,} parking spaces sit {where}."
        )
    return _item("cars", asked, got, False, text, reason)


def _typology(variant: dict[str, Any], site: dict[str, Any] | None) -> dict[str, Any] | None:
    """A building type the brief named that the code let through only in its own form (W2a),
    e.g. courtyard houses standing free with DCPR Table A open spaces around them."""
    bm = (variant.get("metrics") or {}).get("block_metrics") or {}
    adapted = bm.get("typology_adapted")
    if not isinstance(adapted, dict) or not adapted:
        return None
    from pingala_kernel.typology import LABELS

    # the typology the brief asked for most directly: courtyard houses before organic fabric
    typ, note = min(adapted.items(), key=lambda kv: (kv[0] != "courtyard_house", kv[0]))
    label = LABELS.get(typ, typ.replace("_", " "))
    asked = label[0].upper() + label[1:]
    hc = _code_hc(site, kind="setback_side")
    reason = _reason(hc, kind="setback_side", source="code")
    text = str(note)
    if " (" in text:  # the kernel's note ends with the clause in brackets; keep it short here
        text = text.split(" (", 1)[0]
    cite = _cite(reason)
    text = f"{text}." + (f" ({cite})" if cite else "")
    return _item("typology", asked, f"{asked} in the code's form", False, text, reason)


def brief_gap(
    intent: dict[str, Any], variant: dict[str, Any], site: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Asked vs delivered for ``variant`` made from ``intent`` on ``site`` (see module doc)."""
    signals = (intent.get("brief_reading") or {}).get("signals") or {}
    height = _height(intent, variant, site, signals)
    items = [
        height,
        _cars(intent, variant, site, signals),
        _density(intent, variant, site, signals, bool(height and height["status"] == "limited")),
        _open_space(intent, variant, signals),
        _trees(intent, variant, signals),
        _typology(variant, site),
    ]
    found = sorted((i for i in items if i), key=lambda i: PRIORITY.index(i["topic"]))
    limited = [i for i in found if i["status"] == "limited"]
    return {
        "intent_id": intent["id"],
        "variant_id": variant["id"],
        "headline": limited[0]["text"] if limited else None,
        "limited": len(limited),
        "items": found,
    }


__all__ = ["PRIORITY", "brief_gap"]
