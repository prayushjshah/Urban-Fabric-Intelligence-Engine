"""Precedent library and fingerprints of existing areas."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pingala_common.errors import PingalaError

from pingala_gateway.auth.rbac import register_resource, require_resource
from pingala_gateway.schemas import FingerprintCreate, PrecedentSearch
from pingala_gateway.state import ActorDep, SessionDep, StateDep

router = APIRouter(tags=["library"])


@router.post("/precedents/search")
async def search_precedents(
    body: PrecedentSearch, actor: ActorDep, state: StateDep
) -> list[dict[str, Any]]:
    payload: dict[str, Any] = {"filters": body.filters.model_dump(exclude_none=True), "k": body.k}
    if body.query:
        payload["text"] = body.query
    matches: list[dict[str, Any]] = await state.modules["knowledge"].post("/search", json=payload)
    return matches


@router.get("/precedents/{sample_id}/fingerprint")
async def precedent_fingerprint(sample_id: str, actor: ActorDep, state: StateDep) -> dict[str, Any]:
    fingerprint: dict[str, Any] = await state.modules["knowledge"].get(
        f"/samples/{sample_id}/fingerprint"
    )
    return fingerprint


@router.post("/fingerprints", status_code=202)
async def create_fingerprint(
    body: FingerprintCreate, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    org_id = actor.default_org()
    if org_id is None:
        raise PingalaError("FORBIDDEN", "Join an organisation before fingerprinting areas.")
    job: dict[str, Any] = await state.modules["fabric"].post(
        "/fingerprint", json={"geometry": body.geometry}
    )
    await register_resource(
        session,
        actor,
        resource_id=job["id"],
        kind="job",
        org_id=org_id,
        source="fabric",
        project_id=None,
    )
    await session.commit()
    return job


@router.get("/fingerprints/{fingerprint_id}")
async def get_fingerprint(
    fingerprint_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    await require_resource(session, actor, fingerprint_id, ["fingerprint"], "viewer")
    fingerprint: dict[str, Any] = await state.modules["fabric"].get(
        f"/fingerprints/{fingerprint_id}"
    )
    return fingerprint
