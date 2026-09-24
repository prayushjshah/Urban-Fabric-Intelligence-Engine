"""The *comparable* places for one brief and site: retrieval instead of a global quantile.

A statistic taken over all 105 library places answers "what do cities look like on average", which
is not the question. The question is "what do places comparable with *this* brief on *this* site
look like", and the answer is a small pool of measured places, weighted.

Two stages, in this order (context before intent, so a brief that says nothing still lands
somewhere sensible rather than on a world average):

1. **Context** — where the site is: the same city, then the same region, then the same climate
   group. A place in the site's city is fully comparable on context; one sharing only the climate
   group is partly comparable. This stage never looks at the brief.
2. **Intent** — what the brief asks for: the form fit that ``precedents.score_components`` already
   computes (height, FSI, street pattern, junction spacing, cues, named place, region words, text
   overlap). A brief that says nothing about form contributes nothing here, and the pool is then
   decided by context and evidence alone.

Each place's pool weight is ``context x intent x evidence`` (``evidence.place_weight``: trust,
measured before modelled, sample size, current analysis). The best :data:`POOL_K` places are kept,
and a statistic is only taken from the pool when enough of them actually measured the thing asked
for (:data:`MIN_POOL`) — otherwise the caller falls back to the wider hierarchy or says "not
considered: no data". Nothing is invented and nothing is hosted: the text vectors are
``pingala_knowledge``'s local hashed embedding, and the whole ranking is a deterministic function
of the brief, the site and the library (score, then key).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from pingala_knowledge.store import SampleRecord

from pingala_intent import evidence

#: comparable places kept in the pool
POOL_K: Final = 20
#: measurements a pool statistic needs before it is used at all
MIN_POOL: Final = 5
#: context weight: same city, same region, same climate group, anywhere
SAME_CITY: Final = 1.0
SAME_REGION: Final = 0.7
SAME_CLIMATE: Final = 0.55
ELSEWHERE: Final = 0.3
#: a brief that says nothing about form leaves the intent stage neutral
NEUTRAL_FIT: Final = 0.5
#: how strongly the brief's form fit moves a place in the pool (0 = context only, 1 = fit only)
FIT_PULL: Final = 0.8


@dataclass(frozen=True)
class Comparable:
    record: SampleRecord
    weight: float
    context: float
    fit: float

    @property
    def id(self) -> str:
        return self.record.id


def _context_weight(record: SampleRecord, site: Any) -> float:
    """How comparable this place's context is with the site's (module doc, stage 1)."""
    if site is None:
        return ELSEWHERE
    city = (getattr(site, "city", None) or "").strip().lower()
    region = (getattr(site, "region", None) or "").strip().lower()
    group = (getattr(site, "climate_group", None) or "").strip().lower()
    if city and (record.city or "").strip().lower() == city:
        return SAME_CITY
    if region and (record.region or "").strip().lower() == region:
        return SAME_REGION
    if group:
        from pingala_intent.estimate import climate_group

        if (climate_group(record.climate_zone) or "").strip().lower() == group:
            return SAME_CLIMATE
    return ELSEWHERE


def comparables(
    library: Sequence[SampleRecord],
    signals: Any,
    brief: str,
    site: Any,
    *,
    texts: Mapping[str, float] | None = None,
    k: int = POOL_K,
) -> list[Comparable]:
    """The ``k`` places comparable with this brief and site, best first (deterministic)."""
    from pingala_intent.precedents import combine, form_target, sample_form, score_components

    target = form_target(signals, brief) if signals is not None else None
    out: list[Comparable] = []
    for record in library:
        ctx = _context_weight(record, site)
        fit = NEUTRAL_FIT
        if target is not None:
            comps = score_components(
                target, sample_form(record), (texts or {}).get(record.id, 0.0), record
            )
            got = combine(comps)
            if got > 0:
                fit = got
        ev = evidence.place_weight(record)
        # context sets the floor, the brief's fit pulls a place up or down inside it
        relative = fit / NEUTRAL_FIT if fit < NEUTRAL_FIT else 1.0 + (fit - NEUTRAL_FIT)
        pull = (1.0 - FIT_PULL) + FIT_PULL * relative
        # a pool weight is a unit score: it says how much this place counts, never more than one
        out.append(Comparable(record, max(0.0, min(1.0, ctx * pull * ev)), ctx, fit))
    out.sort(key=lambda c: (-c.weight, c.record.key))
    return [c for c in out[:k] if c.weight > 0]


def pool_values(
    pool: Sequence[Comparable], value_of: Callable[[SampleRecord], float | None]
) -> tuple[list[tuple[float, float, str]], int]:
    """``(observations, places with no measurement)``: each observation is ``(value, weight,
    sample id)``. A place whose value is ``None`` measured nothing and is counted, not zeroed."""
    obs: list[tuple[float, float, str]] = []
    blank = 0
    for c in pool:
        v = value_of(c.record)
        if v is None:
            blank += 1
            continue
        obs.append((float(v), c.weight, c.id))
    return obs, blank


def describe(pool: Sequence[Comparable], n_used: int, blank: int) -> str:
    """The pool in plain words, for a provenance note."""
    from pingala_intent.estimate import short_name

    names = ", ".join(short_name(c.record.name) for c in pool[:4])
    more = f" and {len(pool) - 4} more" if len(pool) > 4 else ""
    gap = ""
    if blank:
        gap = f"; {blank} comparable place{'s' if blank != 1 else ''} did not measure it"
    return f"{n_used} comparable measured places ({names}{more}){gap}"


__all__ = [
    "ELSEWHERE",
    "FIT_PULL",
    "MIN_POOL",
    "POOL_K",
    "SAME_CITY",
    "SAME_CLIMATE",
    "SAME_REGION",
    "Comparable",
    "comparables",
    "describe",
    "pool_values",
]
