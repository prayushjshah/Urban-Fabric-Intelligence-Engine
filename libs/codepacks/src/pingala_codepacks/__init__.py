"""Declarative code packs evaluated into UPS hard constraints (Constitution V).

Rule files live in ``libs/codepacks/rules/<pack>/*.yaml`` and follow ``pack.schema.json``. Each rule
is a decision table over named inputs (area type, zone, road width, plot area, use…); the first
matching case wins. Evaluation is deterministic, cites the clause for every value, and reports
inputs it needs rather than guessing them.
"""

from pingala_codepacks.evaluator import (
    Advisory,
    Evaluation,
    MissingInput,
    UncheckedLimit,
    evaluate,
    load_pack,
    pack_inputs,
    packs,
)

__all__ = [
    "Advisory",
    "Evaluation",
    "MissingInput",
    "UncheckedLimit",
    "evaluate",
    "load_pack",
    "pack_inputs",
    "packs",
]
