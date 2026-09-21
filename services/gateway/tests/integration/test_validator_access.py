"""Organisation capabilities and the validation window pass-through (feature 002: T012, T030, T034).

The Data Hub is replaced by a recording fake, so these tests cover the gateway only: capability
checks, 404-style hiding, body validation, actor context forwarding and Problem relaying.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from pingala_common.errors import PingalaError
from pingala_datahub.actor import ACTOR_HEADER as SIGNED_ACTOR_HEADER
from pingala_datahub.actor import SIGNATURE_HEADER, parse_actor
from pingala_gateway.auth.context import Actor
from pingala_gateway.testing import GatewayHarness, run_journey

pytestmark = pytest.mark.asyncio

AREA = "01J9AREAVERSION0000000000A"


class FakeDatahub:
    """Stands in for the Data Hub module client and records every call."""

    name = "datahub"
    mocked = True

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_with: PingalaError | None = None

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        files: Any = None,
        data: Any = None,
    ) -> Any:
        self.calls.append(
            {"method": method, "path": path, "json": json, "params": params, "headers": headers}
        )
        if self.fail_with is not None:
            raise self.fail_with
        if path == "/review/queue":
            return {"areas": [{"area_version_id": AREA, "name": "Nashik, Gangapur Road"}]}
        return {"ok": True, "method": method, "path": path}

    async def aclose(self) -> None:
        return None


def install(gateway: GatewayHarness) -> FakeDatahub:
    fake = FakeDatahub()
    gateway.app.state.gateway.modules._clients["datahub"] = fake
    return fake


def uninstall(gateway: GatewayHarness) -> None:
    gateway.app.state.gateway.modules._clients.pop("datahub", None)


VALIDATOR_ROUTES: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", "/v1/validate/queue", None),
    ("GET", f"/v1/validate/areas/{AREA}", None),
    ("POST", f"/v1/validate/areas/{AREA}/claim", {"layer": "streets"}),
    ("DELETE", f"/v1/validate/areas/{AREA}/claim/streets", None),
    ("GET", f"/v1/validate/areas/{AREA}/layers/buildings/items", None),
    (
        "POST",
        f"/v1/validate/areas/{AREA}/actions",
        {"layer": "streets", "item_ids": ["s1"], "action": "accept"},
    ),
    ("POST", f"/v1/validate/areas/{AREA}/layers/streets/complete", None),
    ("POST", f"/v1/validate/areas/{AREA}/reviews", {"outcome": "approved"}),
    ("GET", f"/v1/validate/areas/{AREA}/history", None),
    ("GET", f"/v1/validate/areas/{AREA}/layers/streets/geojson", None),
    ("GET", f"/v1/validate/areas/{AREA}/imagery", None),
    ("GET", "/v1/validate/library/cells/g5:4000:14756/versions", None),
]
SENIOR_ROUTES: list[tuple[str, str, dict[str, Any] | None]] = [
    (
        "POST",
        "/v1/validate/library/cells/g5:4000:14756/rollback",
        {"to_version_id": "v1", "reason": "Wrong zone merged"},
    ),
]
ADMIN_ROUTES: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", "/v1/validate/settings", None),
    ("PATCH", "/v1/validate/settings", {"required_reviews": 3}),
    ("GET", "/v1/validate/collection-queue", None),
    ("POST", "/v1/validate/collection-queue", {"name": "Pune peths", "priority": 5}),
    ("PATCH", "/v1/validate/collection-queue/area1", {"paused": True}),
    ("PATCH", "/v1/validate/collection-queue/lanes/background", {"paused": True}),
    ("GET", "/v1/validate/sources", None),
    ("PATCH", "/v1/validate/sources/osm", {"status": "paused", "reason": "Terms changed"}),
]
ALL_ROUTES = VALIDATOR_ROUTES + SENIOR_ROUTES + ADMIN_ROUTES


async def test_designers_without_capability_get_not_found_and_nothing_is_fetched(
    gateway: GatewayHarness,
) -> None:
    fake = install(gateway)
    designer = gateway.client("dev@studio-a.test", org="Studio A")
    for method, path, body in ALL_ROUTES:
        problem = await designer.problem(method, path, expect=404, code="NOT_FOUND", json=body)
        text = problem["message"].lower()
        for word in ("valid", "queue", "review", "area", "capabilit", "permission"):
            assert word not in text, (path, problem["message"])
    # Invalid bodies do not leak validation details either: capability is checked first.
    await designer.problem(
        "PATCH", "/v1/validate/settings", expect=404, code="NOT_FOUND", json={"required_reviews": 9}
    )
    assert fake.calls == []
    assert await designer.call("GET", "/v1/me/capabilities", expect=200) == {
        "capabilities": [],
        "organisations": [],
    }


async def test_validator_routes_relay_to_the_datahub_with_actor_context(
    gateway: GatewayHarness,
) -> None:
    fake = install(gateway)
    validator = gateway.client("meera@studio-a.test", org="Studio A", capabilities=("validator",))
    caps = await validator.call("GET", "/v1/me/capabilities", expect=200)
    assert caps["capabilities"] == ["validator"]
    org_id = caps["organisations"][0]["org_id"]

    queue = await validator.call("GET", "/v1/validate/queue", expect=200)
    assert queue["areas"][0]["name"] == "Nashik, Gangapur Road"
    for method, path, body in VALIDATOR_ROUTES:
        await validator.call(method, path, expect=200, json=body)

    assert [(c["method"], c["path"]) for c in fake.calls[1:]] == [
        ("GET", "/review/queue"),
        ("GET", f"/review/areas/{AREA}"),
        ("POST", f"/review/areas/{AREA}/claim"),
        ("DELETE", f"/review/areas/{AREA}/claim/streets"),
        ("GET", f"/review/areas/{AREA}/layers/buildings/items"),
        ("POST", f"/review/areas/{AREA}/actions"),
        ("POST", f"/review/areas/{AREA}/layers/streets/complete"),
        ("POST", f"/review/areas/{AREA}/reviews"),
        ("GET", f"/review/areas/{AREA}/history"),
        ("GET", f"/review/areas/{AREA}/layers/streets/geojson"),
        ("GET", f"/review/areas/{AREA}/imagery"),
        ("GET", "/library/cells/g5:4000:14756/versions"),
    ]
    secret = gateway.settings.service_secret()
    for call in fake.calls:
        signed = parse_actor(
            call["headers"][SIGNED_ACTOR_HEADER], call["headers"][SIGNATURE_HEADER], secret
        )
        assert signed.kind == "user"
        assert signed.org_id == org_id
        assert signed.capabilities == frozenset({"validator"})
        assert signed.id
        assert signed.name  # shown to other validators (lease holder, reviews, history)
    items = next(c for c in fake.calls if c["path"].endswith("/items"))
    assert items["params"] == {"flagged_first": "true"}

    # A validator is neither a senior validator nor a data admin.
    for method, path, body in SENIOR_ROUTES + ADMIN_ROUTES:
        await validator.problem(method, path, expect=404, code="NOT_FOUND", json=body)


async def test_senior_and_admin_capabilities(gateway: GatewayHarness) -> None:
    fake = install(gateway)
    admin = gateway.client(
        "lead@studio-a.test",
        org="Studio A",
        capabilities=("validator", "senior_validator", "data_admin"),
    )
    for method, path, body in ALL_ROUTES:
        expect = 202 if (method, path) == ("POST", "/v1/validate/collection-queue") else 200
        await admin.call(method, path, expect=expect, json=body)
    assert len(fake.calls) == len(ALL_ROUTES)
    settings_call = next(
        c for c in fake.calls if c["method"] == "PATCH" and c["path"] == "/settings"
    )
    assert settings_call["json"] == {"required_reviews": 3}


async def test_request_bodies_are_validated_in_plain_terms(gateway: GatewayHarness) -> None:
    fake = install(gateway)
    admin = gateway.client(
        "lead@studio-a.test", org="Studio A", capabilities=("validator", "data_admin")
    )
    for required in (1, 6):
        await admin.problem(
            "PATCH",
            "/v1/validate/settings",
            expect=422,
            code="VALIDATION_FAILED",
            json={"required_reviews": required},
        )
    await admin.problem(
        "POST",
        f"/v1/validate/areas/{AREA}/actions",
        expect=422,
        code="VALIDATION_FAILED",
        json={"layer": "streets", "item_ids": ["s1"], "action": "correct"},
    )
    await admin.problem(
        "POST",
        f"/v1/validate/areas/{AREA}/claim",
        expect=422,
        code="VALIDATION_FAILED",
        json={"layer": "sewers"},
    )
    assert fake.calls == []


async def test_datahub_problems_are_relayed_unchanged(gateway: GatewayHarness) -> None:
    fake = install(gateway)
    fake.fail_with = PingalaError(
        "CONFLICT",
        "The review panel for this area is full: 5 validators have already reviewed it.",
    )
    validator = gateway.client("rohan@studio-a.test", org="Studio A", capabilities=("validator",))
    problem = await validator.problem(
        "POST",
        f"/v1/validate/areas/{AREA}/reviews",
        expect=409,
        code="CONFLICT",
        json={"outcome": "approved"},
    )
    assert "review panel for this area is full" in problem["message"]


async def test_missing_datahub_is_a_plain_upstream_problem(gateway: GatewayHarness) -> None:
    uninstall(gateway)
    validator = gateway.client("meera@studio-a.test", org="Studio A", capabilities=("validator",))
    problem = await validator.problem(
        "GET", "/v1/validate/queue", expect=503, code="UPSTREAM_UNAVAILABLE"
    )
    assert "Local city data isn't available" in problem["message"]
    # Still hidden from people without the capability.
    designer = gateway.client("dev@studio-a.test", org="Studio A")
    await designer.problem("GET", "/v1/validate/queue", expect=404, code="NOT_FOUND")


async def test_dev_token_capabilities_are_synced_and_org_scoped(gateway: GatewayHarness) -> None:
    install(gateway)
    anonymous = gateway.client()
    token = await anonymous.call(
        "POST",
        "/v1/dev/token",
        expect=200,
        json={"email": "meera@studio-a.test", "org": "Studio A", "capabilities": ["validator"]},
    )
    anonymous.http.headers["authorization"] = f"Bearer {token['access_token']}"
    assert (await anonymous.call("GET", "/v1/me/capabilities", expect=200))["capabilities"] == [
        "validator"
    ]
    await anonymous.call("GET", "/v1/validate/queue", expect=200)

    # Signing in again without the capability removes it.
    plain = gateway.client("meera@studio-a.test", org="Studio A")
    assert (await plain.call("GET", "/v1/me/capabilities", expect=200))["capabilities"] == []
    await plain.problem("GET", "/v1/validate/queue", expect=404, code="NOT_FOUND")

    await anonymous.problem(
        "POST",
        "/v1/dev/token",
        expect=422,
        code="VALIDATION_FAILED",
        json={"email": "x@studio-a.test", "capabilities": ["superuser"]},
    )

    # A validator in Studio B is not a validator for Studio A people.
    other = gateway.client("bob@studio-b.test", org="Studio B", capabilities=("validator",))
    caps = await other.call("GET", "/v1/me/capabilities", expect=200)
    assert len(caps["organisations"]) == 1
    studio_a = gateway.client("ana@studio-a.test", org="Studio A")
    await studio_a.problem("GET", "/v1/validate/queue", expect=404, code="NOT_FOUND")


async def test_actor_capability_requires_membership() -> None:
    actor = Actor(
        "u1",
        None,
        None,
        memberships={"org-a": "viewer"},
        capabilities={"org-a": frozenset({"validator"}), "org-b": frozenset({"data_admin"})},
    )
    assert actor.has_capability("org-a", "validator")
    assert not actor.has_capability("org-a", "data_admin")
    # A stale grant in an organisation the user left counts for nothing.
    assert not actor.has_capability("org-b", "data_admin")
    assert actor.capability_orgs("validator") == ["org-a"]


async def test_designer_data_status_routes_are_project_scoped(gateway: GatewayHarness) -> None:
    fake = install(gateway)
    ana = gateway.client("ana@studio-a.test", org="Studio A")
    world = await run_journey(ana)
    pid = world["project"]["id"]
    site_id = world["site"]["id"]

    status = await ana.call("GET", f"/v1/projects/{pid}/data-status", expect=200)
    assert status["path"] == f"/projects/{pid}/data-status"
    await ana.call("POST", f"/v1/projects/{pid}/data-notices/n1/seen", expect=200)
    await ana.call("POST", f"/v1/sites/{site_id}/refresh-local-data", expect=200)
    assert [c["path"] for c in fake.calls] == [
        f"/projects/{pid}/data-status",
        f"/projects/{pid}/notices/n1/seen",
        f"/sites/{site_id}/refresh-local-data",
    ]

    fake.calls.clear()
    bob = gateway.client("bob@studio-b.test", org="Studio B")
    await bob.problem("GET", f"/v1/projects/{pid}/data-status", expect=404, code="NOT_FOUND")
    await bob.problem(
        "POST", f"/v1/projects/{pid}/data-notices/n1/seen", expect=404, code="NOT_FOUND"
    )
    await bob.problem("POST", f"/v1/sites/{site_id}/refresh-local-data", expect=404)
    assert fake.calls == []

    uninstall(gateway)
    await ana.problem(
        "GET", f"/v1/projects/{pid}/data-status", expect=503, code="UPSTREAM_UNAVAILABLE"
    )


async def test_relays_over_the_module_http_client_with_a_signed_actor(
    gateway: GatewayHarness,
) -> None:
    """The registered ModuleClient has no per-call headers: the gateway signs and sends the
    request over its HTTP client and relays Problems unchanged."""
    secret = gateway.settings.service_secret()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        actor = parse_actor(
            request.headers.get(SIGNED_ACTOR_HEADER), request.headers.get(SIGNATURE_HEADER), secret
        )
        if request.url.path.endswith("/reviews"):
            return httpx.Response(
                409,
                json={
                    "code": "CONFLICT",
                    "message": "You've already reviewed this area.",
                    "retryable": False,
                },
            )
        return httpx.Response(200, json={"areas": [], "actor": actor.id})

    class HttpOnlyClient:
        def __init__(self) -> None:
            self._http = httpx.AsyncClient(
                transport=httpx.MockTransport(handler), base_url="http://datahub.test"
            )

        async def request(self, method: str, path: str, *, json: Any = None) -> Any:
            raise AssertionError("per-call headers are required")

        async def aclose(self) -> None:
            if self._http is not None:
                await self._http.aclose()

    client = HttpOnlyClient()
    gateway.app.state.gateway.modules._clients["datahub"] = client
    validator = gateway.client("meera@studio-a.test", org="Studio A", capabilities=("validator",))
    body = await validator.call("GET", "/v1/validate/queue", expect=200)
    assert body["areas"] == [] and body["actor"]
    problem = await validator.problem(
        "POST",
        f"/v1/validate/areas/{AREA}/reviews",
        expect=409,
        code="CONFLICT",
        json={"outcome": "approved"},
    )
    assert problem["message"] == "You've already reviewed this area."
    assert [r.url.path for r in seen] == ["/review/queue", f"/review/areas/{AREA}/reviews"]

    unconfigured = HttpOnlyClient()
    await unconfigured.aclose()
    unconfigured._http = None  # type: ignore[assignment]
    gateway.app.state.gateway.modules._clients["datahub"] = unconfigured
    await validator.problem("GET", "/v1/validate/queue", expect=503, code="UPSTREAM_UNAVAILABLE")
    gateway.app.state.gateway.modules._clients["datahub"] = client


async def test_local_data_events_follow_the_designer_status() -> None:
    from pingala_gateway.routes.local_data import LocalDataWatch, local_data_events

    watch = LocalDataWatch()
    layers = [{"layer": "streets", "label": "Streets", "status": "collecting"}]
    collecting = {
        "status": "collecting",
        "layers": layers,
        "notices": [],
        "collection": {"id": "c1", "progress": 0.2, "label": "Getting streets…"},
    }
    first = local_data_events("p1", collecting, watch)
    assert [e["event"] for e in first] == ["local_data.collecting"]
    assert local_data_events("p1", collecting, watch) == []
    provisional = {
        "status": "provisional",
        "layers": [
            {"layer": "streets", "label": "Streets", "status": "provisional"},
            {"layer": "heights", "label": "Building heights", "status": "missing"},
        ],
        "notices": [],
        "collection": None,
    }
    names = [e["event"] for e in local_data_events("p1", provisional, watch)]
    assert names == ["local_data.stage_done", "local_data.stage_done", "local_data.provisional"]
    verified = {
        **provisional,
        "status": "verified",
        "notices": [
            {
                "id": "n1",
                "kind": "verified",
                "summary": "Checked.",
                "changes": [],
                "created_at": "2026-09-17T00:00:00+00:00",
            }
        ],
    }
    changed = local_data_events("p1", verified, watch)
    assert [e["event"] for e in changed] == ["local_data.changed"]
    assert '"kind": "verified"' in changed[0]["data"]
    assert local_data_events("p1", verified, watch) == []
