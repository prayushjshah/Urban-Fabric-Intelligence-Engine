"""M1 Ingest contract (module-interfaces.md). Runs against the mock and, once it exists, the real
service (``pingala_ingest.app:create_app``)."""

from __future__ import annotations

from typing import Any, ClassVar

from pingala_common.testing.contract import ContractClient, ContractSuite
from pingala_schema.envelope import open_envelope
from pingala_schema.factories import fid

SOURCE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["id", "name", "access_mode", "licence", "attribution", "kinds"],
    "properties": {
        "id": {"type": "string", "minLength": 1},
        "access_mode": {"enum": ["official_api", "bulk_download", "excluded"]},
        "licence": {"type": "string", "minLength": 1},
        "terms_url": {"type": "string", "format": "uri"},
        "attribution": {"type": "string"},
        "kinds": {"type": "array", "items": {"type": "string"}},
    },
    "if": {"properties": {"access_mode": {"const": "excluded"}}},
    "then": {"required": ["excluded_reason"]},
    "else": {"required": ["terms_url"]},
}

TILE = {
    "type": "Polygon",
    "coordinates": [[[0, 0], [500, 0], [500, 500], [0, 500], [0, 0]]],
}


class IngestContract(ContractSuite):
    targets: ClassVar[dict[str, str]] = {
        "mock": "pingala_ingest.mock:create_app",
        "real": "pingala_ingest.app:create_app",
    }

    async def test_sources_declare_access_mode_and_licence(self, client: ContractClient) -> None:
        sources = await client.call("GET", "/sources", expect=200, schema=SOURCE_SCHEMA, many=True)
        assert sources, "at least one source adapter is registered"

    async def test_get_sample(self, client: ContractClient) -> None:
        sample = await client.call(
            "GET", f"/samples/{fid('sample:siena')}", expect=200, ups="CitySample"
        )
        assert all(d["licence"] and d["acquired_at"] for d in sample["datasets"])

    async def test_get_sample_as_envelope(self, client: ContractClient) -> None:
        envelope = await client.call(
            "GET",
            f"/samples/{fid('sample:siena')}",
            expect=200,
            ups="Envelope",
            headers={"accept": "application/vnd.pingala.envelope+json"},
        )
        assert open_envelope(envelope, "CitySample")["id"] == fid("sample:siena")

    async def test_unknown_sample_is_not_found(self, client: ContractClient) -> None:
        await client.problem("GET", f"/samples/{fid('nope')}", expect=404, code="NOT_FOUND")

    async def test_ingest_workflow_produces_acquired_sample(self, client: ContractClient) -> None:
        job = await client.call(
            "POST",
            "/ingest",
            expect=202,
            json={"tile": TILE, "name": "Test tile", "tags": ["grid"]},
        )
        done = await client.wait_for_job(f"/jobs/{job['id']}")
        assert done["status"] == "succeeded" and len(done["result_ids"]) == 1
        sample = await client.call(
            "GET", f"/samples/{done['result_ids'][0]}", expect=200, ups="CitySample"
        )
        assert sample["status"] == "acquired"

    async def test_ingest_rejects_bad_tile(self, client: ContractClient) -> None:
        await client.problem(
            "POST",
            "/ingest",
            expect=422,
            code="VALIDATION_FAILED",
            json={"tile": {"type": "Polygon", "coordinates": []}, "name": "x"},
        )

    async def test_ingest_missing_fields(self, client: ContractClient) -> None:
        problem = await client.problem(
            "POST", "/ingest", expect=422, code="VALIDATION_FAILED", json={}
        )
        assert "missing" in problem["message"]


class TestIngestContract(IngestContract):
    pass
