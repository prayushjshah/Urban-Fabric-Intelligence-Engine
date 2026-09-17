"""Token verification: OIDC (production) and signed HS256 dev tokens (``DEV_AUTH=true``, never in
production)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import httpx
import jwt
from pingala_common.config import Settings
from pingala_common.errors import PingalaError, unauthenticated

DEV_ISSUER: Final = "pingala-dev"
DEV_AUDIENCE: Final = "pingala-gateway"
OIDC_ALGORITHMS: Final = ["RS256", "RS384", "RS512", "ES256", "ES384", "PS256"]
ROLES: Final = ("owner", "editor", "viewer")
CAPABILITIES: Final = ("validator", "senior_validator", "data_admin")


def issue_dev_token(
    settings: Settings,
    *,
    email: str,
    name: str | None = None,
    org: str = "Dev Studio",
    role: str = "owner",
    capabilities: Iterable[str] = (),
    ttl_s: int | None = None,
) -> str:
    """Mint a dev token. Refuses when dev auth is disabled or the environment is production.

    ``capabilities`` (validator, senior_validator, data_admin) are granted in the token's
    organisation on sign-in. Development only: in production capabilities come from the database.
    """
    if not settings.dev_auth_enabled:
        raise PingalaError(
            "FORBIDDEN",
            "Developer sign-in is turned off on this server. "
            "Sign in with your organisation account.",
        )
    if role not in ROLES:
        raise PingalaError("VALIDATION_FAILED", "Role must be owner, editor or viewer.")
    granted = sorted(set(capabilities))
    if any(c not in CAPABILITIES for c in granted):
        raise PingalaError(
            "VALIDATION_FAILED",
            "Capabilities must be validator, senior_validator or data_admin.",
        )
    now = datetime.now(UTC)
    claims = {
        "iss": DEV_ISSUER,
        "aud": DEV_AUDIENCE,
        "sub": f"dev:{email.lower()}",
        "email": email.lower(),
        "name": name or email.split("@")[0],
        "org": org,
        "role": role,
        "capabilities": granted,
        "iat": now,
        "exp": now + timedelta(seconds=ttl_s or settings.dev_token_ttl_s),
    }
    return jwt.encode(claims, settings.dev_auth_secret.get_secret_value(), algorithm="HS256")


def unverified_issuer(token: str) -> str | None:
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return None
    issuer = claims.get("iss")
    return issuer if isinstance(issuer, str) else None


def decode_dev_token(settings: Settings, token: str) -> dict[str, Any]:
    if not settings.dev_auth_enabled:
        raise unauthenticated()
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            settings.dev_auth_secret.get_secret_value(),
            algorithms=["HS256"],
            audience=DEV_AUDIENCE,
            issuer=DEV_ISSUER,
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise unauthenticated() from exc
    return claims


KeyResolver = Callable[[str], Any]


class OIDCVerifier:
    """Validates ID/access tokens from the identity provider against its JWKS."""

    def __init__(
        self,
        issuer: str,
        audience: str | None,
        *,
        jwks_url: str | None = None,
        key_resolver: KeyResolver | None = None,
    ) -> None:
        self.issuer = issuer.rstrip("/")
        self.audience = audience
        self.jwks_url = jwks_url
        self._resolver = key_resolver
        self._jwks_client: jwt.PyJWKClient | None = None

    def _discover_jwks_url(self) -> str:
        url = f"{self.issuer}/.well-known/openid-configuration"
        try:
            response = httpx.get(url, timeout=5)
            response.raise_for_status()
            jwks_uri = response.json()["jwks_uri"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise PingalaError(
                "UPSTREAM_UNAVAILABLE",
                "We couldn't reach the sign-in provider. Try again in a minute.",
                detail=f"OIDC discovery failed for {url}",
            ) from exc
        return str(jwks_uri)

    def _signing_key(self, token: str) -> Any:
        if self._resolver is not None:
            return self._resolver(token)
        if self._jwks_client is None:
            self._jwks_client = jwt.PyJWKClient(self.jwks_url or self._discover_jwks_url())
        return self._jwks_client.get_signing_key_from_jwt(token).key

    def verify_sync(self, token: str) -> dict[str, Any]:
        try:
            key = self._signing_key(token)
            claims: dict[str, Any] = jwt.decode(
                token,
                key,
                algorithms=OIDC_ALGORITHMS,
                audience=self.audience,
                issuer=self.issuer,
                options={
                    "require": ["exp", "iat", "sub", "iss"],
                    "verify_aud": bool(self.audience),
                },
            )
        except (jwt.PyJWTError, jwt.PyJWKClientError) as exc:
            raise unauthenticated() from exc
        return claims

    async def verify(self, token: str) -> dict[str, Any]:
        return await asyncio.to_thread(self.verify_sync, token)


def verifier_from_settings(settings: Settings) -> OIDCVerifier | None:
    if not settings.oidc_issuer:
        return None
    return OIDCVerifier(
        settings.oidc_issuer,
        settings.oidc_audience or settings.oidc_client_id,
        jwks_url=settings.oidc_jwks_url,
    )
