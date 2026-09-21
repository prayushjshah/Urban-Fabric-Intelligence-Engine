"""Designer-facing local data status and notices (feature 002, US1/US3) → Data Hub.

Designers never see validation machinery: only a status summary, one-time notices and a refresh.
Project access follows the usual rules (non-members get ``404``).

The project event stream (``GET /v1/projects/{id}/events``) also carries ``local_data.*`` events
built here from the same designer-facing status (contracts/datahub-api.md "Events"):
``local_data.collecting`` ``{project_id, collection_id}``, ``local_data.stage_done``
``{project_id, layer, status}``, ``local_data.provisional`` ``{project_id, missing_layers[]}`` and
``local_data.changed`` ``{project_id, notice}``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from fastapi import APIRouter
from pingala_common.errors import PingalaError

from pingala_gateway.auth.rbac import require_resource, require_role
from pingala_gateway.routes.datahub_client import call_datahub
from pingala_gateway.state import ActorDep, GatewayState, SessionDep, StateDep

#: How often the event stream looks at the project's local data status (seconds).
LOCAL_DATA_POLL_S = 5.0


@dataclass
class LocalDataWatch:
    """What one event stream has already told the designer."""

    status: str | None = None
    layers: dict[str, str] = field(default_factory=dict)
    collections: set[str] = field(default_factory=set)
    notices: set[str] = field(default_factory=set)


def _event(name: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"event": name, "data": json.dumps(data)}


def local_data_events(
    project_id: str, status: dict[str, Any], watch: LocalDataWatch
) -> list[dict[str, Any]]:
    """Events for what changed since the last look (pure; the stream calls it)."""
    events: list[dict[str, Any]] = []
    collection = status.get("collection") or None
    if collection and collection.get("id") not in watch.collections:
        watch.collections.add(collection["id"])
        events.append(
            _event(
                "local_data.collecting",
                {"project_id": project_id, "collection_id": collection["id"]},
            )
        )
    first_look = watch.status is None
    for layer in status.get("layers", []):
        before = watch.layers.get(layer["layer"])
        watch.layers[layer["layer"]] = layer["status"]
        if not first_look and before != layer["status"] and layer["status"] != "collecting":
            events.append(
                _event(
                    "local_data.stage_done",
                    {"project_id": project_id, "layer": layer["layer"], "status": layer["status"]},
                )
            )
    current = status.get("status")
    if current == "provisional" and watch.status in ("collecting", "none"):
        missing = [x["layer"] for x in status.get("layers", []) if x["status"] == "missing"]
        events.append(
            _event("local_data.provisional", {"project_id": project_id, "missing_layers": missing})
        )
    watch.status = current
    for notice in status.get("notices", []):
        if notice["id"] in watch.notices:
            continue
        watch.notices.add(notice["id"])
        events.append(_event("local_data.changed", {"project_id": project_id, "notice": notice}))
    return events


async def poll_local_data(
    state: GatewayState, project_id: str, org_id: str, actor_id: str, watch: LocalDataWatch
) -> list[dict[str, Any]]:
    """Look at the project's local data once; nothing (and no error) without a Data Hub."""
    try:
        status = await call_datahub(
            state, "GET", f"/projects/{project_id}/data-status", actor_id=actor_id, org_id=org_id
        )
    except PingalaError:
        return []
    if not isinstance(status, dict):
        return []
    return local_data_events(project_id, status, watch)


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
