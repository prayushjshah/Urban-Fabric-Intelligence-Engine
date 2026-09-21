"""Resume a project where the designer left it (T043): the server is the source of truth.

- ``GET /projects/{id}/state``: everything the web journey needs to rebuild itself: the latest
  brief (with its reading), the site, the working intent and the project's intent edits, the
  latest generation job (seeds or an options set), the working design's variant id, the export
  bundles, and the step to open.
- ``PUT /projects/{id}/state``: the web records the step and the working design (intent +
  variant) as the designer moves, undoes, promotes or exports. Promotions and new generations
  are recorded by the gateway itself, so projects driven through the API resume too.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter
from pingala_common.errors import PingalaError
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pingala_gateway.auth.rbac import require_role
from pingala_gateway.db.models import Brief, Project, ProjectResource, Version, utcnow
from pingala_gateway.db.session import iso
from pingala_gateway.documents import document_key, module_document, remember
from pingala_gateway.exports import load_bundle
from pingala_gateway.jobs import fetch_job, register_results
from pingala_gateway.routes.projects import brief_out, project_out
from pingala_gateway.state import ActorDep, GatewayState, SessionDep, StateDep

router = APIRouter(tags=["projects"])
log = logging.getLogger(__name__)

Step = Literal["describe", "review", "generate", "refine", "export"]


class ProjectStateUpdate(BaseModel):
    """Only the fields sent change; ``null`` clears the working intent or variant."""

    step: Step | None = None
    intent_id: str | None = Field(default=None, min_length=1, max_length=64)
    variant_id: str | None = Field(default=None, min_length=1, max_length=64)


def record_position(
    project: Project,
    *,
    step: str | None = None,
    intent_id: str | None = None,
    variant_id: str | None = None,
    fields: set[str] | None = None,
    when: datetime | None = None,
) -> None:
    """Record where the designer is. ``fields`` names what to change (default: all three)."""
    fields = fields if fields is not None else {"step", "intent_id", "variant_id"}
    if "step" in fields and step is not None:
        project.current_step = step
    if "intent_id" in fields:
        project.current_intent_id = intent_id
    if "variant_id" in fields:
        project.current_variant_id = variant_id
    project.state_updated_at = when or utcnow()


async def record_for(
    session: AsyncSession,
    project_id: str | None,
    *,
    step: str | None = None,
    intent_id: str | None = None,
    variant_id: str | None = None,
    fields: set[str] | None = None,
) -> None:
    """``record_position`` for the project of a resource (committed by the caller)."""
    project = await session.get(Project, project_id) if project_id else None
    if project is not None:
        record_position(
            project, step=step, intent_id=intent_id, variant_id=variant_id, fields=fields
        )


async def _project_resources(session: AsyncSession, project: Project) -> list[ProjectResource]:
    rows = await session.execute(
        select(ProjectResource)
        .where(ProjectResource.project_id == project.id)
        .order_by(ProjectResource.created_at.desc(), ProjectResource.id.desc())
    )
    return list(rows.scalars())


async def _document_or_none(
    state: GatewayState, kind: str, document_id: str | None, source: str | None = None
) -> dict[str, Any] | None:
    """A module document for resuming; a missing or unreachable one is left out (logged)."""
    if not document_id:
        return None
    try:
        return await module_document(state, kind, document_id, source)
    except PingalaError as exc:
        log.warning("resume without %s %s: %s", kind, document_id, exc.code)
        return None


async def _latest_generation(
    session: AsyncSession, state: GatewayState, actor: Any, project: Project
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The latest generation (``{job, strategy, intent_id}``) and the latest seeds generation."""
    rows = await session.execute(
        select(Version)
        .where(Version.project_id == project.id)
        .order_by(Version.created_at.desc(), Version.id.desc())
    )
    latest: dict[str, Any] | None = None
    seeds: dict[str, Any] | None = None
    for version in rows.scalars():
        snapshot = version.snapshot or {}
        job_id = snapshot.get("job_id")
        if not isinstance(job_id, str):
            continue
        strategy = snapshot.get("strategy") or "seeds"
        if latest is not None and (seeds is not None or strategy != "seeds"):
            continue
        resource = await session.get(ProjectResource, job_id)
        if resource is None or resource.kind != "job":
            continue
        try:
            job = await fetch_job(state, resource)
        except PingalaError as exc:  # the job runner restarted: its outcome is unknown
            log.info("resume without job %s: %s", job_id, exc.code)
            continue
        await register_results(session, state, actor, resource, job)
        entry = {"job": job, "strategy": strategy, "intent_id": snapshot.get("intent_id")}
        latest = latest or entry
        if strategy == "seeds":
            seeds = seeds or entry
        if seeds is not None:
            break
    return latest, seeds


def _derived_step(intent: dict[str, Any] | None, variant_id: str | None) -> str:
    if variant_id:
        return "refine"
    if intent is None:
        return "describe"
    return "generate" if intent.get("status") == "confirmed" else "review"


@router.get("/projects/{project_id}/state")
async def get_project_state(
    project_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    """Where the designer left the project, with the records to rebuild the journey from."""
    project = await require_role(session, actor, project_id, "viewer")
    brief = (
        await session.execute(
            select(Brief)
            .where(Brief.project_id == project.id)
            .order_by(Brief.created_at.desc(), Brief.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    resources = await _project_resources(session, project)
    by_kind: dict[str, list[ProjectResource]] = {}
    for resource in resources:
        by_kind.setdefault(resource.kind, []).append(resource)
    intent_ids = [r.id for r in by_kind.get("intent", [])]
    variant_ids = {r.id: r for r in by_kind.get("variant", [])}

    intent_id = (
        project.current_intent_id
        if project.current_intent_id in intent_ids
        else (intent_ids[0] if intent_ids else None)
    )
    intent = await _document_or_none(state, "intent", intent_id)
    site_id = intent["site_context_id"] if intent else None
    if site_id is None and by_kind.get("site"):
        site_id = by_kind["site"][0].id
    site = await _document_or_none(state, "site", site_id)

    generation, seeds = await _latest_generation(session, state, actor, project)
    variant_id = project.current_variant_id if project.current_variant_id in variant_ids else None
    if (
        variant_id is None
        and project.current_variant_id is None
        and intent is not None
        and seeds is not None
        and seeds["intent_id"] == intent["id"]
        and seeds["job"]["status"] == "succeeded"
        and seeds["job"]["result_ids"]
    ):
        # a generation finished while nobody was looking: its first result is the design
        variant_id = seeds["job"]["result_ids"][0]
    if variant_id is not None and intent is None:
        variant_id = None

    exports: list[dict[str, Any]] = []
    for resource in by_kind.get("export", []):
        bundle = state.exports.get(resource.id) or load_bundle(state.storage, resource.id)
        if bundle is not None:
            exports.append(bundle)

    if project.confidentiality == "standard":
        for kind, document in (("intent", intent), ("site", site)):
            if document is not None:
                remember(state.storage, kind, document)
        if variant_id is not None and not state.storage.exists(document_key("variant", variant_id)):
            source = variant_ids[variant_id].source if variant_id in variant_ids else None
            variant = await _document_or_none(state, "variant", variant_id, source)
            if variant is not None:
                remember(state.storage, "variant", variant)
    await session.commit()

    step = project.current_step or _derived_step(intent, variant_id)
    if step == "generate" and variant_id is not None:
        step = "refine"  # the generation finished since
    return {
        "project": project_out(project, actor.role_in(project.org_id)),
        "step": step,
        "brief": brief_out(brief) if brief is not None else None,
        "site": site,
        "intent": intent,
        "intent_ids": intent_ids,
        "generation": generation,
        "current_variant_id": variant_id,
        "exports": exports,
        "updated_at": iso(project.state_updated_at) if project.state_updated_at else None,
    }


async def _belongs(
    session: AsyncSession, project: Project, resource_id: str, kind: str
) -> ProjectResource:
    resource = await session.get(ProjectResource, resource_id)
    if resource is None or resource.kind != kind or resource.project_id != project.id:
        raise PingalaError(
            "VALIDATION_FAILED",
            "That design isn't part of this project. Open the project it was made in.",
        )
    return resource


@router.put("/projects/{project_id}/state")
async def put_project_state(
    project_id: str,
    body: ProjectStateUpdate,
    actor: ActorDep,
    session: SessionDep,
    state: StateDep,
) -> dict[str, Any]:
    """Record the step and the working design, so the project reopens where it was left."""
    project = await require_role(session, actor, project_id, "editor")
    fields = set(body.model_fields_set)
    variant_resource: ProjectResource | None = None
    if body.intent_id is not None:
        await _belongs(session, project, body.intent_id, "intent")
    if body.variant_id is not None:
        variant_resource = await _belongs(session, project, body.variant_id, "variant")
    record_position(
        project,
        step=body.step,
        intent_id=body.intent_id,
        variant_id=body.variant_id,
        fields=fields,
    )
    await session.commit()

    if project.confidentiality == "standard":
        # keep copies of the working design so it reopens after the modules restart
        intent = await _document_or_none(state, "intent", project.current_intent_id)
        if intent is not None:
            remember(state.storage, "intent", intent)
            site = await _document_or_none(state, "site", intent.get("site_context_id"))
            if site is not None:
                remember(state.storage, "site", site)
        variant_id = project.current_variant_id
        if variant_id and not state.storage.exists(document_key("variant", variant_id)):
            source = variant_resource.source if variant_resource is not None else None
            variant = await _document_or_none(state, "variant", variant_id, source)
            if variant is not None:
                remember(state.storage, "variant", variant)
    return {
        "step": project.current_step,
        "intent_id": project.current_intent_id,
        "variant_id": project.current_variant_id,
        "updated_at": iso(project.state_updated_at) if project.state_updated_at else None,
    }
