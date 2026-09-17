"""Deterministic embeddings used until learned encoders are available.

- ``text_embedding``: signed feature hashing of word unigrams and bigrams (plus a tiny synonym
  expansion) into ``TEXT_DIM`` dimensions, L2-normalised. Cosine similarity approximates weighted
  lexical overlap. Uses BLAKE2b, never Python's salted ``hash()``, so it is stable across runs.
- ``form_embedding`` / ``feel_embedding``: centred (value - 0.5), zero-padded vectors in the fixed
  dimensions of the pgvector columns (see migrations/0003_vectors.sql).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from itertools import pairwise

import numpy as np
from numpy.typing import NDArray

TEXT_DIM = 384
FORM_DIM = 256
FEEL_DIM = 8
TEXT_MODEL = "hashing-bigram-v1"

FEEL_KEYS: tuple[str, ...] = (
    "enclosure",
    "complexity",
    "legibility",
    "human_scale",
    "transparency",
    "imageability",
    "safety",
    "liveliness",
)

Vector = NDArray[np.float64]

# Query-side expansions from everyday words to library tag vocabulary.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "medieval": ("organic", "narrow-lanes"),
    "winding": ("organic",),
    "twisting": ("organic",),
    "alleys": ("narrow-lanes",),
    "lanes": ("narrow-lanes",),
    "galis": ("narrow-lanes",),
    "bazaar": ("market",),
    "bazaars": ("market",),
    "souk": ("market",),
    "river": ("waterfront", "ghat"),
    "riverfront": ("waterfront",),
    "seafront": ("waterfront",),
    "canals": ("canal",),
    "courtyards": ("courtyard",),
    "patios": ("courtyard",),
    "arcades": ("arcade",),
    "colonnades": ("arcade",),
    "shophouses": ("shophouse",),
    "hilly": ("hill-town",),
    "hills": ("hill-town",),
    "hillside": ("hill-town",),
    "sectors": ("superblock",),
    "sector": ("superblock",),
    "walled": ("fortified",),
    "squares": ("squares", "plazas"),
    "plazas": ("plazas", "squares"),
    "green": ("trees", "garden-city"),
    "leafy": ("trees",),
    "grid-iron": ("grid",),
    "gridded": ("grid",),
    "car-free": ("pedestrian", "car-free"),
    "pedestrianised": ("pedestrian",),
    "dense": ("high-density",),
}

_TOKEN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def tokens(text: str) -> list[str]:
    """Lower-case word tokens; hyphenated words are kept whole and also split into parts."""
    out: list[str] = []
    for tok in _TOKEN.findall(text.lower()):
        out.append(tok)
        if "-" in tok:
            out.extend(tok.split("-"))
    return out


def _bucket(feature: str) -> tuple[int, float]:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    n = int.from_bytes(digest, "big")
    return n % TEXT_DIM, 1.0 if (n >> 63) & 1 else -1.0


def text_embedding(text: str, expand_synonyms: bool = False) -> Vector:
    """Hashed bag-of-words (unigrams weight 1, bigrams weight 0.5), L2-normalised."""
    vec = np.zeros(TEXT_DIM)
    toks = tokens(text)
    if expand_synonyms:
        extra: list[str] = []
        for t in toks:
            extra.extend(SYNONYMS.get(t, ()))
            if len(t) > 4 and t.endswith("s"):
                extra.append(t[:-1])
        toks = toks + extra
    for t in toks:
        i, sign = _bucket("u:" + t)
        vec[i] += sign
    for a, b in pairwise(toks):
        i, sign = _bucket(f"b:{a} {b}")
        vec[i] += 0.5 * sign
    return _unit(vec)


def sample_text(
    name: str,
    city: str,
    country: str,
    region: str,
    style_tags: Iterable[str],
    era_tags: Iterable[str],
    description: str,
) -> str:
    """Canonical retrieval text for a sample. Tags are repeated to weight them above prose."""
    tags = " ".join(style_tags)
    eras = " ".join(era_tags)
    place = f"{city} {country} {region.replace('_', ' ')}"
    return f"{name}. {place}. {tags}. {tags}. {eras}. {description}"


def form_embedding(features: Sequence[float]) -> Vector:
    if len(features) > FORM_DIM:
        raise ValueError(f"form vector has {len(features)} features; column holds {FORM_DIM}")
    vec = np.zeros(FORM_DIM)
    vec[: len(features)] = np.asarray(features, dtype=float) - 0.5
    return vec


def feel_embedding(scores: Mapping[str, float]) -> Vector:
    """Centred feel scores in FEEL_KEYS order; missing dimensions are neutral (0)."""
    unknown = set(scores) - set(FEEL_KEYS)
    if unknown:
        raise ValueError(f"unknown feel dimensions: {sorted(unknown)}")
    return np.array([scores[k] - 0.5 if k in scores else 0.0 for k in FEEL_KEYS], dtype=float)


def cosine(a: Vector, b: Vector) -> float:
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def _unit(vec: Vector) -> Vector:
    n = float(np.linalg.norm(vec))
    return vec / n if n > 0 else vec
