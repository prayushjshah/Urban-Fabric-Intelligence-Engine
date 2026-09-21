"""Rank method records against a design context and return compact cards within a token budget.

Ranking, highest first:
1. context tags that match the record's ``applies_when.tags`` (2 points each);
2. feature ranges: site area inside the record's ``site_ha`` range (+1) or far outside it (-1);
3. light BM25 on the record text (card, family, steps, metrics), scaled to 0..1;
4. a small prior from the record's ``fit`` for Pingala (0.1 per point).
Ties break on id, so the same query always returns the same answer. No network, no ML.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from pingala_methods.store import Record, estimate_tokens, load_records, load_sources, with_sources

STAGES = (
    "network",
    "blocks",
    "plots",
    "use_density",
    "massing",
    "open_space",
    "evaluation",
    "optimisation",
)
STAGE_ALIASES = {
    "streets": "network",
    "roads": "network",
    "street": "network",
    "block": "blocks",
    "parcels": "plots",
    "plot": "plots",
    "subdivision": "plots",
    "use": "use_density",
    "density": "use_density",
    "landuse": "use_density",
    "land_use": "use_density",
    "buildings": "massing",
    "heights": "massing",
    "parks": "open_space",
    "open": "open_space",
    "green": "open_space",
    "eval": "evaluation",
    "evaluate": "evaluation",
    "optimise": "optimisation",
    "optimize": "optimisation",
    "optimization": "optimisation",
}

#: context tag -> phrases that imply it (matched on whole words, lower case)
TAG_WORDS: dict[str, tuple[str, ...]] = {
    "organic": ("organic", "irregular", "informal", "curving", "curvilinear"),
    "irregular": ("irregular", "odd shaped", "odd-shaped"),
    "grid": ("grid", "orthogonal", "gridiron", "rectilinear"),
    "waterfront": (
        "waterfront",
        "river",
        "riverfront",
        "coast",
        "coastal",
        "lake",
        "sea",
        "creek",
        "canal",
        "harbour",
        "harbor",
    ),
    "flood": ("flood", "flooding", "floods", "monsoon", "stormwater", "runoff", "drainage"),
    "slope": (
        "slope",
        "sloping",
        "hilly",
        "hill",
        "terrain",
        "contour",
        "contours",
        "topography",
        "steep",
    ),
    "existing_stubs": (
        "existing stubs",
        "stubs",
        "stub",
        "existing streets",
        "context streets",
        "surrounding streets",
        "street stubs",
        "connect to context",
        "context connection",
        "connectivity",
    ),
    "heritage": ("heritage", "historic", "old city", "walled city", "pol", "pols", "conservation"),
    "heritage_core": ("heritage core", "old city", "walled city", "gaothan", "historic core"),
    "transit": ("transit", "metro", "bus", "rail", "station", "brts", "tram", "tod"),
    "tod": ("tod", "transit oriented", "transit-oriented"),
    "walkable": (
        "walkable",
        "walkability",
        "pedestrian",
        "walk",
        "walking",
        "15 minute",
        "15-minute",
    ),
    "greenfield": ("greenfield", "new town", "vacant", "undeveloped", "empty site"),
    "brownfield": (
        "brownfield",
        "redevelopment",
        "redevelop",
        "mill land",
        "industrial land",
        "cluster redevelopment",
    ),
    "infill": ("infill", "retrofit", "regeneration"),
    "mixed_use": ("mixed use", "mixed-use", "live work", "live-work", "commercial"),
    "new_town": ("new town", "new city", "township"),
    "hot_dry": ("hot dry", "hot-dry", "arid", "desert", "semi arid", "semi-arid"),
    "hot_humid": ("hot humid", "hot-humid", "humid", "tropical"),
    "cold": ("cold", "snow", "permafrost", "winter city"),
    "high_density": ("high density", "high-density", "dense", "high rise", "high-rise", "towers"),
    "medium_density": ("medium density", "medium-density", "mid rise", "mid-rise"),
    "low_density": ("low density", "low-density", "low rise", "low-rise", "villas", "plotted"),
    "regional": ("regional", "metropolitan", "city scale", "city-scale"),
    "growth": ("growth", "expansion", "sprawl"),
}
STOP = {
    "a",
    "an",
    "and",
    "the",
    "of",
    "in",
    "on",
    "for",
    "to",
    "with",
    "by",
    "at",
    "or",
    "is",
    "site",
    "ha",
    "hectare",
    "hectares",
    "m",
    "km",
    "sq",
    "near",
    "we",
    "our",
    "want",
    "need",
}
_WORD = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class Context:
    tags: frozenset[str] = frozenset()
    site_ha: float | None = None
    density: str | None = None  # low | medium | high
    terms: tuple[str, ...] = ()


@dataclass
class Hit:
    id: str
    score: float
    card: str
    record: Record


@dataclass
class QueryResult:
    context: Context
    stage: str | None
    hits: list[Hit]
    cards: list[str] = field(default_factory=list)
    records: list[Record] = field(default_factory=list)

    @property
    def ids(self) -> list[str]:
        return [h.id for h in self.hits]

    @property
    def text(self) -> str:
        return "\n".join(self.cards)

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.text)


def _phrase_in(phrase: str, text: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text) is not None


def _density_band(fsi: float | None = None, pph: float | None = None) -> str | None:
    if fsi is not None:
        return "low" if fsi < 1.5 else "medium" if fsi < 3.0 else "high"
    if pph is not None:
        return "low" if pph < 300 else "medium" if pph < 700 else "high"
    return None


def parse_context(context: dict[str, Any] | str | None) -> Context:
    """Read tags, site area and density from free text ("organic, waterfront, 12 ha") or a dict
    (``{"tags": [...], "site_ha": 12, "density": "high", "fsi": 3.0, "text": "..."}``)."""
    if context is None:
        return Context()
    if isinstance(context, str):
        text = context.lower()
        data: dict[str, Any] = {}
    else:
        data = dict(context)
        text = str(data.get("text", "")).lower()
    tags = {t for t, words in TAG_WORDS.items() if any(_phrase_in(w, text) for w in words)}
    raw_tags = data.get("tags", [])
    tags |= {
        str(t).strip().lower().replace(" ", "_").replace("-", "_")
        for t in ([raw_tags] if isinstance(raw_tags, str) else raw_tags)
    }
    site_ha = data.get("site_ha")
    if site_ha is None:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:ha\b|hectares?\b)", text)
        k = re.search(r"(\d+(?:\.\d+)?)\s*(?:km2|sq\.?\s*km|square kilomet)", text)
        a = re.search(r"(\d+(?:\.\d+)?)\s*(?:acres?\b)", text)
        site_ha = (
            float(m.group(1))
            if m
            else float(k.group(1)) * 100
            if k
            else float(a.group(1)) * 0.4047
            if a
            else None
        )
    fsi = data.get("fsi")
    if fsi is None:
        f = re.search(r"\b(?:fsi|far)\s*(?:of\s*)?(\d+(?:\.\d+)?)", text)
        fsi = float(f.group(1)) if f else None
    p = re.search(r"(\d+)\s*(?:pph|persons? per ha|people per ha)", text)
    density = data.get("density") or _density_band(fsi, float(p.group(1)) if p else None)
    if density is None:
        for band in ("high", "medium", "low"):
            if f"{band}_density" in tags:
                density = band
                break
    if density:
        tags.add(f"{density}_density")
    terms = tuple(w for w in _WORD.findall(text) if w not in STOP and not w.isdigit())
    return Context(frozenset(tags), float(site_ha) if site_ha is not None else None, density, terms)


def _doc(r: Record) -> list[str]:
    parts = [
        r["card"],
        r["family"].replace("-", " "),
        r["stage"],
        " ".join(r["steps"]),
        " ".join(r["metrics"]),
        " ".join(r["applies_when"]["tags"]).replace("_", " "),
    ]
    return _WORD.findall(" ".join(parts).lower())


def _bm25(
    docs: list[list[str]], terms: tuple[str, ...], k1: float = 1.2, b: float = 0.75
) -> list[float]:
    if not terms or not docs:
        return [0.0] * len(docs)
    n = len(docs)
    avg = sum(len(d) for d in docs) / n
    df = Counter(t for d in docs for t in set(d))
    out = []
    for d in docs:
        tf = Counter(d)
        s = 0.0
        for t in set(terms):
            if tf[t]:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                s += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * len(d) / avg))
        out.append(s)
    top = max(out) or 1.0
    return [x / top for x in out]


def _site_score(ctx: Context, r: Record) -> float:
    rng = r["applies_when"].get("site_ha")
    if ctx.site_ha is None or not rng:
        return 0.0
    lo, hi = rng
    if lo <= ctx.site_ha <= hi:
        return 1.0
    ratio = lo / ctx.site_ha if ctx.site_ha < lo else ctx.site_ha / hi
    return -0.5 if ratio <= 2 else -1.0


def normalise_stage(stage: str | None) -> str | None:
    if stage is None or stage == "" or stage == "all":
        return None
    s = stage.strip().lower().replace("-", "_").replace(" ", "_")
    s = STAGE_ALIASES.get(s, s)
    if s not in STAGES:
        raise ValueError(f"unknown stage {stage!r}; use one of: {', '.join(STAGES)}")
    return s


def card_line(r: Record) -> str:
    """The compact line a prompt sees: id, family, card and where it plugs into the kernel."""
    hook = r["hook"].split("::")[-1]
    return f"- {r['id']} [{r['family']}; {r['source']}] {r['card']} Hook: {hook}"


def query(
    stage: str | None = None,
    context: dict[str, Any] | str | None = None,
    k: int = 5,
    budget_tokens: int = 400,
    full: bool = False,
    records: list[Record] | None = None,
) -> QueryResult:
    """Best ``k`` records for ``stage`` and ``context``; cards stop before ``budget_tokens``.

    ``full=True`` also returns the full records (sources expanded to citations) for the hits
    whose cards were included.
    """
    stage_n = normalise_stage(stage)
    ctx = parse_context(context)
    pool = load_records() if records is None else sorted(records, key=lambda r: r["id"])
    if stage_n:
        pool = [r for r in pool if r["stage"] == stage_n]
    text = _bm25([_doc(r) for r in pool], ctx.terms)
    scored = []
    for r, t in zip(pool, text, strict=True):
        tags = len(ctx.tags & set(r["applies_when"]["tags"]))
        score = round(2.0 * tags + _site_score(ctx, r) + t + 0.1 * r["fit"], 6)
        scored.append(Hit(r["id"], score, card_line(r), r))
    scored.sort(key=lambda h: (-h.score, h.id))
    result = QueryResult(ctx, stage_n, [])
    used = 0
    for hit in scored[: max(0, k)]:
        cost = estimate_tokens(hit.card) + (1 if result.cards else 0)
        if used + cost > budget_tokens:
            break
        result.hits.append(hit)
        result.cards.append(hit.card)
        used += cost
    if full:
        sources = load_sources()
        result.records = [with_sources(h.record, sources) for h in result.hits]
    return result


def stats(records: list[Record] | None = None) -> dict[str, dict[str, int]]:
    rows = load_records() if records is None else records
    return {
        "stage": dict(sorted(Counter(r["stage"] for r in rows).items())),
        "family": dict(sorted(Counter(r["family"] for r in rows).items())),
        "source": dict(sorted(Counter(r["source"] for r in rows).items())),
    }
