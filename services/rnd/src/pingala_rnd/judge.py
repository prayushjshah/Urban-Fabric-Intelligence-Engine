"""Deterministic, explainable judge: 0-1 per criterion, a weighted total and a compliance gate.

Criteria (see ``docs/rnd/judge.md`` for the full rubric):

a. ``compliance`` (hard gate): 1 when the kernel's constraint report passes; otherwise
   ``1 - min(1, violation / 5)`` and the gated total is 0 (Constitution V: a non-compliant design
   never out-ranks a compliant one). Judge v2: rules a missing site input kept from running
   (``constraint_report.unchecked``, RFC-0015) are not violations but cost the total a mild
   ``min(0.2, 0.02 * unchecked)`` and are reported.
b. ``fidelity`` (judge v2, with real places): each ground-truth ask of the brief is scored on the
   design's MEASURED FORM (``pingala_generator.scoring.form``: street orientation entropy, block
   size, height distribution, tower and courtyard shares, use mix, open share, pedestrian share)
   with the generator's ask scoring (``pingala_generator.scoring.fidelity``): explicit numbers
   directly, qualitative cues as positions among real places (an "organic" brief asks for street
   orientation entropy at the upper quartile of all library places, so a grid scores low; a
   "towers" brief asks for floor area in tower typologies, so no towers score 0). Without real
   places the v1 formulas (``ask_scores``) apply. A shortfall the asked-vs-delivered report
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
   ``exp(-(d / tau)^2)`` with ``tau`` calibrated so a typical real sample scores ~0.8. Judge v2
   averages it with the typicality (``1 - |2p - 1|``) of the measured form (FSI, coverage, block
   size, junction density, street orientation, height mean / max / spread, open share) among
   real places of the matching typology (the scenario's archetype, >= 5 places), else the
   site's city / region / climate.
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
from pingala_generator.scoring.fidelity import CUE_QUANTILE, Q_HIGH, Q_LOW, Ask, score_ask
from pingala_generator.scoring.form import measure_form
from pingala_generator.scoring.ranking import REALISM_MEASURES as RANKING_REALISM
from pingala_generator.scoring.reference import (
    MIN_PLACES,
    PEDESTRIAN,
    Distribution,
    Place,
    Reference,
    locate,
)
from shapely.geometry import Point, shape

from pingala_rnd.geometry import (
    Massing,
    fit_error,
    lines,
    region_metrics,
    street_continuity,
    variant_massing,
)

JUDGE_VERSION = "0.2.0"
#: v2: mild cost of rules a missing site input kept from running (reported, never a violation)
UNCHECKED_STEP = 0.02
UNCHECKED_CAP = 0.2
#: v2: realism typicality measures (the ranking's, plus the height distribution's top and spread)
REALISM_MEASURES = (*RANKING_REALISM, "height_max_m", "height_std_m")
#: v2 ask topic -> the asked-vs-delivered report's topic (surfacing rule)
GAP_TOPIC_V2 = {
    "height": "height",
    "height_min": "height",
    "height_level": "height",
    "density": "density",
    "open_space": "open_space",
    "trees": "trees",
    "cars": "cars",
    "street_pattern": "typology",
    "grain": "typology",
    "typology": "typology",
    "courtyards": "typology",
    "coverage": "typology",
}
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
    #: judge v2: the same library's places with their measured form metrics (None = v1 only)
    places: tuple[Place, ...] | None = None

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

    def archetype_keys(self, archetype: str) -> list[str]:
        """Sample keys of the real places of one archetype (the judge's matching typology)."""
        return [s.key for s in self.samples if s.archetype == archetype]

    def reference_for(self, archetype: str, city: str) -> list[RealSample]:
        chosen = [s for s in self.samples if s.archetype == archetype or s.city == city]
        return chosen if len(chosen) >= REALISM_K else list(self.samples)

    def score(self, vector: Sequence[float], archetype: str, city: str) -> tuple[float, list[str]]:
        ref = self.reference_for(archetype, city)
        if not ref:
            return float("nan"), []
        v = np.asarray(vector, dtype=np.float64)[:SCALAR_FEATURES]
        dists = sorted((float(np.linalg.norm(s.vector - v)), s.key) for s in ref)[:REALISM_K]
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


GAP_TOPIC = {
    "height": "height",
    "density": "density",
    "open_space": "open_space",
    "trees": "trees",
    "cars": "cars",
}


def fidelity(
    scores: Mapping[str, float],
    gap: Mapping[str, Any],
    topics: Mapping[str, str] | None = None,
) -> tuple[float, dict[str, str], int]:
    """Mean ask score after the surfacing rule; per-topic status; number of silent gaps."""
    topics = GAP_TOPIC if topics is None else topics
    items = {i["topic"]: i for i in gap.get("items", [])}
    status: dict[str, str] = {}
    final: list[float] = []
    silent = 0
    for topic, s in sorted(scores.items()):
        if s >= SHORTFALL:
            status[topic] = "met"
            final.append(s)
            continue
        item = items.get(topics.get(topic, ""))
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


# ------------------------------------------------------------------------------ fidelity v2

#: scenario typologies whose streets are organic (judge v2)
ORGANIC_TYPOLOGIES = ("medieval_organic", "informal_upgrade")


def judge_asks(
    asks: Mapping[str, Any],
    intent: Mapping[str, Any] | None = None,
) -> list[Ask]:
    """Ground-truth asks -> the generator's measured-form asks (deterministic order).

    Targets the intent derived from data for a cue (courtyard presence from the typology
    profile, tree cover) are used when the intent is given; otherwise the ask is scored on the
    form alone. ``height`` may carry ``min`` ("20 to 30 storeys"); ``fine_grain`` (narrow lanes)
    asks for small blocks; ``uses_shares`` is an asked floor-area mix."""

    def pvalue(group: str, name: str) -> float | None:
        node = ((intent or {}).get(group) or {}).get(name)
        v = node.get("value") if isinstance(node, dict) else None
        return float(v) if isinstance(v, int | float) and v > 0 else None

    out: list[Ask] = []
    h = asks.get("height")
    if h:
        if h["kind"] == "storeys":
            out.append(
                Ask(
                    "height",
                    "storeys",
                    "floors_max",
                    float(h["value"]),
                    why=f"up to {h['value']} storeys",
                )
            )
            if h.get("min"):
                out.append(
                    Ask(
                        "height_min",
                        "at_least",
                        "floors_max",
                        float(h["min"]),
                        why=f"at least {h['min']} storeys",
                    )
                )
        elif h["value"] in ("high", "low"):
            out.append(
                Ask(
                    "height_level",
                    h["value"],
                    "height_max_m",
                    quantile=Q_HIGH if h["value"] == "high" else Q_LOW,
                    why=f"{h['value']}-rise",
                )
            )
        else:
            out.append(Ask("height_level", "typical", "height_mean_m", why="mid-rise"))
    d = asks.get("density")
    if d:
        if d["kind"] == "fsi":
            out.append(Ask("density", "fsi", "fsi", float(d["value"]), why=f"FSI {d['value']}"))
        elif d["value"] in ("high", "low"):
            out.append(
                Ask(
                    "density",
                    d["value"],
                    "fsi",
                    quantile=Q_HIGH if d["value"] == "high" else Q_LOW,
                    why=f"{d['value']} density",
                )
            )
        else:
            out.append(Ask("density", "typical", "fsi", why="moderate density"))
    o = asks.get("open_space")
    if o:
        if o["kind"] == "share":
            out.append(
                Ask(
                    "open_space",
                    "share",
                    "open_share",
                    float(o["value"]),
                    why=f"{float(o['value']):.0%} open space",
                )
            )
        elif o["kind"] == "central_park":
            out.append(
                Ask(
                    "open_space",
                    "central_park",
                    "open_share",
                    quantile=CUE_QUANTILE["central-park"],
                    why="central park",
                )
            )
        else:
            out.append(
                Ask("open_space", "high", "open_share", quantile=CUE_QUANTILE["green"], why="green")
            )
    if asks.get("trees"):
        target = pvalue("open_space", "tree_cover_target")
        if target:
            out.append(Ask("trees", "share", "tree_cover", target, why="trees"))
    c = asks.get("cars")
    if c == "none":
        out.append(
            Ask(
                "cars",
                "car_free",
                PEDESTRIAN,
                quantile=CUE_QUANTILE["car-free"],
                scope="global",
                why="car-free",
            )
        )
    elif c == "limited":
        out.append(
            Ask(
                "cars",
                "high",
                PEDESTRIAN,
                quantile=CUE_QUANTILE["pedestrian"],
                scope="global",
                why="limited cars",
            )
        )
    elif c == "full":
        out.append(
            Ask("cars", "low", PEDESTRIAN, quantile=0.5, scope="global", why="full car access")
        )
    t = asks.get("typology")
    organic = t in ORGANIC_TYPOLOGIES and not asks.get("also_grid")
    if organic:
        out.append(
            Ask(
                "street_pattern",
                "high",
                "orientation_entropy",
                quantile=CUE_QUANTILE["organic"],
                scope="global",
                why="organic streets",
            )
        )
    if organic or asks.get("fine_grain"):  # narrow lanes, alleys: small blocks
        out.append(
            Ask(
                "grain",
                "low",
                "block_area_m2",
                quantile=CUE_QUANTILE["fine-grain"],
                scope="global",
                why="fine grain",
            )
        )
    if not organic and (t == "grid" or asks.get("also_grid")):
        out.append(
            Ask(
                "street_pattern",
                "low",
                "orientation_entropy",
                quantile=CUE_QUANTILE["grid"],
                scope="global",
                why="grid",
            )
        )
    if t == "towers":
        out.append(Ask("typology", "towers", "tower_share", why="towers"))
    elif t in ("courtyard", "perimeter_block"):
        out.append(
            Ask(
                "courtyards",
                "courtyards",
                "court_blocks",
                pvalue("blocks", "courtyard_presence"),
                why="courtyards",
            )
        )
    elif t == "garden_city":
        out.append(Ask("coverage", "low", "coverage", quantile=Q_LOW, why="garden city"))
    shares = asks.get("uses_shares")
    if isinstance(shares, Mapping) and shares:
        out.append(
            Ask("uses", "uses", shares={k: float(v) for k, v in shares.items()}, why="use mix")
        )
    return out


def score_asks_v2(
    asks: Sequence[Ask], form: Mapping[str, Any], reference: Reference | None
) -> tuple[dict[str, float], list[dict[str, Any]]]:
    """Per-topic score (mean of that topic's measured asks) and every ask's record."""
    records = []
    for a in asks:
        if a.kind == "at_least":  # a storeys floor ("20 to 30 storeys"): the tallest reaches it
            r = {**a.to_json(), "measured": round(float(form["floors_max"]), 4)}
            r["score"] = round(clamp(float(form["floors_max"]) / float(a.target or 1.0)), 4)
        else:
            r = score_ask(a, form, reference)
        records.append(r)
    by_topic: dict[str, list[float]] = {}
    for r in records:
        if r["score"] is not None:
            by_topic.setdefault(r["topic"], []).append(float(r["score"]))
    return {k: statistics.fmean(v) for k, v in sorted(by_topic.items())}, records


def typology_distribution(
    places: Sequence[Place], keys: set[str], measure: str
) -> Distribution | None:
    """One measure over the real places of the matching typology (None under ``MIN_PLACES``)."""
    obs = [
        (p.values[measure][0], p.values[measure][1], p.key)
        for p in sorted(places, key=lambda p: p.key)
        if p.key in keys and measure in p.values and p.values[measure][1] > 0
    ]
    if len(obs) < MIN_PLACES:
        return None
    return Distribution(
        measure,
        tuple(v for v, _, _ in obs),
        tuple(w for _, w, _ in obs),
        "global",
        "matching typology",
        tuple(k for _, _, k in obs),
    )


def realism_typicality(
    form: Mapping[str, Any],
    reference: Reference,
    typology_keys: set[str],
) -> tuple[float | None, dict[str, Any]]:
    """Mean typicality of the measured form among real places of the matching typology (when
    >= ``MIN_PLACES`` are measured), else among places comparable to the site."""
    parts: dict[str, Any] = {}
    for m in REALISM_MEASURES:
        dist = typology_distribution(reference.places, typology_keys, m)
        scope = "typology"
        if dist is None:
            dist = reference.distribution(m)
            scope = dist.level if dist is not None else ""
        if dist is None:
            continue
        parts[m] = {
            "typicality": r3(dist.typicality(float(form[m]))),
            "scope": scope,
            "n": dist.n,
        }
    vals = [float(v["typicality"]) for v in parts.values()]
    return (statistics.fmean(vals) if vals else None), parts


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
    #: judge v2: real places (``pingala_generator.scoring.reference``); None = v1 fidelity only
    places: tuple[Place, ...] | None = None

    def judge(
        self,
        variant: Mapping[str, Any],
        form_vec: Sequence[float],
        gap: Mapping[str, Any],
        site: Mapping[str, Any],
        intent: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        report = variant["constraint_report"]
        violation = 0.0
        for v in report["violations"]:
            limit = abs(float(v["limit"])) or 1.0
            violation += 1.0 + abs(float(v["actual"]) - float(v["limit"])) / limit
        compliance = 1.0 if report["passed"] else clamp(1 - violation / 5)
        unchecked = sum(int(u.get("rule_count", 1)) for u in report.get("unchecked") or [])
        got = delivered(variant, form_vec)
        form: dict[str, Any] | None = None
        ask_records: list[dict[str, Any]] = []
        typicality: float | None = None
        typicality_parts: dict[str, Any] = {}
        places = self.places or self.reference.places
        if places:
            ref = locate(places, site)
            form = measure_form(variant)
            per_ask, ask_records = score_asks_v2(judge_asks(self.asks, intent), form, ref)
            fid, status, silent = fidelity(per_ask, gap, GAP_TOPIC_V2)
            keys = set(self.reference.archetype_keys(self.archetype))
            typicality, typicality_parts = realism_typicality(form, ref, keys)
        else:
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
        realism_nn, nearest = self.reference.score(form_vec, self.archetype, self.city)
        realism_parts = [x for x in (realism_nn, typicality) if x is not None and not math.isnan(x)]
        realism = statistics.fmean(realism_parts) if realism_parts else float("nan")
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
        out: dict[str, Any] = {
            "judge_version": JUDGE_VERSION,
            "compliance": r3(compliance),
            "passed": bool(report["passed"]),
            "violations": len(report["violations"]),
            "unchecked": unchecked,
            "unchecked_penalty": r3(min(UNCHECKED_CAP, UNCHECKED_STEP * unchecked)),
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
            "realism_nn": None if math.isnan(realism_nn) else r3(realism_nn),
            "liveability": r3(live),
            "breathability": None if breath is None else r3(breath),
            "delivered": {k: r3(v) for k, v in got.items()},
        }
        if form is not None:
            out["fidelity_method"] = "measured-form-v2"
            out["asks"] = ask_records
            out["realism_typicality"] = None if typicality is None else r3(typicality)
            out["realism_parts"] = typicality_parts
            out["form"] = {k: (r3(v) if isinstance(v, float) else v) for k, v in form.items()}
        else:
            out["fidelity_method"] = "delivered-v1"
        return out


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
    value *= 1.0 - float(result.get("unchecked_penalty") or 0.0)  # v2: mild, reported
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
    "judge_asks",
    "realism_typicality",
    "score_asks_v2",
    "total",
]
