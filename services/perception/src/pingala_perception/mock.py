"""M3 Perception mock (T029).

Endpoints (contracts/module-interfaces.md, M3):

- ``POST /perceive/variant``: ``{variant_id}`` → ``Job`` (renders street views, scores feel).
- ``GET /jobs/{id}``: job status; ``result_ids[0]`` is the subject id of the ``FeelVector``.
- ``GET /feel-vectors/{subject_id}``: the ``FeelVector`` (also available for seed samples).
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pingala_common.errors import not_found
from pingala_common.service import add_job_routes, create_service_app, respond
from pingala_common.workflows import LocalJobRunner, Progress
from pingala_schema.factories import SEED_SAMPLES, feel_vector
from pydantic import BaseModel, Field

ULID_PATTERN = r"^[0-9A-HJKMNP-TV-Z]{26}$"


class PerceiveVariantRequest(BaseModel):
    variant_id: str = Field(pattern=ULID_PATTERN)


def create_app(stage_delay_s: float = 0.0) -> FastAPI:
    app = create_service_app("perception", mock=True)
    runner = LocalJobRunner()
    add_job_routes(app, runner)
    vectors: dict[str, dict[str, Any]] = {}
    for sample in SEED_SAMPLES:
        vector = feel_vector(f"sample:{sample['key']}")
        vectors[vector["subject_id"]] = vector

    @app.post("/perceive/variant", status_code=202)
    async def perceive_variant(body: PerceiveVariantRequest) -> dict[str, Any]:
        async def work(progress: Progress) -> None:
            progress.stage(1, "Rendering street views")
            await asyncio.sleep(stage_delay_s)
            progress.stage(2, "Scoring how the streets feel")
            await asyncio.sleep(stage_delay_s)
            vector = feel_vector(f"variant:{body.variant_id}")
            vector["subject_id"] = body.variant_id
            vectors[body.variant_id] = vector
            progress.add_result(body.variant_id)

        return runner.submit("perception", work, stages=2).to_api()

    @app.get("/feel-vectors/{subject_id}")
    async def get_feel_vector(subject_id: str, request: Request) -> JSONResponse:
        vector = vectors.get(subject_id)
        if vector is None:
            raise not_found("feel analysis")
        return respond(request, "FeelVector", vector)

    return app


__all__ = ["create_app"]
