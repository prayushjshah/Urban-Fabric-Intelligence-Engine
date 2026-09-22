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

    def __init__(self, signals: BriefSignals | SignalView) -> None:
        self._values: dict[str, Any] = (
            dict(signals._values) if isinstance(signals, SignalView) else signal_values(signals)
        )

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
        if values.get("feel"):  # the brief's own feel words are free text (RFC-0018)
            values["feel"] = [{k: v for k, v in f.items() if k != "word"} for f in values["feel"]]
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
    # Barcelona's superilla (plural superilles): a group of blocks with calmed interior streets
    "superill": "superblock",
    "super block": "superblock",
    "super-block": "superblock",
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


# ------------------------------------------------------------------ stated height (RFC-0020)

_METRES = r"(\d{1,4}(?:\.\d+)?)\s*(m\b|metres?\b|meters?\b|mtrs?\b|ft\b|feet\b|foot\b)"
#: a maximum height stated in metres (or feet): "max height 200 m", "height limit of 60 metres",
#: "no taller than 90 m", "up to 120 m tall", "200 m max"
_HEIGHT_MAX_PATTERNS = (
    rf"\b(?:max(?:imum|\.)?|highest|tallest)\s+(?:building\s+)?height\s*(?:of|is|:|=|at|to)?\s*"
    rf"(?:about\s+|around\s+)?{_METRES}",
    rf"\bheights?\s*(?:limit|cap|ceiling|max(?:imum)?)\s*(?:of|is|:|=|at|to)?\s*{_METRES}",
    rf"\b(?:no|not|never)\s+(?:taller|higher)\s+than\s+{_METRES}",
    rf"\b(?:up to|at most|under|below|within)\s+{_METRES}\s*(?:tall|high|in height)\b",
    rf"\btallest\s+(?:building\s+|tower\s+)?(?:of|at|is)?\s*{_METRES}",
    rf"(?<![\d.]){_METRES}\s*(?:max(?:imum)?\s+height|height\s+(?:limit|cap|max(?:imum)?))\b",
    rf"\bheight\s*(?:of|:|=)?\s*(?:up to|at most)\s+{_METRES}",
)


def read_height_max_m(t: str) -> float | None:
    """A maximum building height the lower-cased brief ``t`` states in metres (feet converted);
    ``None`` when it states none (storeys are read separately as ``storeys_max``)."""
    for pattern in _HEIGHT_MAX_PATTERNS:
        m = re.search(pattern, t)
        if not m:
            continue
        value = float(m.group(1))
        if m.group(2).startswith(("ft", "feet", "foot")):
            value *= 0.3048
        if 3.0 <= value <= 1000.0:
            return round(value, 1)
    return None


def stated_height_max(signals: Any, floor_m: float = 3.2) -> tuple[float, str] | None:
    """The brief's stated maximum height ``(metres, phrase)``: metres when stated, else storeys x
    ``floor_m``; the lower of the two when both are stated. ``signals`` is a ``SignalView`` or a
    plain signal dict."""

    def get(name: str) -> Any:
        return signals.get(name) if isinstance(signals, dict) else getattr(signals, name, None)

    found: list[tuple[float, str]] = []
    metres = get("height_max_m")
    if isinstance(metres, int | float) and metres > 0:
        found.append((float(metres), f"{float(metres):g} m"))
    storeys = get("storeys_max")
    if isinstance(storeys, int) and storeys > 0:
        found.append((storeys * floor_m, f"{storeys} storeys"))
    return min(found) if found else None


# ------------------------------------------------------------------ amounts (RFC-0018, primary)

_SCALE = {
    "k": 1e3,
    "thousand": 1e3,
    "lakh": 1e5,
    "lakhs": 1e5,
    "lac": 1e5,
    "crore": 1e7,
    "crores": 1e7,
    "cr": 1e7,
    "m": 1e6,
    "mn": 1e6,
    "million": 1e6,
    "millions": 1e6,
    "bn": 1e9,
    "billion": 1e9,
}
_NUM = r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|lakhs?|lac|crores?|cr|mn|m|millions?|bn|billion)?"
_PEOPLE = r"(?:people|persons|residents|inhabitants|occupants)"
_HOMES = (
    r"(?:homes|dwellings|dwelling units|housing units|residential units|units|flats|apartments|"
    r"houses|households)"
)
_PER_HA = r"\s*(?:/|per)\s*(?:ha\b|hectare)"
_CURRENCY = (
    ("INR", r"₹|\brs\.?|\binr\b|\brupees?\b"),
    ("USD", r"\$|\busd\b|\bdollars?\b"),
    ("EUR", r"€|\beur\b|\beuros?\b"),
    ("GBP", r"£|\bgbp\b|\bpounds?\b"),
)


def _amount(number: str, scale: str | None) -> float | None:
    try:
        value = float(number.replace(",", ""))
    except ValueError:
        return None
    return value * _SCALE.get((scale or "").lower(), 1.0)


def read_quantities(t: str) -> list[dict[str, Any]]:
    """Amounts the brief states that fix how much is built (``BriefSignals.quantities``,
    RFC-0018): population, homes, dwellings or persons per hectare, built-up area and revenue.
    ``t`` is the lower-cased brief. Conservative: a number must sit next to its noun."""
    out: dict[str, dict[str, Any]] = {}

    def put(kind: str, value: float | None, **extra: Any) -> None:
        if value is not None and value > 0 and kind not in out:
            out[kind] = {"kind": kind, "value": round(value, 3), **extra}

    for m in re.finditer(rf"{_NUM}\s*{_HOMES}{_PER_HA}", t):
        put("dwellings_per_ha", _amount(m.group(1), m.group(2)))
    for m in re.finditer(rf"{_NUM}\s*(?:du|d\.u\.)\s*(?:/|per)?\s*(?:ha\b|hectare)", t):
        put("dwellings_per_ha", _amount(m.group(1), m.group(2)))
    for m in re.finditer(rf"{_NUM}\s*(?:{_PEOPLE}|pph){_PER_HA}", t):
        put("persons_per_ha", _amount(m.group(1), m.group(2)))
    for m in re.finditer(rf"{_NUM}\s*pph\b", t):
        put("persons_per_ha", _amount(m.group(1), m.group(2)))
    text_wo_rates = re.sub(rf"{_NUM}\s*(?:{_HOMES}|{_PEOPLE}|du|pph){_PER_HA}", " ", t)
    # "FSI 2 homes": the number belongs to the FSI, not to an amount of homes
    text_wo_rates = re.sub(r"\b(?:fsi|far)\s*(?:of\s*)?\d+(?:\.\d+)?", " ", text_wo_rates)
    for m in re.finditer(
        rf"\b(?:for|house|housing|homes for|home to|population of)\s+{_NUM}\s*{_PEOPLE}",
        text_wo_rates,
    ):
        put("population", _amount(m.group(1), m.group(2)))
    for m in re.finditer(rf"\bpopulation\s+(?:of\s+)?{_NUM}\b", text_wo_rates):
        put("population", _amount(m.group(1), m.group(2)))
    for m in re.finditer(rf"(?<![\d.])\b{_NUM}\s*{_PEOPLE}\b", text_wo_rates):
        put("population", _amount(m.group(1), m.group(2)))
    for m in re.finditer(
        rf"(?<![\d.])\b{_NUM}\s*(?:new\s+|affordable\s+|family\s+)?{_HOMES}\b", text_wo_rates
    ):
        put("homes", _amount(m.group(1), m.group(2)))
    area = r"\s*(m2|m²|sq\.?\s*m|sqm|square met(?:re|er)s?|sq\.?\s*ft|sqft|square f(?:ee|oo)t)"
    for m in re.finditer(
        rf"{_NUM}{area}\s*(?:of\s+)?(?:built[- ]?up(?: area)?|floor (?:area|space)|bua|gfa|"
        r"built area)",
        t,
    ):
        v = _amount(m.group(1), m.group(2))
        feet = "f" in m.group(3)
        put("built_up_area_m2", v * 0.09290304 if v is not None and feet else v)
    for m in re.finditer(
        rf"(?:built[- ]?up area|floor area|floor space|\bbua\b|\bgfa\b)\s*(?:of|:)?\s*{_NUM}{area}",
        t,
    ):
        v = _amount(m.group(1), m.group(2))
        feet = "f" in m.group(3)
        put("built_up_area_m2", v * 0.09290304 if v is not None and feet else v)
    money = rf"((?:₹|\$|€|£|rs\.?|inr|usd|eur|gbp)\s*)?{_NUM}\s*((?:rupees?|dollars?|euros?|pounds?|inr|usd|eur|gbp)\b)?"
    for m in re.finditer(
        rf"\b(?:revenue|sales?|turnover|income|returns?|earn(?:s|ing)?)\s+(?:of\s+|target\s+(?:of\s+)?)?{money}",
        t,
    ):
        v = _amount(m.group(2), m.group(3))
        cur = f"{m.group(1) or ''} {m.group(4) or ''}"
        code = next((c for c, pat in _CURRENCY if re.search(pat, cur)), None)
        put("revenue", v, **({"currency": code} if code else {}))
    return list(out.values())


# ------------------------------------------------------------------ feel words (RFC-0018)

#: The rule reader's reading of common feel words as measurable dimensions (``FeelDimension``):
#: only WHICH dimension a word moves and which way. The numbers never come from here: the
#: builder takes them from the measured library places that match (``density.py``). The model
#: reader (Gemini / Claude) gives its own reading; this is the fallback.
FEEL_LEXICON: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "cozy": (
        r"\bco[sz]y\b|\bintimate\b|\bsnug\b|\bquaint\b|\bcharming\b|\bhomely\b",
        (("height", "down"), ("grain", "down"), ("street_width", "down")),
    ),
    # "walkable" is not a feel word here: it is read as pedestrian priority (a functional ask
    # that moves the pedestrian-street share by its measured quantile), not as density
    "lively": (
        r"\blively\b|\bvibrant\b|\bbustling\b|\bbuzzing\b|\banimated\b",
        (("intensity", "up"), ("grain", "down"), ("pedestrian_share", "up")),
    ),
    "calm": (
        r"\bcalm\b|\bquiet\b|\bpeaceful\b|\bserene\b|\btranquil\b",
        (("green", "up"), ("pedestrian_share", "up"), ("intensity", "down")),
    ),
    "luxurious": (
        r"\bluxur\w*|\bupscale\b|\bexclusive\b|\bpremium\b|\bprestigious\b|\bhigh[- ]end\b|"
        r"\bopulent\b",
        (("spacing", "up"), ("open_space", "up"), ("green", "up")),
    ),
    "royal": (
        r"\broyal\b|\bgrand\b|\bmajestic\b|\bmonumental\b|\bstately\b|\bregal\b",
        (("street_width", "up"), ("open_space", "up"), ("grain", "up")),
    ),
    "airy": (
        r"\bairy\b|\bspacious\b|\bbreezy\b",
        (("spacing", "up"), ("open_space", "up")),
    ),
}
#: qualitative words with no measurable dimension in our data: said, never guessed
UNMEASURED_FEEL: dict[str, str] = {
    "expensive": r"\bexpensive\b|\bcostly\b|\bpricey\b",
    "one of a kind": r"\bone of a kind\b|\bunique\b|\bone[- ]off\b|\bsingular\b",
    "iconic": r"\biconic\b|\blandmark quality\b",
}


def read_feel(t: str) -> tuple[list[dict[str, str]], list[str]]:
    """``(feel, unmeasured words)`` for the lower-cased brief ``t``."""
    feel: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for word, (pattern, dims) in FEEL_LEXICON.items():
        m = re.search(pattern, t)
        if not m:
            continue
        said = m.group(0).strip()
        for dim, direction in dims:
            if (dim, direction) in seen:
                continue
            seen.add((dim, direction))
            feel.append({"word": said or word, "dimension": dim, "direction": direction})
    unmeasured = [w for w, pattern in UNMEASURED_FEEL.items() if re.search(pattern, t)]
    return feel, unmeasured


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
    # "Barcelona-style", "in the style of Jordaan" (RFC-0018: named places set the density)
    places += re.findall(r"\b([A-Z][\w']+(?: [A-Z][\w']+)?)[- ]style\b", text)
    places += re.findall(
        r"\bin the (?:style|spirit|manner) of ([A-Z][\w'\-]+(?: [A-Z][\w'\-]+)?)", text
    )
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
    s["height_max_m"] = read_height_max_m(t)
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
    s["quantities"] = read_quantities(t)
    feel, unmeasured = read_feel(t)
    s["feel"] = feel

    notes: list[str] = []
    if unmeasured:
        words = ", ".join(f'"{w}"' for w in unmeasured)
        notes.append(
            f"Not considered: {words} has no measurable form in our data (no price or "
            "uniqueness data), so it does not set any number."
        )
    if not text.strip():
        notes.append("The brief was empty, so balanced defaults were used.")
    elif not (found or places or feel):
        notes.append(
            "The brief doesn't name a character or place, so the closest library matches set the feel."
        )
    s["notes"] = notes
    return make_signals(**s)
