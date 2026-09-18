"""Source adapter framework (research R9, constitution VIII).

Every public-data source is a ``SourceAdapter`` that declares how it may be accessed
(``official_api`` / ``bulk_download`` / ``excluded``), its licence, terms URL, attribution and rate
limit. ``fetch(tile)`` stores the raw download and returns one UPS ``DatasetRecord`` per data kind;
excluded adapters exist only for audit and never fetch.

A ``Tile`` is a small lon/lat bounding box identified by a kebab-case key.
"""

from __future__ import annotations

import math
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, ClassVar, Literal

from pingala_common.errors import PingalaError
from pingala_schema import validate
from pingala_schema.factories import fid

AccessMode = Literal["official_api", "bulk_download", "excluded"]

EARTH_RADIUS_M = 6_371_008.8
_KEY = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def slugify(text: str) -> str:
    """Kebab-case ASCII key from a display name ("Pune — Kasba Peth" -> "pune-kasba-peth")."""
    ascii_text = text.encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-") or "tile"


@dataclass(frozen=True, slots=True)
class Tile:
    """A lon/lat bounding box ``(min_lon, min_lat, max_lon, max_lat)`` in EPSG:4326."""

    key: str
    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float

    def __post_init__(self) -> None:
        if not _KEY.match(self.key):
            raise PingalaError(
                "VALIDATION_FAILED",
                "Use a short lowercase key with dashes for the tile, for example 'pune-kasba'.",
                detail=f"bad tile key {self.key!r}",
            )
        ok = -180 <= self.min_lon < self.max_lon <= 180 and -85 <= self.min_lat < self.max_lat <= 85
        if not ok:
            raise PingalaError(
                "VALIDATION_FAILED",
                "The bounding box must be min_lon,min_lat,max_lon,max_lat in degrees.",
                detail=f"bad bbox {self.bbox}",
            )

    @classmethod
    def parse(cls, key: str, bbox: str) -> Tile:
        try:
            parts = [float(p) for p in bbox.split(",")]
        except ValueError:
            parts = []
        if len(parts) != 4:
            raise PingalaError(
                "VALIDATION_FAILED",
                "Give the bounding box as four numbers: min_lon,min_lat,max_lon,max_lat.",
                detail=f"bad bbox {bbox!r}",
            )
        return cls(key, *parts)

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        return (self.min_lon, self.min_lat, self.max_lon, self.max_lat)

    @property
    def bbox_label(self) -> str:
        """Canonical text form (6 decimals, ~0.1 m) used for stable ids and cache keys."""
        return ",".join(f"{v:.6f}" for v in self.bbox)

    @property
    def sample_id(self) -> str:
        """Stable CitySample id: same key + bbox => same id (idempotent re-runs)."""
        return str(fid(f"sample:{self.key}:{self.bbox_label}"))

    @property
    def centre(self) -> tuple[float, float]:
        return ((self.min_lon + self.max_lon) / 2, (self.min_lat + self.max_lat) / 2)

    @property
    def width_m(self) -> float:
        lat0 = math.radians(self.centre[1])
        return math.radians(self.max_lon - self.min_lon) * EARTH_RADIUS_M * math.cos(lat0)

    @property
    def height_m(self) -> float:
        return math.radians(self.max_lat - self.min_lat) * EARTH_RADIUS_M

    @property
    def area_km2(self) -> float:
        return self.width_m * self.height_m / 1e6

    def polygon(self) -> dict[str, Any]:
        """UPS Polygon (lon/lat, closed ring, counter-clockwise)."""
        x0, y0, x1, y1 = (round(v, 7) for v in self.bbox)
        return {
            "type": "Polygon",
            "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]],
        }

    def split(self, max_km2: float) -> list[Tile]:
        """Split into a regular grid of sub-tiles, each no larger than ``max_km2``.

        Sub-tiles keep the parent key with a ``-r<row>c<col>`` suffix; order is row-major from the
        south-west so the request sequence is deterministic.
        """
        if max_km2 <= 0:
            raise ValueError("max_km2 must be positive")
        # Cells no wider or taller than sqrt(max) are never larger than max.
        side_m = math.sqrt(max_km2 * 1e6)
        cols = max(1, math.ceil(self.width_m / side_m - 1e-9))
        rows = max(1, math.ceil(self.height_m / side_m - 1e-9))
        dx = (self.max_lon - self.min_lon) / cols
        dy = (self.max_lat - self.min_lat) / rows
        out: list[Tile] = []
        for r in range(rows):
            for c in range(cols):
                out.append(
                    Tile(
                        f"{self.key}-r{r}c{c}" if rows * cols > 1 else self.key,
                        self.min_lon + c * dx,
                        self.min_lat + r * dy,
                        self.max_lon if c == cols - 1 else self.min_lon + (c + 1) * dx,
                        self.max_lat if r == rows - 1 else self.min_lat + (r + 1) * dy,
                    )
                )
        return out


@dataclass(frozen=True, slots=True)
class RateLimit:
    """Politeness contract of a source: one request at a time, a minimum pause between requests
    and exponential backoff on throttling responses."""

    max_concurrent: int = 1
    min_interval_s: float = 1.0
    max_retries: int = 4
    backoff_base_s: float = 15.0
    note: str = ""

    def describe(self) -> str:
        text = f"{self.max_concurrent} request at a time, >= {self.min_interval_s:g} s apart"
        return f"{text}; {self.note}" if self.note else text


@dataclass(slots=True)
class FetchResult:
    """What an adapter acquired for a tile: records plus provenance useful for audit/reports."""

    records: list[dict[str, Any]]
    raw_keys: list[str] = field(default_factory=list)
    source_version: str = ""
    requests_made: int = 0
    cache_hits: int = 0
    payload: Any = None


class SourceAdapter(ABC):
    """Base class for M1 source adapters. Subclasses set the ClassVars and implement ``acquire``."""

    id: ClassVar[str]
    name: ClassVar[str]
    version: ClassVar[str] = "0.1.0"
    access_mode: ClassVar[AccessMode]
    licence: ClassVar[str]
    terms_url: ClassVar[str]
    attribution: ClassVar[str]
    kinds: ClassVar[tuple[str, ...]]
    derived_only: ClassVar[bool] = False
    rate_limit: ClassVar[RateLimit | None] = None
    excluded_reason: ClassVar[str | None] = None

    def describe(self) -> dict[str, Any]:
        """``GET /sources`` entry."""
        out: dict[str, Any] = {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "access_mode": self.access_mode,
            "licence": self.licence,
            "terms_url": self.terms_url,
            "attribution": self.attribution,
            "kinds": list(self.kinds),
            "derived_only": self.derived_only,
            "rate_limit": self.rate_limit.describe() if self.rate_limit else None,
        }
        if self.access_mode == "excluded":
            out["excluded_reason"] = self.excluded_reason or "Excluded by licence review."
        return out

    def fetch(self, tile: Tile) -> list[dict[str, Any]]:
        """Acquire ``tile`` and return schema-valid ``DatasetRecord`` dicts (contract interface)."""
        return self.acquire(tile).records

    @abstractmethod
    def acquire(self, tile: Tile) -> FetchResult: ...

    def dataset_record(
        self,
        tile: Tile,
        kind: str,
        *,
        checksum: str,
        storage_uri: str,
        acquired_at: str,
        source_version: str | None = None,
    ) -> dict[str, Any]:
        """One UPS ``DatasetRecord``. ``storage_uri`` must be a ``StorageUri`` (``store://``,
        ``s3://``; never a local path) and ``source_version`` names the source release, query and
        snapshot (UPS 1.3.0, RFC-0005), the Data Hub's idempotency and re-run key."""
        if self.access_mode == "excluded":
            raise PingalaError(
                "INTERNAL",
                "This data source is excluded and can't be used.",
                detail=f"excluded adapter {self.id} attempted to produce a record",
            )
        if kind not in self.kinds:
            raise ValueError(f"{self.id} does not declare kind {kind!r}")
        record = {
            "id": fid(f"dataset:{self.id}:{tile.key}:{tile.bbox_label}:{kind}:{checksum}"),
            "source_id": self.id,
            "kind": kind,
            "access_mode": self.access_mode,
            "licence": self.licence,
            "terms_url": self.terms_url,
            "attribution": self.attribution,
            "acquired_at": acquired_at,
            "checksum": checksum,
            "storage_uri": storage_uri,
            "derived_only": self.derived_only,
        }
        if source_version:
            record["source_version"] = source_version
        validate("DatasetRecord", record)
        return record


class ExcludedAdapter(SourceAdapter):
    """Registered for audit only (terms forbid automated collection). Never fetches."""

    access_mode = "excluded"

    def acquire(self, tile: Tile) -> FetchResult:
        raise PingalaError(
            "VALIDATION_FAILED",
            f"{self.name} is excluded from data collection: {self.excluded_reason}",
            detail=f"excluded adapter {self.id}",
        )


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
