"""M2 Fabric analysis contract (module-interfaces.md)."""

from __future__ import annotations

from typing import ClassVar

from pingala_common.testing.contract import ContractClient, ContractSuite


def rect(w: float, h: float) -> dict[str, object]:
    x, y = 373_000.0, 2_046_000.0
    ring = [[x, y], [x + w, y], [x + w, y + h], [x, y + h], [x, y]]
    return {"type": "Polygon", "coordinates": [ring]}


class FabricContract(ContractSuite):
    targets: ClassVar[dict[str, str]] = {
        "mock": "pingala_fabric.mock:create_app",
        "real": "pingala_fabric.app:create_app",
    }

    async def test_catalogue(self, client: ContractClient) -> None:
        analyses = await client.call("GET", "/analyses", expect=200, ups="Analysis", many=True)
        ids = [a["id"] for a in analyses]
        assert len(ids) == len(set(ids)), "analysis ids are unique"

    async def test_fingerprint_job(self, client: ContractClient) -> None:
        job = await client.call(
            "POST", "/fingerprint", expect=202, json={"geometry": rect(300, 300)}
        )
        assert job["kind"] == "fingerprint"
        done = await client.wait_for_job(f"/jobs/{job['id']}")
        assert done["status"] == "succeeded"
        fingerprint = await client.call(
            "GET", f"/fingerprints/{done['result_ids'][0]}", expect=200, ups="FabricFingerprint"
        )
        assert 4 <= len(fingerprint["headline_metrics"]) <= 6

    async def test_fingerprint_area_out_of_range(self, client: ContractClient) -> None:
        for size in (50, 800):  # 0.25 ha, 64 ha
            await client.problem(
                "POST",
                "/fingerprint",
                expect=422,
                code="SITE_OUT_OF_RANGE",
                json={"geometry": rect(size, size)},
            )

    async def test_fingerprint_invalid_geometry(self, client: ContractClient) -> None:
        await client.problem(
            "POST",
            "/fingerprint",
            expect=422,
            code="VALIDATION_FAILED",
            json={"geometry": {"type": "Point", "coordinates": [0, 0]}},
        )

    async def test_unknown_job(self, client: ContractClient) -> None:
        await client.problem("GET", "/jobs/unknown", expect=404, code="NOT_FOUND")


class TestFabricContract(FabricContract):
    pass
