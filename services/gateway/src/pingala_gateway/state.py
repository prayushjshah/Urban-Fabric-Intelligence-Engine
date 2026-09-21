"""Gateway process state and FastAPI dependencies."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Annotated, Any

from fastapi import Depends, Request
from pingala_common.config import Settings
from pingala_common.storage import ObjectStorage
from pingala_common.workflows import LocalJobRunner
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pingala_gateway.auth.context import Actor, bearer_token, resolve_actor
from pingala_gateway.auth.tokens import OIDCVerifier
from pingala_gateway.db.session import Database
from pingala_gateway.modules import ModuleRegistry


@dataclass
class GatewayState:
    settings: Settings
    db: Database
    modules: ModuleRegistry
    storage: ObjectStorage
    verifier: OIDCVerifier | None
    runner: LocalJobRunner = field(default_factory=LocalJobRunner)
    #: Export bundles built in-process (Gate 0; persisted by the export workflow later).
    exports: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Export bytes by (export_id, format) -> storage key.
    export_keys: dict[tuple[str, str], str] = field(default_factory=dict)
    #: Place search client (``routes.geocode.Geocoder``), made on first use.
    geocoder: Any = None


def get_state(request: Request) -> GatewayState:
    state: GatewayState = request.app.state.gateway
    return state


StateDep = Annotated[GatewayState, Depends(get_state)]


async def get_session(state: StateDep) -> AsyncIterator[AsyncSession]:
    async with state.db.session() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]


#: A new user's first requests often arrive together; each may try to provision the same user,
#: organisation or membership. The loser of that race retries on a fresh transaction.
PROVISION_ATTEMPTS = 3


async def get_actor(request: Request, state: StateDep) -> Actor:
    token = bearer_token(request.headers.get("authorization"))
    for attempt in range(PROVISION_ATTEMPTS):
        try:
            async with state.db.session() as session:
                return await resolve_actor(session, token, state.settings, state.verifier)
        except IntegrityError:
            if attempt == PROVISION_ATTEMPTS - 1:
                raise
    raise AssertionError("unreachable")


ActorDep = Annotated[Actor, Depends(get_actor)]
