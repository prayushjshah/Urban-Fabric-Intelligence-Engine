"""Brief signals: the structured reading of a natural-language brief.

``BriefSignals`` is the contract between the language model and the deterministic intent builder.
The local Gemma model fills it (``local_llm.py``); ``read_brief_rules`` fills it without a model and
also produces weak labels for fine-tuning data (``ml/intent``).
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

Level = Literal["low", "medium", "high"]


class BriefSignals(BaseModel):
    """Everything the intent builder needs from the brief. ``None`` means "not said"."""

    style_keywords: list[str] = Field(
        default_factory=list, description="Character words, e.g. medieval, grid"
    )
    precedent_places: list[str] = Field(
        default_factory=list, description="Named cities/districts to emulate"
    )
    car_access: Literal["none", "limited", "full"] | None = None
    through_traffic: bool | None = Field(
        default=None, description="Brief asks to carry car traffic"
    )
    pedestrian_priority: bool | None = None
    cycling: bool | None = None
    transit: bool | None = None
    density: Level | None = None
    height: Level | None = None
    storeys_max: int | None = Field(default=None, ge=1, le=100)
    fsi_target: float | None = Field(default=None, gt=0, le=10)
    open_space_share: float | None = Field(default=None, ge=0, le=1)
    green: bool | None = None
    modern_twist: bool | None = None
    uses: list[Literal["residential", "commercial", "civic", "mixed", "industrial"]] = Field(
        default_factory=list
    )
    attractors: list[Literal["plaza", "landmark", "transit", "water", "view_axis"]] = Field(
        default_factory=list
    )
    arcades: bool | None = None
    courtyards: bool | None = None
    language: str = "en"
    notes: list[str] = Field(
        default_factory=list, description="Assumptions or ambiguities, plain language"
    )


STYLE_WORDS = [
    "medieval",
    "organic",
    "grid",
    "perimeter-block",
    "courtyard",
    "garden-city",
    "modernist",
    "high-rise",
    "low-rise",
    "mid-rise",
    "fine-grain",
    "narrow-lanes",
    "boulevard",
    "waterfront",
    "market",
    "bazaar",
    "hill-town",
    "canal",
    "colonial",
    "chawl",
    "pol",
    "wada",
    "peth",
    "haveli",
    "medina",
    "souk",
    "hutong",
    "machiya",
    "shophouse",
    "superblock",
    "planned",
    "plazas",
    "squares",
    "arcade",
    "laneways",
]
_SYNONYMS = {
    "old town": "medieval",
    "historic core": "medieval",
    "winding": "organic",
    "irregular": "organic",
    "european": "medieval",
    "haussmann": "perimeter-block",
    "blocks": "perimeter-block",
    "checkerboard": "grid",
    "orthogonal": "grid",
    "garden city": "garden-city",
    "towers": "high-rise",
    "skyscraper": "high-rise",
    "piazza": "plazas",
    "plaza": "plazas",
    "square": "squares",
    "lanes": "narrow-lanes",
    "alleys": "narrow-lanes",
    "bazar": "bazaar",
    "courtyards": "courtyard",
    "colonnade": "arcade",
    "arcades": "arcade",
    "riverfront": "waterfront",
    "seafront": "waterfront",
    "lake": "waterfront",
}
_WORD_NUMBERS = {
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
}


def _has(t: str, *patterns: str) -> bool:
    return any(re.search(p, t) for p in patterns)


def read_brief_rules(text: str) -> BriefSignals:
    """Deterministic, conservative reading of a brief (fallback and weak labeller)."""
    t = " " + re.sub(r"\s+", " ", text.lower()) + " "
    s = BriefSignals()
    found: list[str] = []
    for phrase, style in _SYNONYMS.items():
        if phrase in t and style not in found:
            found.append(style)
    for word in STYLE_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", t) and word not in found:
            found.append(word)
    s.style_keywords = found

    places = re.findall(r"\blike ([A-Z][\w'\-]+(?: [A-Z][\w'\-]+)?)", text)
    s.precedent_places = sorted(set(places))

    if _has(t, r"car[- ]free", r"no cars", r"without cars"):
        s.car_access, s.pedestrian_priority = "none", True
    elif _has(
        t,
        r"(support|supports|allow|allows|carry|carries|handle|handles|with) (car )?traffic",
        r"car traffic",
        r"cars? (can|should|must) (move|drive|reach)",
        r"vehicular",
    ):
        s.car_access, s.through_traffic = "full", True
    elif _has(t, r"fewer cars", r"limited cars", r"calm(ed)? traffic"):
        s.car_access = "limited"
    if _has(t, r"walkable", r"pedestrian", r"people[- ]first", r"strollable"):
        s.pedestrian_priority = True
    if _has(t, r"cycl", r"bike"):
        s.cycling = True
    if _has(t, r"metro", r"transit", r"railway station", r"\bbrt\b", r"bus station", r"\btod\b"):
        s.transit = True
        s.attractors.append("transit")

    if _has(t, r"\bdense\b", r"high[- ]density", r"compact", r"intense"):
        s.density = "high"
    elif _has(t, r"low[- ]density", r"spacious", r"sparse"):
        s.density = "low"
    if _has(t, r"high[- ]rise", r"\btall\b", r"towers?", r"skyscraper"):
        s.height = "high"
    elif _has(t, r"low[- ]rise", r"low buildings", r"village"):
        s.height = "low"
    elif _has(t, r"mid[- ]rise"):
        s.height = "medium"

    m = re.search(
        r"(\d{1,2}|"
        + "|".join(_WORD_NUMBERS)
        + r")[- ]?(stor(e)?y|stor(e)?ys|storeys|stories|floors?)",
        t,
    )
    if m:
        raw = m.group(1)
        s.storeys_max = int(raw) if raw.isdigit() else _WORD_NUMBERS[raw]
    m = re.search(r"\b(fsi|far)\s*(of\s*)?(\d+(?:\.\d+)?)", t)
    if m:
        s.fsi_target = float(m.group(3))
    m = re.search(r"(\d{1,2})\s*%\s*(green|open|park)", t)
    if m:
        s.open_space_share = int(m.group(1)) / 100
    if _has(t, r"\bgreen\b", r"parks?", r"trees", r"garden"):
        s.green = True
    if _has(t, r"modern twist", r"contemporary", r"\bmodern\b"):
        s.modern_twist = True

    for use, patterns in (
        ("residential", (r"housing", r"homes", r"residential", r"apartments")),
        ("commercial", (r"offices?", r"commercial", r"retail", r"shops")),
        ("civic", (r"school", r"library", r"civic", r"community")),
        ("mixed", (r"mixed[- ]use",)),
    ):
        if _has(t, *patterns):
            s.uses.append(use)  # type: ignore[arg-type]
    if _has(t, r"plaza", r"piazza", r"square", r"central space", r"market"):
        s.attractors.append("plaza")
    if _has(t, r"waterfront", r"riverfront", r"seafront", r"\blake\b", r"\bcreek\b"):
        s.attractors.append("water")
    if _has(t, r"landmark", r"temple", r"church", r"mosque", r"tower as"):
        s.attractors.append("landmark")
    if _has(t, r"view (axis|corridor)", r"vista"):
        s.attractors.append("view_axis")
    s.attractors = list(dict.fromkeys(s.attractors))
    if _has(t, r"arcade", r"colonnade"):
        s.arcades = True
    if _has(t, r"courtyard"):
        s.courtyards = True

    if not text.strip():
        s.notes.append("The brief was empty, so balanced defaults were used.")
    elif not (s.style_keywords or s.precedent_places):
        s.notes.append(
            "The brief doesn't name a character or place, so the closest library matches set the feel."
        )
    return s
