"""Signed actor context: who is calling and which organisations (and roles) they belong to."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pingala_common.config import Settings
from pingala_common.errors import PingalaError, unauthenticated
from pingala_schema.factories import fid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pingala_gateway.auth.tokens import (
    DEV_ISSUER,
    ROLES,
    OIDCVerifier,
    decode_dev_token,
    unverified_issuer,
)
from pingala_gateway.db.models import Membership, Organisation, User

ROLE_RANK: dict[str, int] = {"viewer": 1, "editor": 2, "owner": 3}


@dataclass(frozen=True, slots=True)
class Actor:
    user_id: str
    email: str | None
    name: str | None
    #: org_id -> role
    memberships: dict[str, str] = field(default_factory=dict)

    @property
    def org_ids(self) -> list[str]:
        return sorted(self.memberships)

    def role_in(self, org_id: str) -> str | None:
        return self.memberships.get(org_id)

    def has_role(self, org_id: str, role: str) -> bool:
        current = self.role_in(org_id)
        return current is not None and ROLE_RANK[current] >= ROLE_RANK[role]

    def default_org(self) -> str | None:
        """The organisation new work lands in: the first where the user can edit."""
        ranked = sorted(self.memberships.items(), key=lambda kv: (-ROLE_RANK[kv[1]], kv[0]))
        return ranked[0][0] if ranked else None


def bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise unauthenticated()
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise unauthenticated()
    return token.strip()


async def _upsert_user(session: AsyncSession, subject: str, claims: dict[str, Any]) -> User:
    user = (await session.execute(select(User).where(User.subject == subject))).scalar_one_or_none()
    if user is None:
        user = User(
            subject=subject, email=claims.get("email"), name=claims.get("name"), preferences={}
        )
        session.add(user)
        await session.flush()
    else:
        user.email = claims.get("email", user.email)
        user.name = claims.get("name", user.name)
    return user


async def _memberships(session: AsyncSession, user_id: str) -> dict[str, str]:
    rows = await session.execute(select(Membership).where(Membership.user_id == user_id))
    return {m.org_id: m.role for m in rows.scalars()}


async def resolve_actor(
    session: AsyncSession,
    token: str,
    settings: Settings,
    verifier: OIDCVerifier | None,
) -> Actor:
    """Verify the token, provision the user (and dev org membership) and load memberships."""
    issuer = unverified_issuer(token)
    if issuer == DEV_ISSUER and settings.dev_auth_enabled:
        claims = decode_dev_token(settings, token)
        user = await _upsert_user(session, f"{DEV_ISSUER}|{claims['sub']}", claims)
        org_name = str(claims.get("org") or "Dev Studio")
        role = str(claims.get("role") or "owner")
        if role not in ROLES:
            raise unauthenticated()
        org_id = fid(f"dev-org:{org_name}")
        if await session.get(Organisation, org_id) is None:
            session.add(Organisation(id=org_id, name=org_name, training_opt_in=False))
            await session.flush()
        membership = (
            await session.execute(
                select(Membership).where(Membership.org_id == org_id, Membership.user_id == user.id)
            )
        ).scalar_one_or_none()
        if membership is None:
            session.add(Membership(org_id=org_id, user_id=user.id, role=role))
        else:
            membership.role = role
    elif verifier is not None:
        claims = await verifier.verify(token)
        user = await _upsert_user(session, f"{claims['iss']}|{claims['sub']}", claims)
        if not await _memberships(session, user.id):
            # First sign-in: a personal workspace so the user can start immediately.
            org = Organisation(
                name=f"{claims.get('name') or claims.get('email') or 'My'} workspace"
            )
            session.add(org)
            await session.flush()
            session.add(Membership(org_id=org.id, user_id=user.id, role="owner"))
    else:
        if issuer == DEV_ISSUER:
            raise unauthenticated()
        raise PingalaError(
            "UNAUTHENTICATED",
            "Sign-in isn't configured on this server. "
            "Ask an administrator to set up single sign-on.",
        )
    await session.flush()
    actor = Actor(user.id, user.email, user.name, await _memberships(session, user.id))
    await session.commit()
    return actor
