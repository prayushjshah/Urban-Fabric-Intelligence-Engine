"""Pingala methods catalogue: how cities are built up computationally, as small queryable records.

Records live in ``libs/methods/data/methods.jsonl`` (one method use per line, our own words) with
citations in ``sources.json``. ``query`` ranks them for a stage and design context and returns
compact prompt cards within a token budget.
"""

from pingala_methods.query import (
    STAGES,
    Context,
    Hit,
    QueryResult,
    card_line,
    parse_context,
    query,
    stats,
)
from pingala_methods.store import (
    data_dir,
    estimate_tokens,
    load_records,
    load_sources,
    validate,
    with_sources,
)

__all__ = [
    "STAGES",
    "Context",
    "Hit",
    "QueryResult",
    "card_line",
    "data_dir",
    "estimate_tokens",
    "load_records",
    "load_sources",
    "parse_context",
    "query",
    "stats",
    "validate",
    "with_sources",
]
