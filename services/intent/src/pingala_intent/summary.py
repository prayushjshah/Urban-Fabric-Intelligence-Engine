"""The Review headline (``DesignIntent.summary``): the design intent in plain designer language.

It is composed from the brief's own signals, never from a precedent's character narrative, so it
cannot contradict the brief ("40-storey towers" never turns into "courtyard houses"). The lead
precedent is named only as a source of cues, only when it is a close match, and without the
"(provisional data)" label: data status belongs on the precedent card, not in prose.

Shape (each part only when the brief says it)::

    A dense district of 40-storey residential towers on a strict grid around a big central park.
    Streets are tree-lined and kept free of cars. With cues from Upper West Side, New York.
"""

from __future__ import annotations

from typing import Any

from pingala_intent.precedents import place_phrase
from pingala_intent.signals import SignalView

FALLBACK = "A balanced, walkable mixed-use district."


def _use_word(uses: list[str]) -> str:
    if "mixed" in uses or len(set(uses) - {"civic"}) > 1:
        return "mixed-use"
    if uses and uses[0] in ("residential", "commercial"):
        return str(uses[0])
    return ""


def _storeys(n: int) -> str:
    return f"{n} storey" if n == 1 else f"{n} storeys"


def _buildings(s: Any, kw: set[str]) -> str:
    """The building type the brief asks for, e.g. "40-storey residential towers"."""
    n: int | None = s.storeys_max
    use = _use_word(list(s.uses))
    towers = s.height == "high" or "high-rise" in kw or (n is not None and n >= 12)
    low = s.height == "low" or "low-rise" in kw or (n is not None and n <= 4)
    courtyard = bool(s.courtyards) or "courtyard" in kw
    if towers:
        size = f"{n}-storey" if n else "tall"
        return " ".join(w for w in (size, use, "towers") if w)
    if courtyard:
        base = "low-rise courtyard houses" if low else "courtyard buildings"
        return base + (f", up to {_storeys(n)} high" if n else "")
    if "perimeter-block" in kw:
        return "perimeter blocks around shared courtyards" + (
            f" of up to {_storeys(n)}" if n else ""
        )
    height = "low-rise" if low else "mid-rise" if s.height == "medium" or "mid-rise" in kw else ""
    if height or n or use:
        noun = " ".join(w for w in (height, use, "buildings") if w)
        return noun + (f" of up to {_storeys(n)}" if n else "")
    return ""


def _character(kw: set[str]) -> str:
    if "medieval" in kw:
        return "medieval-style"
    for word in ("garden-city", "modernist", "colonial"):
        if word in kw:
            return word
    return ""


def _layout(kw: set[str], buildings: str) -> str:
    winding = kw & {"medieval", "organic", "hill-town"}
    if "grid" in kw and not winding:
        return "on a strict grid"
    if winding:
        return "along winding streets" if buildings else "of winding streets and small squares"
    if "narrow-lanes" in kw:
        return ""  # said with the streets
    if "boulevard" in kw:
        return "along broad boulevards"
    return ""


def _green(s: Any, kw: set[str]) -> str:
    if "central-park" in kw:
        return "around a big central park"
    if s.open_space_share is not None:
        return f"with {round(s.open_space_share * 100)}% open space"
    if s.green:
        return "with generous green space"
    return ""


def _streets(s: Any, kw: set[str]) -> str:
    """One sentence about the streets, or ``""``."""
    lanes = "narrow-lanes" in kw
    shade = "shaded" in kw
    trees = "tree-lined" in kw
    car_free = s.car_access == "none"
    if s.through_traffic:
        return "Main streets carry car traffic while inner lanes stay quiet."
    if lanes:
        subject = "Narrow shaded lanes" if shade else "Narrow lanes"
        if trees:
            subject += " lined with trees"
        return f"{subject} are kept free of cars." if car_free else f"{subject} link the homes."
    qualities = [q for q, on in (("tree-lined", trees), ("shaded", shade and not trees)) if on]
    if qualities and car_free:
        return f"Streets are {' and '.join(qualities)} and kept free of cars."
    if qualities:
        return f"Streets are {' and '.join(qualities)}."
    if car_free:
        return "Streets are kept free of cars."
    if s.pedestrian_priority:
        return "Streets put people first."
    return ""


def _extras(s: Any, kw: set[str]) -> list[str]:
    out = []
    if s.modern_twist:
        out.append("A contemporary layer of taller, more glazed buildings adds a modern twist.")
    if kw & {"market", "markets", "bazaar"}:
        out.append("Markets and small squares give the neighbourhood its meeting places.")
    elif "plaza" in s.attractors:
        out.append("Small squares give the neighbourhood its meeting places.")
    if s.transit:
        out.append("The densest part sits close to transit.")
    return out


def compose_summary(signals: Any, cue_from: str | None = None) -> str:
    """The headline for ``signals`` (a ``BriefSignals`` or ``SignalView``); ``cue_from`` is the
    lead precedent's name, given only when it is a close match."""
    s = signals if isinstance(signals, SignalView) else SignalView(signals)
    kw = set(s.style_keywords)
    adjectives = [
        a
        for a in (
            "dense" if s.density == "high" else "low-density" if s.density == "low" else "",
            _character(kw),
        )
        if a
    ]
    buildings = _buildings(s, kw)
    layout, green = _layout(kw, buildings), _green(s, kw)
    said = bool(adjectives or buildings or layout or green)
    sentences: list[str] = []
    if said:
        head = " ".join(["A", *adjectives, "district"])
        if head == "A district" and not buildings:
            head = "A walkable district"
        head = ("An" + head[1:]) if head[2:3].lower() in "aeiou" and head[2:3] else head
        first = " ".join(
            p for p in (head, f"of {buildings}" if buildings else "", layout, green) if p
        )
        sentences.append(first + ".")
    street = _streets(s, kw)
    if street:
        sentences.append(street)
    sentences.extend(_extras(s, kw))
    if not sentences:
        sentences.append(FALLBACK)
    elif not said:
        sentences.insert(0, "A walkable district.")
    if cue_from:
        sentences.append(f"With cues from {place_phrase(cue_from)}.")
    return " ".join(sentences)
