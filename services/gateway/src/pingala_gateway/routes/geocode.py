"""Place search for the map site picker: ``GET /v1/geocode?q=`` → Nominatim, server side.

The designer types a place and presses Enter; the web app never calls the geocoder itself. The
proxy keeps to the OSMF Nominatim usage policy (read 2026-09-21,
https://operations.osmfoundation.org/policies/nominatim/, recorded in docs/data-sources.md and
services/datahub/sources.yaml as ``nominatim_geocoding``):

- one search per submit (the web app has no per-keystroke autocomplete; the policy forbids it);
- at most one upstream request per second (``GEOCODER_MIN_INTERVAL_S``, never below 1 s for the
  public instance), made one at a time; if too many searches are already waiting, the designer is
  asked to try again rather than queued indefinitely;
- answers are cached (normalised query → results; ``GEOCODER_CACHE_TTL_S``);
- an identifying application User-Agent (``INGEST_USER_AGENT``, which settings reject if it holds an
  e-mail address) and no personal data beyond the typed place;
- at most 5 results; the service is switchable by configuration (``GEOCODER_URL``).

Response: ``{results: [{name, lon, lat, bbox: [west, south, east, north] | null, kind}],
attribution}``. Results are OSM data (ODbL); the map picker shows the OSM attribution.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections import OrderedDict
from typing import Any, Final
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Query
from pingala_common.config import Settings
from pingala_common.errors import PingalaError

from pingala_gateway.state import ActorDep, StateDep

router = APIRouter(tags=["geocode"])

MAX_RESULTS: Final = 5
#: Searches allowed to wait for the 1 request/s slot before new ones are turned away.
MAX_WAITING: Final = 4
PUBLIC_HOSTS: Final = frozenset({"nominatim.openstreetmap.org"})
ATTRIBUTION: Final = "© OpenStreetMap contributors"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _busy() -> PingalaError:
    return PingalaError(
        "UPSTREAM_UNAVAILABLE",
        "Place search is busy right now. Wait a moment and search again, or move the map yourself.",
        status=429,
        retryable=True,
    )


def _unavailable(detail: str) -> PingalaError:
    return PingalaError(
        "UPSTREAM_UNAVAILABLE",
        "Place search isn't available right now. Move the map to your site yourself, or try again "
        "in a moment.",
        retryable=True,
        detail=detail[:300],
    )


def normalise(query: str) -> str:
    return " ".join(query.split()).casefold()


def _float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # NaN guard


def to_result(item: dict[str, Any]) -> dict[str, Any] | None:
    lon, lat = _float(item.get("lon")), _float(item.get("lat"))
    if lon is None or lat is None:
        return None
    bbox = None
    box = item.get("boundingbox")
    if isinstance(box, list) and len(box) == 4:
        south, north, west, east = (_float(v) for v in box)
        if None not in (south, north, west, east):
            bbox = [west, south, east, north]
    return {
        "name": str(item.get("display_name") or item.get("name") or f"{lat:.5f}, {lon:.5f}"),
        "lon": lon,
        "lat": lat,
        "bbox": bbox,
        "kind": str(item.get("type") or item.get("category") or item.get("class") or "place"),
    }


class Geocoder:
    """Rate-limited, caching Nominatim client (one per gateway process)."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Any = time.monotonic,
        sleep: Any = asyncio.sleep,
    ) -> None:
        self.base_url = settings.geocoder_url.rstrip("/")
        host = urlsplit(self.base_url).hostname or ""
        interval = settings.geocoder_min_interval_s
        self.min_interval = max(interval, 1.0) if host in PUBLIC_HOSTS else interval
        user_agent = settings.ingest_user_agent.strip()
        if not user_agent or _EMAIL.search(user_agent):  # settings already reject this
            raise ValueError("The geocoder User-Agent must name the application, not an e-mail")
        self.user_agent = f"{user_agent} place-search"
        self.ttl = settings.geocoder_cache_ttl_s
        self.cache_size = settings.geocoder_cache_size
        self._cache: OrderedDict[str, tuple[float, list[dict[str, Any]]]] = OrderedDict()
        self._lock = asyncio.Lock()
        self._waiting = 0
        self._last: float | None = None
        self._clock = clock
        self._sleep = sleep
        self.upstream_calls = 0
        self._http = httpx.AsyncClient(
            transport=transport,
            timeout=settings.geocoder_timeout_s,
            headers={"User-Agent": self.user_agent, "Accept": "application/json"},
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    def _cached(self, key: str) -> list[dict[str, Any]] | None:
        hit = self._cache.get(key)
        if hit is None:
            return None
        stored, results = hit
        if self._clock() - stored > self.ttl:
            del self._cache[key]
            return None
        self._cache.move_to_end(key)
        return results

    def _store(self, key: str, results: list[dict[str, Any]]) -> None:
        self._cache[key] = (self._clock(), results)
        self._cache.move_to_end(key)
        while len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)

    async def search(self, query: str, language: str | None = None) -> list[dict[str, Any]]:
        key = normalise(query)
        cached = self._cached(key)
        if cached is not None:
            return cached
        if self._waiting >= MAX_WAITING:
            raise _busy()
        self._waiting += 1
        try:
            async with self._lock:
                cached = self._cached(key)  # someone else may have asked while we waited
                if cached is not None:
                    return cached
                if self._last is not None:
                    wait = self.min_interval - (self._clock() - self._last)
                    if wait > 0:
                        await self._sleep(wait)
                try:
                    results = await self._fetch(" ".join(query.split()), language)
                finally:
                    self._last = self._clock()
        finally:
            self._waiting -= 1
        self._store(key, results)
        return results

    async def _fetch(self, query: str, language: str | None) -> list[dict[str, Any]]:
        params = {
            "q": query,
            "format": "jsonv2",
            "limit": str(MAX_RESULTS),
            "addressdetails": "0",
        }
        headers = {"Accept-Language": language} if language else None
        self.upstream_calls += 1
        try:
            response = await self._http.get(
                f"{self.base_url}/search", params=params, headers=headers
            )
        except httpx.HTTPError as exc:
            raise _unavailable(f"geocoder request failed: {exc!r}") from exc
        if response.status_code == 429:
            raise _busy()
        if response.status_code >= 400:
            raise _unavailable(f"geocoder answered {response.status_code}")
        try:
            items = response.json()
        except ValueError as exc:
            raise _unavailable("geocoder sent something that isn't JSON") from exc
        if not isinstance(items, list):
            raise _unavailable("geocoder sent an unexpected shape")
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in items:
            result = to_result(item) if isinstance(item, dict) else None
            # The geocoder often returns the same place twice (e.g. a boundary and its centre node).
            if result is None or result["name"] in seen:
                continue
            seen.add(result["name"])
            results.append(result)
        return results[:MAX_RESULTS]


def geocoder(state: Any) -> Geocoder:
    existing: Geocoder | None = getattr(state, "geocoder", None)
    if existing is None:
        if not state.settings.geocoder_url:
            raise PingalaError(
                "UPSTREAM_UNAVAILABLE",
                "Place search is turned off on this server. Move the map to your site yourself.",
                detail="GEOCODER_URL is empty",
            )
        existing = Geocoder(state.settings)
        state.geocoder = existing
    return existing


@router.get("/geocode")
async def geocode(
    actor: ActorDep,
    state: StateDep,
    q: str = Query(min_length=2, max_length=200),
    lang: str | None = Query(default=None, max_length=35, pattern=r"^[A-Za-z0-9,;=.\- ]*$"),
) -> dict[str, Any]:
    """Find a place by name or address (one search per submit; see module docstring)."""
    if not q.strip() or len(q.strip()) < 2:
        raise PingalaError("VALIDATION_FAILED", "Type a place, area or address to search for.")
    results = await geocoder(state).search(q, lang)
    return {"results": results, "attribution": ATTRIBUTION}
