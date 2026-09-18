"""Precedent library and fingerprints of existing areas.

``GET /precedents`` lists every library sample's place for the "Explore cities" map;
``GET /precedents/{id}`` is one sample: its validated UPS ``PrecedentMatch`` (headline and full
metrics), its place and a small plan preview. ``data_status`` (``validated`` | ``provisional``)
travels in the place, beside the match: UPS 1.3.0 ``PrecedentMatch`` is closed
(``additionalProperties: false``), so carrying it on the match itself needs an RFC. Until then a
provisional sample's match name ends in "(provisional data)".
"""

from __future__ import annotations

import json
import logging
from typing import Any, Final

from fastapi import APIRouter
from pingala_common.errors import PingalaError
from pingala_common.schemas import ups_errors
from pingala_schema.invariants import InvariantViolation, check_precedent_headline

from pingala_gateway.auth.rbac import register_resource, require_resource
from pingala_gateway.schemas import FingerprintCreate, PrecedentSearch
from pingala_gateway.state import ActorDep, SessionDep, StateDep

router = APIRouter(tags=["library"])
log = logging.getLogger(__name__)

#: Largest plan preview the gateway passes on (public API promise: <= 300 KB).
MAX_PREVIEW_BYTES: Final = 300_000
DATA_STATUSES: Final = frozenset({"validated", "provisional"})


def checked_matches(result: Any) -> list[dict[str, Any]]:
    """UPS 1.3.0 ``PrecedentMatch[]`` from the knowledge module (RFC-0004): each match is
    validated, with its headline naming the analysis version of every value, before it reaches
    people. A wrapped ``PrecedentSearchResult`` is unwrapped. Invalid output is never passed on."""
    matches = result.get("matches") if isinstance(result, dict) else result
    if not isinstance(matches, list):
        matches = [matches]
    problems: list[str] = []
    for i, match in enumerate(matches):
        errors = ups_errors("PrecedentMatch", match)
        if not errors:
            try:
                check_precedent_headline(match)
            except InvariantViolation as exc:
                errors = [str(exc)]
        problems += [f"[{i}] {e}" for e in errors]
    if problems:
        raise PingalaError(
            "INTERNAL",
            "The precedent library sent results we couldn't check, so we didn't show them. "
            "Try again in a moment.",
            detail="; ".join(problems[:5]),
        )
    return matches


@router.post("/precedents/search")
async def search_precedents(
    body: PrecedentSearch, actor: ActorDep, state: StateDep
) -> list[dict[str, Any]]:
    payload: dict[str, Any] = {"filters": body.filters.model_dump(exclude_none=True), "k": body.k}
    if body.query:
        payload["text"] = body.query
    if body.include:
        payload["include"] = list(body.include)
    result: Any = await state.modules["knowledge"].post("/search", json=payload)
    return checked_matches(result)


def _place(place: Any) -> dict[str, Any]:
    """A library place as the public API sends it; an unknown status is shown as provisional."""
    if not isinstance(place, dict) or not place.get("sample_id"):
        raise PingalaError(
            "INTERNAL",
            "The precedent library sent a place we couldn't read. Try again in a moment.",
        )
    out = dict(place)
    if out.get("data_status") not in DATA_STATUSES:
        out["data_status"] = "provisional"  # never claim a validation we can't see
    return out


@router.get("/precedents")
async def list_precedents(actor: ActorDep, state: StateDep) -> dict[str, Any]:
    """Every library sample with where it is (Explore cities map)."""
    body: Any = await state.modules["knowledge"].get("/samples")
    if not isinstance(body, dict):
        body = {}
    return {
        "version": str(body.get("version", "")),
        "samples": [_place(p) for p in body.get("samples", [])],
    }


@router.get("/precedents/{sample_id}")
async def get_precedent(sample_id: str, actor: ActorDep, state: StateDep) -> dict[str, Any]:
    """One library sample: validated match (headline + metrics), place and plan preview."""
    body: Any = await state.modules["knowledge"].get(f"/samples/{sample_id}")
    if not isinstance(body, dict):
        raise PingalaError(
            "INTERNAL", "The precedent library sent a reply we couldn't read. Try again."
        )
    match = checked_matches([body.get("match")])[0]
    preview = body.get("preview")
    if preview is not None and len(json.dumps(preview, separators=(",", ":"))) > MAX_PREVIEW_BYTES:
        log.warning("plan preview of %s is over %d bytes; left out", sample_id, MAX_PREVIEW_BYTES)
        preview = None
    return {"match": match, "place": _place(body.get("place")), "preview": preview}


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
