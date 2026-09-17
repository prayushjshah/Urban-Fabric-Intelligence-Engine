"""M2 Fabric analysis mock (T028).

Endpoints (contracts/module-interfaces.md, M2):

- ``GET /analyses``: the analysis catalogue (``Analysis[]``).
- ``POST /fingerprint``: ``{geometry: Polygon}`` of an existing area (0.5-50 ha) → ``Job``.
- ``GET /jobs/{id}``: job status; ``result_ids[0]`` is the fingerprint id.
- ``GET /fingerprints/{id}``: the resulting ``FabricFingerprint``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pingala_common.errors import PingalaError, not_found
from pingala_common.geometry import area_ha
from pingala_common.schemas import require_ups
from pingala_common.service import add_job_routes, create_service_app, respond
from pingala_common.workflows import LocalJobRunner, Progress
from pingala_schema.factories import analysis, fabric_fingerprint, fid
from pydantic import BaseModel

CATALOGUE: list[dict[str, Any]] = [
    analysis("form.block.mean_area", "m2"),
    {
        **analysis("form.street.median_width", "m"),
        "title": "Median street width",
        "inputs": ["streets"],
        "normalisation": {"method": "minmax", "params": {"min": 2, "max": 60}},
    },
    {
        **analysis("form.fsi", "ratio"),
        "title": "Floor space index (FSI)",
        "inputs": ["footprints", "heights"],
        "normalisation": {"method": "minmax", "params": {"min": 0, "max": 10}},
    },
    {
        **analysis("form.height.mean", "m"),
        "title": "Mean building height",
        "inputs": ["heights"],
        "normalisation": {"method": "minmax", "params": {"min": 3, "max": 300}},
    },
    {
        **analysis("env.solar.annual_radiation", "kWh/m2"),
        "category": "environment",
        "title": "Annual solar radiation on facades",
        "inputs": ["footprints", "heights", "climate"],
        "cost_class": "cpu_heavy",
        "normalisation": {"method": "minmax", "params": {"min": 0, "max": 2000}},
    },
]

MIN_HA, MAX_HA = 0.5, 50.0


class FingerprintRequest(BaseModel):
    geometry: dict[str, Any]


def _check_area(geometry: dict[str, Any]) -> float:
    require_ups("Polygon", geometry, "area boundary")
    size = area_ha(geometry)
    if not MIN_HA <= size <= MAX_HA:
        raise PingalaError(
            "SITE_OUT_OF_RANGE",
            f"This area is {size:,.2f} ha. Fingerprints work for areas between 0.5 and 50 ha; "
            "draw a boundary within that range and try again.",
            detail=f"area_ha={size:.4f}",
        )
    return size


def create_app(stage_delay_s: float = 0.0) -> FastAPI:
    app = create_service_app("fabric", mock=True)
    runner = LocalJobRunner()
    fingerprints: dict[str, dict[str, Any]] = {}
    add_job_routes(app, runner)

    @app.get("/analyses")
    async def list_analyses() -> list[dict[str, Any]]:
        return CATALOGUE

    @app.post("/fingerprint", status_code=202)
    async def fingerprint(body: FingerprintRequest) -> dict[str, Any]:
        size = _check_area(body.geometry)
        digest = hashlib.sha256(json.dumps(body.geometry, sort_keys=True).encode()).hexdigest()

        async def work(progress: Progress) -> None:
            for number, label in enumerate(
                ["Measuring streets and blocks", "Measuring buildings", "Building the fingerprint"],
                start=1,
            ):
                progress.stage(number, label)
                await asyncio.sleep(stage_delay_s)
            subject = fid(f"area:{digest}")
            fp = fabric_fingerprint("pune-kasba")
            fp["subject_id"] = subject
            fp["name"] = f"Your area ({size:,.1f} ha)"
            fp["form"]["subject_id"] = subject
            fp["feel"]["subject_id"] = subject
            for values in fp["groups"].values():
                for value in values:
                    value["subject_id"] = subject
            fingerprints[subject] = fp
            progress.add_result(subject)

        return runner.submit("fingerprint", work, stages=3).to_api()

    @app.get("/fingerprints/{fingerprint_id}")
    async def get_fingerprint(fingerprint_id: str, request: Request) -> JSONResponse:
        fp = fingerprints.get(fingerprint_id)
        if fp is None:
            raise not_found("fingerprint")
        return respond(request, "FabricFingerprint", fp)

    return app
