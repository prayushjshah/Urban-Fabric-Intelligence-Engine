"""Design journey: sites → constraints → intents → generations → variants → exports, plus jobs."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, Response
from pingala_common.errors import PingalaError, not_found
from pingala_common.workflows import Progress
from pingala_schema import new_id
from sqlalchemy.ext.asyncio import AsyncSession

from pingala_gateway.auth.context import Actor
from pingala_gateway.auth.rbac import register_resource, require_resource, require_role
from pingala_gateway.db.models import Brief, EditTurn, Project, ProjectResource, Version
from pingala_gateway.db.session import set_tenant_context
from pingala_gateway.documents import module_document
from pingala_gateway.edit_feedback import (
    STALE_OPTIONS,
    UNDO_FOLLOW_UP,
    EditMeta,
    find_option,
    load_turn,
    mark_kept,
    record_outcome,
    record_turn,
    resolve_choice,
    resolve_custom,
)
from pingala_gateway.exports import (
    FILE_NAMES,
    build_bundle,
    check_exportable,
    export_key,
    load_bundle,
    pending_bundle,
)
from pingala_gateway.jobs import fetch_job, register_results
from pingala_gateway.routes.projects import stored_reading
from pingala_gateway.routes.resume import record_for, record_position
from pingala_gateway.schemas import (
    ConstraintsRequest,
    EditFeedbackRequest,
    ExportCreate,
    GenerationCreate,
    IntentCreate,
    IntentEdit,
    SiteGeometry,
)
from pingala_gateway.state import ActorDep, GatewayState, SessionDep, StateDep

router = APIRouter(tags=["design"])
log = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MISSING_INPUTS_HEADER = "X-Pingala-Missing-Inputs"
#: Why a brief was read by the rule reader alone (from the intent module; UPS has no field yet).
READING_FALLBACK_HEADER = "X-Pingala-Reading-Fallback"
READING_FALLBACKS = frozenset({"quota", "unavailable", "not_configured"})
#: How the intent module read a chat edit (feedback loop; from ``pingala_intent.mock``).
EDIT_READER_HEADER = "X-Pingala-Edit-Reader"
EDIT_CATALOGUE_HEADER = "X-Pingala-Edit-Catalogue"
EDIT_CLASS_HEADER = "X-Pingala-Edit-Class"
#: The chat edit's turn (for Undo / thumbs feedback) and whether a language model read it.
EDIT_TURN_HEADER = "X-Pingala-Edit-Turn"
EDIT_INTERPRETED_HEADER = "X-Pingala-Edit-Interpreted"
#: Optional multipart form fields relayed to the site processor with an uploaded boundary.
SITE_FORM_FIELDS = ("crs", "units", "adjacent_roads")


# ---------------------------------------------------------------------------------------------
# Sites


@router.post("/projects/{project_id}/sites", status_code=201)
async def upload_site(
    project_id: str, request: Request, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    project = await require_role(session, actor, project_id, "editor")
    site_module = state.modules["site"]
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None or isinstance(upload, str):
            raise PingalaError(
                "BOUNDARY_UNREADABLE",
                "No boundary file was attached. Choose a DXF, DWG, 3DM, KML or GeoJSON file.",
            )
        data = await upload.read()
        if len(data) > MAX_UPLOAD_BYTES:
            raise PingalaError(
                "VALIDATION_FAILED",
                "That file is larger than 50 MB. Export only the site boundary.",
            )
        # the site service acts for the project's organisation with the Data Hub (feature 002)
        fields: dict[str, Any] = {"project_id": project.id, "org_id": project.org_id}
        for key in SITE_FORM_FIELDS:
            value = form.get(key)
            if isinstance(value, str) and value.strip():
                fields[key] = value.strip()
        site = await site_module.post(
            "/sites",
            files={
                "file": (
                    upload.filename or "boundary",
                    data,
                    upload.content_type or "application/octet-stream",
                )
            },
            data=fields,
        )
    else:
        try:
            payload = SiteGeometry.model_validate(json.loads(await request.body() or b"{}"))
        except ValueError as exc:
            raise PingalaError(
                "VALIDATION_FAILED",
                "Send a boundary file, or JSON with a 'geometry' polygon drawn on the map.",
                detail=str(exc)[:300],
            ) from exc
        site = await site_module.post(
            "/sites",
            json={
                **payload.model_dump(exclude_none=True),
                "project_id": project.id,
                "org_id": project.org_id,
            },
        )
    await register_resource(
        session,
        actor,
        resource_id=site["id"],
        kind="site",
        org_id=project.org_id,
        source="site",
        project_id=project.id,
    )
    await session.commit()
    result: dict[str, Any] = site
    return result


@router.get("/sites/{site_id}")
async def get_site(
    site_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    await require_resource(session, actor, site_id, ["site"], "viewer")
    return await module_document(state, "site", site_id)


@router.post("/sites/{site_id}/confirm")
async def confirm_site(
    site_id: str, request: Request, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    await require_resource(session, actor, site_id, ["site"], "editor")
    raw = await request.body()
    try:
        body = json.loads(raw) if raw.strip() else {}
    except ValueError as exc:
        raise PingalaError(
            "VALIDATION_FAILED", "The confirmation request isn't valid JSON."
        ) from exc
    site: dict[str, Any] = await state.modules["site"].post(f"/sites/{site_id}/confirm", json=body)
    return site


@router.post("/sites/{site_id}/constraints")
async def apply_constraints(
    site_id: str, body: ConstraintsRequest, actor: ActorDep, session: SessionDep, state: StateDep
) -> JSONResponse:
    await require_resource(session, actor, site_id, ["site"], "editor")
    payload = body.model_dump(exclude_none=True, exclude={"brief_id"})
    if body.brief_id:
        # W2a: the brief's uses, read by the deterministic rule reader (no model, nothing sent
        # anywhere), for the zone where no land use is mapped around the site
        from pingala_intent.signals import read_brief_rules

        await set_tenant_context(session, actor.org_ids)
        brief = await session.get(Brief, body.brief_id)
        if brief is None or actor.role_in(brief.org_id) is None:
            raise not_found("brief")
        uses = [str(getattr(u, "value", u)) for u in (read_brief_rules(brief.text).uses or [])]
        if uses:
            payload["brief_uses"] = uses
    site, headers = await state.modules["site"].request_with_headers(
        "POST",
        f"/sites/{site_id}/constraints",
        json={**payload, "actor_user_id": actor.user_id},
    )
    response = JSONResponse(site)
    missing = headers.get(MISSING_INPUTS_HEADER)
    if missing is not None:
        response.headers[MISSING_INPUTS_HEADER] = missing
    return response


@router.get("/sites/{site_id}/code-check")
async def site_code_check(
    site_id: str,
    actor: ActorDep,
    session: SessionDep,
    state: StateDep,
    code_pack: Annotated[str | None, Query(max_length=40)] = None,
    zone: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    """What a code pack still needs for this site, and its advisories (site processor extra)."""
    await require_resource(session, actor, site_id, ["site"], "viewer")
    params = {k: v for k, v in (("code_pack", code_pack), ("zone", zone)) if v is not None}
    check: dict[str, Any] = await state.modules["site"].get(
        f"/sites/{site_id}/code-check", params=params
    )
    return check


@router.get("/sites/{site_id}/suggestions")
async def site_suggestions(
    site_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    """Location-based code pack and input suggestions the designer confirms."""
    await require_resource(session, actor, site_id, ["site"], "viewer")
    suggestions: dict[str, Any] = await state.modules["site"].get(f"/sites/{site_id}/suggestions")
    return suggestions


@router.get("/codepacks")
async def list_codepacks(actor: ActorDep, state: StateDep) -> list[dict[str, Any]]:
    """Code packs the site processor can apply, with their inputs (any signed-in user)."""
    packs: list[dict[str, Any]] = await state.modules["site"].get("/codepacks")
    return packs


# ---------------------------------------------------------------------------------------------
# Intents


@router.post("/intents", status_code=201)
async def create_intent(
    body: IntentCreate, actor: ActorDep, session: SessionDep, state: StateDep
) -> JSONResponse:
    await set_tenant_context(session, actor.org_ids)
    brief = await session.get(Brief, body.brief_id)
    if brief is None or actor.role_in(brief.org_id) is None:
        raise not_found("brief")
    project = await require_role(session, actor, brief.project_id, "editor")
    site_resource = await require_resource(session, actor, body.site_id, ["site"], "viewer")
    if site_resource.project_id != project.id:
        raise PingalaError(
            "VALIDATION_FAILED",
            "The brief and the site belong to different projects. Pick a site from this project.",
        )
    site = await state.modules["site"].get(f"/sites/{body.site_id}")
    if site["status"] not in ("confirmed", "constrained"):
        raise PingalaError(
            "CONFLICT",
            "Confirm the site boundary before we interpret the brief. "
            "Review the site and choose Confirm.",
        )
    intent, headers = await state.modules["intent"].request_with_headers(
        "POST",
        "/intents",
        json={
            "brief_id": brief.id,
            "site_context_id": body.site_id,
            "project_id": project.id,
            "brief_text": brief.text,
            "user_limits": brief.user_limits,
            "site_context": site,
            "actor_user_id": actor.user_id,
            "confidentiality": brief.confidentiality,
            # RFC-0018: the project's design mode, recorded on the intent and its variants
            "mode": project.mode or "explore",
        },
    )
    # RFC-0003: the brief keeps its latest reading (restricted: without free text)
    reading = stored_reading(intent.get("brief_reading"), brief)
    if reading is not None:
        brief.reading = reading
    await register_resource(
        session,
        actor,
        resource_id=intent["id"],
        kind="intent",
        org_id=project.org_id,
        source="intent",
        project_id=project.id,
    )
    # a fresh reading replaces the working design (T043: resume on Review)
    record_position(project, step="review", intent_id=intent["id"], variant_id=None)
    await session.commit()
    return _with_reading(JSONResponse(intent, status_code=201), headers)


def _with_reading(response: JSONResponse, headers: Any) -> JSONResponse:
    """Relay why the brief was read without the language model (UPS has no field yet)."""
    reason = headers.get(READING_FALLBACK_HEADER)
    if reason in READING_FALLBACKS:
        response.headers[READING_FALLBACK_HEADER] = reason
    return response


@router.get("/intents/{intent_id}")
async def get_intent(
    intent_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> JSONResponse:
    await require_resource(session, actor, intent_id, ["intent"], "viewer")
    try:
        intent, headers = await state.modules["intent"].request_with_headers(
            "GET", f"/intents/{intent_id}"
        )
    except PingalaError as exc:
        if exc.code != "NOT_FOUND":
            raise
        # the modules restarted: the working design's kept copy (T043)
        return JSONResponse(await module_document(state, "intent", intent_id))
    return _with_reading(JSONResponse(intent), headers)


def _edit_meta(headers: Any) -> EditMeta:
    return EditMeta(
        reader=str(headers.get(EDIT_READER_HEADER) or "rules:unknown"),
        catalogue=headers.get(EDIT_CATALOGUE_HEADER),
        ambiguity_class=str(headers.get(EDIT_CLASS_HEADER) or "other"),
    )


def _edit_response(body: dict[str, Any], turn: EditTurn | None, status_code: int) -> JSONResponse:
    """The child intent (201) or the reply (200). The turn id travels in a header (a
    ``DesignIntent`` has no field for it) and, on a reply, in the body."""
    if turn is not None and status_code == 200:
        body = {**body, "turn_id": turn.id}
    response = JSONResponse(body, status_code=status_code)
    if turn is not None:
        response.headers[EDIT_TURN_HEADER] = turn.id
        response.headers[EDIT_INTERPRETED_HEADER] = "true" if turn.interpreted else "false"
    return response


@router.post("/intents/{intent_id}/edits", status_code=201)
async def edit_intent(
    intent_id: str, body: IntentEdit, actor: ActorDep, session: SessionDep, state: StateDep
) -> Any:
    """A chat edit (``text``), a picked option (``choice``: applied from the turn that offered it,
    no model call; only on the intent version it was offered for) or a JSON Patch. A chat edit
    may answer ``200`` with a question and 2-4 options instead of a new intent."""
    resource = await require_resource(session, actor, intent_id, ["intent"], "editor")
    project = await session.get(Project, resource.project_id) if resource.project_id else None
    intents = state.modules["intent"]
    salt = state.settings.pool_salt()
    upstream: dict[str, Any] = {"actor_user_id": actor.user_id}
    previous: EditTurn | None = None
    choice_turn: EditTurn | None = None
    option: dict[str, Any] | None = None
    if body.choice is not None:
        choice_turn = await load_turn(
            session, body.choice.turn_id, actor.org_ids, resource.project_id
        )
        if choice_turn.intent_id != intent_id or not choice_turn.options:
            raise PingalaError("CONFLICT", STALE_OPTIONS, detail="options of another version")
        if choice_turn.child_intent_id is not None:
            if choice_turn.chosen_option_id == body.choice.option_id:
                # the same choice again (a retried request): the intent it already made
                child_doc = await module_document(state, "intent", choice_turn.child_intent_id)
                return _edit_response(child_doc, choice_turn, 201)
            raise PingalaError("CONFLICT", STALE_OPTIONS, detail="the question was answered")
        option = find_option(choice_turn, body.choice.option_id)
        upstream |= {
            "text": choice_turn.request or option["label"],
            "choice": {
                "option_id": option["id"],
                "label": option["label"],
                "description": option.get("description", ""),
                "changes": option["changes"],
            },
        }
    elif body.text is not None:
        upstream["text"] = body.text
        if body.follow_up is not None:
            follow = body.follow_up.model_dump(exclude_none=True, exclude={"turn_id"})
            if body.follow_up.turn_id:
                previous = await load_turn(
                    session, body.follow_up.turn_id, actor.org_ids, resource.project_id
                )
                follow["options"] = [
                    {"label": o["label"], "description": o.get("description", "")}
                    for o in (previous.options or [])
                ]
            upstream["follow_up"] = follow
    else:
        upstream["patch"] = body.patch
    if resource.project_id is not None:
        # another edit: the edits before it were kept
        await mark_kept(session, resource.project_id)
    reply, headers = await intents.request_with_headers(
        "POST", f"/intents/{intent_id}/edits", json=upstream
    )
    turn: EditTurn | None = None
    if project is not None and body.patch is None:
        meta = _edit_meta(headers)
        if choice_turn is not None and option is not None and "id" in reply:
            await resolve_choice(session, choice_turn, option["id"], reply)
            turn = choice_turn
        else:
            if previous is not None:
                await resolve_custom(session, previous, body.text or "")
            turn = await record_turn(
                session,
                salt=salt,
                project=project,
                user_id=actor.user_id,
                intent_id=intent_id,
                text=body.text or "",
                reply=reply,
                meta=meta,
                follow_up_of=previous,
            )
    if "id" not in reply:
        # a question (with options), or nothing could change: no new intent (constitution 2.1.1)
        await session.commit()
        return _edit_response(reply, turn, 200)
    await register_resource(
        session,
        actor,
        resource_id=reply["id"],
        kind="intent",
        org_id=resource.org_id,
        source="intent",
        project_id=resource.project_id,
    )
    # the edit is the working intent; the design on screen stays until it is regenerated
    await record_for(session, resource.project_id, intent_id=reply["id"], fields={"intent_id"})
    await session.commit()
    return _edit_response(reply, turn, 201)


@router.post("/edit-turns/{turn_id}/feedback")
async def edit_feedback(
    turn_id: str,
    body: EditFeedbackRequest,
    actor: ActorDep,
    session: SessionDep,
    state: StateDep,
) -> dict[str, Any]:
    """What happened to a chat edit: ``undone`` (Undo: the version it replaced is the working
    one again) and/or an explicit thumbs up/down. Recorded in the feedback pool when the
    organisation opted in; the reply carries the quiet follow-up after undoing a language-model
    edit."""
    turn = await session.get(EditTurn, turn_id)
    if turn is None or turn.org_id not in actor.org_ids:
        raise not_found("chat edit")
    await require_role(session, actor, turn.project_id, "editor")
    reopened: str | None = None
    if body.outcome == "undone" and turn.child_intent_id is not None:
        await state.modules["intent"].post(f"/intents/{turn.intent_id}/reopen")
        await record_for(session, turn.project_id, intent_id=turn.intent_id, fields={"intent_id"})
        reopened = turn.intent_id
    feedback = await record_outcome(session, turn, outcome=body.outcome, rating=body.rating)
    await session.commit()
    return {
        "turn_id": turn.id,
        "recorded": feedback is not None,
        "intent_id": reopened,
        "follow_up": UNDO_FOLLOW_UP if reopened and turn.interpreted else None,
    }


@router.post("/intents/{intent_id}/confirm")
async def confirm_intent(
    intent_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    await require_resource(session, actor, intent_id, ["intent"], "editor")
    intent: dict[str, Any] = await state.modules["intent"].post(f"/intents/{intent_id}/confirm")
    return intent


# ---------------------------------------------------------------------------------------------
# Generation and variants


@router.post("/generations", status_code=202)
async def create_generation(
    body: GenerationCreate, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    resource = await require_resource(session, actor, body.intent_id, ["intent"], "editor")
    intent = await module_document(state, "intent", body.intent_id)
    if intent["status"] != "confirmed":
        raise PingalaError(
            "INTENT_NOT_CONFIRMED",
            "Review and confirm the design intent before generating. Open the intent card and "
            "choose Confirm.",
        )
    if resource.project_id is not None:
        # a new generation: earlier edits were kept (the edit's own regeneration doesn't count)
        await mark_kept(session, resource.project_id, except_intent=body.intent_id)
    site = await module_document(state, "site", intent["site_context_id"])
    request_body: dict[str, Any] = {
        "intent_id": body.intent_id,
        "site_context_id": site["id"],
        "n_variants": body.n_variants,
        "strategy": body.strategy,
        "locks": body.locks,
        "intent": intent,
        "site_context": site,
    }
    if body.seed is not None:
        request_body["seed"] = body.seed
    job: dict[str, Any] = await state.modules["generator"].post("/generations", json=request_body)
    await register_resource(
        session,
        actor,
        resource_id=job["id"],
        kind="job",
        org_id=resource.org_id,
        source="generator",
        project_id=resource.project_id,
    )
    if resource.project_id is not None:
        session.add(
            Version(
                project_id=resource.project_id,
                org_id=resource.org_id,
                label=(
                    f"Made {body.n_variants} design options"
                    if body.strategy == "options"
                    else f"Generated {body.n_variants} variant(s)"
                ),
                snapshot={
                    "intent_id": body.intent_id,
                    "job_id": job["id"],
                    "seed": body.seed,
                    "n_variants": body.n_variants,
                    "strategy": body.strategy,
                    "locks": body.locks,
                },
                created_by=actor.user_id,
            )
        )
        if body.strategy == "seeds":
            # the new design replaces the working one once it is ready (an options set doesn't)
            await record_for(
                session,
                resource.project_id,
                step="generate",
                intent_id=body.intent_id,
                variant_id=None,
            )
    await session.commit()
    return job


async def _variant(
    state: GatewayState, session: AsyncSession, actor: Actor, variant_id: str, role: str
) -> tuple[ProjectResource, dict[str, Any]]:
    resource = await require_resource(session, actor, variant_id, ["variant"], role)
    variant = await module_document(state, "variant", variant_id, resource.source)
    return resource, variant


@router.get("/variants/{variant_id}")
async def get_variant(
    variant_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    _, variant = await _variant(state, session, actor, variant_id, "viewer")
    return variant


@router.get("/variants/{variant_id}/brief-gap")
async def variant_brief_gap(
    variant_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    """What the brief asked for vs what this design gives, and the rule that holds it back."""
    _, variant = await _variant(state, session, actor, variant_id, "viewer")
    site: dict[str, Any] | None = None
    try:
        site = await state.modules["site"].get(f"/sites/{variant['site_context_id']}")
    except PingalaError as exc:  # explain without the site's rules rather than fail
        log.warning("brief gap without site context for %s: %s", variant_id, exc.code)
    gap: dict[str, Any] = await state.modules["intent"].post(
        f"/intents/{variant['intent_id']}/brief-gap",
        json={"variant": variant, "site_context": site},
    )
    return gap


ELEMENT_GROUPS = (
    ("buildings", "id"),
    ("blocks", "id"),
    ("parcels", "id"),
    ("open_spaces", "id"),
    ("attractors", "id"),
)


@router.get("/variants/{variant_id}/explain")
async def explain_variant(
    variant_id: str,
    actor: ActorDep,
    session: SessionDep,
    state: StateDep,
    element: str | None = None,
    path: str | None = None,
) -> dict[str, Any]:
    _, variant = await _variant(state, session, actor, variant_id, "viewer")
    if element:
        candidates = [
            *variant["network"]["edges"],
            *(i for g, _ in ELEMENT_GROUPS for i in variant[g]),
        ]
        item = next((c for c in candidates if c.get("id") == element), None)
        if item is None:
            raise not_found("element")
        refs = set(item.get("rule_refs", []))
        rule = next(
            (r for r in variant["rules"] if r["id"] in refs or element in r.get("applies_to", [])),
            None,
        )
        if rule is None:
            raise PingalaError("NOT_FOUND", "No design rule is recorded for this element yet.")
        return {
            "statement": rule["statement"],
            "rationale": rule["rationale"],
            "provenance": rule["provenance"],
            "rule_id": rule["id"],
            "element": element,
        }
    if path:
        explanation: dict[str, Any] = await state.modules["intent"].get(
            f"/intents/{variant['intent_id']}/explain", params={"path": path}
        )
        return explanation
    raise PingalaError(
        "VALIDATION_FAILED", "Choose a building, street or parameter to explain (element or path)."
    )


# ---------------------------------------------------------------------------------------------
# Exports


@router.post("/variants/{variant_id}/exports", status_code=202)
async def create_export(
    variant_id: str, body: ExportCreate, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    resource, variant = await _variant(state, session, actor, variant_id, "viewer")
    check_exportable(variant, body.allow_violations)
    export_id = new_id()
    formats: list[str] = list(body.formats)
    state.exports[export_id] = pending_bundle(export_id, variant, formats)

    async def work(progress: Progress) -> None:
        state.exports[export_id]["status"] = "building"
        progress.stage(1, "Writing export files")
        site, code_check = await _export_context(state, variant)
        try:
            bundle, keys = await asyncio.to_thread(
                build_bundle, state.storage, export_id, variant, formats, site, code_check
            )
        except Exception:
            state.exports[export_id]["status"] = "failed"
            raise
        state.exports[export_id] = bundle
        for fmt, key in keys.items():
            state.export_keys[(export_id, fmt)] = key
        progress.add_result(export_id)

    job = state.runner.submit("export", work, stages=1)
    for rid, kind in ((export_id, "export"), (job.id, "job")):
        await register_resource(
            session,
            actor,
            resource_id=rid,
            kind=kind,
            org_id=resource.org_id,
            source="gateway",
            project_id=resource.project_id,
        )
    if resource.project_id is not None:
        await mark_kept(session, resource.project_id)  # exported: the edits were kept
    await session.commit()
    return job.to_api()


async def _export_context(
    state: GatewayState, variant: dict[str, Any]
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The variant's site (boundary, context, limits) and code check for the export files.

    Either may be missing (module down, mock without the endpoint); the files then say so instead
    of failing the export (the book lists code limits as not checked)."""
    site_id = variant["site_context_id"]
    site: dict[str, Any] | None = None
    code_check: dict[str, Any] | None = None
    try:
        site = await state.modules["site"].get(f"/sites/{site_id}")
    except PingalaError as exc:
        log.warning("export without site context for %s: %s", site_id, exc.code)
    if site is not None:
        try:
            code_check = await state.modules["site"].get(f"/sites/{site_id}/code-check")
        except PingalaError as exc:
            log.warning("export without code check for %s: %s", site_id, exc.code)
    return site, code_check


@router.get("/exports/{export_id}")
async def get_export(
    export_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    await require_resource(session, actor, export_id, ["export"], "viewer")
    bundle = state.exports.get(export_id) or load_bundle(state.storage, export_id)
    if bundle is None:
        raise PingalaError(
            "NOT_FOUND",
            "This export is no longer available. Create the export again.",
        )
    return bundle


@router.get("/exports/{export_id}/files/{export_format}")
async def download_export_file(
    export_id: str, export_format: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> Response:
    await require_resource(session, actor, export_id, ["export"], "viewer")
    if export_format not in FILE_NAMES:
        raise not_found("export file")
    name, content_type = FILE_NAMES[export_format]
    key = state.export_keys.get((export_id, export_format))
    if key is None:
        stored = load_bundle(state.storage, export_id)
        if stored is None or export_format not in stored.get("formats", []):
            raise not_found("export file")
        key = export_key(export_id, name)
    return Response(
        state.storage.get_bytes(key),
        media_type=content_type,
        headers={"content-disposition": f'attachment; filename="{name}"'},
    )


# ---------------------------------------------------------------------------------------------
# Jobs


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    resource = await require_resource(session, actor, job_id, ["job"], "viewer")
    job = await fetch_job(state, resource)
    await register_results(session, state, actor, resource, job)
    return job
