"""Source adapters (M1). ``registered_sources()`` lists every adapter for ``GET /sources``,
including excluded sources kept for audit (constitution VIII, docs/data-sources.md)."""

from __future__ import annotations

from typing import Any

from pingala_ingest.adapters.base import (
    AccessMode,
    ExcludedAdapter,
    FetchResult,
    RateLimit,
    SourceAdapter,
    Tile,
    slugify,
)
from pingala_ingest.adapters.osm import OsmOverpassAdapter, OverpassClient, build_query


class ListingPortalsExcluded(ExcludedAdapter):
    id = "listing-portals"
    name = "Real-estate listing portals (scraping)"
    licence = "Proprietary"
    terms_url = "https://example.invalid/each-portal-terms-of-use"  # one per portal, see register
    attribution = ""
    kinds = ("pricing",)
    excluded_reason = "Terms of use forbid automated collection; registered for audit only."


def registered_sources() -> list[dict[str, Any]]:
    """Adapter descriptions without instantiating network clients."""
    osm = OsmOverpassAdapter.__new__(OsmOverpassAdapter)
    return [osm.describe(), ListingPortalsExcluded().describe()]


__all__ = [
    "AccessMode",
    "ExcludedAdapter",
    "FetchResult",
    "ListingPortalsExcluded",
    "OsmOverpassAdapter",
    "OverpassClient",
    "RateLimit",
    "SourceAdapter",
    "Tile",
    "build_query",
    "registered_sources",
    "slugify",
]
