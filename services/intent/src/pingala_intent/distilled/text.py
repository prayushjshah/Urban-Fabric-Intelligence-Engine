"""Brief text -> features, and the numbers a brief contains -> candidates.

Two jobs, both deterministic and both fitted on the training briefs only.

:class:`Vocabulary` turns a brief into a sparse set of word features (unigrams and bigrams, folded
to lower case with every run of digits replaced by ``#``, so "FSI 4.6" and "FSI 7.2" share the
feature ``fsi #``). The vocabulary is the words the *training* briefs actually used, above a minimum
count, in a fixed order — so a saved reader always knows what column 412 meant.

:func:`candidates` lists every number in a brief with the words around it. The reader student does
not *generate* numbers, it *chooses* one of these: a brief that says "FSI 4.6 but nothing taller
than 9 m" offers 4.6 and 9, and the student learns which slot each belongs in. That is why its
numbers are either exactly what the brief said or absent — it cannot hallucinate 4.7.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

import numpy as np

#: a number, with the thousands separators and the decimal point it may carry
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
WORD = re.compile(r"[a-z]+(?:'[a-z]+)?|%|\d[\d,]*(?:\.\d+)?")
DIGITS = re.compile(r"\d[\d,]*(?:\.\d+)?")
#: words that tell a number what it measures
UNIT_WORDS = {
    "m": "m", "metre": "m", "metres": "m", "meter": "m", "meters": "m",
    "storey": "storeys", "storeys": "storeys", "storey's": "storeys", "floor": "storeys",
    "floors": "storeys", "storeys.": "storeys",
    "%": "pct", "percent": "pct", "pc": "pct",
    "homes": "homes", "home": "homes", "dwellings": "homes", "units": "homes", "flats": "homes",
    "people": "people", "residents": "people", "persons": "people", "population": "people",
    "m2": "m2", "sqm": "m2", "sq": "m2", "ha": "ha", "hectare": "ha", "hectares": "ha",
}
#: how many words of context a candidate carries on each side
BEFORE = 4
AFTER = 3


#: display name -> slug, so a reading that names a place in words lands on the same feature
PLACE_ALIASES = {
    "eixample": "barcelona_eixample", "cerda": "barcelona_eixample",
    "superblock": "barcelona_superblocks", "superilles": "barcelona_superblocks",
    "haussmann": "paris_haussmann", "paris": "paris_haussmann",
    "manhattan": "manhattan", "midtown": "manhattan",
    "amsterdam": "amsterdam_canal_ring", "grachtengordel": "amsterdam_canal_ring",
    "siena": "siena", "copenhagen": "copenhagen", "tokyo": "tokyo",
    "mumbai fort": "mumbai_fort", "fort": "mumbai_fort",
    "pol": "ahmedabad_pol", "ahmedabad": "ahmedabad_pol",
    "singapore": "singapore", "venice": "venice", "venetian": "venice",
    "georgian": "london_georgian", "london": "london_georgian",
    "bloomsbury": "london_georgian",
    "hong kong": "hong_kong", "jaipur": "jaipur",
    "brownstone": "brooklyn", "brooklyn": "brooklyn",
    "barcelona": "barcelona_eixample",
}


def place_slug(name: str) -> str:
    """The slug a named place belongs to, or ``other``.

    Readings name places in words ("Eixample-style chamfered blocks", "Haussmannian"), so the same
    place has to fold to the same feature however the brief said it. A place outside the vocabulary
    lands in ``other`` rather than looking like no place at all.
    """
    low = " ".join(str(name).lower().replace("-", " ").replace("_", " ").split())
    slug = low.replace(" ", "_")
    if slug in PLACE_ALIASES.values():
        return slug
    for needle, known in PLACE_ALIASES.items():
        if needle in low:
            return known
    return "other"


def words(text: str) -> list[str]:
    """Lower-case word tokens; ``%`` is a word of its own so "30 %" and "30%" agree."""
    return WORD.findall(str(text).lower().replace("%", " % "))


def shape(token: str) -> str:
    """``"4.6"`` -> ``"#"``, everything else unchanged: the pattern, not the value."""
    return "#" if DIGITS.fullmatch(token) else token


def grams(text: str) -> list[str]:
    """The unigram and bigram features of a brief (numbers folded to ``#``)."""
    toks = [shape(w) for w in words(text)]
    out = [f"1:{t}" for t in toks]
    out += [f"2:{a} {b}" for a, b in pairwise(toks)]
    return out


@dataclass
class Vocabulary:
    """The feature columns, in a fixed order. Fitted on the training briefs only."""

    terms: list[str] = field(default_factory=list)
    _index: dict[str, int] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._index = {t: i for i, t in enumerate(self.terms)}

    @classmethod
    def fit(cls, texts: Iterable[str], *, min_count: int = 3, max_terms: int = 4000) -> Vocabulary:
        from collections import Counter

        counts: Counter[str] = Counter()
        for text in texts:
            counts.update(set(grams(text)))
        kept = [(term, n) for term, n in counts.items() if n >= min_count]
        # most frequent first, then alphabetically: no tie depends on dict order
        kept.sort(key=lambda pair: (-pair[1], pair[0]))
        return cls([term for term, _ in kept[:max_terms]])

    def __len__(self) -> int:
        return len(self.terms)

    def row(self, features: Iterable[str]) -> np.ndarray:
        out = np.zeros(len(self.terms), dtype=np.float64)
        for name in features:
            i = self._index.get(name)
            if i is not None:
                out[i] = 1.0
        return out

    def text_row(self, text: str) -> np.ndarray:
        return self.row(grams(text))

    def matrix(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, len(self.terms)), dtype=np.float64)
        return np.vstack([self.text_row(t) for t in texts])


# ------------------------------------------------------------------------------ the numbers


@dataclass(frozen=True)
class Candidate:
    """One number in a brief, with what surrounds it."""

    value: float
    index: int
    unit: str
    before: tuple[str, ...]
    after: tuple[str, ...]

    def features(self) -> list[str]:
        out = [f"u:{self.unit}", f"i:{min(self.index, 3)}", f"mag:{_magnitude(self.value)}"]
        out += [f"b{k + 1}:{shape(w)}" for k, w in enumerate(self.before)]
        out += [f"a{k + 1}:{shape(w)}" for k, w in enumerate(self.after)]
        out += [f"bw:{shape(w)}" for w in self.before]
        out += [f"aw:{shape(w)}" for w in self.after]
        if self.before:
            out.append(f"b2g:{shape(self.before[-1])} #")
        if self.after:
            out.append(f"a2g:# {shape(self.after[0])}")
        return out


def _magnitude(value: float) -> str:
    if value <= 0:
        return "0"
    for edge, name in ((1.0, "tiny"), (10.0, "ones"), (100.0, "tens"), (1000.0, "hundreds"),
                       (100_000.0, "thousands")):
        if value < edge:
            return name
    return "huge"


def candidates(text: str) -> list[Candidate]:
    """Every number in the brief, in order, with the words round it."""
    toks = words(text)
    out: list[Candidate] = []
    for i, tok in enumerate(toks):
        if not DIGITS.fullmatch(tok):
            continue
        value = float(tok.replace(",", ""))
        after = tuple(toks[i + 1: i + 1 + AFTER])
        before = tuple(toks[max(0, i - BEFORE): i])
        unit = next((UNIT_WORDS[w] for w in after[:2] if w in UNIT_WORDS), "")
        if not unit:
            unit = next((UNIT_WORDS[w] for w in reversed(before[-2:]) if w in UNIT_WORDS), "")
        out.append(Candidate(value, len(out), unit, before, after))
    return out


def candidate_vocabulary(texts: Iterable[str], *, min_count: int = 3,
                         max_terms: int = 4000) -> Vocabulary:
    """The feature columns for candidate selection, fitted on the training briefs."""
    from collections import Counter

    counts: Counter[str] = Counter()
    for text in texts:
        for cand in candidates(text):
            counts.update(set(cand.features()))
    kept = [(term, n) for term, n in counts.items() if n >= min_count]
    kept.sort(key=lambda pair: (-pair[1], pair[0]))
    return Vocabulary([term for term, _ in kept[:max_terms]])


def matches(field_name: str, wanted: float, candidate: float) -> bool:
    """Whether a candidate number *is* the value the teacher put in ``field_name``.

    Shares are the one place the units differ: a brief says "30% open space" and a reading says
    ``0.3``, so a share matches both 0.3 and 30. Everything else must match to a rounding error.
    """
    if field_name == "open_space_share":
        return abs(candidate - wanted) < 1e-6 or abs(candidate / 100.0 - wanted) < 1e-6
    return abs(candidate - wanted) < 1e-6


def as_field(field_name: str, candidate: float) -> float:
    """The chosen candidate as the field wants it (a percentage becomes a share)."""
    if field_name == "open_space_share" and candidate > 1.0:
        return candidate / 100.0
    return candidate


def quantity_candidates(text: str) -> list[tuple[str, Candidate]]:
    """Candidates whose unit makes them an amount (homes, people, floor area), with the UPS kind."""
    kinds = {"homes": "homes", "people": "population", "m2": "built_up_area_m2"}
    out = []
    for cand in candidates(text):
        kind = kinds.get(cand.unit)
        if kind is None:
            continue
        joined = " ".join(cand.after)
        if "per ha" in joined or "ha" in cand.after[:2]:
            kind = "dwellings_per_ha" if kind == "homes" else (
                "persons_per_ha" if kind == "population" else kind)
        out.append((kind, cand))
    return out


def brief_text_of(item: Mapping[str, Any]) -> str:
    return str((item.get("brief") or {}).get("text") or "")


__all__ = [
    "AFTER",
    "BEFORE",
    "Candidate",
    "Vocabulary",
    "as_field",
    "brief_text_of",
    "candidate_vocabulary",
    "candidates",
    "grams",
    "matches",
    "quantity_candidates",
    "shape",
    "words",
]
