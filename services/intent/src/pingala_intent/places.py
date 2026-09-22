"""Named places: which measured library place a brief (or an edit) names, and whose form it wants.

"Like Barcelona" asks for the Barcelona block, not for an average of every Barcelona place in the
library. A named place therefore resolves to one **lead** place whose measured form (block size,
street grid, coverage, courtyards, chamfered corners, heights, FSI) the intent reproduces:

1. **Which places match the name**, most specific first:

   - a neighbourhood whose name contains it ("Eixample", "Haussmann" -> the Haussmannian 9th
     arrondissement); when the brief also names the city, only that city's neighbourhoods count;
   - a district alias (:data:`ALIASES`: "Manhattan" -> the library's Manhattan neighbourhoods);
   - the city ("Barcelona" -> every Barcelona place).

2. **Which of them leads**:

   - one place: that place;
   - several, and the brief says something about form ("towers", "grid", "superblocks", a height,
     an FSI): the place that fits that form best (``precedents.score_components`` on the form
     components only; "Manhattan grid towers" -> the Upper West Side grid);
   - several and no form words: the place the library curates as the city's signature fabric
     (the seed library's entry for the city, which the analysed copy records as
     ``supersedes_seed_key``; "like Barcelona" -> the Eixample);
   - no curated signature: no lead; the city's places together (the named-place FSI is their
     reliability-weighted median, as RFC-0018 does).

Seed and Data Hub copies of one neighbourhood count once; the freshly analysed copy wins (the
seed copy's metrics can come from older analysis versions).

Place names are found in the brief reader's ``precedent_places`` and, for briefs the rule reader
read ("Barcelona superblocks", "Paris Haussmann blocks"), in the brief text itself: capitalised
city names of the library, district aliases, full neighbourhood names, and within a named city the
capitalised words that start one of its neighbourhood names. A named place that is not in the
library is said ("not in our data"), never replaced by generic blocks silently.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Final

from pingala_knowledge.store import SampleRecord

#: District names that are not a library city or neighbourhood name -> (city, neighbourhood name
#: fragments in that district). Geography only (which neighbourhoods lie in the district), no
#: numbers: the form still comes from the measured places.
ALIASES: Final[dict[str, tuple[str, tuple[str, ...]]]] = {
    "manhattan": (
        "new york",
        (
            "greenwich village",
            "harlem",
            "hudson yards",
            "lower east side",
            "soho",
            "upper west side",
        ),
    ),
    "brooklyn": ("new york", ("park slope", "williamsburg")),
}
#: capitalised words that start sentences or name generic things, never a neighbourhood token
_STOP: Final = frozenset(
    {
        "like",
        "with",
        "make",
        "give",
        "more",
        "less",
        "the",
        "and",
        "residential",
        "housing",
        "towers",
        "blocks",
        "block",
        "streets",
        "street",
        "city",
        "town",
        "district",
        "quarter",
        "centre",
        "center",
        "grid",
        "style",
        "place",
        "old",
        "new",
        "high",
        "low",
        "mid",
        "fsi",
        "max",
        "maximum",
        "height",
    }
)
#: least form fit gap between the best and second place for the form to choose the lead
FORM_MARGIN: Final = 0.02


def key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


def short_name(record: SampleRecord) -> str:
    """ "Barcelona — Eixample (provisional data)" -> "Eixample"."""
    from pingala_intent.estimate import short_name as _short

    return _short(record.name)


def _hood_key(record: SampleRecord) -> str:
    return key(re.sub(r"\(.*?\)", " ", short_name(record)))


def _fresh(record: SampleRecord) -> int:
    """Copies of one place: the analysed Data Hub copy (current analysis versions) first."""
    return 0 if record.metadata.get("origin") else 1


def unique_places(records: Iterable[SampleRecord]) -> list[SampleRecord]:
    """One record per place (seed and Data Hub copies share a name), freshest copy first."""
    from pingala_intent.precedents import display_name

    best: dict[str, SampleRecord] = {}
    for r in sorted(records, key=lambda r: (_fresh(r), r.key)):
        k = key(display_name(r.name))
        best.setdefault(k, r)
    return sorted(best.values(), key=lambda r: r.key)


def _cities(library: Sequence[SampleRecord]) -> dict[str, str]:
    return {key(r.city): r.city for r in library if r.city}


def _word_in(text: str, phrase: str, any_case: bool = False) -> bool:
    """``phrase`` (lower case) appears in ``text`` as whole words, capitalised in the original
    (``any_case``: in any case)."""
    pattern = r"(?<![\w])" + r"\s+".join(re.escape(w) for w in phrase.split()) + r"(?![\w])"
    return any(
        any_case or m.group(0)[:1].isupper()
        for m in re.finditer(pattern, text, flags=re.IGNORECASE)
    )


def names_in(
    text: str,
    library: Sequence[SampleRecord],
    stated: Iterable[str] = (),
    *,
    any_case: bool = False,
) -> list[str]:
    """Place names a brief or an edit names: the reader's ``stated`` places, then capitalised city
    names, district aliases and neighbourhood names found in ``text`` (module doc; ``any_case``:
    city names and aliases in any case, for short chat edits). Order kept, duplicates dropped."""
    out: list[str] = [str(p).strip() for p in stated if str(p).strip()]
    if not text:
        return list(dict.fromkeys(out))
    cities = _cities(library)
    named_cities = [c for c in cities if len(c) >= 4 and _word_in(text, c, any_case)]
    out += [cities[c] for c in named_cities]
    out += [a.title() for a in ALIASES if _word_in(text, a, any_case)]
    for r in library:
        hood = _hood_key(r)
        if len(hood) >= 4 and hood not in cities and _word_in(text, hood):
            out.append(short_name(r))
    scope = [
        r
        for r in library
        if key(r.city) in named_cities
        or any(key(r.city) == ALIASES[a][0] for a in ALIASES if _word_in(text, a, any_case))
    ]
    if scope:
        words = {_hood_key(r): r for r in scope}
        for tok in re.findall(r"\b[A-Z][\w'\-]{3,}", text):
            low = tok.lower()
            if low in _STOP or key(low) in cities or low in ALIASES:
                continue
            if any(w.startswith(low) for hood in words for w in hood.split()):
                out.append(tok)
    return list(dict.fromkeys(out))


@dataclass(frozen=True)
class NamedPlace:
    """What the brief's named place resolves to."""

    #: the names as the brief gives them, e.g. ("Barcelona",) or ("Paris", "Haussmann")
    names: tuple[str, ...]
    #: neighbourhood | district | city
    level: str
    #: the matching places, one copy each
    records: tuple[SampleRecord, ...]
    #: the place whose measured form the design reproduces (None: the city's places together)
    lead: SampleRecord | None
    #: how the lead was chosen, in plain words
    why: str

    @property
    def label(self) -> str:
        return " ".join(self.names)

    @property
    def lead_label(self) -> str:
        if self.lead is None:
            return self.label
        from pingala_intent.precedents import place_phrase

        return place_phrase(self.lead.name)


def _match(
    names: Sequence[str], library: Sequence[SampleRecord]
) -> tuple[str, list[SampleRecord], tuple[str, ...]] | None:
    """``(level, records, names used)`` for the names, most specific first."""
    cities = _cities(library)
    named_cities = {key(n) for n in names if key(n) in cities}
    hoods: list[SampleRecord] = []
    used: list[str] = []
    for n in names:
        k = key(n)
        if not k or k in cities or k in ALIASES:
            continue
        found = [
            r
            for r in library
            if k in _hood_key(r) or any(w.startswith(k) for w in _hood_key(r).split())
        ]
        if named_cities:
            found = [r for r in found if key(r.city) in named_cities] or []
        if found:
            hoods += found
            used.append(n)
    if hoods:
        within = [n for n in names if key(n) in named_cities]
        return "neighbourhood", unique_places(hoods), tuple(within + used)
    for n in names:
        alias = ALIASES.get(key(n))
        if alias is None:
            continue
        city, parts = alias
        found = [
            r for r in library if key(r.city) == city and any(p in _hood_key(r) for p in parts)
        ]
        if found:
            return "district", unique_places(found), (n,)
    for n in names:
        if key(n) in cities:
            found = [r for r in library if key(r.city) == key(n)]
            return "city", unique_places(found), (n,)
    return None


def _form_fit(records: Sequence[SampleRecord], signals: Any, brief: str) -> list[tuple[float, str]]:
    """``(fit, key)`` of each place on the brief's form alone (no place, region or text terms);
    empty when the brief says nothing about form."""
    from pingala_intent.precedents import (
        FormTarget,
        combine,
        form_target,
        sample_form,
        score_components,
    )

    target = form_target(signals, brief)
    form_only = FormTarget(
        height_mean_m=target.height_mean_m,
        height_max_m=target.height_max_m,
        fsi=target.fsi,
        organicness=target.organicness,
        intersections_per_km2=target.intersections_per_km2,
        cues=target.cues,
    )
    if not form_only.says_form:
        return []
    out = []
    for r in records:
        comps = score_components(form_only, sample_form(r), 0.0, r)
        comps.pop("text", None)
        out.append((combine(comps), r.key))
    return sorted(out, key=lambda x: (-x[0], x[1]))


def resolve(
    names: Sequence[str], library: Sequence[SampleRecord], signals: Any = None, brief: str = ""
) -> NamedPlace | None:
    """The named place (module doc); ``None`` when no name matches a library place."""
    found = _match(names, library)
    if found is None:
        return None
    level, records, used = found
    if len(records) == 1:
        return NamedPlace(used, level, tuple(records), records[0], "the only measured match")
    by_key = {r.key: r for r in records}
    fits = _form_fit(records, signals, brief) if signals is not None else []
    if fits and (len(fits) == 1 or fits[0][0] - fits[1][0] >= FORM_MARGIN):
        lead = by_key[fits[0][1]]
        return NamedPlace(
            used,
            level,
            tuple(records),
            lead,
            f"the best fit of the brief's form among {len(records)} measured places",
        )
    signature = [r for r in records if r.metadata.get("supersedes_seed_key")]
    if len(signature) == 1:
        lead = signature[0]
        return NamedPlace(
            used,
            level,
            tuple(records),
            lead,
            f"the library's signature fabric of {used[0]} (of {len(records)} measured places)",
        )
    return NamedPlace(used, level, tuple(records), None, f"{len(records)} measured places together")


def unmatched(names: Sequence[str], library: Sequence[SampleRecord]) -> list[str]:
    """Named places no library place matches (said as "not in our data")."""
    return [n for n in names if _match([n], library) is None]


__all__ = [
    "ALIASES",
    "NamedPlace",
    "names_in",
    "resolve",
    "short_name",
    "unique_places",
    "unmatched",
]
