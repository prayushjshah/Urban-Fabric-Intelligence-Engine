"""Brief fidelity on the measured form (W3): what the brief asked, checked on what was built.

An *ask* is one thing the brief said (``DesignIntent.brief_reading.signals``, or a judge's ground
truth). Each is scored 0-1 on the design's measured form (``form.measure_form``):

- **Explicit numbers** are checked directly: storeys (``min(1, N / floors_max)``), FSI
  (``1 - |fsi - x| / x`` with ``x`` capped by the code's FSI), open-space share (``share / p``).
- **Qualitative cues** are positions in real distributions (``reference``): a level or style cue
  names a quantile of comparable places (the intent builder's ``CUE_QUANTILE``: upper / lower
  quartile for high / low, 0.9 for a central park and car-free, 0.1 for a strict grid) and the
  design scores ``p / q`` towards a high quantile or ``(1 - p) / (1 - q)`` towards a low one,
  where ``p`` is the design's position among those places. Levels (height, density, green) are
  positioned among places comparable to the *site*; style cues (organic, grid, fine grain) describe
  a kind of place anywhere, so they are positioned among *all* library places.
- **Shares the intent derived from data for a cue** (courtyard presence from the typology profile,
  tree cover, the asked use shares) are the targets for courtyards, trees and uses.
- **Towers**: the floor-area share in tower typologies (the height position is its own ask).

Without a reference (no library) an ask that needs a distribution is reported as not measured
(score ``None``, left out of the mean), never scored against a typed-in number.
"""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pingala_generator.scoring.objectives import clamp, pvalue, site_limit
from pingala_generator.scoring.reference import PEDESTRIAN, Reference

#: The intent builder's cue quantiles (``pingala_intent.estimate.CUE_QUANTILE``) plus the
#: quartiles a level cue ("high", "low") names.
Q_HIGH = 0.75
Q_LOW = 0.25
CUE_QUANTILE: dict[str, float] = {
    "green": 0.75,
    "central-park": 0.9,
    "grid": 0.1,
    "car-free": 0.9,
    "pedestrian": 0.75,
    "organic": Q_HIGH,
    "fine-grain": Q_LOW,
}
ORGANIC = ("organic", "medieval", "medina", "souk", "hill-town", "hutong", "informal")
FINE_GRAIN = (
    "fine-grain",
    "narrow-lanes",
    "laneways",
    "medieval",
    "organic",
    "pol",
    "peth",
    "wada",
    "medina",
    "souk",
    "hutong",
    "machiya",
    "chawl",
)
GRID = ("grid", "planned", "superblock")
TOWERS = ("high-rise",)
COURTYARD = ("courtyard", "pol", "wada", "haveli", "perimeter-block")
GARDEN = ("garden-city",)


@dataclass(frozen=True)
class Ask:
    """One thing the brief asked. ``kind``: ``storeys`` / ``fsi`` / ``share`` (explicit),
    ``high`` / ``low`` / ``typical`` (position cue), ``towers``, ``courtyards``, ``cars``,
    ``uses``, ``central_park``, ``trees``."""

    topic: str
    kind: str
    measure: str = ""
    target: float | None = None
    quantile: float | None = None
    scope: str = "site"  # site comparables or "global" (style cues)
    why: str = ""
    shares: Mapping[str, float] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"topic": self.topic, "kind": self.kind, "why": self.why}
        if self.measure:
            out["measure"] = self.measure
        if self.target is not None:
            out["target"] = round(self.target, 4)
        if self.quantile is not None:
            out["quantile"] = self.quantile
            out["scope"] = self.scope
        if self.shares:
            out["shares"] = {k: round(v, 4) for k, v in sorted(self.shares.items())}
        return out


def _signals(intent: Mapping[str, Any]) -> dict[str, Any]:
    reading = intent.get("brief_reading") or {}
    return dict(reading.get("signals") or {})


def asks_from_intent(intent: Mapping[str, Any], site: Mapping[str, Any] | None) -> list[Ask]:
    """The brief's asks, from the brief reading the intent carries (deterministic order)."""
    s = _signals(intent)
    words = {str(w).lower() for w in s.get("style_keywords") or []}
    asks: list[Ask] = []
    storeys = s.get("storeys_max")
    if isinstance(storeys, int | float) and storeys > 0:
        asks.append(
            Ask(
                "height",
                "storeys",
                "floors_max",
                float(storeys),
                why=f"up to {int(storeys)} storeys",
            )
        )
    level = s.get("height") or (
        "high"
        if words & set(TOWERS)
        else "low"
        if "low-rise" in words
        else "medium"
        if "mid-rise" in words
        else None
    )
    if level in ("high", "low"):
        asks.append(
            Ask(
                "height_level",
                level,
                "height_max_m",
                quantile=Q_HIGH if level == "high" else Q_LOW,
                why=f"{level}-rise: tallest building at the "
                f"{'upper' if level == 'high' else 'lower'} quartile of comparable places",
            )
        )
    elif level == "medium":
        asks.append(
            Ask(
                "height_level",
                "typical",
                "height_mean_m",
                why="mid-rise: mean height typical of comparable places",
            )
        )
    fsi = s.get("fsi_target")
    if isinstance(fsi, int | float) and fsi > 0:
        # the code caps the ask only in Comply mode (RFC-0018: in Explore it is a baseline)
        cap = site_limit(site, "fsi_max", min) if intent.get("mode") != "explore" else None
        x = min(float(fsi), cap) if cap else float(fsi)
        asks.append(
            Ask(
                "density",
                "fsi",
                "fsi",
                x,
                why=f"FSI {fsi}" + (f" (code allows {cap})" if cap and cap < fsi else ""),
            )
        )
    elif s.get("density") in ("high", "low"):
        d = s["density"]
        asks.append(
            Ask(
                "density",
                d,
                "fsi",
                quantile=Q_HIGH if d == "high" else Q_LOW,
                why=f"{d} density: FSI at the {'upper' if d == 'high' else 'lower'} "
                "quartile of comparable places",
            )
        )
    share = s.get("open_space_share")
    if isinstance(share, int | float) and share > 0:
        asks.append(
            Ask(
                "open_space",
                "share",
                "open_share",
                float(share),
                why=f"{round(share * 100)}% open space",
            )
        )
    elif "central-park" in words:
        asks.append(
            Ask(
                "open_space",
                "central_park",
                "open_share",
                quantile=CUE_QUANTILE["central-park"],
                why="a large central park: open share at the 90th percentile and a park",
            )
        )
    elif s.get("green") or "garden-city" in words:
        asks.append(
            Ask(
                "open_space",
                "high",
                "open_share",
                quantile=CUE_QUANTILE["green"],
                why="green: open share at the upper quartile of comparable places",
            )
        )
    if "tree-lined" in words:
        target = pvalue(dict(intent), "open_space", "tree_cover_target", 0.0)
        if target > 0:
            asks.append(
                Ask(
                    "trees",
                    "share",
                    "tree_cover",
                    target,
                    why="tree-lined: tree cover at the intent's data-derived target",
                )
            )
    car = s.get("car_access")
    if car == "none":
        asks.append(
            Ask(
                "cars",
                "car_free",
                PEDESTRIAN,
                quantile=CUE_QUANTILE["car-free"],
                scope="global",
                why="car-free: pedestrian street share at the 90th "
                "percentile of all places and no street parking",
            )
        )
    elif s.get("pedestrian_priority") or car == "limited":
        asks.append(
            Ask(
                "cars",
                "high",
                PEDESTRIAN,
                quantile=CUE_QUANTILE["pedestrian"],
                scope="global",
                why="pedestrian priority: pedestrian street share at the "
                "upper quartile of all places",
            )
        )
    elif car == "full" or s.get("through_traffic"):
        asks.append(
            Ask(
                "cars",
                "low",
                PEDESTRIAN,
                quantile=0.5,
                scope="global",
                why="car traffic: no more pedestrian-only streets than the median place",
            )
        )
    if words & set(ORGANIC):
        asks.append(
            Ask(
                "street_pattern",
                "high",
                "orientation_entropy",
                quantile=CUE_QUANTILE["organic"],
                scope="global",
                why="organic streets: orientation entropy at the upper quartile of all places",
            )
        )
    elif words & set(GRID):
        asks.append(
            Ask(
                "street_pattern",
                "low",
                "orientation_entropy",
                quantile=CUE_QUANTILE["grid"],
                scope="global",
                why="grid: orientation entropy at the 10th percentile of all places",
            )
        )
    if words & set(FINE_GRAIN):
        asks.append(
            Ask(
                "grain",
                "low",
                "block_area_m2",
                quantile=CUE_QUANTILE["fine-grain"],
                scope="global",
                why="fine grain: mean block area at the lower quartile of all places",
            )
        )
    if words & set(TOWERS):
        asks.append(
            Ask("typology", "towers", "tower_share", why="towers: floor area in tower typologies")
        )
    if s.get("courtyards") or words & set(COURTYARD):
        target = pvalue(dict(intent), "blocks", "courtyard_presence", 0.0)
        asks.append(
            Ask(
                "courtyards",
                "courtyards",
                "court_blocks",
                target if target > 0 else None,
                why="courtyards: share of blocks with a courtyard at the intent's "
                "typology-profile share",
            )
        )
    if words & set(GARDEN):
        asks.append(
            Ask(
                "coverage",
                "low",
                "coverage",
                quantile=Q_LOW,
                why="garden city: ground coverage at the lower quartile of comparable places",
            )
        )
    shares = (intent.get("uses") or {}).get("shares") or {}
    asked = {
        k: float(v["value"])
        for k, v in shares.items()
        if isinstance(v, dict)
        and isinstance(v.get("value"), int | float)
        and (v.get("provenance") or {}).get("source") in ("user", "brief")
    }
    if asked:
        full = {
            k: float(v["value"])
            for k, v in shares.items()
            if isinstance(v, dict) and isinstance(v.get("value"), int | float)
        }
        full["residential"] = max(0.0, 1.0 - sum(full.values()))
        asks.append(Ask("uses", "uses", shares=full, why="use mix: the asked shares of floor area"))
    return asks


def _position(
    ask: Ask, value: float, reference: Reference | None
) -> tuple[float | None, dict[str, Any] | None]:
    if reference is None:
        return None, None
    dist = reference.distribution(ask.measure, global_only=ask.scope == "global")
    if dist is None:
        return None, None
    return dist.position(value), dist.ref()


def _toward(p: float, kind: str, q: float) -> float:
    if kind == "high":
        return clamp(p / q) if q > 0 else 1.0
    if kind == "low":
        return clamp((1 - p) / (1 - q)) if q < 1 else 1.0
    return 1.0 - abs(2.0 * p - 1.0)


def score_ask(ask: Ask, form: Mapping[str, Any], reference: Reference | None) -> dict[str, Any]:
    """``{"score": 0-1 or None, "measured": value, "position": p, "data": distribution ref}``."""
    out: dict[str, Any] = {**ask.to_json()}
    value = form.get(ask.measure) if ask.measure else None
    if isinstance(value, int | float):
        out["measured"] = round(float(value), 4)
    score: float | None = None
    if ask.kind == "storeys" and ask.target:
        top = float(form["floors_max"])
        score = 1.0 if top <= ask.target else clamp(ask.target / top)
    elif ask.kind in ("fsi", "share") and ask.target:
        v = float(value or 0.0)
        score = (
            clamp(v / ask.target)
            if ask.kind == "share"
            else clamp(1 - abs(v - ask.target) / ask.target)
        )
    elif ask.kind == "towers":
        score = clamp(float(form["tower_share"]))
    elif ask.kind == "courtyards":
        v = float(form["court_blocks"])
        score = clamp(v / ask.target) if ask.target else clamp(v)
    elif ask.kind == "uses":
        got = dict(form.get("uses") or {})
        measured = {
            "residential": got.get("residential", 0.0) + got.get("mixed", 0.0),
            "commercial": got.get("commercial", 0.0),
            "civic": got.get("civic", 0.0),
        }
        keys = sorted(set(measured) | set(ask.shares))
        score = clamp(
            1 - 0.5 * sum(abs(measured.get(k, 0.0) - ask.shares.get(k, 0.0)) for k in keys)
        )
        out["measured_shares"] = {k: round(v, 4) for k, v in sorted(measured.items())}
    elif ask.kind in ("high", "low", "typical", "car_free", "central_park"):
        p, ref = _position(ask, float(value or 0.0), reference)
        if p is not None:
            out["position"] = round(p, 4)
            out["data"] = ref
            base = "high" if ask.kind in ("car_free", "central_park") else ask.kind
            score = _toward(p, base, ask.quantile if ask.quantile is not None else 0.5)
            if ask.kind == "car_free":
                score = 0.5 * score + 0.5 * float(float(form["on_street_parking"]) == 0.0)
            elif ask.kind == "central_park":
                score = 0.5 * score + 0.5 * float(float(form["central_park_m2"]) > 0.0)
        elif ask.kind == "car_free":  # no distribution: the street-parking half still measures
            score = float(float(form["on_street_parking"]) == 0.0)
            out["note"] = "pedestrian share not positioned: no reference data"
        else:
            out["note"] = "not measured: no reference data"
    elif ask.kind == "share" and not ask.target:
        out["note"] = "not measured: no target"
    out["score"] = None if score is None else round(score, 4)
    return out


def brief_fidelity(
    asks: Sequence[Ask], form: Mapping[str, Any], reference: Reference | None
) -> tuple[float | None, list[dict[str, Any]]]:
    """Mean score over the measured asks (None when the brief asked nothing measurable)."""
    results = [score_ask(a, form, reference) for a in asks]
    scored = [float(r["score"]) for r in results if r["score"] is not None]
    return (statistics.fmean(scored) if scored else None), results


__all__ = [
    "CUE_QUANTILE",
    "Ask",
    "asks_from_intent",
    "brief_fidelity",
    "score_ask",
]
