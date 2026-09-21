"""Data Hub service: coverage, on-demand collections, internal resolved layers (T014, T022, T023),
review workflow (T031-T035), reviews / merge / rollback / settings / history (T041-T044), designer
status and notices (T047, T048) and the background queue (T051, T052).

Routes (contracts/datahub-api.md; every route needs a signed actor, see :mod:`.actor`):

- ``GET /coverage?bbox=minlon,minlat,maxlon,maxlat``
- ``POST /collections`` ``{bbox, project_id?, requested_by?, context_band_m?}`` -> 202
- ``GET /collections/{id}``
- ``GET /cells/{key}/resolved?layers=streets,buildings,land_use&version=current|<id>``
  (service actors only; there is no bulk export route, FR-003)
- ``GET /sources``; ``PATCH /sources/{id}`` ``{status, reason}`` (data_admin)
- validators: ``GET /review/queue``; ``GET /review/areas/{id}``; ``POST|DELETE .../claim``;
  ``GET .../layers/{layer}/items``; ``POST .../actions``; ``POST .../layers/{layer}/complete``;
  ``POST .../reviews``; ``GET .../history``; ``GET .../layers/{layer}/geojson``;
  ``GET .../imagery`` (+ ``.../imagery/{cell}/{file}``); ``GET /library/cells/{key}/versions``
- senior validators: ``POST /library/cells/{key}/rollback``
  ``{to_version_id|"provisional", reason}``
- data admins: ``GET|PATCH /settings``; ``GET|POST /queue``; ``PATCH /queue/{area_id}``;
  ``PATCH /queue/lanes/{lane}``
- services and designers (org-scoped): ``POST /usage`` (services);
  ``GET /projects/{id}/data-status``;
  ``POST /projects/{id}/notices/{notice_id}/seen``; ``POST /sites/{id}/refresh-local-data``
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pingala_common.config import Settings, get_settings
from pingala_common.errors import PingalaError, not_found
from pingala_common.service import create_service_app
from pingala_common.workflows import LocalJobRunner
from pydantic import BaseModel, Field, field_validator
from shapely.geometry import box
from sqlalchemy import select

from pingala_datahub import audit, library, notices, precedents, review, tiles
from pingala_datahub.actor import Actor, actor_from_request, require_capability, require_service
from pingala_datahub.cells import Cell, cells_for_bbox, cells_for_geometry, context_band
from pingala_datahub.collect import Collector
from pingala_datahub.db import Database
from pingala_datahub.models import LANES, Area, CollectionRequest, iso
from pingala_datahub.models import Cell as CellRow
from pingala_datahub.plan import (
    CORE_LAYERS,
    LAYER_NAMES,
    StageSet,
    default_stage_set,
    planned,
)
from pingala_datahub.queue import CollectionQueue
from pingala_datahub.registry import SourceRegister, default_register, set_source_status
from pingala_datahub.worker import (
    RateLimiter,
    is_lane_paused,
    load_priority_file,
    region_coverage,
    set_lane_paused,
)

log = logging.getLogger("pingala.datahub.app")

ULID = r"^[0-9A-HJKMNP-TV-Z]{26}$"
#: On-demand requests collect the site plus a bounded band (spec edge case: very large requests).
MAX_ON_DEMAND_CELLS = 36
MAX_COVERAGE_CELLS = 400
BBox = tuple[float, float, float, float]

REQUEST_LABELS = {
    "queued": "Getting local data…",
    "running": "Getting local data…",
    "complete": "Provisional local data",
    "partial": "Provisional local data (some layers missing)",
    "failed": "Local data couldn't be collected",
}
STAGE_STATUS_LABELS = {"queued": "Waiting", "skipped": "Skipped", "failed": "Not available"}


# ---------------------------------------------------------------------------------------------
# state


@dataclass
class DataHubState:
    settings: Settings
    db: Database
    register: SourceRegister
    stages: StageSet
    queue: CollectionQueue
    cache_dir: Path
    hooks: review.ReviewHooks
    quotas: dict[str, float]
    background_kicked: bool = False

    @property
    def secret(self) -> str:
        return self.settings.service_secret()

    def defaults(self) -> dict[str, Any]:
        return {
            "required_reviews": self.settings.required_reviews,
            "context_band_m": self.settings.context_band_m,
        }


def get_state(request: Request) -> DataHubState:
    state: DataHubState = request.app.state.datahub
    return state


def current_actor(request: Request) -> Actor:
    state = get_state(request)
    actor = actor_from_request(request, state.secret)
    request.state.actor = actor
    return actor


async def current_actor_async(request: Request) -> Actor:
    """Async variant (runs on the event loop) that also starts the always-on background lane when
    ``DATAHUB_BACKGROUND_WORKER`` is set (T051)."""
    actor = current_actor(request)
    state = get_state(request)
    if state.settings.datahub_background_worker and not state.background_kicked:
        state.background_kicked = True
        state.queue.kick("background")
    return actor


ActorDep = Annotated[Actor, Depends(current_actor_async)]


# ---------------------------------------------------------------------------------------------
# helpers


def parse_bbox(raw: str | list[float] | tuple[float, ...]) -> BBox:
    try:
        parts = [float(p) for p in (raw.split(",") if isinstance(raw, str) else raw)]
    except (TypeError, ValueError):
        parts = []
    ok = (
        len(parts) == 4
        and -180 <= parts[0] < parts[2] <= 180
        and -85 <= parts[1] < parts[3] <= 85
    )
    if not ok:
        raise PingalaError(
            "VALIDATION_FAILED",
            "Give the area as four numbers: min_lon,min_lat,max_lon,max_lat.",
            detail=f"bad bbox {raw!r}",
        )
    return (parts[0], parts[1], parts[2], parts[3])


def on_demand_cells(bbox: BBox, band_m: float) -> tuple[list[str], float]:
    """Cells for the site plus its band; the band shrinks when the request would be too large."""
    site = box(*bbox)
    for band in (band_m, band_m / 2, 0.0):
        keys = [c.key for c in cells_for_geometry(context_band(site, band) if band else site)]
        if len(keys) <= MAX_ON_DEMAND_CELLS:
            return sorted(keys), band
    raise PingalaError(
        "SITE_OUT_OF_RANGE",
        "This area is too large to collect on demand. Draw a site of at most 50 ha.",
        detail=f"{len(keys)} cells > {MAX_ON_DEMAND_CELLS}",
    )


def stage_view(entry: dict[str, Any]) -> dict[str, Any]:
    status = entry["status"]
    plan = planned(entry["layer"], entry["source_id"])
    name = LAYER_NAMES.get(entry["layer"], entry["layer"])
    if status == "running":
        status_label = f"{entry['label']}…"
    elif status == "done":
        status_label = plan.ready_label if plan else f"{name} ready"
    else:
        status_label = STAGE_STATUS_LABELS.get(status, status)
    return {
        "layer": entry["layer"],
        "source_id": entry["source_id"],
        "label": entry["label"],
        "status": status,
        "status_label": status_label,
        "started_at": entry.get("started_at"),
        "finished_at": entry.get("finished_at"),
        "message": entry.get("message") or "",
    }


def collection_view(req: CollectionRequest, area: Area, missing: list[str]) -> dict[str, Any]:
    stages = [stage_view(e) for e in req.stages]
    done = sum(1 for e in req.stages if e["status"] in ("done", "skipped", "failed"))
    label = REQUEST_LABELS[req.status]
    running = next((s for s in stages if s["status"] == "running"), None)
    if running is not None:
        label = running["status_label"]
    return {
        "id": req.id,
        "area_id": req.area_id,
        "lane": req.lane,
        "priority": req.priority,
        "status": req.status,
        "label": label,
        "requested_at": iso(req.requested_at),
        "finished_at": iso(req.finished_at),
        "cells": list(area.cells),
        "progress": {"done": done, "of": len(stages)},
        "stages": stages,
        "missing_layers": missing,
    }


class CollectionBody(BaseModel):
    bbox: list[float] | str
    project_id: str | None = Field(default=None, pattern=ULID)
    requested_by: str | None = Field(default=None, max_length=64)
    context_band_m: float | None = Field(default=None, ge=0, le=1000)
    name: str | None = Field(default=None, max_length=200)

    @field_validator("bbox")
    @classmethod
    def _bbox(cls, value: list[float] | str) -> list[float] | str:
        parse_bbox(value)
        return value


class SourcePatch(BaseModel):
    status: str = Field(pattern="^(enabled|paused)$")
    reason: str | None = Field(default=None, max_length=500)


class ClaimBody(BaseModel):
    layer: str = Field(max_length=16)


class ActionBody(BaseModel):
    layer: str = Field(max_length=16)
    item_ids: list[str] = Field(min_length=1, max_length=10_000)
    action: str = Field(pattern="^(accept|correct|reject)$")
    after: dict[str, Any] | None = None
    reason: str | None = Field(default=None, max_length=2000)


class ReviewBody(BaseModel):
    outcome: str = Field(pattern="^(approved|flagged)$")
    notes: str | None = Field(default=None, max_length=4000)


class RollbackBody(BaseModel):
    to_version_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="", max_length=2000)


class SettingsBody(BaseModel):
    required_reviews: Any = None
    context_band_m: float | None = None


class QueueBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    bbox: list[float] | str | None = None
    cells: list[str] | None = Field(default=None, max_length=MAX_COVERAGE_CELLS)
    priority: int = Field(default=0, ge=-1000, le=999)
    region: str | None = Field(default=None, max_length=64)
    tags: list[str] = Field(default_factory=list, max_length=20)


class QueuePatch(BaseModel):
    priority: int | None = Field(default=None, ge=-1000, le=999)
    paused: bool | None = None


class LanePatch(BaseModel):
    paused: bool
    reason: str | None = Field(default=None, max_length=500)


class UsageBody(BaseModel):
    project_id: str = Field(min_length=1, max_length=64)
    bbox: list[float] | str
    site_id: str | None = Field(default=None, max_length=64)
    code_pack: str | None = Field(default=None, max_length=40)
    inputs: dict[str, Any] | None = None


# ---------------------------------------------------------------------------------------------
# app


def _typology_hooks(settings: Settings, db: Database) -> dict[str, Any] | None:
    """Block typology dataset hooks (optional package ``pingala_typology``; off with
    ``DATAHUB_TYPOLOGY_REFRESH=false``)."""
    if not getattr(settings, "datahub_typology_refresh", False):
        return None
    try:
        from pingala_typology import hooks
    except ImportError:
        return None
    return {
        "merge": hooks.merge_hook(settings),
        "rollback": hooks.rollback_hook(settings),
        "collect": hooks.collect_hook(settings, db),
    }


def create_app(
    settings: Settings | None = None,
    *,
    stages: StageSet | None = None,
    register: SourceRegister | None = None,
    database: Database | None = None,
    migrate: bool = True,
) -> FastAPI:
    settings = settings or get_settings()
    app = create_service_app(
        "datahub",
        mock=False,
        description="On-demand and background city data, quality checks, validation and library.",
    )
    db = database or Database(settings.datahub_db_url)
    if migrate:
        db.migrate(data_root=settings.data_root)
    register = register or default_register()
    stages = stages or default_stage_set(settings)
    cache_dir = Path(settings.data_root) / "raw"
    collector = Collector(
        db,
        register,
        stages,
        cache_dir,
        default_required_reviews=settings.required_reviews,
        default_context_band_m=settings.context_band_m,
        limiter=RateLimiter.from_settings(settings, register),
    )
    queue = CollectionQueue(db, collector, LocalJobRunner())
    refresh_precedents = precedents.merge_hook(settings)
    typology = _typology_hooks(settings, db)
    if typology is not None:
        queue.worker.on_collected = typology["collect"]

    def on_merge(s: Any, area: Area, version: Any, merged: list[dict[str, Any]]) -> None:
        notices.on_merge(s, area, version, merged)
        refresh_precedents(s, area, version, merged)  # FR-045: validated areas become precedents
        if typology is not None:  # the block typology dataset follows the same areas
            typology["merge"](s, area, version, merged)

    def on_rollback(s: Any, result: dict[str, Any]) -> None:
        precedents.rollback_hook(settings)(s, result)
        if typology is not None:
            typology["rollback"](s, result)

    hooks = review.ReviewHooks(
        storage_root=Path(settings.data_root),
        on_merge=on_merge,
        on_returned=notices.on_returned,
        on_rollback=on_rollback,
    )
    try:
        quotas = load_priority_file().regions
    except (OSError, ValueError):
        quotas = {}
    queue.worker.quotas = quotas
    app.state.datahub = DataHubState(
        settings, db, register, stages, queue, cache_dir, hooks, quotas
    )

    @app.get("/coverage")
    async def get_coverage(
        request: Request, actor: ActorDep, bbox: str = Query(max_length=120)
    ) -> dict[str, Any]:
        state = get_state(request)
        cells = cells_for_bbox(*parse_bbox(bbox))
        if len(cells) > MAX_COVERAGE_CELLS:
            raise PingalaError(
                "VALIDATION_FAILED", "That area is too large to check at once. Zoom in."
            )
        with state.db.session() as s:
            return library.coverage(s, [c.key for c in cells])

    @app.post("/collections", status_code=202)
    async def create_collection(
        body: CollectionBody, request: Request, actor: ActorDep
    ) -> JSONResponse:
        state = get_state(request)
        bbox = parse_bbox(body.bbox)
        with state.db.session() as s:
            from pingala_datahub.registry import org_settings

            band_default = org_settings(s, actor.org_id, state.defaults()).context_band_m
        band = body.context_band_m if body.context_band_m is not None else band_default
        cells, band_used = on_demand_cells(bbox, band)
        centre = ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)
        req, created = state.queue.submit(
            cells=cells,
            lane="on_demand",
            org_id=actor.org_id,
            name=body.name or f"Site and surroundings near {centre[1]:.4f}, {centre[0]:.4f}",
            requested_by=body.requested_by or actor.id,
            project_id=body.project_id,
            meta={"bbox": list(bbox), "context_band_m": band_used},
        )
        state.queue.kick("on_demand")
        return JSONResponse(
            {
                "collection_id": req.id,
                "area_id": req.area_id,
                "lane": req.lane,
                "created": created,
                "cells": cells,
                "context_band_m": band_used,
                "stages": [stage_view(e) for e in req.stages],
            },
            status_code=202,
        )

    @app.get("/collections/{collection_id}")
    async def get_collection(collection_id: str, request: Request, actor: ActorDep) -> Any:
        state = get_state(request)
        with state.db.session() as s:
            req = s.get(CollectionRequest, collection_id)
            if req is None:
                raise not_found("collection")
            area = s.get(Area, req.area_id)
            assert area is not None
            if area.org_id != actor.org_id and not actor.is_service:
                raise not_found("collection")
            missing = (
                library.coverage(s, list(area.cells))["missing_layers"]
                if req.status not in ("queued", "running")
                else []
            )
            view = collection_view(req, area, missing)
        if view["status"] in ("queued", "running"):
            state.queue.kick(req.lane)  # resume after a restart
        return view

    @app.get("/cells/{key}/resolved")
    async def get_resolved(
        key: str,
        request: Request,
        actor: ActorDep,
        layers: str = Query(default=",".join(CORE_LAYERS), max_length=300),
        version: str = Query(default="current", max_length=64),
    ) -> dict[str, Any]:
        require_service(actor)
        try:
            Cell.from_key(key)
        except ValueError as exc:
            raise not_found("place") from exc
        wanted = [layer.strip() for layer in layers.split(",") if layer.strip()]
        unknown = [layer for layer in wanted if layer not in LAYER_NAMES]
        if unknown:
            raise PingalaError(
                "VALIDATION_FAILED",
                f"Unknown layer(s): {', '.join(unknown)}.",
                detail=f"known: {', '.join(LAYER_NAMES)}",
            )
        state = get_state(request)
        with state.db.session() as s:
            return library.resolve_cell(
                s, key, wanted, version, storage_root=state.hooks.storage_root
            )

    @app.get("/sources")
    async def list_sources(request: Request, actor: ActorDep) -> list[dict[str, Any]]:
        state = get_state(request)
        with state.db.session() as s:
            from pingala_datahub.registry import org_settings

            switches = org_settings(s, actor.org_id, state.defaults()).source_switches or {}
        return [
            entry.to_api(switches.get(source_id))
            for source_id, entry in sorted(state.register.entries.items())
        ]

    @app.patch("/sources/{source_id}")
    async def patch_source(
        source_id: str, body: SourcePatch, request: Request, actor: ActorDep
    ) -> dict[str, Any]:
        require_capability(actor, "data_admin")
        state = get_state(request)
        with state.db.session() as s:
            return set_source_status(
                s,
                state.register,
                org_id=actor.org_id,
                source_id=source_id,
                status=body.status,
                actor_id=actor.id,
                reason=body.reason,
                defaults=state.defaults(),
            )

    install_review_routes(app)
    install_queue_routes(app)
    install_designer_routes(app)
    return app


# ---------------------------------------------------------------------------------------------
# Review, library and settings (validators, senior validators, data admins)


def install_review_routes(app: FastAPI) -> None:
    @app.get("/review/queue")
    def review_queue(request: Request, actor: ActorDep) -> dict[str, Any]:
        with get_state(request).db.session() as s:
            return review.review_queue(s, actor)

    @app.get("/review/areas/{area_version_id}")
    def review_area(area_version_id: str, request: Request, actor: ActorDep) -> dict[str, Any]:
        with get_state(request).db.session() as s:
            return review.area_detail(s, actor, area_version_id)

    @app.post("/review/areas/{area_version_id}/claim")
    def claim_layer(
        area_version_id: str, body: ClaimBody, request: Request, actor: ActorDep
    ) -> dict[str, Any]:
        with get_state(request).db.session() as s:
            return review.claim(s, actor, area_version_id, body.layer)

    @app.delete("/review/areas/{area_version_id}/claim/{layer}")
    def release_layer(
        area_version_id: str, layer: str, request: Request, actor: ActorDep
    ) -> dict[str, Any]:
        with get_state(request).db.session() as s:
            return review.release(s, actor, area_version_id, layer)

    @app.get("/review/areas/{area_version_id}/layers/{layer}/items")
    def layer_items(
        area_version_id: str,
        layer: str,
        request: Request,
        actor: ActorDep,
        flagged_first: bool = True,
        cursor: str | None = Query(default=None, max_length=256),
        limit: int = Query(default=review.DEFAULT_PAGE, ge=1, le=review.MAX_PAGE),
    ) -> dict[str, Any]:
        with get_state(request).db.session() as s:
            return review.items_page(
                s, actor, area_version_id, layer,
                flagged_first=flagged_first, cursor=cursor, limit=limit,
            )

    @app.get("/review/areas/{area_version_id}/layers/{layer}/geojson")
    def layer_geojson(
        area_version_id: str, layer: str, request: Request, actor: ActorDep
    ) -> dict[str, Any]:
        review.check_layer(layer)
        with get_state(request).db.session() as s:
            return tiles.layer_geojson(s, actor, area_version_id, layer)

    @app.get("/review/areas/{area_version_id}/imagery")
    def area_imagery(area_version_id: str, request: Request, actor: ActorDep) -> dict[str, Any]:
        state = get_state(request)
        with state.db.session() as s:
            return tiles.imagery(
                s, actor, area_version_id, state.cache_dir,
                f"/review/areas/{area_version_id}/imagery",
            )

    @app.get("/review/areas/{area_version_id}/imagery/{cell_key}/{name}")
    def area_imagery_file(
        area_version_id: str, cell_key: str, name: str, request: Request, actor: ActorDep
    ) -> FileResponse:
        state = get_state(request)
        with state.db.session() as s:
            path = tiles.imagery_file(s, actor, area_version_id, state.cache_dir, cell_key, name)
        return FileResponse(path, media_type="image/png")

    @app.post("/review/areas/{area_version_id}/actions")
    def validation_action(
        area_version_id: str, body: ActionBody, request: Request, actor: ActorDep
    ) -> dict[str, Any]:
        with get_state(request).db.session() as s:
            return review.act(
                s, actor, area_version_id,
                layer=body.layer, item_ids=body.item_ids, action=body.action,
                after=body.after, reason=body.reason,
            )

    @app.post("/review/areas/{area_version_id}/layers/{layer}/complete")
    def complete_layer(
        area_version_id: str, layer: str, request: Request, actor: ActorDep
    ) -> dict[str, Any]:
        with get_state(request).db.session() as s:
            return review.complete_layer(s, actor, area_version_id, layer)

    @app.post("/review/areas/{area_version_id}/reviews")
    def submit_review(
        area_version_id: str, body: ReviewBody, request: Request, actor: ActorDep
    ) -> dict[str, Any]:
        state = get_state(request)
        with state.db.session() as s:
            return review.submit_review(
                s, actor, area_version_id, outcome=body.outcome, notes=body.notes,
                hooks=state.hooks,
            )

    @app.get("/review/areas/{area_version_id}/history")
    def area_history(
        area_version_id: str, request: Request, actor: ActorDep
    ) -> list[dict[str, Any]]:
        with get_state(request).db.session() as s:
            return review.history(s, actor, area_version_id)

    @app.post("/library/cells/{cell_key}/rollback")
    def rollback(
        cell_key: str, body: RollbackBody, request: Request, actor: ActorDep
    ) -> dict[str, Any]:
        require_capability(actor, "senior_validator")
        state = get_state(request)
        with state.db.session() as s:
            require_org_cell(s, actor, cell_key)
            result = library.rollback_cell(
                s, cell_key, body.to_version_id,
                actor_id=actor.id, org_id=actor.org_id, reason=body.reason,
            )
            result["notices"] = len(notices.on_rollback(s, result))
            if state.hooks.on_rollback is not None:
                state.hooks.on_rollback(s, result)  # precedent sample reverts or is removed
            return result

    @app.get("/library/cells/{cell_key}/versions")
    def cell_versions(cell_key: str, request: Request, actor: ActorDep) -> dict[str, Any]:
        require_capability(actor, "validator")
        state = get_state(request)
        with state.db.session() as s:
            require_org_cell(s, actor, cell_key)
            row = s.get(CellRow, cell_key)
            return {
                "cell_key": cell_key,
                "current_version_id": row.current_version_id if row else None,
                "versions": [
                    {
                        "id": v.id,
                        "number": v.number,
                        "created_at": iso(v.created_at),
                        "area_version_id": v.created_by_merge_of,
                        "reviewers": [r.get("name") for r in v.provenance.get("reviewers", [])],
                        "corrections": len(v.provenance.get("corrections", [])),
                        "current": row is not None and v.id == row.current_version_id,
                    }
                    for v in library.cell_versions(s, cell_key)
                ],
            }

    @app.get("/settings")
    def get_data_settings(request: Request, actor: ActorDep) -> dict[str, Any]:
        state = get_state(request)
        with state.db.session() as s:
            return review.get_settings(s, actor, state.defaults())

    @app.patch("/settings")
    def patch_data_settings(
        body: SettingsBody, request: Request, actor: ActorDep
    ) -> dict[str, Any]:
        state = get_state(request)
        with state.db.session() as s:
            return review.patch_settings(
                s, actor, state.defaults(),
                required_reviews=body.required_reviews, context_band_m=body.context_band_m,
                hooks=state.hooks,
            )


def require_org_cell(session: Any, actor: Actor, cell_key: str) -> None:
    """Rollback and version lists only for places the organisation has collected."""
    for area in session.execute(select(Area).where(Area.org_id == actor.org_id)).scalars():
        if cell_key in area.cells:
            return
    raise review.hidden("cell not collected by this organisation")


# ---------------------------------------------------------------------------------------------
# Background queue (data_admin)


def queue_item_view(area: Area, req: CollectionRequest | None) -> dict[str, Any]:
    meta = area.meta or {}
    out: dict[str, Any] = {
        "area_id": area.id,
        "name": area.name,
        "lane": area.origin,
        "priority": area.priority,
        "region": meta.get("region"),
        "tags": meta.get("tags", []),
        "paused": bool(meta.get("paused")),
        "cells": list(area.cells),
        "created_at": iso(area.created_at),
        "status": "not_started",
        "progress": {"done": 0, "of": 0},
        "failures": [],
    }
    if req is not None:
        stages = list(req.stages or [])
        out.update(
            collection_id=req.id,
            status="paused" if meta.get("paused") and req.status == "queued" else req.status,
            progress={
                "done": sum(1 for e in stages if e["status"] in ("done", "skipped", "failed")),
                "of": len(stages),
            },
            requested_at=iso(req.requested_at),
            finished_at=iso(req.finished_at),
            attempts=req.attempts,
            not_before=iso(req.not_before),
            failures=[
                {"layer": e["layer"], "source_id": e["source_id"], "message": e.get("message", "")}
                for e in stages
                if e["status"] == "failed" or e.get("cells_failed")
            ],
        )
    return out


def latest_requests(session: Any, area_ids: list[str]) -> dict[str, CollectionRequest]:
    out: dict[str, CollectionRequest] = {}
    rows = session.execute(
        select(CollectionRequest)
        .where(CollectionRequest.area_id.in_(area_ids))
        .order_by(CollectionRequest.requested_at)
    ).scalars()
    for row in rows:
        out[row.area_id] = row
    return out


def install_queue_routes(app: FastAPI) -> None:
    @app.get("/queue")
    def list_queue(
        request: Request,
        actor: ActorDep,
        lane: str | None = Query(default=None, pattern="^(on_demand|background)$"),
        status: str | None = Query(default=None, max_length=32),
    ) -> dict[str, Any]:
        require_capability(actor, "data_admin")
        state = get_state(request)
        with state.db.session() as s:
            query = select(Area).where(Area.org_id == actor.org_id)
            if lane:
                query = query.where(Area.origin == lane)
            areas = list(s.execute(query).scalars())
            requests = latest_requests(s, [a.id for a in areas])
            items = [queue_item_view(a, requests.get(a.id)) for a in areas]
            if status:
                items = [i for i in items if i["status"] == status]
            items.sort(key=lambda i: (-i["priority"], i["created_at"] or ""))
            lanes = {
                name: {
                    **{
                        st: sum(1 for i in items if i["lane"] == name and i["status"] == st)
                        for st in ("queued", "running", "complete", "partial", "failed", "paused")
                    },
                    "paused": is_lane_paused(s, name),
                }
                for name in LANES
            }
            return {
                "items": items,
                "lanes": lanes,
                "regions": region_coverage(s, actor.org_id, state.quotas),
            }

    @app.post("/queue", status_code=202)
    async def add_to_queue(body: QueueBody, request: Request, actor: ActorDep) -> JSONResponse:
        require_capability(actor, "data_admin")
        state = get_state(request)
        bbox: BBox | None = None
        if body.cells:
            try:
                cells = sorted({Cell.from_key(k).key for k in body.cells})
            except ValueError as exc:
                raise PingalaError("VALIDATION_FAILED", "Some cell keys aren't valid.") from exc
        elif body.bbox is not None:
            bbox = parse_bbox(body.bbox)
            cells = [c.key for c in cells_for_bbox(*bbox)]
        else:
            raise PingalaError("VALIDATION_FAILED", "Give the area as a bbox or a list of cells.")
        if len(cells) > MAX_COVERAGE_CELLS:
            raise PingalaError("VALIDATION_FAILED", "That area is too large for one queue entry.")
        req, created = state.queue.submit(
            cells=cells,
            lane="background",
            org_id=actor.org_id,
            name=body.name,
            requested_by=actor.id,
            priority=body.priority,
            meta={
                "bbox": list(bbox) if bbox else None,
                "region": body.region or "unassigned",
                "tags": body.tags,
            },
        )
        with state.db.session() as s:
            if created:
                audit.record(
                    s, actor_id=actor.id, org_id=actor.org_id, action="setting_change",
                    entity="queue", entity_id=req.area_id,
                    after={"name": body.name, "cells": len(cells), "priority": body.priority,
                           "region": body.region},
                    reason="Queued for background collection",
                )
            paused = is_lane_paused(s, "background")
        if not paused:
            state.queue.kick("background")
        return JSONResponse(
            {
                "area_id": req.area_id,
                "collection_id": req.id,
                "created": created,
                "cells": cells,
                "lane": "background",
            },
            status_code=202,
        )

    @app.patch("/queue/lanes/{lane}")
    async def patch_lane(
        lane: str, body: LanePatch, request: Request, actor: ActorDep
    ) -> dict[str, Any]:
        require_capability(actor, "data_admin")
        if lane not in LANES:
            raise not_found("lane")
        state = get_state(request)
        with state.db.session() as s:
            result = set_lane_paused(
                s, lane, body.paused, actor_id=actor.id, reason=body.reason or ""
            )
        if not body.paused:
            state.queue.kick(lane)
        return result

    @app.patch("/queue/{area_id}")
    async def patch_queue(
        area_id: str, body: QueuePatch, request: Request, actor: ActorDep
    ) -> dict[str, Any]:
        require_capability(actor, "data_admin")
        state = get_state(request)
        with state.db.session() as s:
            area = s.get(Area, area_id)
            if area is None or area.org_id != actor.org_id:
                raise not_found("queue entry")
            before = {"priority": area.priority, "paused": bool((area.meta or {}).get("paused"))}
            if body.priority is not None and area.origin == "background":
                area.priority = body.priority
                for req in s.execute(
                    select(CollectionRequest).where(
                        CollectionRequest.area_id == area.id,
                        CollectionRequest.status.in_(("queued", "running")),
                    )
                ).scalars():
                    req.priority = body.priority
            if body.paused is not None:
                area.meta = {**(area.meta or {}), "paused": body.paused}
            after = {"priority": area.priority, "paused": bool((area.meta or {}).get("paused"))}
            if after != before:
                audit.record(
                    s, actor_id=actor.id, org_id=actor.org_id, action="setting_change",
                    entity="queue", entity_id=area.id, before=before, after=after,
                )
            s.flush()
            view = queue_item_view(area, latest_requests(s, [area.id]).get(area.id))
        if body.paused is False:
            state.queue.kick(area.origin)
        return view


# ---------------------------------------------------------------------------------------------
# Designer-facing status and notices (through the gateway and the site service)


def install_designer_routes(app: FastAPI) -> None:
    @app.post("/usage")
    def register_usage(body: UsageBody, request: Request, actor: ActorDep) -> dict[str, Any]:
        require_service(actor)
        bbox = parse_bbox(body.bbox)
        with get_state(request).db.session() as s:
            return notices.register_usage(
                s, org_id=actor.org_id, project_id=body.project_id, bbox=bbox,
                site_id=body.site_id, code_pack=body.code_pack, inputs=body.inputs,
            )

    @app.get("/projects/{project_id}/data-status")
    def data_status(project_id: str, request: Request, actor: ActorDep) -> dict[str, Any]:
        with get_state(request).db.session() as s:
            return notices.data_status(s, actor, project_id)

    @app.post("/projects/{project_id}/notices/{notice_id}/seen")
    def notice_seen(
        project_id: str, notice_id: str, request: Request, actor: ActorDep
    ) -> dict[str, Any]:
        with get_state(request).db.session() as s:
            return notices.mark_seen(s, actor, project_id, notice_id)

    @app.post("/sites/{site_id}/refresh-local-data")
    def refresh_local_data(site_id: str, request: Request, actor: ActorDep) -> dict[str, Any]:
        state = get_state(request)
        with state.db.session() as s:
            return notices.refresh_site(s, actor, site_id, storage_root=state.hooks.storage_root)


@lru_cache(maxsize=1)
def shared_app() -> FastAPI:
    """One in-process Data Hub per process (``DATAHUB_URL=inprocess``): the gateway and the site
    service share its queue and database."""
    return create_app()
