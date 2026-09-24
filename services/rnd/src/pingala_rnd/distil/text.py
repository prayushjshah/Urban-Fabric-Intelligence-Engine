"""The brief-text featuriser lives in the product (:mod:`pingala_intent.distilled.text`).

Re-exported here so the distillation modules read as one pipeline; there is only ever one
implementation, and it is the one the product runs.
"""

from __future__ import annotations

from pingala_intent.distilled.text import (
    AFTER,
    BEFORE,
    Candidate,
    Vocabulary,
    as_field,
    brief_text_of,
    candidate_vocabulary,
    candidates,
    grams,
    matches,
    quantity_candidates,
    shape,
    words,
)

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
