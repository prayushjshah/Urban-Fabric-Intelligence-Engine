"""Data Hub service (T014, T022, T023): coverage, on-demand collections and internal resolved
layers. Review, queue administration, library rollback and settings routes are added by their own
tasks (T031-T052) on the same app and state.

Routes (contracts/datahub-api.md; every route needs a signed actor, see :mod:`.actor`):

- ``GET /coverage?bbox=minlon,minlat,maxlon,maxlat``
- ``POST /collections`` ``{bbox, project_id?, requested_by?, context_band_m?}`` -> 202
- ``GET /collections/{id}``
- ``GET /cells/{key}/resolved?layers=streets,buildings,land_use&version=current|<id>``
  (service actors only; there is no bulk export route, FR-003)
- ``GET /sources``; ``PATCH /sources/{id}`` ``{status, reason}`` (data_admin)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pingala_common.config import Settings, get_settings
from pingala_common.errors import PingalaError, not_found
from pingala_common.service import create_service_app
from pingala_common.workflows import LocalJobRunner
from pydantic import BaseModel, Field, field_validator
from shapely.geometry import box

from pingala_datahub import library
from pingala_datahub.actor import Actor, actor_from_request, require_capability, require_service
from pingala_datahub.cells import Cell, cells_for_bbox, cells_for_geometry, context_band
from pingala_datahub.collect import Collector
from pingala_datahub.db import Database
from pingala_datahub.models import Area, CollectionRequest
from pingala_datahub.plan import (
    CORE_LAYERS,
    LAYER_NAMES,
    StageSet,
    default_stage_set,
    planned,
)
from pingala_datahub.queue import CollectionQueue
from pingala_datahub.registry import SourceRegister, default_register, set_source_status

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


ActorDep = Annotated[Actor, Depends(current_actor)]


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
        "requested_at": req.requested_at.isoformat(),
        "finished_at": req.finished_at.isoformat() if req.finished_at else None,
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


# ---------------------------------------------------------------------------------------------
# app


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
        db.migrate()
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
    )
    queue = CollectionQueue(db, collector, LocalJobRunner())
    app.state.datahub = DataHubState(settings, db, register, stages, queue, cache_dir)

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
            return library.resolve_cell(s, key, wanted, version)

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

    return app


@lru_cache(maxsize=1)
def shared_app() -> FastAPI:
    """One in-process Data Hub per process (``DATAHUB_URL=inprocess``): the gateway and the site
    service share its queue and database."""
    return create_app()
