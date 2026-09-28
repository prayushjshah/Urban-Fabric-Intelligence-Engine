"""Data-driven option ranking (W3, audit row #23): objectives measured against real places,
weights from the brief.

**Objectives** (all 0-1, maximised). Each data objective is the design's position among
comparable real places (``reference``: the site's city, else its region / climate group, else all
library places), measured on the design's own form (``form.measure_form``):

- ``yield``: closeness of the design's FSI to the intent's FSI target (RFC-0018: the target the
  density hierarchy found, never capped by the code in Explore mode):
  ``1 - |FSI - target| / target``; the FSI's position among comparable places is kept as a fact.
  The target always adds a unit of weight, with its tier (``brief`` for a stated amount, else
  ``data``);
- ``walkability``: mean of the positions of intersection density and of *small* blocks
  (``1 - position(mean block area)``);
- ``open_space``: position of the open-space share;
- ``character_match``: brief fidelity on the measured form (``fidelity``); when the brief asked
  nothing measurable, the typicality of the form among comparable places (the method is recorded);
- ``realism``: typicality (``1 - |2p - 1|``) of FSI, coverage, block size, intersection density,
  street orientation, mean height and open share among comparable places;
- ``light``: the kernel's breathability (RFC-0013; no measured distribution exists for it), else
  its street height-to-width daylight proxy;
- ``context_fit``: the kernel's street continuity (RFC-0012) when the site has context streets.

Compliance stays a gate, never a weight (Constitution V; ``rank_key``).

**Weights** come from the brief. Every applicable objective starts with one unit (the documented
default where the brief is silent: no objective is preferred without an ask). Each ask of the
brief adds a unit to the objective it concerns: every measurable ask adds one to brief fidelity
(``character_match``); a density ask (high density, an FSI, towers) adds one to yield; an
open-space ask (a share, green, a central park, trees, garden city) adds one to open space; a
walking ask (car-free, pedestrian priority, lanes, markets, cycling, transit) adds one to
walkability. Weights are the units normalised to sum 1, and each records its source (``brief`` with
the asks behind it, or ``default``).

**Fitted defaults** (``weights``; ``docs/research/ranking/README.md``). The default unit is a free
choice: with the brief silent, nothing says light should weigh as much as yield. ``rank fit`` fits
those defaults to the teacher's preference over the eight options the engine itself generated, and
``RANKING_WEIGHTS_PATH`` turns them on. They change **which of eight legitimate options is shown
first**, nothing else: an ask of the brief still adds its unit on top (the fitted defaults are
normalised to mean 1, so a brief keeps exactly the force it has today), and the compliance gate and
the hard checks sit before the weighted score. A weight the brief asked for keeps ``source:
"brief"`` (or ``"data"``); only a silent objective reads a fitted default, and then says ``source:
"fitted"`` with the fit's provenance.
"""

from __future__ import annotations

import statistics
from collections.abc import Mapping
from typing import Any

from pingala_generator.scoring import weights as weights_file
from pingala_generator.scoring.fidelity import Ask, asks_from_intent, brief_fidelity
from pingala_generator.scoring.form import measure_form
from pingala_generator.scoring.objectives import breathability, context_fit, daylight
from pingala_generator.scoring.reference import Reference

METHOD = "data-positioned-v1"
#: measures whose typicality among comparable places is the realism objective
REALISM_MEASURES: tuple[str, ...] = (
    "fsi",
    "coverage",
    "block_area_m2",
    "intersection_density",
    "orientation_entropy",
    "height_mean_m",
    "open_share",
)
#: objective order in the optimiser's vector (light and context fit last, when they apply)
ORDER: tuple[str, ...] = (
    "yield",
    "character_match",
    "walkability",
    "open_space",
    "realism",
    "light",
    "context_fit",
)
DEFAULT_UNITS = 1.0
#: brief words (style keywords) that ask for each objective
WALK_WORDS = frozenset(
    {
        "narrow-lanes",
        "laneways",
        "market",
        "bazaar",
        "arcade",
        "plazas",
        "squares",
        "souk",
        "fine-grain",
    }
)
OPEN_WORDS = frozenset({"central-park", "tree-lined", "garden-city"})
YIELD_WORDS = frozenset({"high-rise"})


#: density-hierarchy tiers whose FSI target always carries a unit of weight (RFC-0018)
TARGET_TIERS = frozenset({"primary", "secondary", "tertiary", "context"})


def fsi_target(intent: Mapping[str, Any]) -> dict[str, Any] | None:
    """The intent's FSI target with where it came from (``massing.fsi_basis``, RFC-0018):
    ``{fsi, tier, source, note}``; ``None`` when the intent has none."""
    massing = intent.get("massing") or {}
    node = massing.get("fsi_target") or {}
    value = node.get("value")
    if not isinstance(value, int | float) or value <= 0:
        return None
    basis = massing.get("fsi_basis") or {}
    used = next((s for s in basis.get("chain", []) if s.get("status") == "used"), None)
    out: dict[str, Any] = {
        "fsi": round(float(value), 3),
        "tier": basis.get("tier"),
        "source": (node.get("provenance") or {}).get("source"),
    }
    if used is not None:
        out["note"] = str(used.get("note", ""))[:300]
    return out


def brief_weights(
    intent: Mapping[str, Any], asks: list[Ask], objectives: list[str]
) -> dict[str, dict[str, Any]]:
    """Weight of each objective with its provenance (deterministic from the intent)."""
    s = dict((intent.get("brief_reading") or {}).get("signals") or {})
    words = {str(w).lower() for w in s.get("style_keywords") or []}
    because: dict[str, list[str]] = {k: [] for k in objectives}
    from_data: dict[str, list[str]] = {k: [] for k in objectives}
    if "character_match" in because:
        because["character_match"] += [a.why for a in asks]
    if "yield" in because:
        if s.get("density") == "high":
            because["yield"].append("high density")
        if isinstance(s.get("fsi_target"), int | float):
            because["yield"].append(f"FSI {s['fsi_target']}")
        because["yield"] += sorted(f"'{w}'" for w in words & YIELD_WORDS)
        target = fsi_target(intent)
        if (
            target is not None
            and target.get("tier") in TARGET_TIERS
            and not isinstance(s.get("fsi_target"), int | float)
        ):
            # RFC-0018: the density hierarchy's target always weighs, with its tier
            reason = (
                f"FSI target {target['fsi']:g} ({target['tier']} tier of the density hierarchy)"
            )
            (because if target["tier"] == "primary" else from_data)["yield"].append(reason)
    if "open_space" in because:
        if isinstance(s.get("open_space_share"), int | float):
            because["open_space"].append(f"{round(s['open_space_share'] * 100)}% open space")
        if s.get("green"):
            because["open_space"].append("green")
        because["open_space"] += sorted(f"'{w}'" for w in words & OPEN_WORDS)
    if "walkability" in because:
        if s.get("car_access") in ("none", "limited"):
            because["walkability"].append(f"car access {s['car_access']}")
        for key in ("pedestrian_priority", "cycling", "transit"):
            if s.get(key):
                because["walkability"].append(key.replace("_", " "))
        because["walkability"] += sorted(f"'{w}'" for w in words & WALK_WORDS)
    fitted = weights_file.current()
    units = {
        k: fitted.unit(k, DEFAULT_UNITS) + len(v) + len(from_data[k])
        for k, v in because.items()
    }
    total = sum(units.values())
    out: dict[str, dict[str, Any]] = {}
    for k in objectives:
        asked = bool(because[k]) or bool(from_data[k])
        silent_fitted = not asked and fitted.has(k)
        out[k] = {
            "weight": round(units[k] / total, 4),
            "units": round(units[k], 4),
            "source": (
                "brief" if because[k] else "data" if from_data[k]
                else "fitted" if silent_fitted else "default"
            ),
            "because": because[k] + from_data[k]
            or ([fitted.why(k)] if silent_fitted
                else ["brief silent: one default unit (every objective weighs the same)"]),
        }
        if silent_fitted:
            out[k]["provenance"] = fitted.provenance()
    return out


def _pos(reference: Reference, measure: str, value: float) -> tuple[float | None, dict | None]:
    dist = reference.distribution(measure)
    if dist is None:
        return None, None
    return dist.position(value), dist.ref()


def _typical(reference: Reference, form: Mapping[str, Any]) -> tuple[float | None, dict]:
    parts: dict[str, float] = {}
    for m in REALISM_MEASURES:
        dist = reference.distribution(m)
        if dist is not None:
            parts[m] = round(dist.typicality(float(form[m])), 4)
    return (statistics.fmean(parts.values()) if parts else None), parts


def rank_option(
    variant: dict[str, Any],
    intent: Mapping[str, Any],
    site: Mapping[str, Any] | None,
    reference: Reference,
) -> dict[str, Any]:
    """Objective scores, weights and overall of one option, all with provenance."""
    form = measure_form(variant)
    detail: dict[str, Any] = {}
    scores: dict[str, float | None] = {}
    p_fsi, ref = _pos(reference, "fsi", form["fsi"])
    target = fsi_target(intent)
    if target is not None:
        # RFC-0018: closeness to the FSI target the density hierarchy set (a stated amount, a
        # named place or character, feel words, the surroundings); in Explore mode the code does
        # not cap the target, in Comply mode the intent's target is already within the code
        goal = float(target["fsi"])
        scores["yield"] = max(0.0, 1.0 - abs(float(form["fsi"]) - goal) / goal)
        detail["yield"] = {
            "measured": {"fsi": round(form["fsi"], 3)},
            "method": "closeness to the FSI target: 1 - |FSI - target| / target",
            "target": target,
            "position": p_fsi,
            "data": ref,
        }
    else:
        scores["yield"] = p_fsi
        detail["yield"] = {
            "measured": {"fsi": round(form["fsi"], 3)},
            "position": p_fsi,
            "data": ref,
        }
    p_int, ref_int = _pos(reference, "intersection_density", form["intersection_density"])
    p_blk, ref_blk = _pos(reference, "block_area_m2", form["block_area_m2"])
    walk_parts = [x for x in (p_int, None if p_blk is None else 1 - p_blk) if x is not None]
    scores["walkability"] = statistics.fmean(walk_parts) if walk_parts else None
    detail["walkability"] = {
        "measured": {
            "intersection_density": round(form["intersection_density"], 1),
            "block_area_m2": round(form["block_area_m2"], 1),
        },
        "position": {"intersection_density": p_int, "block_area_m2": p_blk},
        "data": {"intersection_density": ref_int, "block_area_m2": ref_blk},
    }
    p_open, ref_open = _pos(reference, "open_share", form["open_share"])
    scores["open_space"] = p_open
    detail["open_space"] = {
        "measured": {"open_share": round(form["open_share"], 3)},
        "position": p_open,
        "data": ref_open,
    }
    typical, typical_parts = _typical(reference, form)
    scores["realism"] = typical
    detail["realism"] = {"typicality": typical_parts}
    asks = asks_from_intent(intent, site)
    fid, ask_results = brief_fidelity(asks, form, reference)
    if fid is not None:
        scores["character_match"] = fid
        character_method = "brief-fidelity-on-measured-form"
    else:
        scores["character_match"] = typical
        scores["realism"] = None  # the same measure: not counted twice
        character_method = "typicality-vs-comparable-places (brief asked nothing measurable)"
    detail["character_match"] = {"method": character_method, "asks": ask_results}
    breath = breathability(variant)
    scores["light"] = breath if breath is not None else daylight(variant)
    detail["light"] = {
        "source": "kernel breathability (RFC-0013)"
        if breath is not None
        else "kernel street height-to-width (daylight proxy)",
        "note": "no measured distribution of light and air between buildings in our data",
    }
    fit = context_fit(variant)
    if fit is not None:
        scores["context_fit"] = fit
        detail["context_fit"] = {"source": "kernel street continuity (RFC-0012)"}
    applicable = [k for k in ORDER if scores.get(k) is not None]
    weights = brief_weights(
        intent,
        [a for a, r in zip(asks, ask_results, strict=True) if r["score"] is not None],
        applicable,
    )
    overall = sum(weights[k]["weight"] * float(scores[k] or 0.0) for k in applicable)
    for k, d in detail.items():
        if isinstance(d.get("position"), float):
            d["position"] = round(d["position"], 4)
        elif isinstance(d.get("position"), dict):
            d["position"] = {
                m: None if v is None else round(v, 4) for m, v in d["position"].items()
            }
        d["score"] = None if scores.get(k) is None else round(float(scores[k] or 0.0), 4)
    fitted = weights_file.current()
    return {
        "method": METHOD,
        "character_method": character_method,
        "reference": reference.describe(),
        # where the *default* unit of a silent objective came from: the engine's one unit each,
        # or the fit against the teacher's preference over the options we generated
        "defaults": {
            "units": {k: round(fitted.unit(k, DEFAULT_UNITS), 4) for k in applicable},
            **fitted.provenance(),
        },
        "scores": {k: round(float(scores[k] or 0.0), 4) for k in applicable},
        "objectives": applicable,
        "weights": weights,
        "overall": round(overall, 4),
        "detail": detail,
        "form": {
            k: (round(v, 4) if isinstance(v, float) else v)
            for k, v in form.items()
            if not isinstance(v, dict)
        },
    }


__all__ = ["METHOD", "ORDER", "REALISM_MEASURES", "brief_weights", "rank_option"]
