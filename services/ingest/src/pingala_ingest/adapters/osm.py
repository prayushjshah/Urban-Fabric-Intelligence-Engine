"""OpenStreetMap adapter over the Overpass API (small development tiles).

Usage policy (https://wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances and
https://dev.overpass-api.de/overpass-doc/en/preface/commons.html):

- one request at a time (a process-wide lock) with a minimum pause between requests;
- exponential backoff on 429 / 502 / 503 / 504 and Overpass "runtime error" remarks, honouring
  ``Retry-After``;
- requests are no larger than ``ingest_max_request_km2`` (1 km² by default): larger tiles are split;
- every response is cached on disk (``data/raw/osm/...``, gitignored) keyed by the exact query, so
  re-runs never download again unless ``refresh=True``;
- a configurable User-Agent that names the application (never a personal e-mail address).

Bulk or production acquisition must use planet/regional extracts or a self-hosted Overpass instance
(``OVERPASS_URL``), as recorded in ``docs/data-sources.md``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar

import httpx
from pingala_common.errors import PingalaError
from pingala_common.storage import ObjectStorage, sha256_bytes

from pingala_ingest.adapters.base import (
    FetchResult,
    RateLimit,
    SourceAdapter,
    Tile,
    utc_now_iso,
)

log = logging.getLogger("pingala.ingest.osm")

QUERY_VERSION = "osm-overpass-q1"
OSM_KINDS: tuple[str, ...] = (
    "streets",
    "footprints",
    "heights",
    "land_use",
    "open_space",
    "trees",
    "pois",
)
RETRY_STATUS = frozenset({429, 502, 503, 504})


def build_query(tile: Tile, timeout_s: int = 60) -> str:
    """Overpass QL for every layer we use, in one request per (sub-)tile.

    ``out geom`` returns way/relation geometry inline, so no second request for nodes is needed.
    """
    s, w, n, e = tile.min_lat, tile.min_lon, tile.max_lat, tile.max_lon
    bb = f"{s:.7f},{w:.7f},{n:.7f},{e:.7f}"
    return (
        f"[out:json][timeout:{int(timeout_s)}];\n"
        "(\n"
        f'  way["highway"]({bb});\n'
        f'  way["building"]({bb});\n'
        f'  relation["building"]["type"="multipolygon"]({bb});\n'
        f'  way["landuse"]({bb});\n'
        f'  relation["landuse"]["type"="multipolygon"]({bb});\n'
        f'  way["leisure"]({bb});\n'
        f'  relation["leisure"]["type"="multipolygon"]({bb});\n'
        f'  way["natural"~"^(wood|scrub|grassland|heath|water|tree_row)$"]({bb});\n'
        f'  way["place"="square"]({bb});\n'
        f'  node["natural"="tree"]({bb});\n'
        f'  node["amenity"]({bb});\n'
        f'  node["shop"]({bb});\n'
        f'  node["tourism"]({bb});\n'
        f'  node["historic"]({bb});\n'
        f'  way["amenity"]({bb});\n'
        ");\n"
        "out geom;\n"
    )


def query_hash(query: str) -> str:
    return hashlib.sha256(f"{QUERY_VERSION}\n{query}".encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------------------------
# HTTP client


class OverpassClient:
    """Polite, serialised Overpass client. ``transport``, ``sleep`` and ``clock`` are injectable
    for tests (no network in tests)."""

    _lock: ClassVar[threading.Lock] = threading.Lock()
    _last_request_at: ClassVar[float | None] = None

    def __init__(
        self,
        url: str,
        user_agent: str,
        *,
        timeout_s: float = 90.0,
        min_interval_s: float = 2.0,
        max_retries: int = 4,
        backoff_base_s: float = 15.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if "@" in user_agent:
            raise ValueError("The User-Agent must not contain an e-mail address")
        self.url = url
        self.user_agent = user_agent
        self.timeout_s = timeout_s
        self.min_interval_s = min_interval_s
        self.max_retries = max_retries
        self.backoff_base_s = backoff_base_s
        self._transport = transport
        self._sleep = sleep
        self._clock = clock
        self.requests_made = 0

    def _wait_turn(self) -> None:
        last = type(self)._last_request_at
        if last is not None:
            wait = self.min_interval_s - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)

    def post(self, query: str) -> bytes:
        """POST a query; returns the raw JSON bytes of a successful response."""
        with (
            type(self)._lock,
            httpx.Client(
                transport=self._transport,
                timeout=httpx.Timeout(self.timeout_s + 30.0, connect=15.0),
                headers={"User-Agent": self.user_agent, "Accept": "application/json"},
            ) as http,
        ):
            last_problem = ""
            for attempt in range(self.max_retries + 1):
                self._wait_turn()
                type(self)._last_request_at = self._clock()
                self.requests_made += 1
                retry_after: float | None = None
                try:
                    response = http.post(self.url, data={"data": query})
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    last_problem = f"{type(exc).__name__}: {exc}"
                else:
                    if response.status_code == 200:
                        remark = _runtime_remark(response.content)
                        if remark is None:
                            return response.content
                        last_problem = f"Overpass remark: {remark}"
                    elif response.status_code in RETRY_STATUS:
                        last_problem = f"HTTP {response.status_code}"
                        retry_after = _retry_after(response.headers.get("Retry-After"))
                    else:
                        raise PingalaError(
                            "UPSTREAM_UNAVAILABLE",
                            "OpenStreetMap data could not be downloaded for this tile.",
                            retryable=False,
                            detail=f"Overpass HTTP {response.status_code}: {response.text[:300]}",
                        )
                if attempt == self.max_retries:
                    break
                delay = max(retry_after or 0.0, self.backoff_base_s * (2**attempt))
                log.warning("Overpass busy (%s); retrying in %.0f s", last_problem, delay)
                self._sleep(delay)
        raise PingalaError(
            "UPSTREAM_UNAVAILABLE",
            "The OpenStreetMap service is busy. Try again in a few minutes.",
            detail=f"Overpass failed after {self.max_retries + 1} attempts: {last_problem}",
        )


def _retry_after(value: str | None) -> float | None:
    try:
        return float(value) if value else None
    except ValueError:
        return None


def _runtime_remark(content: bytes) -> str | None:
    """Overpass reports timeouts/memory errors as HTTP 200 with a ``remark``; treat as retryable."""
    try:
        body = json.loads(content)
    except ValueError:
        return "response was not JSON"
    remark = body.get("remark") if isinstance(body, dict) else None
    if isinstance(remark, str) and ("runtime error" in remark or "timed out" in remark):
        return remark
    if not isinstance(body, dict) or "elements" not in body:
        return "response has no elements"
    return None


# ---------------------------------------------------------------------------------------------
# Adapter


@dataclass(frozen=True, slots=True)
class CachedResponse:
    key: str
    checksum: str
    acquired_at: str
    osm_base: str
    from_cache: bool


class OsmOverpassAdapter(SourceAdapter):
    id = "osm"
    name = "OpenStreetMap (Overpass API)"
    version = "0.1.0"
    access_mode = "official_api"
    licence = "ODbL-1.0"
    terms_url = "https://www.openstreetmap.org/copyright"
    attribution = "© OpenStreetMap contributors"
    kinds = OSM_KINDS
    derived_only = False
    rate_limit = RateLimit(
        max_concurrent=1,
        min_interval_s=2.0,
        max_retries=4,
        backoff_base_s=15.0,
        note="<= 1 km² per request; disk cache; small development tiles only",
    )

    def __init__(
        self,
        storage: ObjectStorage,
        client: OverpassClient,
        *,
        max_request_km2: float = 1.0,
        refresh: bool = False,
        query_timeout_s: int = 60,
    ) -> None:
        self.storage = storage
        self.client = client
        self.max_request_km2 = max_request_km2
        self.refresh = refresh
        self.query_timeout_s = query_timeout_s

    def build_query(self, tile: Tile) -> str:
        """Overpass QL for one (sub-)tile; subclasses may extend it (the cache key follows)."""
        return build_query(tile, self.query_timeout_s)

    def _fetch_sub(self, parent: Tile, sub: Tile) -> CachedResponse:
        query = self.build_query(sub)
        qh = query_hash(query)
        key = f"osm/{parent.key}/{sub.key}-{qh}.json"
        meta_key = f"osm/{parent.key}/{sub.key}-{qh}.meta.json"
        if not self.refresh and self.storage.exists(key) and self.storage.exists(meta_key):
            meta = json.loads(self.storage.get_bytes(meta_key))
            self.storage.get_verified(key, meta["checksum"])  # corrupt cache fails loudly
            return CachedResponse(
                key, meta["checksum"], meta["acquired_at"], meta.get("osm_base", ""), True
            )
        raw = self.client.post(query)
        body = json.loads(raw)
        stored = self.storage.put_bytes(key, raw, "application/json")
        meta = {
            "source_id": self.id,
            "adapter_version": self.version,
            "query_version": QUERY_VERSION,
            "endpoint": self.client.url,
            "query": query,
            "bbox": sub.bbox_label,
            "acquired_at": utc_now_iso(),
            "checksum": stored.checksum,
            "size_bytes": stored.size_bytes,
            "osm_base": str(body.get("osm3s", {}).get("timestamp_osm_base", "")),
            "generator": str(body.get("generator", "")),
            "licence": self.licence,
            "attribution": self.attribution,
            "terms_url": self.terms_url,
        }
        self.storage.put_bytes(
            meta_key, json.dumps(meta, indent=2, sort_keys=True).encode(), "application/json"
        )
        return CachedResponse(key, stored.checksum, meta["acquired_at"], meta["osm_base"], False)

    def acquire(self, tile: Tile) -> FetchResult:
        subs = tile.split(self.max_request_km2)
        responses = [self._fetch_sub(tile, sub) for sub in subs]
        elements: dict[tuple[str, int], dict[str, Any]] = {}
        for resp in responses:
            for el in json.loads(self.storage.get_bytes(resp.key)).get("elements", []):
                elements.setdefault((el["type"], int(el["id"])), el)
        osm_base = max((r.osm_base for r in responses), default="")
        merged = {
            "source_id": self.id,
            "licence": self.licence,
            "attribution": self.attribution,
            "bbox": tile.bbox_label,
            "osm_base": osm_base,
            "parts": [{"key": r.key, "checksum": r.checksum} for r in responses],
            "elements": [elements[k] for k in sorted(elements)],
        }
        merged_bytes = json.dumps(merged, sort_keys=True, separators=(",", ":")).encode()
        merged_key = f"osm/{tile.key}/{tile.key}-merged-{sha256_bytes(merged_bytes)[7:23]}.json"
        stored = self.storage.put_bytes(merged_key, merged_bytes, "application/json")
        acquired_at = min(r.acquired_at for r in responses)
        source_version = f"{self.id}@{self.version}/{QUERY_VERSION}/osm_base={osm_base}"
        # UPS 1.3.0 StorageUri (RFC-0005): the storage's own URI, never a local path
        # (store://<key> for the development file store, s3://<bucket>/<key> for S3).
        records = [
            self.dataset_record(
                tile,
                kind,
                checksum=stored.checksum,
                storage_uri=stored.uri,
                acquired_at=acquired_at,
                source_version=source_version,
            )
            for kind in self.kinds
        ]
        return FetchResult(
            records=records,
            raw_keys=[r.key for r in responses] + [merged_key],
            source_version=source_version,
            requests_made=sum(0 if r.from_cache else 1 for r in responses),
            cache_hits=sum(1 if r.from_cache else 0 for r in responses),
            payload=merged,
        )
