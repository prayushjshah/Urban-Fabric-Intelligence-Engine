"""Source adapter framework and the OSM Overpass adapter (no network)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from jsonschema import Draft202012Validator
from pingala_common.config import Settings
from pingala_common.errors import PingalaError
from pingala_ingest.adapters import (
    ListingPortalsExcluded,
    OsmOverpassAdapter,
    Tile,
    build_query,
    registered_sources,
    slugify,
)
from pingala_ingest.adapters.osm import OSM_KINDS
from pingala_schema import is_valid
from pydantic import ValidationError

SOURCE_SCHEMA: dict[str, Any] = {  # same shape as the M1 contract test
    "type": "object",
    "required": ["id", "name", "access_mode", "licence", "attribution", "kinds"],
    "properties": {"access_mode": {"enum": ["official_api", "bulk_download", "excluded"]}},
    "if": {"properties": {"access_mode": {"const": "excluded"}}},
    "then": {"required": ["excluded_reason"]},
    "else": {"required": ["terms_url"]},
}


# --------------------------------------------------------------------------- tiles


def test_tile_parse_and_stable_id() -> None:
    a = Tile.parse("pune-kasba", "73.85463,18.51675,73.85937,18.52125")
    b = Tile.parse("pune-kasba", "73.854630,18.516750,73.859370,18.521250")
    assert a.sample_id == b.sample_id
    assert (
        Tile.parse("pune-kasba-2", "73.85463,18.51675,73.85937,18.52125").sample_id != a.sample_id
    )
    assert 0.24 < a.area_km2 < 0.26
    poly = a.polygon()
    assert poly["coordinates"][0][0] == poly["coordinates"][0][-1]


@pytest.mark.parametrize(
    ("key", "bbox"),
    [
        ("Bad Key", "0,0,1,1"),
        ("ok", "1,0,0,1"),
        ("ok", "0,0,1"),
        ("ok", "a,b,c,d"),
    ],
)
def test_tile_rejects_bad_input(key: str, bbox: str) -> None:
    with pytest.raises(PingalaError) as err:
        Tile.parse(key, bbox)
    assert err.value.code == "VALIDATION_FAILED"


def test_split_keeps_requests_under_limit() -> None:
    tile = Tile.parse("big", "2.14,41.38,2.17,41.40")  # ~2.5 x 2.2 km
    parts = tile.split(1.0)
    assert len(parts) > 1
    assert all(p.area_km2 <= 1.0 + 1e-6 for p in parts)
    assert abs(sum(p.area_km2 for p in parts) - tile.area_km2) < 1e-3
    assert len({p.key for p in parts}) == len(parts)
    assert Tile.parse("small", "2.16,41.388,2.166,41.392").split(1.0)[0].key == "small"


def test_slugify() -> None:
    assert slugify("Pune — Kasba Peth") == "pune-kasba-peth"


def test_query_uses_south_west_north_east() -> None:
    q = build_query(Tile.parse("t", "73.8,18.5,73.9,18.6"))
    assert "(18.5000000,73.8000000,18.6000000,73.9000000)" in q
    assert "out geom;" in q and '"highway"' in q and '"building"' in q


# --------------------------------------------------------------------------- source register


def test_sources_declare_access_mode_licence_and_rate_limit() -> None:
    validator = Draft202012Validator(SOURCE_SCHEMA)
    sources = registered_sources()
    for s in sources:
        validator.validate(s)
    osm = next(s for s in sources if s["id"] == "osm")
    assert osm["licence"] == "ODbL-1.0"
    assert osm["attribution"] == "© OpenStreetMap contributors"
    assert osm["access_mode"] == "official_api"
    assert "1 request at a time" in osm["rate_limit"]


def test_excluded_adapter_never_fetches(grid_tile: Tile) -> None:
    with pytest.raises(PingalaError):
        ListingPortalsExcluded().fetch(grid_tile)


# --------------------------------------------------------------------------- client politeness


def test_user_agent_is_sent_and_emails_are_refused(recorder: Any) -> None:
    recorder.client().post("[out:json];")
    assert recorder.requests[0].headers["user-agent"] == "Pingala-test/0.1 (+tests)"
    with pytest.raises(ValueError):
        recorder.client(user_agent="Pingala (someone@example.com)")


def test_settings_default_user_agent_has_no_email() -> None:
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.ingest_user_agent == "Pingala-dev/0.1 (+local development)"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ingest_user_agent="bot mail: me@example.org")  # type: ignore[call-arg]


def test_min_interval_between_requests(recorder: Any) -> None:
    client = recorder.client(min_interval_s=2.0)
    client.post("q1")
    client.post("q2")
    assert recorder.sleeps == [pytest.approx(2.0)]


def test_backoff_on_429_and_504_honours_retry_after(recorder: Any) -> None:
    recorder.queue = [
        httpx.Response(429, headers={"Retry-After": "40"}),
        httpx.Response(504),
    ]
    client = recorder.client(min_interval_s=0.0, backoff_base_s=10.0)
    body = client.post("q")
    assert json.loads(body)["elements"]
    assert recorder.sleeps == [40.0, 20.0]  # max(Retry-After, 10), then 10 * 2
    assert len(recorder.requests) == 3


def test_runtime_error_remark_is_retried(recorder: Any) -> None:
    recorder.queue = [
        httpx.Response(200, json={"elements": [], "remark": "runtime error: Query timed out"})
    ]
    client = recorder.client(min_interval_s=0.0, backoff_base_s=1.0)
    client.post("q")
    assert len(recorder.requests) == 2


def test_gives_up_politely(recorder: Any) -> None:
    recorder.queue = [httpx.Response(429) for _ in range(5)]
    client = recorder.client(min_interval_s=0.0, max_retries=2, backoff_base_s=1.0)
    with pytest.raises(PingalaError) as err:
        client.post("q")
    assert err.value.code == "UPSTREAM_UNAVAILABLE" and err.value.retryable
    assert len(recorder.requests) == 3


def test_client_errors_are_not_retried(recorder: Any) -> None:
    recorder.queue = [httpx.Response(400, text="bad query")]
    with pytest.raises(PingalaError):
        recorder.client(min_interval_s=0.0).post("q")
    assert len(recorder.requests) == 1


# --------------------------------------------------------------------------- adapter


def test_fetch_stores_raw_and_returns_valid_records(
    make_adapter: Any, grid_tile: Tile, settings: Settings
) -> None:
    adapter: OsmOverpassAdapter = make_adapter()
    result = adapter.acquire(grid_tile)
    assert sorted(r["kind"] for r in result.records) == sorted(OSM_KINDS)
    for r in result.records:
        assert is_valid("DatasetRecord", r)
        assert r["licence"] == "ODbL-1.0" and r["access_mode"] == "official_api"
        assert r["storage_uri"].startswith("store://osm/")  # RFC-0005: no local paths
    assert result.requests_made == 1 and result.cache_hits == 0
    raw = list((settings.raw_data_root / "osm" / grid_tile.key).glob("*.json"))
    assert len(raw) == 3  # response, meta sidecar, merged
    meta = json.loads(next(p for p in raw if p.name.endswith(".meta.json")).read_text("utf-8"))
    assert meta["licence"] == "ODbL-1.0" and meta["checksum"].startswith("sha256:")
    assert meta["osm_base"] == "2026-09-01T00:00:00Z"


def test_second_fetch_uses_cache_and_refresh_downloads(
    make_adapter: Any, recorder: Any, grid_tile: Tile
) -> None:
    first = make_adapter().acquire(grid_tile)
    second = make_adapter().acquire(grid_tile)
    assert len(recorder.requests) == 1
    assert second.cache_hits == 1 and second.requests_made == 0
    assert [r["id"] for r in first.records] == [r["id"] for r in second.records]
    assert first.records == second.records  # acquired_at comes from the cache sidecar
    make_adapter(refresh=True).acquire(grid_tile)
    assert len(recorder.requests) == 2


def test_large_tile_is_split_and_merged_without_duplicates(
    make_adapter: Any, recorder: Any
) -> None:
    tile = Tile.parse("wide", "73.80,18.50,73.82,18.51")  # ~2.1 x 1.1 km
    result = make_adapter(max_request_km2=1.0).acquire(tile)
    assert len(recorder.requests) == len(tile.split(1.0)) > 1
    ids = [(e["type"], e["id"]) for e in result.payload["elements"]]
    assert len(ids) == len(set(ids)) == len(recorder.payload["elements"])
