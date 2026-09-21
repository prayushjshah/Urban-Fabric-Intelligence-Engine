"""Rule-based, explainable block and plot typology labels.

Each block typology is a list of soft conditions on measured block features. A condition's
membership ramps linearly from 0 to 1 between two documented thresholds (``lo`` -> ``hi`` for
"at least", reversed for "at most"); the typology's score is the weighted mean of its memberships,
multiplied by ``REQUIRED_PENALTY`` when a required condition's membership is below
``REQUIRED_MIN``. The label is the best-scoring typology; below ``MIXED_MAX_SCORE`` the block is
``mixed`` (the best candidate is kept as ``typology_secondary``). Every label carries the reasons
(the conditions and measured values) and a confidence.

Confidence = best score x margin factor (0.5 + 0.5 x min(1, (best - second) / 0.2)) x data factor
(0.8 + 0.2 x share of footprint area whose height is measured, not estimated).

Plot labels come from plot evidence (party walls per side, height, coverage, building shape,
courtyard) with the block label as context; see :func:`classify_plot`.

Thresholds are first-pass values from the urban-morphology literature (e.g. Berghauser Pont &
Haupt's Spacematrix ranges; Conzen's plot/building distinction) checked against named reference
areas in the collected data (Barcelona Eixample, London terraces, Toa Payoh, Chandigarh, Beijing
hutongs, Varanasi galis). They are data, not law: change them here and rebuild.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

TYPOLOGIES: Final = (
    "closed_perimeter_block",
    "open_perimeter_block",
    "terrace_row",
    "detached_pavilion",
    "semi_detached",
    "courtyard_house",
    "tower_in_park",
    "slab",
    "point_block_on_podium",
    "informal_organic",
    "mixed",
    "open_or_undeveloped",
)
LABELS: Final[dict[str, str]] = {
    "closed_perimeter_block": "closed perimeter block",
    "open_perimeter_block": "open perimeter block",
    "terrace_row": "terrace / row",
    "detached_pavilion": "detached / pavilion",
    "semi_detached": "semi-detached",
    "courtyard_house": "courtyard house",
    "tower_in_park": "tower in park",
    "slab": "slab",
    "point_block_on_podium": "point block on podium",
    "informal_organic": "informal / organic fine grain",
    "mixed": "mixed",
    "open_or_undeveloped": "open / undeveloped",
}
#: words that name a typology in free text (query)
TYPOLOGY_WORDS: Final[dict[str, tuple[str, ...]]] = {
    "closed_perimeter_block": (
        "perimeter",
        "perimeter block",
        "closed block",
        "eixample",
        "courtyard block",
    ),
    "open_perimeter_block": ("open block", "open perimeter", "open perimeter block"),
    "terrace_row": (
        "terrace",
        "terraces",
        "terraced",
        "row house",
        "row houses",
        "rowhouse",
        "townhouse",
        "townhouses",
        "brownstone",
        "shophouse",
        "shophouses",
        "chawl",
    ),
    "detached_pavilion": (
        "detached",
        "villa",
        "villas",
        "bungalow",
        "bungalows",
        "pavilion",
        "plotted",
        "suburban",
    ),
    "semi_detached": ("semi detached", "semi-detached", "duplex", "twin house"),
    "courtyard_house": (
        "courtyard house",
        "courtyard houses",
        "haveli",
        "hutong",
        "siheyuan",
        "riad",
        "pol",
        "pols",
        "wada",
    ),
    "tower_in_park": ("tower", "towers", "tower in park", "high rise", "high-rise"),
    "slab": ("slab", "slabs", "zeilenbau", "housing estate", "estate"),
    "point_block_on_podium": ("podium", "point block", "podium tower"),
    "informal_organic": (
        "informal",
        "organic",
        "slum",
        "basti",
        "kampung",
        "gali",
        "galis",
        "medina",
        "fine grain",
        "fine-grain",
    ),
    "mixed": ("mixed", "mixed typology"),
}

MIXED_MAX_SCORE: Final = 0.5
REQUIRED_MIN: Final = 0.2
REQUIRED_PENALTY: Final = 0.3
UNDEVELOPED_MAX_COVERAGE: Final = 0.03
#: grain by median footprint (m2): fine <= 150 < medium <= 600 < coarse
GRAIN_FINE_M2: Final = 150.0
GRAIN_MEDIUM_M2: Final = 600.0


def grain(footprint_median_m2: float | None) -> str | None:
    if footprint_median_m2 is None:
        return None
    if footprint_median_m2 <= GRAIN_FINE_M2:
        return "fine"
    return "medium" if footprint_median_m2 <= GRAIN_MEDIUM_M2 else "coarse"


@dataclass(frozen=True)
class Cond:
    feature: str
    op: str  # ">=" or "<="
    lo: float
    hi: float
    weight: float = 1.0
    required: bool = False

    def membership(self, value: float | None) -> float | None:
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return None
        if self.op == ">=":
            if value <= self.lo:
                return 0.0
            if value >= self.hi:
                return 1.0
            return (value - self.lo) / (self.hi - self.lo)
        # "<=": full membership at or below lo, none at or above hi
        if value <= self.lo:
            return 1.0
        if value >= self.hi:
            return 0.0
        return (self.hi - value) / (self.hi - self.lo)

    def text(self, value: float | None) -> str:
        v = "n/a" if value is None else f"{value:.3g}"
        bound = self.hi if self.op == ">=" else self.lo
        return f"{self.feature}={v}{self.op}{bound:g}"


#: typology -> conditions on block features (feature names are block row columns)
BLOCK_RULES: Final[dict[str, tuple[Cond, ...]]] = {
    "closed_perimeter_block": (
        Cond("frontage_continuity", ">=", 0.6, 0.8, 2.0, True),
        Cond("sides_walled", ">=", 2.0, 3.0, 1.0),
        Cond("coverage", ">=", 0.25, 0.4),
        Cond("edge_building_share", ">=", 0.55, 0.75),
        Cond("interior_open_share", ">=", 0.02, 0.08, 0.5),
        Cond("height_median_m", ">=", 6.0, 10.0),
        Cond("footprint_median_m2", ">=", 40.0, 80.0),
        Cond("area_m2", ">=", 1200.0, 3500.0),
    ),
    "open_perimeter_block": (
        Cond("frontage_continuity", ">=", 0.3, 0.45, 1.0, True),
        Cond("frontage_continuity", "<=", 0.72, 0.85, 1.0, True),
        Cond("edge_building_share", ">=", 0.45, 0.65, 1.5),
        Cond("coverage", ">=", 0.18, 0.28),
        Cond("coverage", "<=", 0.5, 0.62),
        Cond("height_median_m", ">=", 7.0, 11.0),
        Cond("gap_median_m", ">=", 2.0, 6.0),
        Cond("footprint_median_m2", ">=", 60.0, 150.0, 1.5),
        Cond("area_m2", ">=", 2000.0, 4000.0),
    ),
    "terrace_row": (
        Cond("party_wall_2_share", ">=", 0.3, 0.55, 2.0, True),
        Cond("footprint_median_m2", "<=", 180.0, 320.0, 1.5),
        Cond("footprint_median_m2", ">=", 25.0, 50.0),
        Cond("height_median_m", "<=", 14.0, 20.0),
        Cond("frontage_built_share_10m", ">=", 0.45, 0.7),
        # rows along one or two street sides; walled on 3-4 sides it is a (fine-grain) perimeter
        Cond("sides_walled", "<=", 2.0, 3.5, 1.5),
    ),
    "semi_detached": (
        Cond("party_wall_1_share", ">=", 0.3, 0.5, 2.0, True),
        Cond("party_wall_2_share", "<=", 0.2, 0.4),
        Cond("footprint_median_m2", "<=", 200.0, 350.0),
        Cond("footprint_median_m2", ">=", 40.0, 70.0, 1.5),
        Cond("height_median_m", "<=", 11.0, 15.0),
        Cond("coverage", "<=", 0.45, 0.6),
    ),
    "detached_pavilion": (
        Cond("party_wall_share", "<=", 0.2, 0.45, 2.0, True),
        Cond("gap_median_m", ">=", 1.5, 4.0, 1.5),
        Cond("coverage", "<=", 0.4, 0.6),
        Cond("height_median_m", "<=", 22.0, 30.0),
        Cond("frontage_continuity", "<=", 0.4, 0.65),
    ),
    "courtyard_house": (
        Cond("courtyards_per_ha", ">=", 3.0, 8.0, 2.0, True),
        Cond("height_median_m", "<=", 9.0, 13.0),
        Cond("coverage", ">=", 0.3, 0.5),
        Cond("footprint_median_m2", "<=", 300.0, 600.0),
    ),
    "tower_in_park": (
        Cond("height_median_m", ">=", 22.0, 35.0, 2.0, True),
        Cond("coverage", "<=", 0.25, 0.4),
        Cond("frontage_continuity", "<=", 0.3, 0.55),
        Cond("gap_median_m", ">=", 6.0, 15.0),
    ),
    "slab": (
        Cond("slab_share", ">=", 0.3, 0.6, 2.0, True),
        Cond("height_median_m", ">=", 8.0, 13.0),
        Cond("coverage", "<=", 0.35, 0.55),
        Cond("frontage_continuity", "<=", 0.5, 0.7),
        Cond("gap_median_m", ">=", 5.0, 12.0),
    ),
    "point_block_on_podium": (
        Cond("podium_tower", ">=", 0.0, 1.0, 2.0, True),
        Cond("tall_share", ">=", 0.1, 0.3),
        Cond("coverage", ">=", 0.3, 0.5),
        Cond("frontage_continuity", ">=", 0.3, 0.55),
    ),
    "informal_organic": (
        Cond("footprint_median_m2", "<=", 70.0, 130.0, 2.0, True),
        Cond("building_density_per_ha", ">=", 80.0, 160.0),
        Cond("coverage", ">=", 0.3, 0.45),
        Cond("orientation_dispersion", ">=", 0.1, 0.3),
        Cond("height_median_m", "<=", 10.0, 15.0),
        Cond("gap_median_m", "<=", 1.0, 3.0),
    ),
}


def _num(row: Mapping[str, Any], key: str) -> float | None:
    v = row.get(key)
    if v is None or isinstance(v, str):
        return None
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    f = float(v)
    return None if math.isnan(f) else f


def score_block(row: Mapping[str, Any]) -> dict[str, tuple[float, list[str]]]:
    """typology -> (score, reasons) for every rule-based typology."""
    out: dict[str, tuple[float, list[str]]] = {}
    for typ, conds in BLOCK_RULES.items():
        total = weight = 0.0
        penalised = False
        reasons = []
        for c in conds:
            value = _num(row, c.feature)
            m = c.membership(value)
            if m is None:
                if c.required:  # the defining evidence is missing: not applicable
                    penalised = True
                    total, weight = 0.0, 1.0
                    reasons.append(f"{c.feature} unknown")
                    break
                continue  # unknown optional feature: neither for nor against
            total += c.weight * m
            weight += c.weight
            if c.required and m < REQUIRED_MIN:
                penalised = True
            reasons.append(c.text(value))
        score = total / weight if weight else 0.0
        if penalised:
            score *= REQUIRED_PENALTY
        out[typ] = (round(score, 4), reasons)
    return out


@dataclass(frozen=True)
class Label:
    typology: str
    confidence: float
    secondary: str | None
    scores: dict[str, float]
    reasons: str


def classify_block(row: Mapping[str, Any]) -> Label:
    n = _num(row, "building_count") or 0.0
    cov = _num(row, "coverage") or 0.0
    if n == 0 or cov < UNDEVELOPED_MAX_COVERAGE:
        return Label(
            "open_or_undeveloped",
            0.9,
            None,
            {},
            f"building_count={int(n)}; coverage={cov:.3g}<{UNDEVELOPED_MAX_COVERAGE}",
        )
    scored = score_block(row)
    ranked = sorted(scored.items(), key=lambda kv: (-kv[1][0], kv[0]))
    (best, (s1, reasons)), (second, (s2, _)) = ranked[0], ranked[1]
    measured = _num(row, "height_measured_share")
    data_factor = 0.8 + 0.2 * (measured if measured is not None else 0.0)
    margin = 0.5 + 0.5 * min(1.0, max(0.0, s1 - s2) / 0.2)
    scores = {k: v[0] for k, v in ranked[:4]}
    if s1 < MIXED_MAX_SCORE:
        conf = round((1.0 - s1) * 0.8 * data_factor, 3)
        text = f"best {best} {s1:.2f}<{MIXED_MAX_SCORE}; " + "; ".join(reasons)
        return Label("mixed", conf, best, scores, text)
    conf = round(s1 * margin * data_factor, 3)
    return Label(best, conf, second, scores, "; ".join(reasons))


PERIMETER = ("closed_perimeter_block", "open_perimeter_block")
TALL_M: Final = 30.0
SLAB_ELONGATION: Final = 3.0
SLAB_MIN_LENGTH_M: Final = 40.0
ATTACHED_MAX_M: Final = 0.3
FINE_GRAIN_M2: Final = 90.0


def classify_plot(plot: Mapping[str, Any], block_typology: str) -> tuple[str, float, str]:
    """``(typology, confidence, reasons)`` of one plot from its own evidence + block context."""
    n = int(_num(plot, "building_count") or 0)
    if n == 0:
        return "open_or_undeveloped", 0.9, "no building on the plot"
    h = _num(plot, "height_m") or 0.0
    cov = _num(plot, "coverage") or 0.0
    attached = int(_num(plot, "attached_sides") or 0)
    main = _num(plot, "main_building_area_m2") or 0.0
    elong = _num(plot, "main_building_elongation") or 1.0
    length = _num(plot, "main_building_length_m") or 0.0
    court = bool(plot.get("courtyard"))
    reasons = [f"attached_sides={attached}", f"height={h:.3g}m", f"coverage={cov:.2f}"]
    if h >= TALL_M and cov <= 0.35:
        label = "tower_in_park"
    elif h >= TALL_M and block_typology == "point_block_on_podium":
        label = "point_block_on_podium"
    elif elong >= SLAB_ELONGATION and length >= SLAB_MIN_LENGTH_M and h >= 10 and attached == 0:
        label = "slab"
        reasons.append(f"elongation={elong:.2g}, length={length:.3g}m")
    elif court and h <= 10.0 and main <= 600.0 and block_typology not in PERIMETER:
        label = "courtyard_house"
        reasons.append("courtyard")
    elif attached == 2:
        if block_typology in PERIMETER:
            label = block_typology
        elif main <= FINE_GRAIN_M2 and block_typology == "informal_organic":
            label = "informal_organic"
        else:
            label = "terrace_row"
    elif attached == 1:
        if block_typology in (*PERIMETER, "terrace_row", "informal_organic"):
            label = block_typology
        else:
            label = "semi_detached"
    elif block_typology == "informal_organic" and main <= FINE_GRAIN_M2:
        label = "informal_organic"
    elif block_typology == "point_block_on_podium" and h < TALL_M:
        label = "point_block_on_podium"
    else:
        label = "detached_pavilion"
    conf = 0.8 if label == block_typology else 0.6
    if plot.get("plots_inferred"):
        conf *= 0.9
    measured = _num(plot, "height_measured_share")
    conf *= 0.85 + 0.15 * (measured if measured is not None else 0.0)
    return label, round(conf, 3), "; ".join(reasons)
