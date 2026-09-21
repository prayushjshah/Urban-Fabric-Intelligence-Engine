"""Rank typology profiles against a design context; compact cards within a token budget.

Context parsing reuses the methods catalogue (``pingala_methods.parse_context``: climate tags such
as ``hot_humid``, density, heritage, organic, grid ...) plus typology words ("perimeter", "row
houses", "villas", "podium" ...), region / country words and a few climate words the methods tags
lack (mediterranean, temperate, subtropical).

Score, highest first:
1. typology named in the text: +3;
2. climate: profile group equals a context climate +2, related climate +1 (hot_humid <->
   subtropical_humid); a region match +1.5;
3. density / character affinity of the typology (table ``AFFINITY``): +1 per matching tag;
4. evidence: +0.25 x log10(1 + blocks + plots); the ``all`` group -0.5 when the context names a
   climate or region (a local profile is preferred);
5. one profile per typology unless ``k`` is larger than the number of typologies that scored.
Ties break on id. No network, no ML.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from pingala_typology.classify import TYPOLOGY_WORDS
from pingala_typology.profiles import estimate_tokens

CLIMATE_WORDS: Final[dict[str, tuple[str, ...]]] = {
    "hot_humid": ("hot humid", "hot-humid", "humid", "tropical", "monsoon", "equatorial"),
    "hot_dry": ("hot dry", "hot-dry", "arid", "desert", "semi arid", "semi-arid"),
    "mediterranean": ("mediterranean",),
    "temperate_oceanic": ("temperate", "oceanic", "mild", "maritime"),
    "subtropical_humid": ("subtropical", "sub-tropical", "humid subtropical"),
    "cold": ("cold", "snow", "nordic", "continental", "winter"),
}
RELATED: Final = {
    "hot_humid": ("subtropical_humid",),
    "subtropical_humid": ("hot_humid",),
    "hot_dry": ("mediterranean",),
    "mediterranean": ("hot_dry", "temperate_oceanic"),
    "temperate_oceanic": ("cold", "mediterranean"),
    "cold": ("temperate_oceanic",),
}
REGION_WORDS: Final[dict[str, tuple[str, ...]]] = {
    "south_asia": (
        "india",
        "indian",
        "mumbai",
        "pune",
        "delhi",
        "ahmedabad",
        "south asia",
        "bangladesh",
        "pakistan",
        "nepal",
        "sri lanka",
    ),
    "southeast_asia": (
        "singapore",
        "jakarta",
        "manila",
        "hanoi",
        "southeast asia",
        "indonesia",
        "vietnam",
        "malaysia",
        "thailand",
        "bangkok",
    ),
    "east_asia": (
        "china",
        "japan",
        "beijing",
        "tokyo",
        "shanghai",
        "osaka",
        "kyoto",
        "korea",
        "east asia",
    ),
    "europe": (
        "europe",
        "european",
        "amsterdam",
        "barcelona",
        "paris",
        "london",
        "berlin",
        "copenhagen",
        "stockholm",
        "zurich",
        "helsinki",
    ),
    "north_america": ("usa", "america", "new york", "nyc", "north america", "canada"),
    "latin_america": (
        "latin america",
        "brazil",
        "mexico",
        "colombia",
        "peru",
        "buenos aires",
        "havana",
    ),
    "africa": ("africa", "african", "cairo", "lagos", "nairobi", "zanzibar", "marrakech"),
    "west_asia": ("middle east", "iran", "turkey", "istanbul", "gulf", "west asia"),
    "oceania": ("australia", "new zealand", "melbourne", "sydney", "auckland"),
}
#: context tag -> typologies it favours (density / character)
AFFINITY: Final[dict[str, tuple[str, ...]]] = {
    "high_density": (
        "closed_perimeter_block",
        "point_block_on_podium",
        "tower_in_park",
        "informal_organic",
        "slab",
    ),
    "medium_density": (
        "open_perimeter_block",
        "terrace_row",
        "closed_perimeter_block",
        "slab",
        "courtyard_house",
    ),
    "low_density": ("detached_pavilion", "semi_detached", "terrace_row"),
    "heritage": ("closed_perimeter_block", "courtyard_house", "terrace_row", "informal_organic"),
    "heritage_core": ("courtyard_house", "informal_organic", "terrace_row"),
    "organic": ("informal_organic", "courtyard_house"),
    "grid": ("closed_perimeter_block", "open_perimeter_block", "terrace_row"),
    "mixed_use": ("closed_perimeter_block", "point_block_on_podium", "terrace_row"),
    "residential": (
        "open_perimeter_block",
        "terrace_row",
        "slab",
        "detached_pavilion",
        "semi_detached",
    ),
    "hot_humid": ("detached_pavilion", "open_perimeter_block", "point_block_on_podium"),
    "hot_dry": ("courtyard_house", "closed_perimeter_block", "informal_organic"),
    "walkable": ("closed_perimeter_block", "terrace_row", "open_perimeter_block"),
    "transit": ("point_block_on_podium", "closed_perimeter_block"),
    "tod": ("point_block_on_podium", "closed_perimeter_block"),
}


def _phrase_in(phrase: str, text: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text) is not None


@dataclass(frozen=True)
class TypContext:
    tags: frozenset[str] = frozenset()
    climates: frozenset[str] = frozenset()
    regions: frozenset[str] = frozenset()
    typologies: frozenset[str] = frozenset()


@dataclass
class Hit:
    id: str
    score: float
    card: str
    profile: dict[str, Any]


@dataclass
class QueryResult:
    context: TypContext
    hits: list[Hit] = field(default_factory=list)
    cards: list[str] = field(default_factory=list)

    @property
    def ids(self) -> list[str]:
        return [h.id for h in self.hits]

    @property
    def text(self) -> str:
        return "\n".join(self.cards)

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.text)


def parse_context(context: str | dict[str, Any] | None) -> TypContext:
    if context is None:
        return TypContext()
    text = (context if isinstance(context, str) else str(context.get("text", ""))).lower()
    tags: set[str] = set()
    try:
        from pingala_methods import parse_context as methods_context

        tags |= set(methods_context(context).tags)
    except ImportError:  # pragma: no cover - methods is a dependency
        pass
    if _phrase_in("residential", text) or _phrase_in("housing", text):
        tags.add("residential")
    climates = {c for c, words in CLIMATE_WORDS.items() if any(_phrase_in(w, text) for w in words)}
    climates |= {t for t in tags if t in CLIMATE_WORDS}
    regions = {r for r, words in REGION_WORDS.items() if any(_phrase_in(w, text) for w in words)}
    typs = {t for t, words in TYPOLOGY_WORDS.items() if any(_phrase_in(w, text) for w in words)}
    if isinstance(context, dict):
        climates |= set(context.get("climates", []))
        regions |= set(context.get("regions", []))
        typs |= set(context.get("typologies", []))
    return TypContext(frozenset(tags), frozenset(climates), frozenset(regions), frozenset(typs))


def load_profiles(path: Path) -> list[dict[str, Any]]:
    rows = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    return sorted(rows, key=lambda p: p["id"])


def score(ctx: TypContext, p: dict[str, Any]) -> float:
    s = 0.0
    typ = p["typology"]
    if typ in ctx.typologies:
        s += 3.0
    kind, value = p["group"]["kind"], p["group"]["value"]
    if kind == "climate":
        if value in ctx.climates:
            s += 2.0
        elif any(value in RELATED.get(c, ()) for c in ctx.climates):
            s += 1.0
        elif ctx.climates:
            s -= 1.0
    elif kind == "region":
        if value in ctx.regions:
            s += 1.5
        elif ctx.regions:
            s -= 1.0
    elif ctx.climates or ctx.regions:
        s -= 0.5
    s += sum(1.0 for tag in ctx.tags | ctx.climates if typ in AFFINITY.get(tag, ()))
    if typ == "mixed":
        s -= 0.5
    s += 0.25 * math.log10(1 + p["n_blocks"] + p["n_plots"])
    return round(s, 6)


def query(
    profiles: list[dict[str, Any]],
    context: str | dict[str, Any] | None = None,
    k: int = 3,
    budget_tokens: int = 200,
) -> QueryResult:
    ctx = parse_context(context)
    ranked = sorted(
        (Hit(p["id"], score(ctx, p), p["card"], p) for p in profiles),
        key=lambda h: (-h.score, h.id),
    )
    result = QueryResult(ctx)
    chosen: list[Hit] = []
    seen: set[str] = set()
    for h in ranked:  # best profile of each typology first
        if h.profile["typology"] not in seen:
            chosen.append(h)
            seen.add(h.profile["typology"])
    picked = {h.id for h in chosen}
    chosen += [h for h in ranked if h.id not in picked]
    used = 0
    for hit in chosen[: max(0, k)]:
        cost = estimate_tokens(hit.card) + (1 if result.cards else 0)
        if used + cost > budget_tokens:
            break
        result.hits.append(hit)
        result.cards.append(hit.card)
        used += cost
    return result
