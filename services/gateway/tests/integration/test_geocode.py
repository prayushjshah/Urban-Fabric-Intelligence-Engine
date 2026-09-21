"""Place search proxy for the map site picker (``GET /v1/geocode``), upstream mocked."""

from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx
import pytest
from pingala_gateway.routes.geocode import MAX_RESULTS, Geocoder, to_result
from pingala_gateway.testing import GatewayHarness

pytestmark = pytest.mark.asyncio

PUNE = {
    "display_name": "Kasba Peth, Pune, Maharashtra, India",
    "lat": "18.5196",
    "lon": "73.8554",
    "boundingbox": ["18.5100", "18.5300", "73.8450", "73.8650"],
    "type": "suburb",
}


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


class Upstream:
    def __init__(self, items: list[dict[str, Any]] | None = None, status: int = 200) -> None:
        self.items = items if items is not None else [PUNE]
        self.status = status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status, json=self.items)


def install(
    gateway: GatewayHarness, upstream: Upstream, clock: FakeClock | None = None
) -> Geocoder:
    clock = clock or FakeClock()
    geocoder = Geocoder(
        gateway.settings,
        transport=httpx.MockTransport(upstream),
        clock=clock,
        sleep=clock.sleep,
    )
    gateway.app.state.gateway.geocoder = geocoder
    return geocoder


async def test_search_maps_results_and_sends_a_policy_compliant_request(
    gateway: GatewayHarness,
) -> None:
    others = [dict(PUNE, display_name=f"Kasba Peth {n}, Pune") for n in range(1, 8)]
    upstream = Upstream([PUNE, *others])  # 8 distinct places; the proxy keeps the first 5
    geocoder = install(gateway, upstream)
    client = gateway.client("geo@studio-a.test")
    body = await client.call("GET", "/v1/geocode", expect=200, params={"q": "  Kasba   Peth "})
    assert len(body["results"]) == MAX_RESULTS
    first = body["results"][0]
    assert first == {
        "name": "Kasba Peth, Pune, Maharashtra, India",
        "lon": pytest.approx(73.8554),
        "lat": pytest.approx(18.5196),
        "bbox": [73.845, 18.51, 73.865, 18.53],
        "kind": "suburb",
    }
    assert body["attribution"] == "© OpenStreetMap contributors"

    (request,) = upstream.requests
    assert request.url.path == "/search"
    assert request.url.params["q"] == "Kasba Peth"
    assert request.url.params["limit"] == str(MAX_RESULTS)
    assert request.url.params["format"] == "jsonv2"
    user_agent = request.headers["user-agent"]
    assert user_agent.startswith(gateway.settings.ingest_user_agent)
    assert "@" not in user_agent and not re.search(r"[\w.+-]+@[\w-]+\.", user_agent)
    # Nothing about the designer travels upstream.
    assert "authorization" not in request.headers and "cookie" not in request.headers
    await geocoder.aclose()


async def test_repeated_searches_are_cached(gateway: GatewayHarness) -> None:
    upstream = Upstream()
    geocoder = install(gateway, upstream)
    client = gateway.client("geo@studio-a.test")
    for q in ("Kasba Peth", "kasba peth", " KASBA  PETH "):
        await client.call("GET", "/v1/geocode", expect=200, params={"q": q})
    assert len(upstream.requests) == 1 and geocoder.upstream_calls == 1
    await geocoder.aclose()


async def test_upstream_requests_are_at_least_one_second_apart(gateway: GatewayHarness) -> None:
    upstream = Upstream()
    clock = FakeClock()
    geocoder = install(gateway, upstream, clock)
    client = gateway.client("geo@studio-a.test")
    await client.call("GET", "/v1/geocode", expect=200, params={"q": "Pune"})
    clock.now += 0.25
    await client.call("GET", "/v1/geocode", expect=200, params={"q": "London"})
    assert clock.slept == [pytest.approx(0.75)]
    clock.now += 5
    await client.call("GET", "/v1/geocode", expect=200, params={"q": "Ahmedabad"})
    assert len(clock.slept) == 1  # enough time had passed
    assert geocoder.min_interval == 1.0
    await geocoder.aclose()


async def test_public_instance_is_never_faster_than_one_per_second(
    gateway: GatewayHarness,
) -> None:
    settings = gateway.settings.model_copy(update={"geocoder_min_interval_s": 0.1})
    geocoder = Geocoder(settings, transport=httpx.MockTransport(Upstream()))
    assert geocoder.min_interval == 1.0
    await geocoder.aclose()
    own = settings.model_copy(update={"geocoder_url": "http://nominatim.internal:8080"})
    geocoder = Geocoder(own, transport=httpx.MockTransport(Upstream()))
    assert geocoder.min_interval == pytest.approx(0.1)
    await geocoder.aclose()


async def test_too_many_waiting_searches_are_turned_away(gateway: GatewayHarness) -> None:
    upstream = Upstream()
    release = asyncio.Event()

    async def slow_sleep(_: float) -> None:
        await release.wait()

    geocoder = Geocoder(
        gateway.settings,
        transport=httpx.MockTransport(upstream),
        sleep=slow_sleep,
    )
    gateway.app.state.gateway.geocoder = geocoder
    client = gateway.client("geo@studio-a.test")
    await client.call("GET", "/v1/geocode", expect=200, params={"q": "first"})
    waiting = [
        asyncio.create_task(client.http.get("/v1/geocode", params={"q": f"place {i}"}))
        for i in range(4)
    ]
    for _ in range(50):
        if geocoder._waiting >= 4:
            break
        await asyncio.sleep(0.01)
    busy = await client.http.get("/v1/geocode", params={"q": "one more"})
    assert busy.status_code == 429
    assert "busy" in busy.json()["message"]
    release.set()
    assert [r.status_code for r in await asyncio.gather(*waiting)] == [200] * 4
    await geocoder.aclose()


async def test_upstream_failure_is_a_plain_problem(gateway: GatewayHarness) -> None:
    geocoder = install(gateway, Upstream(status=503))
    client = gateway.client("geo@studio-a.test")
    response = await client.http.get("/v1/geocode", params={"q": "Pune"})
    assert response.status_code == 503
    problem = response.json()
    assert problem["code"] == "UPSTREAM_UNAVAILABLE" and problem["retryable"]
    assert "Move the map" in problem["message"]
    await geocoder.aclose()


async def test_needs_sign_in_and_a_real_query(gateway: GatewayHarness) -> None:
    geocoder = install(gateway, Upstream())
    anonymous = gateway.client()
    assert (await anonymous.http.get("/v1/geocode", params={"q": "Pune"})).status_code == 401
    client = gateway.client("geo@studio-a.test")
    assert (await client.http.get("/v1/geocode", params={"q": "P"})).status_code == 422
    assert (await client.http.get("/v1/geocode", params={"q": "x" * 201})).status_code == 422
    assert geocoder.upstream_calls == 0
    await geocoder.aclose()


async def test_results_without_coordinates_are_dropped() -> None:
    assert to_result({"display_name": "Nowhere"}) is None
    assert to_result({"lat": "1", "lon": "2", "boundingbox": ["a"]}) == {
        "name": "1.00000, 2.00000",
        "lon": 2.0,
        "lat": 1.0,
        "bbox": None,
        "kind": "place",
    }


async def test_duplicate_places_are_listed_once(gateway: GatewayHarness) -> None:
    # Nominatim often answers with the same place twice (boundary and centre node).
    install(gateway, Upstream([PUNE, dict(PUNE, lat="18.5197"), dict(PUNE, display_name="Pune")]))
    client = gateway.client("ana@studio-a.test")
    body = await client.call("GET", "/v1/geocode", expect=200, params={"q": "Kasba Peth"})
    assert [r["name"] for r in body["results"]] == [PUNE["display_name"], "Pune"]
