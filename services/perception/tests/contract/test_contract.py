"""M3 Perception contract (module-interfaces.md)."""

from __future__ import annotations

from typing import ClassVar

from pingala_common.testing.contract import ContractClient, ContractSuite
from pingala_schema.factories import fid


class PerceptionContract(ContractSuite):
    targets: ClassVar[dict[str, str]] = {
        "mock": "pingala_perception.mock:create_app",
        "real": "pingala_perception.app:create_app",
    }

    async def test_perceive_variant(self, client: ContractClient) -> None:
        variant_id = fid("variant:GS-01:42")
        job = await client.call(
            "POST", "/perceive/variant", expect=202, json={"variant_id": variant_id}
        )
        done = await client.wait_for_job(f"/jobs/{job['id']}")
        assert done["status"] == "succeeded" and done["result_ids"] == [variant_id]
        vector = await client.call(
            "GET", f"/feel-vectors/{variant_id}", expect=200, ups="FeelVector"
        )
        assert vector["subject_id"] == variant_id

    async def test_seed_sample_feel_vector(self, client: ContractClient) -> None:
        await client.call(
            "GET", f"/feel-vectors/{fid('sample:siena')}", expect=200, ups="FeelVector"
        )

    async def test_rejects_bad_variant_id(self, client: ContractClient) -> None:
        await client.problem(
            "POST",
            "/perceive/variant",
            expect=422,
            code="VALIDATION_FAILED",
            json={"variant_id": "not-a-ulid"},
        )

    async def test_unknown_feel_vector(self, client: ContractClient) -> None:
        await client.problem("GET", f"/feel-vectors/{fid('x')}", expect=404, code="NOT_FOUND")


class TestPerceptionContract(PerceptionContract):
    pass
