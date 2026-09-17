"""Calls from the gateway to the Data Hub (feature 002) with a signed actor context.

The Data Hub trusts only the signed ``X-Pingala-Actor`` header (``pingala_datahub.actor``):
base64url JSON ``{kind: "user", id, org_id, capabilities[]}`` plus an HMAC-SHA256 signature with
the shared service secret (``Settings.service_secret()``).

``ModuleClient.request`` has no per-call headers, so the request goes through the module's HTTP
client directly, relaying upstream Problems unchanged exactly as ``ModuleClient`` does. Until the
Data Hub is configured every call answers with a plain ``UPSTREAM_UNAVAILABLE`` Problem.
"""

from __future__ import annotations

import inspect
from collections.abc import Iterable
from typing import Any, Final

import httpx
from pingala_common.errors import PingalaError, error_from_problem, upstream_unavailable
from pingala_common.telemetry import outgoing_headers

from pingala_gateway.state import GatewayState

MODULE: Final = "datahub"


def datahub_unavailable() -> PingalaError:
    return PingalaError(
        "UPSTREAM_UNAVAILABLE",
        "Local city data isn't available on this server yet. Your work is saved; "
        "try again later or ask an administrator to turn it on.",
        retryable=True,
        detail="The 'datahub' module is not registered or not configured",
    )


def actor_headers(
    state: GatewayState,
    *,
    actor_id: str,
    org_id: str,
    capabilities: Iterable[str],
    name: str | None = None,
) -> dict[str, str]:
    """Signed actor headers for a person acting through the gateway (``name`` is shown to other
    validators: lease holder, reviewers, history)."""
    from pingala_datahub.actor import sign_actor

    payload: dict[str, Any] = {
        "kind": "user",
        "id": actor_id,
        "org_id": org_id,
        "capabilities": sorted(set(capabilities)),
    }
    if name:
        payload["name"] = name
    return sign_actor(payload, state.settings.service_secret())


def _accepts_headers(method: Any) -> bool:
    try:
        return "headers" in inspect.signature(method).parameters
    except (TypeError, ValueError):
        return False


async def call_datahub(
    state: GatewayState,
    method: str,
    path: str,
    *,
    actor_id: str,
    org_id: str,
    capabilities: Iterable[str] = (),
    json: Any = None,
    params: dict[str, Any] | None = None,
    name: str | None = None,
) -> Any:
    """Relay one request to the Data Hub on behalf of the signed-in person."""
    try:
        client = state.modules[MODULE]
    except KeyError as exc:
        raise datahub_unavailable() from exc
    headers = actor_headers(
        state, actor_id=actor_id, org_id=org_id, capabilities=capabilities, name=name
    )
    query = {k: v for k, v in (params or {}).items() if v is not None} or None

    request = getattr(client, "request", None)
    if request is not None and _accepts_headers(request):
        # A client that takes per-call headers (tests, or a future ModuleClient).
        return await request(method, path, json=json, params=query, headers=headers)

    http: httpx.AsyncClient | None = getattr(client, "_http", None)
    if http is None:
        raise datahub_unavailable()
    try:
        response = await http.request(
            method,
            path,
            json=json,
            params=query,
            headers={**dict(outgoing_headers()), **headers},
        )
    except httpx.TransportError as exc:
        raise upstream_unavailable("local city data") from exc
    try:
        body = response.json()
    except ValueError:
        body = response.text
    if response.status_code >= 400:
        raise error_from_problem(body, response.status_code)
    return body
