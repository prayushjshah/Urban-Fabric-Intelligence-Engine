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
    "car_contradiction",
    "density_contradiction",
    "is_restricted",
    "make_signals",
    "merge_signals",
    "normalise_signals",
    "reachable_fsi",
    "read_brief_rules",
    "read_contradictions",
    "read_height_max_m",
    "read_open_space_share",
    "read_storeys_max",
    "reading",
    "signal_values",
    "stated_height_max",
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
#: what a height cap is said *about*, when the sentence names it ("no **building** above 30 m")
_BUILT = r"(?:buildings?|towers?|blocks?|structures?|roofs?|storeys?|stories|floors?)"
#: an upper bound, in the words briefs use ("no more than", "at most", "up to", "under", ...)
_AT_MOST = (
    r"(?:no more than|not more than|no greater than|at most|up to|under|below|beneath|within|"
    r"max(?:imum|\.)? of|max(?:imum|\.)?|less than)"
)
#: negations that open a cap ("**nothing** taller than 12 m", "**no building** above 84 m")
_NO = r"(?:no|not|never|nothing|none)"
#: "above 30 m", "over 30 m", "taller than 30 m", "exceeding 30 m"
_OVER = r"(?:taller than|higher than|above|over|beyond|exceeding|in excess of|greater than)"
#: a maximum height stated in metres (or feet): "max height 200 m", "height limit of 60 metres",
#: "no taller than 90 m", "nothing taller than 12 m", "no building above 84 m",
#: "cap the buildings at 120 metres", "keep everything under 30 m", "up to 120 m tall", "200 m max"
_HEIGHT_MAX_PATTERNS = (
    rf"\b(?:max(?:imum|\.)?|highest|tallest)\s+(?:{_BUILT}\s+)?height\s*(?:of|is|:|=|at|to)?\s*"
    rf"(?:about\s+|around\s+)?{_METRES}",
    rf"\bheights?\s*(?:limit(?:ed)?|cap(?:ped)?|ceiling|max(?:imum)?)\s*"
    rf"(?:of|is|:|=|at|to)?\s*{_METRES}",
    rf"\b{_NO}\s+(?:{_BUILT}\s+)?(?:{_OVER})\s+{_METRES}",
    rf"\b{_NO}\s+{_BUILT}\s+(?:may|can|should|shall|must)\s+(?:be|go|rise|stand)?\s*"
    rf"(?:{_OVER}|{_AT_MOST})\s+{_METRES}",
    rf"\b(?:cap|limit|restrict|hold|keep|stay)\s+(?:the\s+|it\s+|them\s+|all\s+|every\s+)?"
    rf"(?:{_BUILT}|everything|anything)?\s*(?:at|to|under|below|beneath|within)\s+{_METRES}",
    rf"\b(?:up to|at most|under|below|within)\s+{_METRES}\s*(?:tall|high|in height)\b",
    rf"\b{_BUILT}\s+(?:\w+\s+){{0,3}}?{_AT_MOST}\s+{_METRES}\b",
    rf"\btallest\s+(?:{_BUILT}\s+)?(?:of|at|is)?\s*{_METRES}",
    rf"(?<![\d.]){_METRES}\s*(?:max(?:imum)?\s+height|height\s+(?:limit|cap|max(?:imum)?))\b",
    rf"(?<![\d.]){_METRES}\s*(?:or less|or lower|or under)\b",
    rf"\bheight\s*(?:of|:|=)?\s*(?:{_AT_MOST})\s+{_METRES}",
)


def read_height_max_m(t: str) -> float | None:
    """A maximum building height the lower-cased brief ``t`` states in metres (feet converted);
    ``None`` when it states none (storeys are read separately as ``storeys_max``).

    English only: the patterns are written for English briefs. A brief in another language
    states nothing the rules can read, and the model reader is what reads it (``merge_signals``).
    """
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


#: a storey count, in digits or the words briefs use
_FLOORS_N = r"(\d{1,2}|" + "|".join(_WORD_NUMBERS) + r")"
_FLOORS = r"(?:stor(?:e)?ys?|stories|floors?|levels?)"
#: phrases that state a *minimum* number of floors: never a cap
_FLOORS_MIN = r"(?:at least|no fewer than|not fewer than|minimum(?: of)?|min\.?|more than|over)"
#: a maximum number of storeys: "max 4 storeys", "no more than 4 storeys", "up to 45 floors",
#: "nothing taller than 5 storeys", "no building above 12 floors", "keep everything to 10 storeys"
_STOREYS_MAX_PATTERNS = (
    rf"\b{_AT_MOST}\s+{_FLOORS_N}[- ]?{_FLOORS}",
    rf"\b{_NO}\s+(?:{_BUILT}\s+)?(?:{_OVER})\s+{_FLOORS_N}[- ]?{_FLOORS}",
    rf"\b(?:cap|limit|restrict|hold|keep|stay|lower)\s+(?:the\s+|it\s+|them\s+|all\s+|every\s+)?"
    rf"(?:{_BUILT}|everything|anything)?\s*(?:at|to|under|below|beneath|within)\s+"
    rf"{_FLOORS_N}[- ]?{_FLOORS}",
    rf"\b{_FLOORS}\s*(?:limit|cap|max(?:imum)?)\s*(?:of|is|:|=|at|to)?\s*{_FLOORS_N}\b",
    rf"(?<![\d.]){_FLOORS_N}[- ]?{_FLOORS}\s*(?:or less|or fewer|max(?:imum)?)\b",
)


def read_storeys_max(t: str) -> int | None:
    """A maximum number of storeys the lower-cased brief ``t`` states; ``None`` when it states
    none. A cap phrasing wins; a bare "N storeys" is read as a cap only when the brief does not
    state it as a minimum ("at least 6 storeys"). English only (see :func:`read_height_max_m`)."""
    for pattern in _STOREYS_MAX_PATTERNS:
        m = re.search(pattern, t)
        if m:
            raw = m.group(1)
            n = int(raw) if raw.isdigit() else _WORD_NUMBERS[raw]
            if 1 <= n <= 100:
                return n
    for m in re.finditer(rf"(?<![\d.]){_FLOORS_N}[- ]?{_FLOORS}", t):
        if re.search(rf"{_FLOORS_MIN}\s+$", t[: m.start()]):
            continue  # "at least 6 storeys" is a floor, not a cap
        raw = m.group(1)
        n = int(raw) if raw.isdigit() else _WORD_NUMBERS[raw]
        if 1 <= n <= 100:
            return n
    return None


# ------------------------------------------------------------------ stated open space (RFC-0020)

_PERCENT = r"(\d{1,3}(?:\.\d+)?)\s*(?:%|per ?cent\b|percent\b)"
#: the words a brief uses for open space
_OPEN = (
    r"(?:green(?:ery|\s+space|\s+area|\s+cover)?|open\s*(?:space|area|ground)?|parks?|"
    r"parkland|gardens?|public\s+(?:space|realm)|landscap\w+|open)"
)
#: "of the site", "of it", "of the land" - optional between the share and what it is for
_OF_SITE = r"(?:of\s+(?:the\s+|this\s+)?(?:site|plot|land|area|scheme|ground|it|that)\s+)?"
#: a stated *minimum* share of the site kept open: "30% open space", "at least 35% green open
#: space", "60% of the site as park", "keep 40% of the site as parks", "make 25% of it parks"
_OPEN_SHARE_PATTERNS = (
    rf"{_PERCENT}\s*{_OF_SITE}(?:as|for|in|to be|kept as|given to|under)?\s*{_OPEN}\b",
    rf"\b{_OPEN}\s*(?:space|area|cover)?\s*(?:of|at|:|=)?\s*{_PERCENT}",
    rf"\b(?:keep|leave|reserve|set aside|dedicate|allocate|give|make)\s+{_PERCENT}\s*{_OF_SITE}"
    rf"(?:as|for|to)?\s*{_OPEN}\b",
)
#: an upper bound on open space is not a minimum to deliver ("no more than 20% open space")
_OPEN_CAPPED = rf"(?:{_AT_MOST}|{_NO}\s+{_OVER})\s*$"


def read_open_space_share(t: str) -> float | None:
    """The share of the site the lower-cased brief ``t`` asks to keep open (0-1); ``None`` when
    it states none. A stated *upper* bound ("no more than 20% open space") is not read as a share
    to deliver. English only (see :func:`read_height_max_m`)."""
    for pattern in _OPEN_SHARE_PATTERNS:
        for m in re.finditer(pattern, t):
            if re.search(_OPEN_CAPPED, t[: m.start()].rstrip() + " "):
                continue
            share = float(m.group(1)) / 100
            if 0 < share <= 0.95:
                return round(share, 3)
    return None


# --------------------------------------------------------- the brief against itself (RFC-0020)

#: the brief asks for no cars at all
CAR_FREE_CUES = (
    r"car[- ]free",
    r"no cars",
    r"without cars",
    r"pedestrian[- ]only",
    r"traffic[- ]free",
    r"no (motor )?vehicles",
)
#: the brief asks the district to *carry* car traffic: every street is a car street ("full")
CAR_TRAFFIC_CUES = (
    r"(support|supports|allow|allows|carry|carries|handle|handles|with) (car )?traffic",
    r"car traffic",
    r"through[- ]traffic",
    r"vehicular",
    r"(drive|driven) (up )?to (every|each|the) (plot|door|home|house|building)",
)
#: the brief asks only that cars *get in* — deliveries, servicing, fire, a car to the door. Cars
#: reach the buildings and the streets inside need not all be car streets, so this is "limited",
#: not "full": a service and emergency route is not a traffic network.
CAR_SERVICE_CUES = (
    r"cars? (can|should|must) (move|drive|reach)",
    r"(reachable|accessible|reached|served|serviced) by (a |the )?(cars?|vehicles?|road)",
    r"\bcar access\b",
    r"(deliveries|servicing|loading|emergency|fire) (access )?by (cars?|vans?|trucks?|vehicles?)",
)
#: every cue that says cars get in at all (used where only that matters, e.g. the brief's own
#: contradiction with "car-free")
CAR_ACCESS_CUES = (*CAR_TRAFFIC_CUES, *CAR_SERVICE_CUES)
#: a share of the site that buildings can plausibly cover on the plots that are left, and the
#: share of a site its streets take: only used to tell a brief that contradicts itself from one
#: that is merely ambitious (deliberately generous, so a true contradiction is what is reported)
PLAUSIBLE_COVERAGE = 0.6
PLAUSIBLE_STREET_SHARE = 0.2
#: how far past the plausible maximum a stated FSI must sit before the brief is called
#: self-contradicting
CONTRADICTION_MARGIN = 1.25


def reachable_fsi(cap_floors: int, open_space_share: float | None) -> float:
    """The largest FSI a site could plausibly reach under a stated floor cap (and a stated open
    space share): built plots x coverage x floors. Generous on purpose (see
    :data:`PLAUSIBLE_COVERAGE`); it decides only whether a brief contradicts itself."""
    usable = max(0.0, 1.0 - min(0.95, open_space_share or 0.0) - PLAUSIBLE_STREET_SHARE)
    return usable * PLAUSIBLE_COVERAGE * max(1, cap_floors)


def density_contradiction(signals: Any, floor_m: float = 3.2) -> dict[str, Any] | None:
    """The brief's stated density against the brief's own height (or storey, or open-space)
    statement, when no design could hold both: ``{fsi, cap_m, cap_phrase, floors, reachable}``.
    ``None`` when the statements can live together. Deterministic, no model."""

    def get(name: str) -> Any:
        return signals.get(name) if isinstance(signals, dict) else getattr(signals, name, None)

    fsi = get("fsi_target")
    cap = stated_height_max(signals, floor_m)
    if not isinstance(fsi, int | float) or fsi <= 0 or cap is None:
        return None
    floors = max(1, int(cap[0] / floor_m + 1e-9))
    share = get("open_space_share")
    reach = reachable_fsi(floors, share if isinstance(share, int | float) else None)
    if float(fsi) <= reach * CONTRADICTION_MARGIN:
        return None
    return {
        "fsi": float(fsi),
        "cap_m": cap[0],
        "cap_phrase": cap[1],
        "floors": floors,
        "open_space_share": share if isinstance(share, int | float) else None,
        "reachable": round(reach, 2),
    }


def car_contradiction(t: str) -> bool:
    """The lower-cased brief ``t`` asks both for car-free streets and for cars to get in."""
    return _has(t, *CAR_FREE_CUES) and _has(t, *CAR_ACCESS_CUES)


def read_contradictions(t: str, signals: Any) -> list[str]:
    """Plain sentences for the contradictions inside the brief itself (Constitution V: surfaced,
    never silent). Each says what clashes, which statement the design follows and why."""
    notes: list[str] = []
    dense = density_contradiction(signals)
    if dense is not None:
        park = (
            f" and {round(dense['open_space_share'] * 100)}% of the site as open space"
            if dense["open_space_share"]
            else ""
        )
        notes.append(
            f"The brief asks for FSI {dense['fsi']:g} and for {dense['cap_phrase']}{park}. "
            f"{dense['cap_phrase']} is about {dense['floors']} floor"
            f"{'s' if dense['floors'] != 1 else ''}, which holds about FSI "
            f"{dense['reachable']:g} at most. The stated maximum is followed and the density "
            "falls short; raise the height or lower the FSI to have both."
        )
    if car_contradiction(t):
        notes.append(
            "The brief asks for car-free streets and also for cars to reach the plots. "
            "Car-free is followed: the streets stay car-free and vehicles are kept to the edge "
            "for deliveries and emergencies. Say which you prefer."
        )
    return notes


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

    car_free = _has(t, *CAR_FREE_CUES)
    if car_free:
        s["car_access"], s["pedestrian_priority"] = "none", True
    elif _has(t, *CAR_TRAFFIC_CUES):
        s["car_access"], s["through_traffic"] = "full", True
    elif _has(t, *CAR_SERVICE_CUES):
        s["car_access"] = "limited"  # cars get in; not every street is a car street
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

    s["storeys_max"] = read_storeys_max(t)
    s["height_max_m"] = read_height_max_m(t)
    # "FSI 5", "FSI of 5", "change the FSI to 5", "FAR at 5" (a chat edit states it the same way)
    m = re.search(r"\b(fsi|far)\s*(?:of|to|at|:|=)?\s*(\d+(?:\.\d+)?)", t)
    if m and 0 < float(m.group(2)) <= 10:
        s["fsi_target"] = float(m.group(2))
    s["open_space_share"] = read_open_space_share(t)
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

    # the brief against itself: said before anything else, because it changes what is delivered
    notes: list[str] = read_contradictions(t, s)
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
