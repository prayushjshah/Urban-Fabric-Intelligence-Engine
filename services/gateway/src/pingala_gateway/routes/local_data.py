"""Designer-facing local data status and notices (feature 002, US1/US3) → Data Hub.

Designers never see validation machinery: only a status summary, one-time notices and a refresh.
Project access follows the usual rules (non-members get ``404``).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from pingala_gateway.auth.rbac import require_resource, require_role
from pingala_gateway.routes.datahub_client import call_datahub
from pingala_gateway.state import ActorDep, SessionDep, StateDep

router = APIRouter(tags=["local-data"])


@router.get("/projects/{project_id}/data-status")
async def data_status(
    project_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> Any:
    """``{status, layers[], notices[], collection?}``: the designer-facing summary only."""
    project = await require_role(session, actor, project_id, "viewer")
    return await call_datahub(
        state,
        "GET",
        f"/projects/{project_id}/data-status",
        actor_id=actor.user_id,
        org_id=project.org_id,
    )


@router.post("/projects/{project_id}/data-notices/{notice_id}/seen")
async def notice_seen(
    project_id: str, notice_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> Any:
    project = await require_role(session, actor, project_id, "viewer")
    return await call_datahub(
        state,
        "POST",
        f"/projects/{project_id}/notices/{notice_id}/seen",
        actor_id=actor.user_id,
        org_id=project.org_id,
    )


@router.post("/sites/{site_id}/refresh-local-data")
async def refresh_local_data(
    site_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> Any:
    """Re-evaluate the site's constraints on the current verified data and return new conflicts
    (nothing regenerates). Stub: relayed to the Data Hub until the site service owns it (T048)."""
    resource = await require_resource(session, actor, site_id, ["site"], "editor")
    return await call_datahub(
        state,
        "POST",
        f"/sites/{site_id}/refresh-local-data",
        actor_id=actor.user_id,
        org_id=resource.org_id,
    )
