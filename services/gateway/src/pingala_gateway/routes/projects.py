"""Projects, briefs, versions, share links and the project event stream."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
import re
import secrets
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query
from pingala_common.errors import PingalaError, forbidden
from pingala_common.schemas import require_ups, ups_errors
from sqlalchemy import select
from sse_starlette.sse import EventSourceResponse

from pingala_gateway.auth.rbac import require_role
from pingala_gateway.db.models import Brief, Project, ProjectResource, ShareLink, Version
from pingala_gateway.db.session import iso, set_tenant_context
from pingala_gateway.documents import forget
from pingala_gateway.jobs import fetch_job, register_results
from pingala_gateway.routes.local_data import LOCAL_DATA_POLL_S, LocalDataWatch, poll_local_data
from pingala_gateway.schemas import BriefCreate, ProjectCreate, ProjectUpdate, ShareLinkCreate
from pingala_gateway.state import ActorDep, SessionDep, StateDep

router = APIRouter(tags=["projects"])
log = logging.getLogger(__name__)

#: ``BriefSignals`` fields that may quote or paraphrase the brief. Never stored for restricted
#: briefs (RFC-0003 section 2b); keep in step with the intent service's ``FREE_TEXT_FIELDS``.
FREE_TEXT_SIGNALS = ("notes",)

#: The name a new project gets from the web; its first brief names it instead.
DEFAULT_PROJECT_NAME = "Untitled project"
NAME_WORDS = 6
NAME_CHARS = 60
_ARTICLES = frozenset({"a", "an", "the"})
#: Words that start a qualifying phrase: the name stops before them ("... town | with a ...").
_CUT_WORDS = frozenset(
    {"with", "that", "which", "where", "for", "and", "near", "around", "on", "in", "along"}
    | {"of", "to", "but", "while", "so", "by", "at"}
)
_PUNCT = ",.;:!?\"'()"
_DASHES = "-\N{EM DASH}\N{EN DASH}"

#: One-line project status for the projects home, by the step the designer left it at.
STATUS_LABELS = {
    "describe": "Describing the brief",
    "review": "Reviewing the brief",
    "generate": "Generating the design",
    "refine": "Refining the design",
    "export": "Exporting the design",
}


def name_from_brief(text: str) -> str | None:
    """A short project name from the brief's opening phrase, e.g. "Medieval European town"."""
    first = re.split(rf"(?<=[.!?])\s|\s[{_DASHES}]\s|[;:\n]", text.strip(), maxsplit=1)[0]
    words = first.split()
    while words and words[0].lower() in _ARTICLES:
        words.pop(0)
    kept: list[str] = []
    for word in words[:NAME_WORDS]:
        if len(kept) >= 2 and word.strip(_PUNCT).lower() in _CUT_WORDS:
            break
        kept.append(word)
    while kept and kept[-1].strip(_PUNCT).lower() in _CUT_WORDS | _ARTICLES:
        kept.pop()
    name = " ".join(kept).strip(_PUNCT + " " + _DASHES)
    if not name:
        return None
    return (name[0].upper() + name[1:])[:NAME_CHARS].rstrip()


def project_out(project: Project, role: str | None = None) -> dict[str, Any]:
    body = {
        "id": project.id,
        "name": project.name,
        "units": project.units,
        "created_at": iso(project.created_at),
        "org_id": project.org_id,
        "confidentiality": project.confidentiality,
        # RFC-0018: how new designs treat the statutory code (explore | comply)
        "mode": project.mode or "explore",
    }
    if project.state_updated_at is not None:
        body["updated_at"] = iso(project.state_updated_at)
    if project.current_step in STATUS_LABELS:
        body["status_label"] = STATUS_LABELS[project.current_step]
    if role:
        body["role"] = role
    return body


def brief_out(brief: Brief) -> dict[str, Any]:
    """The brief as a UPS ``Brief`` (RFC-0003), with its latest stored reading."""
    body: dict[str, Any] = {
        "id": brief.id,
        "project_id": brief.project_id,
        "text": brief.text,
        "language": brief.language,
        "reference_sample_ids": list(brief.reference_sample_ids),
        "created_at": iso(brief.created_at),
        "confidentiality": brief.confidentiality,
    }
    if brief.user_limits is not None:
        body["user_limits"] = brief.user_limits
    if brief.reading is not None:
        body["reading"] = brief.reading
    require_ups("Brief", body, "brief")
    return body


def stored_reading(reading: dict[str, Any] | None, brief: Brief) -> dict[str, Any] | None:
    """The reading as it may be kept on ``brief``: stamped with the brief's confidentiality and,
    for a restricted brief, without free-text fields. ``None`` if it is not this brief's or not a
    valid UPS ``BriefReading`` (then nothing is kept)."""
    if not reading or reading.get("brief_id") != brief.id:
        return None
    out = copy.deepcopy(reading)
    out["confidentiality"] = brief.confidentiality
    signals = out.get("signals", {})
    if brief.confidentiality == "restricted":
        for name in FREE_TEXT_SIGNALS:
            signals.pop(name, None)
        filled = [f for f in out.get("filled_by_rules", []) if f in signals]
        if filled:
            out["filled_by_rules"] = filled
        else:
            out.pop("filled_by_rules", None)
    errors = ups_errors("BriefReading", out)
    if errors:
        log.warning("Not storing an invalid brief reading: %s", "; ".join(errors[:3]))
        return None
    return out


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
        org_id=org_id,
        name=body.name.strip(),
        units=body.units,
        mode=body.mode,
        created_by=actor.user_id,
    )
    session.add(project)
    await session.commit()
    return project_out(project, actor.role_in(org_id))


@router.get("/projects/{project_id}")
async def get_project(project_id: str, actor: ActorDep, session: SessionDep) -> dict[str, Any]:
    project = await require_role(session, actor, project_id, "viewer")
    return project_out(project, actor.role_in(project.org_id))


@router.patch("/projects/{project_id}")
async def update_project(
    project_id: str, body: ProjectUpdate, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    """Project settings (editor). Confidentiality applies to the project and all its briefs;
    restricting drops free text from their stored readings for good. The design mode (RFC-0018)
    applies to designs made from now on: existing intents and variants keep their own mode and
    compliance labels (FR-003)."""
    project = await require_role(session, actor, project_id, "editor")
    if body.mode is not None:
        project.mode = body.mode
    if body.confidentiality is None:
        await session.commit()
        return project_out(project, actor.role_in(project.org_id))
    project.confidentiality = body.confidentiality
    rows = await session.execute(select(Brief).where(Brief.project_id == project.id))
    for brief in rows.scalars():
        brief.confidentiality = body.confidentiality
        brief.reading = stored_reading(brief.reading, brief)
    if body.confidentiality == "restricted":
        # restricted projects keep no copies of their documents in the gateway (T043)
        resources = await session.execute(
            select(ProjectResource).where(
                ProjectResource.project_id == project.id,
                ProjectResource.kind.in_(("site", "intent", "variant")),
            )
        )
        for resource in resources.scalars():
            forget(state.storage, resource.kind, resource.id)
    await session.commit()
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
        # the stricter of the project's setting and the request
        confidentiality="restricted"
        if "restricted" in (project.confidentiality, body.confidentiality)
        else "standard",
        created_by=actor.user_id,
    )
    session.add(brief)
    if project.name == DEFAULT_PROJECT_NAME and brief.confidentiality == "standard":
        # an unnamed project takes its name from the brief (never from a restricted one)
        project.name = name_from_brief(body.text) or project.name
    await session.commit()
    return brief_out(brief)


@router.get("/projects/{project_id}/briefs")
async def list_briefs(
    project_id: str, actor: ActorDep, session: SessionDep
) -> list[dict[str, Any]]:
    """The project's briefs (UPS ``Brief``), newest first, each with its latest stored reading."""
    project = await require_role(session, actor, project_id, "viewer")
    rows = await session.execute(
        select(Brief)
        .where(Brief.project_id == project.id)
        .order_by(Brief.created_at.desc(), Brief.id.desc())
    )
    return [brief_out(b) for b in rows.scalars()]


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
