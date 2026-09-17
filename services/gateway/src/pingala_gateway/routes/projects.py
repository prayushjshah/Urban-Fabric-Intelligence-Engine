"""Projects, briefs, versions, share links and the project event stream."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query
from pingala_common.errors import PingalaError, forbidden
from sqlalchemy import select
from sse_starlette.sse import EventSourceResponse

from pingala_gateway.auth.rbac import require_role
from pingala_gateway.db.models import Brief, Project, ProjectResource, ShareLink, Version
from pingala_gateway.db.session import iso, set_tenant_context
from pingala_gateway.jobs import fetch_job, register_results
from pingala_gateway.routes.local_data import LOCAL_DATA_POLL_S, LocalDataWatch, poll_local_data
from pingala_gateway.schemas import BriefCreate, ProjectCreate, ShareLinkCreate
from pingala_gateway.state import ActorDep, SessionDep, StateDep

router = APIRouter(tags=["projects"])


def project_out(project: Project, role: str | None = None) -> dict[str, Any]:
    body = {
        "id": project.id,
        "name": project.name,
        "units": project.units,
        "created_at": iso(project.created_at),
        "org_id": project.org_id,
    }
    if role:
        body["role"] = role
    return body


def brief_out(brief: Brief) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": brief.id,
        "project_id": brief.project_id,
        "text": brief.text,
        "language": brief.language,
        "reference_sample_ids": list(brief.reference_sample_ids),
        "created_at": iso(brief.created_at),
    }
    if brief.user_limits is not None:
        body["user_limits"] = brief.user_limits
    return body


@router.get("/projects")
async def list_projects(actor: ActorDep, session: SessionDep) -> list[dict[str, Any]]:
    if not actor.org_ids:
        return []
    await set_tenant_context(session, actor.org_ids)
    rows = await session.execute(
        select(Project)
        .where(Project.org_id.in_(actor.org_ids))
        .order_by(Project.created_at.desc(), Project.id.desc())
    )
    return [project_out(p, actor.role_in(p.org_id)) for p in rows.scalars()]


@router.post("/projects", status_code=201)
async def create_project(
    body: ProjectCreate,
    actor: ActorDep,
    session: SessionDep,
    x_org_id: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    org_id = x_org_id or actor.default_org()
    if org_id is None or actor.role_in(org_id) is None:
        raise PingalaError(
            "NOT_FOUND",
            "We couldn't find that organisation. Check that you belong to it, or leave the "
            "organisation unset to use your own.",
        )
    if not actor.has_role(org_id, "editor"):
        raise forbidden("create projects in this organisation")
    await set_tenant_context(session, actor.org_ids)
    project = Project(
        org_id=org_id, name=body.name.strip(), units=body.units, created_by=actor.user_id
    )
    session.add(project)
    await session.commit()
    return project_out(project, actor.role_in(org_id))


@router.get("/projects/{project_id}")
async def get_project(project_id: str, actor: ActorDep, session: SessionDep) -> dict[str, Any]:
    project = await require_role(session, actor, project_id, "viewer")
    return project_out(project, actor.role_in(project.org_id))


@router.post("/projects/{project_id}/briefs", status_code=201)
async def create_brief(
    project_id: str,
    body: BriefCreate,
    actor: ActorDep,
    session: SessionDep,
) -> dict[str, Any]:
    project = await require_role(session, actor, project_id, "editor")
    brief = Brief(
        project_id=project.id,
        org_id=project.org_id,
        text=body.text,
        language=body.language,
        reference_sample_ids=body.reference_sample_ids,
        user_limits=body.user_limits,
        created_by=actor.user_id,
    )
    session.add(brief)
    await session.commit()
    return brief_out(brief)


@router.get("/projects/{project_id}/versions")
async def list_versions(
    project_id: str, actor: ActorDep, session: SessionDep
) -> list[dict[str, Any]]:
    project = await require_role(session, actor, project_id, "viewer")
    rows = await session.execute(
        select(Version)
        .where(Version.project_id == project.id)
        .order_by(Version.created_at.desc(), Version.id.desc())
    )
    return [
        {
            "id": v.id,
            "project_id": v.project_id,
            "label": v.label,
            "snapshot": v.snapshot,
            "created_by": v.created_by,
            "created_at": iso(v.created_at),
        }
        for v in rows.scalars()
    ]


@router.post("/projects/{project_id}/share-links", status_code=201)
async def create_share_link(
    project_id: str,
    actor: ActorDep,
    session: SessionDep,
    body: ShareLinkCreate | None = None,
) -> dict[str, Any]:
    body = body or ShareLinkCreate()
    project = await require_role(session, actor, project_id, "editor")
    token = secrets.token_urlsafe(32)
    link = ShareLink(
        project_id=project.id,
        org_id=project.org_id,
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        permission=body.permission,
        expires_at=datetime.now(UTC) + timedelta(days=body.expires_in_days),
        created_by=actor.user_id,
    )
    session.add(link)
    await session.commit()
    return {
        "id": link.id,
        "project_id": project.id,
        "permission": link.permission,
        "expires_at": iso(link.expires_at) if link.expires_at else None,
        # Shown once; only the hash is stored.
        "token": token,
        "url": f"/share/{token}",
    }


@router.get("/projects/{project_id}/events")
async def project_events(
    project_id: str,
    actor: ActorDep,
    state: StateDep,
    session: SessionDep,
    until_idle: Annotated[
        bool, Query(description="Close the stream when no job is running")
    ] = False,
    interval_s: Annotated[float, Query(ge=0, le=10)] = 0.5,
) -> EventSourceResponse:
    """Server-sent events: ``stage_progress``, ``variant_ready``, ``export_ready``,
    ``fingerprint_ready``, ``job_failed``, ``local_data.*`` (feature 002: collecting, stage_done,
    provisional, changed) and ``idle`` when ``until_idle`` closes the stream."""
    project = await require_role(session, actor, project_id, "viewer")

    async def stream() -> AsyncIterator[dict[str, Any]]:
        seen: dict[str, tuple[str, int]] = {}
        watch = LocalDataWatch()
        looked_at = -LOCAL_DATA_POLL_S
        while True:
            now = asyncio.get_running_loop().time()
            if now - looked_at >= LOCAL_DATA_POLL_S:
                looked_at = now
                for event in await poll_local_data(
                    state, project.id, project.org_id, actor.user_id, watch
                ):
                    yield event
            busy = False
            async with state.db.session() as s:
                await set_tenant_context(s, actor.org_ids)
                rows = await s.execute(
                    select(ProjectResource)
                    .where(ProjectResource.project_id == project.id, ProjectResource.kind == "job")
                    .order_by(ProjectResource.created_at, ProjectResource.id)
                )
                for resource in rows.scalars().all():
                    try:
                        job = await fetch_job(state, resource)
                    except PingalaError:
                        continue
                    busy = busy or job["status"] in ("queued", "running")
                    marker = (job["status"], job["progress"]["stage"])
                    if seen.get(resource.id) == marker:
                        continue
                    seen[resource.id] = marker
                    for event in job_events(job):
                        yield event
                    await register_results(s, state, actor, resource, job)
            if until_idle and not busy:
                yield {"event": "idle", "data": "{}"}
                return
            await asyncio.sleep(interval_s)

    return EventSourceResponse(stream(), ping=15)


READY_EVENTS = {
    "generation": ("variant_ready", "variant_id"),
    "regeneration": ("variant_ready", "variant_id"),
    "export": ("export_ready", "export_id"),
    "fingerprint": ("fingerprint_ready", "fingerprint_id"),
}


def job_events(job: dict[str, Any]) -> list[dict[str, Any]]:
    """SSE events for one observed job state (progress first, then outcome)."""
    marker = f"{job['id']}:{job['status']}:{job['progress']['stage']}"
    events = [{"event": "stage_progress", "id": marker, "data": json.dumps(job)}]
    if job["status"] == "succeeded" and job["kind"] in READY_EVENTS:
        name, key = READY_EVENTS[job["kind"]]
        for result_id in job["result_ids"]:
            events.append(
                {"event": name, "data": json.dumps({"job_id": job["id"], key: result_id})}
            )
    elif job["status"] == "failed":
        payload = {"job_id": job["id"], "message": job["progress"]["label"]}
        events.append({"event": "job_failed", "data": json.dumps(payload)})
    return events
