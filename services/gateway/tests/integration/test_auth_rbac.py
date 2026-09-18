"""Authentication, RBAC and tenant isolation (T025)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from pingala_common.config import UnsafeConfiguration
from pingala_common.errors import PingalaError
from pingala_gateway.app import create_app
from pingala_gateway.auth.tokens import OIDCVerifier, issue_dev_token
from pingala_gateway.testing import GatewayHarness, make_settings, rect, run_journey

pytestmark = pytest.mark.asyncio


async def test_requires_authentication(gateway: GatewayHarness) -> None:
    anonymous = gateway.client()
    await anonymous.problem("GET", "/v1/projects", expect=401, code="UNAUTHENTICATED")
    forged = gateway.client()
    forged.http.headers["authorization"] = "Bearer not-a-token"
    await forged.problem("GET", "/v1/projects", expect=401, code="UNAUTHENTICATED")
    wrong_secret = jwt.encode(
        {
            "iss": "pingala-dev",
            "aud": "pingala-gateway",
            "sub": "dev:x",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(hours=1),
            "org": "Studio A",
            "role": "owner",
        },
        "some-other-secret-of-sufficient-length-123456",
        algorithm="HS256",
    )
    forged.http.headers["authorization"] = f"Bearer {wrong_secret}"
    await forged.problem("GET", "/v1/projects", expect=401, code="UNAUTHENTICATED")


async def test_tenant_isolation_hides_other_orgs(gateway: GatewayHarness) -> None:
    ana = gateway.client("ana@studio-a.test", org="Studio A")
    world = await run_journey(ana)
    pid = world["project"]["id"]

    bob = gateway.client("bob@studio-b.test", org="Studio B")
    assert await bob.call("GET", "/v1/projects", expect=200) == []
    for method, path in (
        ("GET", f"/v1/projects/{pid}"),
        ("GET", f"/v1/projects/{pid}/versions"),
        ("POST", f"/v1/projects/{pid}/briefs"),
        ("GET", f"/v1/sites/{world['site']['id']}"),
        ("POST", f"/v1/sites/{world['site']['id']}/confirm"),
        ("POST", f"/v1/intents/{world['intent']['id']}/confirm"),
        ("GET", f"/v1/variants/{world['variant']['id']}"),
        ("GET", f"/v1/jobs/{world['generation_job']['id']}"),
        ("GET", f"/v1/exports/{world['export']['id']}"),
    ):
        body = {"text": "hijack"} if path.endswith("briefs") else None
        problem = await bob.problem(method, path, expect=404, code="NOT_FOUND", json=body)
        assert pid not in problem["message"]
    await bob.problem(
        "POST",
        "/v1/intents",
        expect=404,
        code="NOT_FOUND",
        json={"brief_id": world["brief"]["id"], "site_id": world["site"]["id"]},
    )
    await bob.problem(
        "POST",
        "/v1/generations",
        expect=404,
        code="NOT_FOUND",
        json={"intent_id": world["intent"]["id"]},
    )
    # Bob's own project cannot borrow Ana's site either.
    own = await bob.call("POST", "/v1/projects", expect=201, json={"name": "B"})
    brief = await bob.call(
        "POST", f"/v1/projects/{own['id']}/briefs", expect=201, json={"text": "x"}
    )
    await bob.problem(
        "POST",
        "/v1/intents",
        expect=404,
        code="NOT_FOUND",
        json={"brief_id": brief["id"], "site_id": world["site"]["id"]},
    )


async def test_roles(gateway: GatewayHarness) -> None:
    owner = gateway.client("ana@studio-a.test", org="Studio A", role="owner")
    project = await owner.call("POST", "/v1/projects", expect=201, json={"name": "Roles"})
    pid = project["id"]

    viewer = gateway.client("vic@studio-a.test", org="Studio A", role="viewer")
    listed = await viewer.call("GET", "/v1/projects", expect=200)
    assert [p["id"] for p in listed] == [pid] and listed[0]["role"] == "viewer"
    await viewer.call("GET", f"/v1/projects/{pid}", expect=200)
    await viewer.problem(
        "POST", f"/v1/projects/{pid}/briefs", expect=403, code="FORBIDDEN", json={"text": "x"}
    )
    await viewer.problem(
        "POST",
        f"/v1/projects/{pid}/sites",
        expect=403,
        code="FORBIDDEN",
        json={"geometry": rect(300, 300)},
    )
    await viewer.problem("POST", "/v1/projects", expect=403, code="FORBIDDEN", json={"name": "no"})
    await viewer.problem("POST", f"/v1/projects/{pid}/share-links", expect=403, code="FORBIDDEN")

    editor = gateway.client("eve@studio-a.test", org="Studio A", role="editor")
    await editor.call("POST", f"/v1/projects/{pid}/briefs", expect=201, json={"text": "Homes"})


async def test_dev_auth_refused_in_production(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, pingala_env="production", pingala_mocks="none")
    assert not settings.dev_auth_enabled
    with pytest.raises(UnsafeConfiguration):
        create_app(settings)
    with pytest.raises(PingalaError):
        issue_dev_token(settings, email="x@y.z")


async def test_dev_tokens_rejected_when_dev_auth_off(tmp_path: Path) -> None:
    on = make_settings(tmp_path)
    token = issue_dev_token(on, email="ana@studio-a.test")
    harness = await GatewayHarness.start(tmp_path / "off", dev_auth=False)
    try:
        client = harness.client()
        client.http.headers["authorization"] = f"Bearer {token}"
        await client.problem("GET", "/v1/projects", expect=401, code="UNAUTHENTICATED")
        await client.problem(
            "POST", "/v1/dev/token", expect=404, code="NOT_FOUND", json={"email": "a@b.c"}
        )
    finally:
        await harness.aclose()


async def test_dev_token_endpoint(gateway: GatewayHarness) -> None:
    anonymous = gateway.client()
    token = await anonymous.call(
        "POST", "/v1/dev/token", expect=200, json={"email": "web@studio-a.test", "role": "editor"}
    )
    anonymous.http.headers["authorization"] = f"Bearer {token['access_token']}"
    await anonymous.call("POST", "/v1/projects", expect=201, json={"name": "From web"})


async def test_oidc_tokens(tmp_path: Path) -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    issuer, audience = "https://id.example.test", "pingala-web"
    harness = await GatewayHarness.start(tmp_path, dev_auth=False)
    harness.app.state.gateway.verifier = OIDCVerifier(
        issuer, audience, key_resolver=lambda _token: key.public_key()
    )
    now = datetime.now(UTC)
    claims = {
        "iss": issuer,
        "aud": audience,
        "sub": "user-123",
        "email": "sso@client.test",
        "name": "Sso User",
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    try:
        client = harness.client()
        client.http.headers["authorization"] = (
            f"Bearer {jwt.encode(claims, key, algorithm='RS256')}"
        )
        assert await client.call("GET", "/v1/projects", expect=200) == []
        project = await client.call("POST", "/v1/projects", expect=201, json={"name": "SSO"})
        assert project["role"] == "owner", "first sign-in provisions a personal workspace"

        for bad in (
            {**claims, "aud": "someone-else"},
            {**claims, "exp": now - timedelta(minutes=1)},
        ):
            client.http.headers["authorization"] = (
                f"Bearer {jwt.encode(bad, key, algorithm='RS256')}"
            )
            await client.problem("GET", "/v1/projects", expect=401, code="UNAUTHENTICATED")
        other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        client.http.headers["authorization"] = (
            f"Bearer {jwt.encode(claims, other_key, algorithm='RS256')}"
        )
        await client.problem("GET", "/v1/projects", expect=401, code="UNAUTHENTICATED")
    finally:
        await harness.aclose()


async def test_first_sign_in_survives_concurrent_requests(gateway: GatewayHarness) -> None:
    # A new user's first page load fires several requests at once; each provisions the same user,
    # organisation and membership. None may fail with a server error.
    import asyncio

    newcomer = gateway.client("new@studio-c.test", org="Studio C", capabilities=("validator",))
    results = await asyncio.gather(
        *(newcomer.call("GET", "/v1/me/capabilities", expect=200) for _ in range(6)),
        *(newcomer.call("GET", "/v1/projects", expect=200) for _ in range(6)),
    )
    assert len(results) == 12
