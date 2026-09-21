"""Brief signals: the structured reading of a natural-language brief (UPS ``BriefSignals``).

``BriefSignals`` is generated from ``packages/schema`` (RFC-0003): it is the contract between the
brief reader (Gemini, ``gemini_llm.py``; paused local Gemma, ``local_llm.py``) and the
deterministic intent builder. "Not said" is written by **omitting** a field, never as ``null``.
``read_brief_rules`` fills it without a model and also produces weak labels for fine-tuning data
(``ml/intent``). ``reading`` wraps signals into a UPS ``BriefReading`` for storage, dropping
free-text fields from restricted readings (RFC-0003 section 2b).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Literal

from pingala_schema.models import BriefSignals

__all__ = [
    "DESIGN_CUES",
    "FREE_TEXT_FIELDS",
    "LIST_FIELDS",
    "BriefSignals",
    "Confidentiality",
    "SignalView",
    "is_restricted",
    "make_signals",
    "merge_signals",
    "normalise_signals",
    "read_brief_rules",
    "reading",
    "signal_values",
]

Confidentiality = Literal["standard", "restricted"]

#: BriefSignals fields that are lists ("not said" = omitted; an empty list is never written).
LIST_FIELDS = frozenset(
    name for name, field in BriefSignals.model_fields.items() if "list[" in str(field.annotation)
)
#: Free-text fields that may quote or paraphrase the brief: never stored for restricted briefs.
#: Any future field of that kind must be added here and to the schema rule (RFC-0003 section 2b).
FREE_TEXT_FIELDS = ("notes",)


def _said(value: Any) -> bool:
    return value is not None and value != []


def make_signals(**values: Any) -> BriefSignals:
    """Build a ``BriefSignals`` leaving out every field that was not said (``None`` or ``[]``)."""
    return BriefSignals.model_validate({k: v for k, v in values.items() if _said(v)})


def normalise_signals(signals: BriefSignals) -> BriefSignals:
    """Drop ``null`` and empty-list fields a model returned ("not said" = omitted)."""
    return make_signals(**signal_values(signals))


def signal_values(signals: BriefSignals) -> dict[str, Any]:
    """Plain JSON values of the fields that were said (enums as strings)."""
    values: dict[str, Any] = signals.model_dump(mode="json", exclude_none=True)
    return values


class SignalView:
    """Read-only plain-value view for the builder: enum values as strings, unsaid lists as ``[]``
    and other unsaid fields as ``None``."""

    def __init__(self, signals: BriefSignals) -> None:
        self._values = signal_values(signals)

    def __getattr__(self, name: str) -> Any:
        if name not in BriefSignals.model_fields:
            raise AttributeError(name)
        return self._values.get(name, [] if name in LIST_FIELDS else None)


def merge_signals(primary: BriefSignals, fallback: BriefSignals) -> tuple[BriefSignals, list[str]]:
    """Model reading first; the deterministic reader only fills fields the model left empty.

    Returns the merged signals and the fields the rule reader filled (``filled_by_rules``).
    Notes are combined (model first).
    """
    first, second = signal_values(primary), signal_values(fallback)
    merged = dict(first)
    filled: list[str] = []
    for name in BriefSignals.model_fields:
        if name not in first and name in second:
            merged[name] = second[name]
            filled.append(name)
    notes = list(dict.fromkeys([*first.get("notes", []), *second.get("notes", [])]))
    if notes:
        merged["notes"] = notes
    # The rule reader's design cues (e.g. "central-park", "tree-lined") are kept next to the
    # model's own keywords so the same brief moves the same parameters with or without the model.
    cues = [k for k in second.get("style_keywords", []) if k in DESIGN_CUES]
    if "style_keywords" in first and cues:
        merged["style_keywords"] = list(dict.fromkeys([*first["style_keywords"], *cues]))
    return BriefSignals.model_validate(merged), filled


def is_restricted(row: dict[str, Any]) -> bool:
    """True when a stored Brief, BriefReading, DesignIntent or dataset row is restricted at any
    level (its own ``confidentiality`` or its reading's). Such rows are never used for training
    or evaluation (RFC-0003 section 2b)."""
    nested = row.get("reading") or row.get("brief_reading")
    levels = [row.get("confidentiality")]
    if isinstance(nested, dict):
        levels.append(nested.get("confidentiality"))
    return "restricted" in levels


def reading(
    brief_id: str,
    signals: BriefSignals,
    reader: str,
    *,
    filled_by_rules: list[str] | tuple[str, ...] = (),
    confidentiality: Confidentiality = "standard",
    read_at: datetime | None = None,
) -> dict[str, Any]:
    """A UPS ``BriefReading`` (JSON). Restricted readings omit free-text fields."""
    values = signal_values(signals)
    if confidentiality == "restricted":
        for name in FREE_TEXT_FIELDS:
            values.pop(name, None)
    out: dict[str, Any] = {
        "brief_id": brief_id,
        "signals": values,
        "reader": reader,
        "read_at": (read_at or datetime.now(UTC)).isoformat().replace("+00:00", "Z"),
        "confidentiality": confidentiality,
    }
    filled = [f for f in dict.fromkeys(filled_by_rules) if f in values]
    if filled:
        out["filled_by_rules"] = filled
    return out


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


#: Design cues the rule reader writes as style keywords (BriefSignals has no field for them yet):
#: each moves specific intent parameters in the builder.
DESIGN_CUES: dict[str, tuple[str, ...]] = {
    "central-park": (
        r"\b(big|large|central|grand|huge|generous|main) (central |green )?park\b",
        r"\bcentral (green|park|lawn|garden)\b",
        r"\bpark (at|in) the (centre|center|heart|middle)\b",
    ),
    "tree-lined": (
        r"\b(lots|plenty|loads) of trees\b",
        r"\bmany trees\b",
        r"\btree[- ]lined\b",
        r"\bleafy\b",
        r"\burban forest\b",
        r"\btree canopy\b",
    ),
    "shaded": (r"\bshaded\b", r"\bshady\b", r"\bshade\b"),
    "grid": (r"\bstrict(ly)? (on a )?grid\b", r"\bgrid(ded)?\b", r"\bgridiron\b"),
}


def _has(t: str, *patterns: str) -> bool:
    return any(re.search(p, t) for p in patterns)


def read_brief_rules(text: str) -> BriefSignals:
    """Deterministic, conservative reading of a brief (fallback and weak labeller)."""
    t = " " + re.sub(r"\s+", " ", text.lower()) + " "
    s: dict[str, Any] = {}
    found: list[str] = []
    for phrase, style in _SYNONYMS.items():
        if phrase in t and style not in found:
            found.append(style)
    for word in STYLE_WORDS:
        if re.search(rf"\b{re.escape(word)}s?\b", t) and word not in found:  # plurals too
            found.append(word)
    for cue, patterns in DESIGN_CUES.items():
        if cue not in found and _has(t, *patterns):
            found.append(cue)
    s["style_keywords"] = found

    places = re.findall(r"\blike ([A-Z][\w'\-]+(?: [A-Z][\w'\-]+)?)", text)
    s["precedent_places"] = sorted(set(places))

    if _has(
        t,
        r"car[- ]free",
        r"no cars",
        r"without cars",
        r"pedestrian[- ]only",
        r"traffic[- ]free",
        r"no (motor )?vehicles",
    ):
        s["car_access"], s["pedestrian_priority"] = "none", True
    elif _has(
        t,
        r"(support|supports|allow|allows|carry|carries|handle|handles|with) (car )?traffic",
        r"car traffic",
        r"cars? (can|should|must) (move|drive|reach)",
        r"vehicular",
    ):
        s["car_access"], s["through_traffic"] = "full", True
    elif _has(t, r"fewer cars", r"limited cars", r"calm(ed)? traffic"):
        s["car_access"] = "limited"
    if _has(t, r"walkable", r"pedestrian", r"people[- ]first", r"strollable"):
        s["pedestrian_priority"] = True
    if _has(t, r"cycl", r"bike"):
        s["cycling"] = True
    attractors: list[str] = []
    if _has(t, r"metro", r"transit", r"railway station", r"\bbrt\b", r"bus station", r"\btod\b"):
        s["transit"] = True
        attractors.append("transit")

    if _has(t, r"\bdense\b", r"high[- ]density", r"compact", r"intense"):
        s["density"] = "high"
    elif _has(t, r"low[- ]density", r"spacious", r"sparse"):
        s["density"] = "low"
    if _has(t, r"high[- ]rise", r"\btall\b", r"towers?", r"skyscraper"):
        s["height"] = "high"
    elif _has(t, r"low[- ]rise", r"low buildings", r"village"):
        s["height"] = "low"
    elif _has(t, r"mid[- ]rise"):
        s["height"] = "medium"

    m = re.search(
        r"(\d{1,2}|"
        + "|".join(_WORD_NUMBERS)
        + r")[- ]?(stor(e)?y|stor(e)?ys|storeys|stories|floors?)",
        t,
    )
    if m:
        raw = m.group(1)
        storeys = int(raw) if raw.isdigit() else _WORD_NUMBERS[raw]
        if 1 <= storeys <= 100:
            s["storeys_max"] = storeys
    m = re.search(r"\b(fsi|far)\s*(of\s*)?(\d+(?:\.\d+)?)", t)
    if m and 0 < float(m.group(3)) <= 10:
        s["fsi_target"] = float(m.group(3))
    m = re.search(r"(\d{1,2})\s*%\s*(green|open|park)", t)
    if m:
        s["open_space_share"] = int(m.group(1)) / 100
    if _has(t, r"\bgreen\b", r"parks?", r"trees", r"garden"):
        s["green"] = True
    if _has(t, r"modern twist", r"contemporary", r"\bmodern\b"):
        s["modern_twist"] = True

    uses: list[str] = []
    for use, patterns in (
        ("residential", (r"housing", r"homes", r"residential", r"apartments")),
        ("commercial", (r"offices?", r"commercial", r"retail", r"shops", r"\bmarkets?\b")),
        ("civic", (r"school", r"library", r"civic", r"community")),
        ("mixed", (r"mixed[- ]use",)),
    ):
        if _has(t, *patterns):
            uses.append(use)
    s["uses"] = uses
    if _has(t, r"plaza", r"piazza", r"square", r"central space", r"market"):
        attractors.append("plaza")
    if _has(t, r"waterfront", r"riverfront", r"seafront", r"\blake\b", r"\bcreek\b"):
        attractors.append("water")
    if _has(t, r"landmark", r"temple", r"church", r"mosque", r"tower as"):
        attractors.append("landmark")
    if _has(t, r"view (axis|corridor)", r"vista"):
        attractors.append("view_axis")
    s["attractors"] = list(dict.fromkeys(attractors))
    if _has(t, r"arcade", r"colonnade"):
        s["arcades"] = True
    if _has(t, r"courtyard"):
        s["courtyards"] = True

    if not text.strip():
        s["notes"] = ["The brief was empty, so balanced defaults were used."]
    elif not (found or places):
        s["notes"] = [
            "The brief doesn't name a character or place, so the closest library matches set the feel."
        ]
    return make_signals(**s)
