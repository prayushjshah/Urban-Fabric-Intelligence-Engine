"""Organisation capabilities for the validation window (feature 002, FR-030).

Capabilities are separate from project roles: ``validator`` opens the validation window and acts
on data, ``senior_validator`` may also roll library versions back, ``data_admin`` manages
settings, sources and the background queue.

A caller without the capability gets the same ``404 NOT_FOUND`` Problem as for a missing page, so
nothing about the queue, areas or reviews is revealed (spec US2 scenario 5).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Final

from pingala_common.errors import PingalaError

from pingala_gateway.auth.context import Actor
from pingala_gateway.state import ActorDep

VALIDATOR: Final = "validator"
SENIOR_VALIDATOR: Final = "senior_validator"
DATA_ADMIN: Final = "data_admin"


def hidden() -> PingalaError:
    """The Problem for callers without a capability: indistinguishable from a missing page."""
    return PingalaError(
        "NOT_FOUND", "We couldn't find what you were looking for. Check the link and try again."
    )


@dataclass(frozen=True, slots=True)
class CapabilityContext:
    """The authorised caller and the organisation the capability applies to."""

    actor: Actor
    org_id: str
    capability: str

    @property
    def capabilities(self) -> frozenset[str]:
        return self.actor.capabilities.get(self.org_id, frozenset())


def require_capability(capability: str) -> Callable[[Actor], Awaitable[CapabilityContext]]:
    """FastAPI dependency factory: ``Depends(require_capability("validator"))``.

    Senior validators and data admins do not implicitly hold ``validator``; grants are explicit.
    When the caller holds the capability in several organisations the first (sorted) one is used.
    """

    async def dependency(actor: ActorDep) -> CapabilityContext:
        orgs = actor.capability_orgs(capability)
        if not orgs:
            raise hidden()
        return CapabilityContext(actor=actor, org_id=orgs[0], capability=capability)

    return dependency
