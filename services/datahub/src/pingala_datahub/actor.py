"""Signed actor context (contracts/datahub-api.md: "All routes require a signed actor context").

Callers (the gateway, the site service) send two headers:

- ``X-Pingala-Actor``: base64url JSON
  ``{kind: "service"|"user", id, org_id, service?, capabilities[], name?}``
- ``X-Pingala-Actor-Signature``: hex HMAC-SHA256 of the header value with the shared service secret
  (``DATAHUB_SERVICE_SECRET``; derived from the dev secret in development)

The Data Hub trusts nothing else about who is calling. Designers never call it directly.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass, field
from typing import Any, Literal

from fastapi import Request
from pingala_common.errors import PingalaError

ACTOR_HEADER = "x-pingala-actor"
SIGNATURE_HEADER = "x-pingala-actor-signature"
CAPABILITIES = ("validator", "senior_validator", "data_admin")


@dataclass(frozen=True)
class Actor:
    kind: Literal["service", "user"]
    id: str
    org_id: str
    service: str | None = None
    capabilities: frozenset[str] = field(default_factory=frozenset)
    #: Display name for validators' work (reviews, leases, history); optional.
    name: str | None = None

    @property
    def is_service(self) -> bool:
        return self.kind == "service"

    def has(self, capability: str) -> bool:
        return capability in self.capabilities

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "kind": self.kind,
            "id": self.id,
            "org_id": self.org_id,
            "capabilities": sorted(self.capabilities),
        }
        if self.service:
            out["service"] = self.service
        if self.name:
            out["name"] = self.name
        return out


def sign_actor(actor: Actor | dict[str, Any], secret: str) -> dict[str, str]:
    """Headers for a request made on behalf of ``actor``."""
    payload = actor.to_json() if isinstance(actor, Actor) else actor
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    value = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    signature = hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()
    return {ACTOR_HEADER: value, SIGNATURE_HEADER: signature}


def service_actor(service: str, org_id: str = "system") -> Actor:
    return Actor(kind="service", id=f"service:{service}", org_id=org_id, service=service)


def _unauthenticated(detail: str) -> PingalaError:
    return PingalaError(
        "UNAUTHENTICATED",
        "This internal service only accepts requests signed by Pingala services.",
        detail=detail,
    )


def parse_actor(value: str | None, signature: str | None, secret: str) -> Actor:
    if not value or not signature:
        raise _unauthenticated("missing actor headers")
    expected = hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise _unauthenticated("bad actor signature")
    try:
        data = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
        kind = data["kind"]
        if kind not in ("service", "user"):
            raise ValueError(kind)
        return Actor(
            kind=kind,
            id=str(data["id"]),
            org_id=str(data["org_id"]),
            service=data.get("service"),
            capabilities=frozenset(c for c in data.get("capabilities", []) if c in CAPABILITIES),
            name=str(data["name"])[:120] if data.get("name") else None,
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise _unauthenticated("malformed actor header") from exc


def actor_from_request(request: Request, secret: str) -> Actor:
    return parse_actor(
        request.headers.get(ACTOR_HEADER), request.headers.get(SIGNATURE_HEADER), secret
    )


def require_service(actor: Actor) -> None:
    """Internal-only routes (resolved layers): refuse anything but a service actor, without
    revealing what the route would return (FR-003)."""
    if not actor.is_service:
        raise PingalaError(
            "NOT_FOUND",
            "We couldn't find what you were looking for. Check the address.",
            detail="route is internal to services",
        )


def require_capability(actor: Actor, capability: str) -> None:
    """Validation routes act for a person: service actors don't bypass capabilities."""
    if actor.has(capability):
        return
    raise PingalaError(
        "NOT_FOUND",
        "We couldn't find what you were looking for. Check the address.",
        detail=f"capability {capability} required",
    )
