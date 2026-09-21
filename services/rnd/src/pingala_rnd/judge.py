"""Deterministic, explainable judge: 0-1 per criterion, a weighted total and a compliance gate.

Criteria (see ``docs/rnd/judge.md`` for the full rubric):

a. ``compliance`` (hard gate): 1 when the kernel's constraint report passes; otherwise
   ``1 - min(1, violation / 5)`` and the gated total is 0 (Constitution V: a non-compliant design
   never out-ranks a compliant one).
b. ``fidelity``: each ground-truth ask of the brief (height, density, open space, trees, cars,
   typology form) scored on the delivered geometry. A shortfall the asked-vs-delivered report
   (``pingala_intent.gap.brief_gap``) explains with a rule keeps its score (floor 0.5: holding
   back for the code is correct and surfaced); a shortfall it does not report is a *silent gap*
   and loses half its score.
c. ``context``: street continuity with the surrounding stubs (the kernel's RFC-0012
   ``street_continuity`` when the site carries context streets, else a vector version of
   OpenGen's) and
   the fit of the design's six OpenGen metrics to the 60 m surroundings ring
   (``exp(-mean |d - c| / corpus SD)``).
d. ``realism``: distance of the design's form vector (the library's 12 scalar form features,
   re-analysed on the design) to its 3 nearest real samples of the same archetype / city,
   ``exp(-(d / tau)^2)`` with ``tau`` calibrated so a typical real sample scores ~0.8.
e. ``liveability``: the generator's walkability, open-space and daylight scores (0.4/0.3/0.3);
   with the kernel's breathability (RFC-0013: gap-to-height, light wells, coverage, spacing
   floor) 0.3/0.25/0.2 and 0.25 breathability.
f. ``diversity``: distance of the option's form vector to its nearest sibling option.

Total = 0.30 fidelity + 0.20 context + 0.20 realism + 0.20 liveability + 0.10 diversity (criteria
that cannot be measured, e.g. continuity without stubs, are left out and the rest renormalised).

An LLM judge can be plugged in later (``LLMJudge``); it is disabled and never called.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np
from shapely.geometry import Point, shape

from pingala_rnd.geometry import (
    Massing,
    fit_error,
    lines,
    region_metrics,
    street_continuity,
    variant_massing,
)

JUDGE_VERSION = "0.1.0"
WEIGHTS: dict[str, float] = {
    "fidelity": 0.30,
    "context": 0.20,
    "realism": 0.20,
    "liveability": 0.20,
    "diversity": 0.10,
}
SHORTFALL = 0.75
SILENT_FACTOR = 0.5
EXPLAINED_FLOOR = 0.5
REALISM_K = 3
DIVERSITY_SCALE = 0.15
SCALAR_FEATURES = 12  # the first 12 FormVector features are the scalar form metrics
ORIENTATION_ENTROPY = 11  # index of form.network.orientation_entropy (normalised)


def clamp(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def r3(x: float) -> float:
    return round(float(x) + 0.0, 3) + 0.0


# ------------------------------------------------------------------------------ realism reference


@dataclass(frozen=True)
class RealSample:
    key: str
    city: str
    archetype: str
    vector: np.ndarray


@dataclass
class RealismReference:
    samples: list[RealSample]
    tau: float = 0.3

    @classmethod
    def build(cls, samples: Sequence[RealSample]) -> RealismReference:
        ref = cls(list(samples))
        if len(samples) >= 2:
            m = np.array([s.vector for s in samples])
            d = np.linalg.norm(m[:, None, :] - m[None, :, :], axis=-1)
            np.fill_diagonal(d, np.inf)
            nn = float(np.median(d.min(axis=1)))
            ref.tau = max(0.05, nn / math.sqrt(-math.log(0.8)))
        return ref

    def reference_for(self, archetype: str, city: str) -> list[RealSample]:
        chosen = [s for s in self.samples if s.archetype == archetype or s.city == city]
        return chosen if len(chosen) >= REALISM_K else list(self.samples)

    def score(self, vector: Sequence[float], archetype: str, city: str) -> tuple[float, list[str]]:
        ref = self.reference_for(archetype, city)
        if not ref:
            return float("nan"), []
        v = np.asarray(vector, dtype=np.float64)[:SCALAR_FEATURES]
        dists = sorted(
            (float(np.linalg.norm(s.vector - v)), s.key) for s in ref
        )[:REALISM_K]
        d = statistics.fmean(x for x, _ in dists)
        return clamp(math.exp(-((d / self.tau) ** 2))), [k for _, k in dists]


# ------------------------------------------------------------------------------ fidelity


def _buildings(variant: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [
        b
        for b in variant["buildings"]
        if b.get("structure", "building") != "podium" and b.get("use") != "parking"
    ]


def _length(e: Mapping[str, Any]) -> float:
    return sum(g.length for g in lines(shape(e["geometry"])))


def delivered(variant: Mapping[str, Any], form_vec: Sequence[float]) -> dict[str, float]:
    """Plain measures of what the design delivers (used by fidelity and the reports)."""
    bs = _buildings(variant)
    floors = [int(b.get("floors") or 1) for b in bs] or [0]
    heights = [float(b["height_m"]) for b in bs] or [0.0]
    edges = variant["network"]["edges"]
    total = sum(_length(e) for e in edges) or 1.0
    ped = sum(_length(e) for e in edges if e.get("class") == "pedestrian") / total
    bm = variant["metrics"].get("block_metrics") or {}
    return {
        "floors_max": float(max(floors)),
        "floors_mean": float(statistics.fmean(floors)),
        "height_mean_m": float(statistics.fmean(heights)),
        "height_max_m": float(max(heights)),
        "fsi": float(variant["metrics"]["fsi_achieved"]),
        "open_space_ratio": float(variant["metrics"]["open_space_ratio"]),
        "tree_cover": float(bm.get("tree_cover_ratio") or 0.0),
        "central_park_m2": float(bm.get("central_park_m2") or 0.0),
        "pedestrian_share": ped,
        "on_street_parking": float((variant.get("parking") or {}).get("on_street", 0)),
        "orientation_entropy": float(form_vec[ORIENTATION_ENTROPY]) if form_vec else 0.0,
        "coverage": float(bm.get("ground_coverage") or 0.0),
        "buildings": float(len(bs)),
    }


def ask_scores(
    asks: Mapping[str, Any], got: Mapping[str, float], site_ha: float
) -> dict[str, float]:
    """Delivered score (0-1) per ground-truth ask topic."""
    out: dict[str, float] = {}
    h = asks.get("height")
    if h:
        if h["kind"] == "storeys":
            n = float(h["value"])
            over = max(0.0, got["floors_max"] - n) / n
            under = max(0.0, 0.5 * n - got["floors_mean"]) / (0.5 * n)
            out["height"] = clamp(1 - 1.5 * over - 0.5 * under)
        elif h["value"] == "low":
            out["height"] = clamp(1 - max(0.0, got["floors_max"] - 4) / 6)
        elif h["value"] == "high":
            out["height"] = clamp(max(got["height_max_m"] / 45.0, got["height_mean_m"] / 30.0))
        else:  # mid: mean 12-30 m
            m = got["height_mean_m"]
            out["height"] = clamp(1 - max(0.0, 12 - m) / 12 - max(0.0, m - 30) / 30)
    d = asks.get("density")
    if d:
        fsi = got["fsi"]
        if d["kind"] == "fsi":
            x = float(d["value"])
            out["density"] = clamp(1 - abs(fsi - x) / x)
        elif d["value"] == "high":
            out["density"] = clamp(fsi / 2.5)
        elif d["value"] == "low":
            out["density"] = clamp(1 - max(0.0, fsi - 1.2) / 1.2)
        else:
            out["density"] = clamp(1 - abs(fsi - 1.8) / 1.8)
    o = asks.get("open_space")
    if o:
        ratio = got["open_space_ratio"]
        if o["kind"] == "share":
            out["open_space"] = clamp(ratio / float(o["value"]))
        elif o["kind"] == "central_park":
            park = got["central_park_m2"] / max(0.12 * site_ha * 10_000, 1.0)
            out["open_space"] = 0.5 * clamp(ratio / 0.3) + 0.5 * clamp(park)
        else:
            out["open_space"] = clamp(ratio / 0.25)
    if asks.get("trees"):
        out["trees"] = clamp(got["tree_cover"] / 0.3)
    c = asks.get("cars")
    if c == "none":
        out["cars"] = 0.5 * clamp(got["pedestrian_share"] / 0.5) + 0.5 * float(
            got["on_street_parking"] == 0
        )
    elif c == "limited":
        out["cars"] = clamp(got["pedestrian_share"] / 0.2)
    elif c == "full":
        out["cars"] = clamp((1 - got["pedestrian_share"]) / 0.8)
    t = asks.get("typology")
    ent = got["orientation_entropy"]
    if t in ("medieval_organic", "informal_upgrade") and not asks.get("also_grid"):
        out["form"] = clamp((ent - 0.35) / 0.4)
    elif t == "grid" or asks.get("also_grid"):
        out["form"] = clamp((0.85 - ent) / 0.4)
    elif t == "towers":
        out["form"] = clamp(got["height_max_m"] / 60.0)
    elif t == "garden_city":
        out["form"] = clamp(1 - max(0.0, got["coverage"] - 0.3) / 0.3)
    return out


GAP_TOPIC = {"height": "height", "density": "density", "open_space": "open_space",
             "trees": "trees", "cars": "cars"}


def fidelity(
    scores: Mapping[str, float], gap: Mapping[str, Any]
) -> tuple[float, dict[str, str], int]:
    """Mean ask score after the surfacing rule; per-topic status; number of silent gaps."""
    items = {i["topic"]: i for i in gap.get("items", [])}
    status: dict[str, str] = {}
    final: list[float] = []
    silent = 0
    for topic, s in sorted(scores.items()):
        if s >= SHORTFALL:
            status[topic] = "met"
            final.append(s)
            continue
        item = items.get(GAP_TOPIC.get(topic, ""))
        if item is not None and item.get("status") == "limited" and item.get("reason"):
            status[topic] = "explained"
            final.append(max(s, EXPLAINED_FLOOR))
        elif item is not None and item.get("status") == "limited":
            status[topic] = "surfaced"
            final.append(s)
        else:
            status[topic] = "silent"
            silent += 1
            final.append(s * SILENT_FACTOR)
    return (statistics.fmean(final) if final else 1.0), status, silent


# ------------------------------------------------------------------------------ the judge


@dataclass
class ScenarioJudge:
    """Everything the judge needs about one scenario (built once, reused for every option)."""

    asks: dict[str, Any]
    typology: str
    archetype: str
    city: str
    site_ha: float
    ring: Any  # shapely geometry of the surroundings band
    ring_metrics: dict[str, float]
    stubs: list[Point]
    reference: RealismReference
    notes: list[str] = field(default_factory=list)

    def judge(
        self,
        variant: Mapping[str, Any],
        form_vec: Sequence[float],
        gap: Mapping[str, Any],
        site: Mapping[str, Any],
    ) -> dict[str, Any]:
        report = variant["constraint_report"]
        violation = 0.0
        for v in report["violations"]:
            limit = abs(float(v["limit"])) or 1.0
            violation += 1.0 + abs(float(v["actual"]) - float(v["limit"])) / limit
        compliance = 1.0 if report["passed"] else clamp(1 - violation / 5)
        got = delivered(variant, form_vec)
        per_ask = ask_scores(self.asks, got, self.site_ha)
        fid, status, silent = fidelity(per_ask, gap)
        # context: continuity + metric fit to the ring
        edges = [g for e in variant["network"]["edges"] for g in lines(shape(e["geometry"]))]
        cont = street_continuity(self.stubs, edges)
        cont_source = "rnd-vector"
        bm = variant["metrics"].get("block_metrics") or {}
        if isinstance(bm.get("street_continuity"), int | float):
            # the kernel's own measure (RFC-0012) when the site carries context streets
            cont = {
                "stubs": int(bm.get("context_stubs", 0)),
                "continued": int(bm.get("context_stubs_continued", 0)),
                "continuity": float(bm["street_continuity"]),
            }
            cont_source = "kernel"
        design_metrics = region_metrics(variant_massing(dict(variant)), shape(site["boundary"]))
        fit = (
            math.exp(-fit_error(design_metrics, self.ring_metrics))
            if self.ring_metrics
            else float("nan")
        )
        parts = [x for x in (cont["continuity"], fit) if not math.isnan(x)]
        context = statistics.fmean(parts) if parts else float("nan")
        realism, nearest = self.reference.score(form_vec, self.archetype, self.city)
        s = variant["scores"]
        breath = breathability(variant)
        if breath is None:
            live = clamp(
                0.4 * s["walkability"]
                + 0.3 * float(s.get("open_space", 0.0))
                + 0.3 * s["daylight_proxy"]
            )
        else:  # RFC-0013: light and air between buildings
            live = clamp(
                0.3 * s["walkability"]
                + 0.25 * float(s.get("open_space", 0.0))
                + 0.2 * s["daylight_proxy"]
                + 0.25 * breath
            )
        return {
            "judge_version": JUDGE_VERSION,
            "compliance": r3(compliance),
            "passed": bool(report["passed"]),
            "violations": len(report["violations"]),
            "fidelity": r3(fid),
            "ask_scores": {k: r3(v) for k, v in per_ask.items()},
            "ask_status": status,
            "silent_gaps": silent,
            "context": r3(context) if not math.isnan(context) else None,
            "continuity": None if math.isnan(cont["continuity"]) else r3(cont["continuity"]),
            "continuity_source": cont_source,
            "stubs": int(cont["stubs"]),
            "stubs_continued": int(cont["continued"]),
            "metric_fit": None if math.isnan(fit) else r3(fit),
            "design_metrics": {k: r3(v) for k, v in design_metrics.items()},
            "realism": None if math.isnan(realism) else r3(realism),
            "realism_nearest": nearest,
            "liveability": r3(live),
            "breathability": None if breath is None else r3(breath),
            "delivered": {k: r3(v) for k, v in got.items()},
        }


def breathability(variant: Mapping[str, Any]) -> float | None:
    """The kernel's breathability (``metrics.buildable``, RFC-0013); None when not measured."""
    value = ((variant.get("metrics") or {}).get("buildable") or {}).get("breathability")
    return clamp(float(value)) if isinstance(value, int | float) else None


def diversity(vectors: Sequence[Sequence[float]]) -> list[float]:
    """Per option: distance of its scalar form features to the nearest sibling (0-1)."""
    if len(vectors) < 2:
        return [0.0 for _ in vectors]
    m = np.array([list(v)[:SCALAR_FEATURES] for v in vectors], dtype=np.float64)
    d = np.linalg.norm(m[:, None, :] - m[None, :, :], axis=-1)
    np.fill_diagonal(d, np.inf)
    return [r3(clamp(float(x) / DIVERSITY_SCALE)) for x in d.min(axis=1)]


def total(result: Mapping[str, Any]) -> tuple[float, float]:
    """(total, gated_total) from the criteria present in ``result``."""
    present = {k: w for k, w in WEIGHTS.items() if result.get(k) is not None}
    weight = sum(present.values())
    value = sum(w * float(result[k]) for k, w in present.items()) / weight if weight else 0.0
    gated = value if result.get("passed") else 0.0
    return r3(value), r3(gated)


def finish(results: list[dict[str, Any]], vectors: Sequence[Sequence[float]]) -> None:
    """Add diversity and totals to every option result of one scenario (in place)."""
    for result, div in zip(results, diversity(vectors), strict=True):
        result["diversity"] = div
        result["total"], result["gated_total"] = total(result)


# ------------------------------------------------------------------------------ LLM judge hook


class LLMJudge(Protocol):
    """Optional second opinion on an option (plain-language summary in, criteria out)."""

    def judge(self, summary: Mapping[str, Any]) -> Mapping[str, float] | None: ...


class DisabledLLMJudge:
    """The only judge wired in: never calls anything (no LLM is used by the R&D judge)."""

    enabled = False

    def judge(self, summary: Mapping[str, Any]) -> Mapping[str, float] | None:
        return None


def context_ring_metrics(massing: Massing, ring: Any) -> dict[str, float]:
    return region_metrics(massing, ring) if ring is not None and not ring.is_empty else {}


__all__ = [
    "JUDGE_VERSION",
    "WEIGHTS",
    "DisabledLLMJudge",
    "LLMJudge",
    "RealSample",
    "RealismReference",
    "ScenarioJudge",
    "ask_scores",
    "context_ring_metrics",
    "delivered",
    "diversity",
    "fidelity",
    "finish",
    "total",
]

