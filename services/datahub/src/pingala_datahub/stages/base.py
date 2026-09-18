"""Stage contract shared by every collection stage (fast and heavy).

A stage fetches ONE layer from ONE open source for ONE cell and returns immutable results.
It must be:
- idempotent: same (cell, source_version) => same checksum, and it may use a disk cache;
- polite: respect ``rate_limit``; network code lives behind ``fetch`` so tests use recorded
  fixtures;
- honest: estimated values are flagged, and missing data is returned as
  ``StageResult(missing=True)``, never faked;
- responsible: ``licence`` / ``terms_url`` / ``attribution`` must match a row in
  docs/data-sources.md (mirrored in services/datahub/sources.yaml); imagery-derived stages set
  ``derived_only=True`` and never return images or personal data.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

from pingala_datahub.cells import Cell

Speed = Literal["fast", "heavy", "registry"]
Layer = Literal[
    "streets", "buildings", "land_use", "open_space", "trees", "pois", "transit",
    "heights", "terrain", "greenery", "climate", "population", "imagery_measurements",
    "land_rates", "plan_zones",
]


@dataclass(frozen=True)
class RateLimit:
    requests_per_minute: float
    max_concurrent: int = 1


@dataclass
class StageItem:
    """One reviewable feature (or raster summary) produced by a stage."""

    external_ref: str  # e.g. "osm:way/123", "overture:08b...", "ghsl:cell"
    geometry: dict[str, Any] | None  # GeoJSON in WGS84 (None for cell-level summaries)
    attributes: dict[str, Any]  # e.g. {"class": "local", "width_m": 9.0, "width_estimated": True}
    estimation: dict[str, Any] | None = None  # {"method": ..., "inputs": {...}, "confidence": 0..1}


@dataclass
class StageResult:
    source_id: str
    layer: Layer
    cell_key: str
    source_version: str
    licence: str
    terms_url: str
    attribution: str
    access_mode: Literal["official_api", "bulk_download"]
    derived_only: bool
    checksum: str  # "sha256:<hex>" of the canonical raw payload
    raw_uri: str  # UPS StorageUri of the raw payload (store://<key under the cache>, s3://...)
    items: list[StageItem] = field(default_factory=list)
    missing: bool = False  # source had no data for this cell (stated, not faked)
    message: str = ""  # plain-language note (e.g. "No footprints published for this area")


class Stage(ABC):
    """Base class for all stages. Subclasses set the class attributes and implement ``run``."""

    source_id: str
    layer: Layer
    speed: Speed
    licence: str
    terms_url: str
    attribution: str
    access_mode: Literal["official_api", "bulk_download"]
    derived_only: bool = False
    rate_limit: RateLimit = RateLimit(requests_per_minute=10)

    @abstractmethod
    def source_version(self) -> str:
        """Version/release of the source (e.g. Overture release date, OSM base timestamp)."""

    @abstractmethod
    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        """Collect this stage's layer for one cell."""

    def prefetch(  # noqa: B027 - optional hook with a no-op default
        self, cells: list[Cell], *, cache_dir: str, refresh: bool = False
    ) -> None:
        """Optional: fetch several cells in one polite request before ``run`` is called per cell
        (e.g. one bbox query for a whole on-demand area). Default: nothing to do."""
