"""Validation window pass-through (feature 002, T012/T034): ``/v1/validate/*`` → Data Hub.

Every route checks an organisation capability first. Callers without it get the same
``404 NOT_FOUND`` Problem as an unknown page and the Data Hub is never called, so nothing about the
queue, areas or reviews is revealed. The Data Hub applies the review rules (leases, quorum,
max 5 reviewers) and answers with plain-language Problems, relayed unchanged.

Route map (gateway ``/v1`` → Data Hub, contracts/datahub-api.md):

- ``GET  /validate/queue`` → ``GET /review/queue`` (validator)
- ``GET  /validate/areas/{id}`` → ``GET /review/areas/{id}`` (validator; area summary with layer
  states and reviews: an addition the review screen needs)
- ``POST /validate/areas/{id}/claim`` → ``POST /review/areas/{id}/claim``
- ``DELETE /validate/areas/{id}/claim/{layer}`` → ``DELETE /review/areas/{id}/claim/{layer}``
- ``GET  /validate/areas/{id}/layers/{layer}/items`` → ``GET /review/.../layers/{layer}/items``
- ``POST /validate/areas/{id}/actions`` → ``POST /review/areas/{id}/actions``
- ``POST /validate/areas/{id}/layers/{layer}/complete`` → ``POST /review/.../complete``
- ``POST /validate/areas/{id}/reviews`` → ``POST /review/areas/{id}/reviews``
- ``GET  /validate/areas/{id}/history`` → ``GET /review/areas/{id}/history``
- ``GET  /validate/areas/{id}/layers/{layer}/geojson`` → review map GeoJSON (T035)
- ``GET  /validate/areas/{id}/imagery`` → Sentinel-2 overlay descriptor (``url`` or ``null`` with
  a plain reason)
- ``GET  /validate/library/cells/{key}/versions`` → library versions of a place (validator)
- ``POST /validate/library/cells/{key}/rollback`` → ``POST /library/cells/{key}/rollback``
  (senior_validator)
- ``GET|PATCH /validate/settings`` → ``GET|PATCH /settings`` (data_admin)
- ``GET|POST /validate/collection-queue``, ``PATCH /validate/collection-queue/{area_id}``,
  ``GET /validate/sources``, ``PATCH /validate/sources/{id}`` → ``/queue``, ``/sources``
  (data_admin); ``PATCH /validate/collection-queue/lanes/{lane}`` pauses or resumes a lane

``GET /me/capabilities`` tells the web app whether to offer the validation window at all.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, Field, model_validator

from pingala_gateway.auth.capabilities import (
    DATA_ADMIN,
    SENIOR_VALIDATOR,
    VALIDATOR,
    CapabilityContext,
    require_capability,
)
from pingala_gateway.routes.datahub_client import call_datahub
from pingala_gateway.state import ActorDep, GatewayState, StateDep

router = APIRouter(tags=["validation"])

#: Reviewable layers, in stepper order: Streets → Buildings → Land use & plan → Code & area type.
Layer = Literal["streets", "buildings", "land_use", "code"]
ID_PATTERN = r"^[A-Za-z0-9_.:\-]{1,64}$"

ValidatorDep = Annotated[CapabilityContext, Depends(require_capability(VALIDATOR))]
SeniorDep = Annotated[CapabilityContext, Depends(require_capability(SENIOR_VALIDATOR))]
AdminDep = Annotated[CapabilityContext, Depends(require_capability(DATA_ADMIN))]
AreaVersionId = Annotated[str, Path(pattern=ID_PATTERN)]
EntityId = Annotated[str, Path(pattern=ID_PATTERN)]


class ClaimCreate(BaseModel):
    layer: Layer


class ValidationActionCreate(BaseModel):
    layer: Layer
    item_ids: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        min_length=1, max_length=500
    )
    action: Literal["accept", "correct", "reject"]
    after: dict[str, Any] | None = None
    reason: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _correct_needs_value(self) -> ValidationActionCreate:
        if self.action == "correct" and not self.after:
            raise ValueError("A correction needs the corrected value.")
        return self


class ReviewCreate(BaseModel):
    outcome: Literal["approved", "flagged"]
    notes: str | None = Field(default=None, max_length=4000)


class RollbackCreate(BaseModel):
    to_version_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=2000)


class SettingsPatch(BaseModel):
    required_reviews: int | None = Field(default=None, ge=2, le=5)
    context_band_m: int | None = Field(default=None, ge=0, le=2000)


class QueueAreaCreate(BaseModel):
    model_config = {"extra": "allow"}

    name: str = Field(min_length=1, max_length=200)
    priority: int = 0
    region: str | None = Field(default=None, max_length=100)


class QueuePatch(BaseModel):
    priority: int | None = None
    paused: bool | None = None


class LanePatch(BaseModel):
    paused: bool
    reason: str | None = Field(default=None, max_length=500)


class SourcePatch(BaseModel):
    status: Literal["enabled", "paused"]
    reason: str = Field(min_length=1, max_length=2000)


async def _relay(
    state: GatewayState,
    ctx: CapabilityContext,
    method: str,
    path: str,
    *,
    json: Any = None,
    params: dict[str, Any] | None = None,
) -> Any:
    return await call_datahub(
        state,
        method,
        path,
        actor_id=ctx.actor.user_id,
        org_id=ctx.org_id,
        capabilities=ctx.capabilities,
        json=json,
        params=params,
        name=ctx.actor.name or ctx.actor.email,
    )


# ---------------------------------------------------------------------------------------------
# Who may see the validation window


@router.get("/me/capabilities")
async def my_capabilities(actor: ActorDep) -> dict[str, Any]:
    """The caller's own organisation capabilities (their own only; reveals nothing else)."""
    held = {org: caps for org, caps in actor.capabilities.items() if org in actor.memberships}
    return {
        "capabilities": sorted({c for caps in held.values() for c in caps}),
        "organisations": [
            {"org_id": org, "capabilities": sorted(caps)} for org, caps in sorted(held.items())
        ],
    }


# ---------------------------------------------------------------------------------------------
# Review (validator)


@router.get("/validate/queue")
async def review_queue(ctx: ValidatorDep, state: StateDep) -> Any:
    return await _relay(state, ctx, "GET", "/review/queue")


@router.get("/validate/areas/{area_version_id}")
async def review_area(area_version_id: AreaVersionId, ctx: ValidatorDep, state: StateDep) -> Any:
    return await _relay(state, ctx, "GET", f"/review/areas/{area_version_id}")


@router.post("/validate/areas/{area_version_id}/claim")
async def claim_layer(
    area_version_id: AreaVersionId, body: ClaimCreate, ctx: ValidatorDep, state: StateDep
) -> Any:
    return await _relay(
        state, ctx, "POST", f"/review/areas/{area_version_id}/claim", json=body.model_dump()
    )


@router.delete("/validate/areas/{area_version_id}/claim/{layer}")
async def release_layer(
    area_version_id: AreaVersionId, layer: Layer, ctx: ValidatorDep, state: StateDep
) -> Any:
    return await _relay(state, ctx, "DELETE", f"/review/areas/{area_version_id}/claim/{layer}")


@router.get("/validate/areas/{area_version_id}/layers/{layer}/items")
async def layer_items(
    area_version_id: AreaVersionId,
    layer: Layer,
    ctx: ValidatorDep,
    state: StateDep,
    flagged_first: bool = True,
    cursor: Annotated[str | None, Query(max_length=256)] = None,
) -> Any:
    return await _relay(
        state,
        ctx,
        "GET",
        f"/review/areas/{area_version_id}/layers/{layer}/items",
        params={"flagged_first": str(flagged_first).lower(), "cursor": cursor},
    )


@router.post("/validate/areas/{area_version_id}/actions")
async def validation_action(
    area_version_id: AreaVersionId,
    body: ValidationActionCreate,
    ctx: ValidatorDep,
    state: StateDep,
) -> Any:
    return await _relay(
        state,
        ctx,
        "POST",
        f"/review/areas/{area_version_id}/actions",
        json=body.model_dump(exclude_none=True),
    )


@router.post("/validate/areas/{area_version_id}/layers/{layer}/complete")
async def complete_layer(
    area_version_id: AreaVersionId, layer: Layer, ctx: ValidatorDep, state: StateDep
) -> Any:
    return await _relay(
        state, ctx, "POST", f"/review/areas/{area_version_id}/layers/{layer}/complete"
    )


@router.post("/validate/areas/{area_version_id}/reviews")
async def submit_review(
    area_version_id: AreaVersionId, body: ReviewCreate, ctx: ValidatorDep, state: StateDep
) -> Any:
    return await _relay(
        state,
        ctx,
        "POST",
        f"/review/areas/{area_version_id}/reviews",
        json=body.model_dump(exclude_none=True),
    )


@router.get("/validate/areas/{area_version_id}/layers/{layer}/geojson")
async def layer_geojson(
    area_version_id: AreaVersionId, layer: Layer, ctx: ValidatorDep, state: StateDep
) -> Any:
    return await _relay(
        state, ctx, "GET", f"/review/areas/{area_version_id}/layers/{layer}/geojson"
    )


@router.get("/validate/areas/{area_version_id}/imagery")
async def area_imagery(area_version_id: AreaVersionId, ctx: ValidatorDep, state: StateDep) -> Any:
    return await _relay(state, ctx, "GET", f"/review/areas/{area_version_id}/imagery")


@router.get("/validate/library/cells/{cell_key}/versions")
async def cell_versions(cell_key: EntityId, ctx: ValidatorDep, state: StateDep) -> Any:
    return await _relay(state, ctx, "GET", f"/library/cells/{cell_key}/versions")


@router.get("/validate/areas/{area_version_id}/history")
async def area_history(area_version_id: AreaVersionId, ctx: ValidatorDep, state: StateDep) -> Any:
    return await _relay(state, ctx, "GET", f"/review/areas/{area_version_id}/history")


# ---------------------------------------------------------------------------------------------
# Rollback (senior_validator)


@router.post("/validate/library/cells/{cell_key}/rollback")
async def rollback_cell(
    cell_key: EntityId, body: RollbackCreate, ctx: SeniorDep, state: StateDep
) -> Any:
    return await _relay(
        state, ctx, "POST", f"/library/cells/{cell_key}/rollback", json=body.model_dump()
    )


# ---------------------------------------------------------------------------------------------
# Settings, background queue and sources (data_admin)


@router.get("/validate/settings")
async def get_settings(ctx: AdminDep, state: StateDep) -> Any:
    return await _relay(state, ctx, "GET", "/settings")


@router.patch("/validate/settings")
async def patch_settings(body: SettingsPatch, ctx: AdminDep, state: StateDep) -> Any:
    return await _relay(state, ctx, "PATCH", "/settings", json=body.model_dump(exclude_none=True))


@router.get("/validate/collection-queue")
async def collection_queue(
    ctx: AdminDep,
    state: StateDep,
    lane: Literal["on_demand", "background"] | None = None,
    status: Annotated[str | None, Query(max_length=32)] = None,
) -> Any:
    return await _relay(state, ctx, "GET", "/queue", params={"lane": lane, "status": status})


@router.post("/validate/collection-queue", status_code=202)
async def queue_area(body: QueueAreaCreate, ctx: AdminDep, state: StateDep) -> Any:
    return await _relay(state, ctx, "POST", "/queue", json=body.model_dump(exclude_none=True))


@router.patch("/validate/collection-queue/lanes/{lane}")
async def patch_queue_lane(
    lane: Literal["on_demand", "background"], body: LanePatch, ctx: AdminDep, state: StateDep
) -> Any:
    return await _relay(
        state, ctx, "PATCH", f"/queue/lanes/{lane}", json=body.model_dump(exclude_none=True)
    )


@router.patch("/validate/collection-queue/{area_id}")
async def patch_queue_area(
    area_id: EntityId, body: QueuePatch, ctx: AdminDep, state: StateDep
) -> Any:
    return await _relay(
        state, ctx, "PATCH", f"/queue/{area_id}", json=body.model_dump(exclude_none=True)
    )


@router.get("/validate/sources")
async def sources(ctx: AdminDep, state: StateDep) -> Any:
    return await _relay(state, ctx, "GET", "/sources")


@router.patch("/validate/sources/{source_id}")
async def patch_source(
    source_id: EntityId, body: SourcePatch, ctx: AdminDep, state: StateDep
) -> Any:
    return await _relay(state, ctx, "PATCH", f"/sources/{source_id}", json=body.model_dump())
