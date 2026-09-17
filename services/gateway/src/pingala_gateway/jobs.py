"""Job lookup across sources (generator, fabric, gateway exports) + result registration."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from pingala_gateway.auth.context import Actor
from pingala_gateway.auth.rbac import register_resource
from pingala_gateway.db.models import ProjectResource
from pingala_gateway.state import GatewayState

RESULT_KIND = {"generation": "variant", "regeneration": "variant", "fingerprint": "fingerprint"}


async def fetch_job(state: GatewayState, resource: ProjectResource) -> dict[str, Any]:
    if resource.source == "gateway":
        return state.runner.get(resource.id).to_api()
    job: dict[str, Any] = await state.modules[resource.source].get(f"/jobs/{resource.id}")
    return job


async def register_results(
    session: AsyncSession,
    state: GatewayState,
    actor: Actor,
    resource: ProjectResource,
    job: dict[str, Any],
) -> None:
    """Make finished job results addressable (and tenant-scoped) through the gateway."""
    kind = RESULT_KIND.get(job["kind"])
    if job["status"] != "succeeded" or kind is None:
        return
    for result_id in job["result_ids"]:
        await register_resource(
            session,
            actor,
            resource_id=result_id,
            kind=kind,
            org_id=resource.org_id,
            source=resource.source,
            project_id=resource.project_id,
        )
    await session.commit()
