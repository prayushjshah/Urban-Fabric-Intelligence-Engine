"""M1 Ingest mock (T027): schema-valid CitySamples and source adapters from UPS factories.

Endpoints (contracts/module-interfaces.md, M1):

- ``GET /sources``: registered source adapters with access mode, licence and attribution.
- ``GET /samples``: seed library samples (mock convenience for browsing).
- ``GET /samples/{id}``: one ``CitySample``.
- ``POST /ingest``: starts ``IngestSampleWorkflow`` as a job; the result is a ``CitySample`` with
  status ``acquired`` (HTTP stand-in for the Temporal workflow).
"""

from __future__ import annotations

import asyncio
import hashlib
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pingala_common.errors import PingalaError, not_found
from pingala_common.schemas import require_ups
from pingala_common.service import add_job_routes, create_service_app, respond
from pingala_common.workflows import LocalJobRunner, Progress
from pingala_schema.factories import SEED_SAMPLES, city_sample, fid
from pydantic import BaseModel, Field

SOURCES: list[dict[str, Any]] = [
    {
        "id": "osm",
        "name": "OpenStreetMap",
        "access_mode": "bulk_download",
        "licence": "ODbL-1.0",
        "terms_url": "https://www.openstreetmap.org/copyright",
        "attribution": "© OpenStreetMap contributors",
        "kinds": ["streets", "footprints", "land_use", "pois", "trees", "open_space"],
        "rate_limit": None,
    },
    {
        "id": "overture",
        "name": "Overture Maps",
        "access_mode": "bulk_download",
        "licence": "CDLA-Permissive-2.0 / ODbL-1.0 (per theme)",
        "terms_url": "https://docs.overturemaps.org/attribution/",
        "attribution": "© Overture Maps Foundation",
        "kinds": ["footprints", "heights", "pois"],
        "rate_limit": None,
    },
    {
        "id": "mapillary",
        "name": "Mapillary",
        "access_mode": "official_api",
        "licence": "CC-BY-SA-4.0",
        "terms_url": "https://www.mapillary.com/terms",
        "attribution": "© Mapillary contributors",
        "kinds": ["street_imagery"],
        "rate_limit": "50000 requests/day",
    },
    {
        "id": "sentinel2",
        "name": "Copernicus Sentinel-2",
        "access_mode": "official_api",
        "licence": "Copernicus open data",
        "terms_url": "https://sentinels.copernicus.eu/web/sentinel/terms-conditions",
        "attribution": "Contains modified Copernicus Sentinel data",
        "kinds": ["satellite"],
        "rate_limit": None,
    },
    {
        "id": "listing-portals",
        "name": "Real-estate listing portals (scraping)",
        "access_mode": "excluded",
        "licence": "Proprietary",
        "terms_url": "https://example.invalid/terms",
        "attribution": "",
        "kinds": ["pricing"],
        "rate_limit": None,
        "excluded_reason": "Terms forbid automated collection; registered for audit only.",
    },
]


class IngestRequest(BaseModel):
    tile: dict[str, Any] = Field(description="UPS Polygon of the tile to acquire")
    name: str = Field(min_length=1)
    tags: list[str] = Field(default_factory=list)


def _samples_by_id() -> dict[str, dict[str, Any]]:
    return {fid(f"sample:{s['key']}"): city_sample(s["key"]) for s in SEED_SAMPLES}


def create_app(stage_delay_s: float = 0.0) -> FastAPI:
    app = create_service_app("ingest", mock=True)
    runner = LocalJobRunner()
    samples = _samples_by_id()
    add_job_routes(app, runner)

    @app.get("/sources")
    async def list_sources() -> list[dict[str, Any]]:
        return SOURCES

    @app.get("/samples")
    async def list_samples() -> list[dict[str, Any]]:
        return list(samples.values())

    @app.get("/samples/{sample_id}")
    async def get_sample(sample_id: str, request: Request) -> JSONResponse:
        sample = samples.get(sample_id)
        if sample is None:
            raise not_found("city sample")
        return respond(request, "CitySample", sample)

    @app.post("/ingest", status_code=202)
    async def ingest(body: IngestRequest) -> dict[str, Any]:
        require_ups("Polygon", body.tile, "tile boundary")
        key = hashlib.sha256(repr((body.tile, body.name)).encode()).hexdigest()[:12]
        if not body.name.strip():
            raise PingalaError("VALIDATION_FAILED", "Give the sample a name and try again.")

        async def work(progress: Progress) -> None:
            labels = ["Checking source licences", "Downloading open data", "Recording datasets"]
            for number, label in enumerate(labels, start=1):
                progress.stage(number, label)
                await asyncio.sleep(stage_delay_s)
            sample = city_sample("siena")
            sample.update(
                id=fid(f"sample:ingested:{key}"),
                name=body.name,
                tile=body.tile,
                status="acquired",
                style_tags=body.tags,
            )
            samples[sample["id"]] = sample
            progress.add_result(sample["id"])

        return runner.submit("ingest", work, stages=3).to_api()

    return app
