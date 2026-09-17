"""Data Hub stand-in (T008): same routes and response shapes as :mod:`pingala_datahub.app`, with
canned, deterministic data and no database or network (Constitution II: every module has a mock).

Behaviour: any bbox is "none" until a collection is requested; a collection completes immediately
with a small provisional street and building around the bbox centre, and waits in the review queue.
Review, library, settings, queue and designer-status routes live in :mod:`.mock_review`.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pingala_common.config import get_settings
from pingala_common.errors import PingalaError, not_found
from pingala_common.service import create_service_app
from pingala_schema.factories import fid

from pingala_datahub.actor import actor_from_request, require_capability, require_service
from pingala_datahub.app import (
    CollectionBody,
    SourcePatch,
    on_demand_cells,
    parse_bbox,
    stage_view,
)
from pingala_datahub.cells import Cell, cells_for_bbox
from pingala_datahub.library import STATUS_LABELS
from pingala_datahub.mock_review import MockState, install_mock_review
from pingala_datahub.plan import CORE_LAYERS, FAST_LAYERS, FAST_PLAN, LAYER_NAMES
from pingala_datahub.registry import default_register

MOCK_LICENCE = {
    "licence": "ODbL-1.0",
    "terms_url": "https://www.openstreetmap.org/copyright",
    "attribution": "© OpenStreetMap contributors",
}


def _done_stages() -> list[dict[str, Any]]:
    out = []
    for planned in FAST_PLAN:
        entry = planned.to_entry()
        entry.update(
            status="done",
            started_at="2026-09-17T00:00:00+00:00",
            finished_at="2026-09-17T00:00:01+00:00",
        )
        out.append(stage_view(entry))
    return out


def _resolved(key: str, collection_id: str, layers: list[str]) -> dict[str, Any]:
    min_lon, min_lat, max_lon, max_lat = Cell.from_key(key).bbox
    cx, cy = (min_lon + max_lon) / 2, (min_lat + max_lat) / 2
    d = 0.0002
    features: dict[str, list[dict[str, Any]]] = {
        "streets": [
            {
                "type": "Feature",
                "id": str(fid(f"mock-item:{key}:street")),
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[round(cx - 4 * d, 7), cy], [round(cx + 4 * d, 7), cy]],
                },
                "properties": {
                    "class": "residential",
                    "width_m": 9.0,
                    "width_estimated": True,
                    "external_ref": "mock:street/1",
                    "source_id": "osm_overpass",
                },
            }
        ],
        "buildings": [
            {
                "type": "Feature",
                "id": str(fid(f"mock-item:{key}:building")),
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [cx, cy + d],
                            [cx + d, cy + d],
                            [cx + d, cy + 2 * d],
                            [cx, cy + 2 * d],
                            [cx, cy + d],
                        ]
                    ],
                },
                "properties": {
                    "use": "residential",
                    "height_m": 9.6,
                    "height_estimated": True,
                    "external_ref": "mock:building/1",
                    "source_id": "osm_overpass",
                },
            }
        ],
    }
    return {
        "cell_key": key,
        "status": "provisional",
        "version_id": f"provisional:{collection_id}",
        "layers": {
            layer: {"type": "FeatureCollection", "features": features.get(layer, [])}
            for layer in layers
        },
        "sources": [
            {"dataset_id": str(fid(f"mock-ds:{key}:{layer}")), "layer": layer,
             "source_id": "osm_overpass", "source_version": "mock", **MOCK_LICENCE}
            for layer in layers
        ],
        "missing_layers": [layer for layer in layers if layer not in features],
        "flags": {"estimated": 2},
        "corrections_applied": 0,
    }


def create_app() -> FastAPI:
    app = create_service_app("datahub", mock=True, description="Data Hub stand-in.")
    collected: dict[str, str] = {}  # cell key -> collection id
    collections: dict[str, dict[str, Any]] = {}
    review_state = MockState()

    def actor(request: Request) -> Any:
        return actor_from_request(request, get_settings().service_secret())

    def cell_view(key: str) -> dict[str, Any]:
        if key in collected:
            return {"key": key, "status": "provisional", "layers_available": list(CORE_LAYERS)}
        return {"key": key, "status": "none", "layers_available": []}

    @app.get("/coverage")
    async def coverage(request: Request, bbox: str = Query(max_length=120)) -> dict[str, Any]:
        actor(request)
        cells = [cell_view(c.key) for c in cells_for_bbox(*parse_bbox(bbox))]
        status = "provisional" if all(c["status"] == "provisional" for c in cells) else "none"
        missing = [] if status == "provisional" else list(FAST_LAYERS)
        if status == "provisional":
            missing = [layer for layer in FAST_LAYERS if layer not in CORE_LAYERS]
        return {
            "status": status,
            "designer_status": status,
            "label": STATUS_LABELS[status],
            "cells": cells,
            "missing_layers": missing,
            "core_ready": status == "provisional",
        }

    @app.post("/collections", status_code=202)
    async def create_collection(body: CollectionBody, request: Request) -> JSONResponse:
        who = actor(request)
        bbox = parse_bbox(body.bbox)
        band = body.context_band_m if body.context_band_m is not None else 300.0
        cells, used = on_demand_cells(bbox, band)
        collection_id = str(fid(f"mock-collection:{','.join(cells)}"))
        area_id = str(fid(f"mock-area:{','.join(cells)}"))
        for key in cells:
            collected[key] = collection_id
        review_state.register_collection(
            who.org_id, cells, body.project_id, body.name or "Site and surroundings"
        )
        collections[collection_id] = {
            "id": collection_id,
            "area_id": area_id,
            "lane": "on_demand",
            "priority": 1000,
            "status": "complete",
            "label": "Provisional local data",
            "requested_at": "2026-09-17T00:00:00+00:00",
            "finished_at": "2026-09-17T00:00:02+00:00",
            "cells": cells,
            "progress": {"done": len(FAST_PLAN), "of": len(FAST_PLAN)},
            "stages": _done_stages(),
            "missing_layers": [layer for layer in FAST_LAYERS if layer not in CORE_LAYERS],
            "org_id": who.org_id,
        }
        return JSONResponse(
            {
                "collection_id": collection_id,
                "area_id": area_id,
                "lane": "on_demand",
                "created": True,
                "cells": cells,
                "context_band_m": used,
                "stages": _done_stages(),
            },
            status_code=202,
        )

    @app.get("/collections/{collection_id}")
    async def get_collection(collection_id: str, request: Request) -> dict[str, Any]:
        actor(request)
        found = collections.get(collection_id)
        if found is None:
            raise not_found("collection")
        return {k: v for k, v in found.items() if k != "org_id"}

    @app.get("/cells/{key}/resolved")
    async def resolved(
        key: str,
        request: Request,
        layers: str = Query(default=",".join(CORE_LAYERS), max_length=300),
        version: str = Query(default="current", max_length=64),
    ) -> dict[str, Any]:
        require_service(actor(request))
        try:
            Cell.from_key(key)
        except ValueError as exc:
            raise not_found("place") from exc
        if key not in collected:
            raise PingalaError("NOT_FOUND", "There's no local data for that place yet.")
        wanted = [layer for layer in layers.split(",") if layer in LAYER_NAMES]
        return _resolved(key, collected[key], wanted)

    @app.get("/sources")
    async def sources(request: Request) -> list[dict[str, Any]]:
        actor(request)
        return [e.to_api() for _, e in sorted(default_register().entries.items())]

    @app.patch("/sources/{source_id}")
    async def patch_source(source_id: str, body: SourcePatch, request: Request) -> dict[str, Any]:
        require_capability(actor(request), "data_admin")
        entry = default_register().require(source_id)
        if body.status == "enabled" and entry.status == "paused":
            raise PingalaError(
                "CONFLICT",
                "This source is paused in the licence register, so it can't be enabled here.",
            )
        return entry.to_api(body.status)

    install_mock_review(app, actor, review_state)
    return app
