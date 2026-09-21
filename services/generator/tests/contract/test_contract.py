"""M7 Generator contract (module-interfaces.md): job progress, determinism, compliance."""

from __future__ import annotations

from typing import Any, ClassVar

from pingala_common.testing.contract import ContractClient, ContractSuite
from pingala_schema.factories import design_intent, fid, site_context
from pingala_schema.invariants import check_content_hash, check_variant_geometry

INTENT = fid("intent:GS-01")


class GeneratorContract(ContractSuite):
    targets: ClassVar[dict[str, str]] = {
        "mock": "pingala_generator.mock:create_app",
        "real": "pingala_generator.app:create_app",
    }

    async def generate(self, client: ContractClient, **body: Any) -> list[dict[str, Any]]:
        job = await client.call(
            "POST", "/generations", expect=202, json={"intent_id": INTENT, **body}
        )
        assert job["kind"] == "generation" and job["progress"]["of"] == 8
        # kernel 0.8.0 makes three massings of each design (the RFC-0018 previews): about 4 s
        # per 12 ha variant, so three variants need more than the harness's 10 s default
        done = await client.wait_for_job(f"/jobs/{job['id']}", timeout_s=30.0)
        assert done["status"] == "succeeded", done
        assert done["progress"]["stage"] == 8 and done["progress"]["label"]
        return [
            await client.call("GET", f"/variants/{vid}", expect=200, ups="DesignVariant")
            for vid in done["result_ids"]
        ]

    async def test_generates_n_variants(self, client: ContractClient) -> None:
        variants = await self.generate(client, n_variants=3, seed=7)
        assert [v["seed"] for v in variants] == [7, 8, 9]
        for variant in variants:
            check_content_hash(variant)
            assert variant["status"] == "ready" and variant["intent_id"] == INTENT

    async def test_same_seed_same_content_hash(self, client: ContractClient) -> None:
        first = await self.generate(client, seed=42)
        second = await self.generate(client, seed=42)
        assert first[0]["content_hash"] == second[0]["content_hash"]
        other = await self.generate(client, seed=43)
        assert other[0]["content_hash"] != first[0]["content_hash"]

    async def test_variant_inside_site_and_compliant(self, client: ContractClient) -> None:
        site = site_context("GS-01")
        (variant,) = await self.generate(client, seed=1, site_context=site)
        check_variant_geometry(variant, site)
        assert variant["constraint_report"]["passed"] is True

    async def test_hard_constraint_violation_is_reported(self, client: ContractClient) -> None:
        site = site_context("GS-01")
        for constraint in site["hard_constraints"]:
            if constraint["kind"] == "height_max":
                constraint["value"] = 8  # below any buildable 3-floor block: infeasible
        (variant,) = await self.generate(client, seed=1, site_context=site)
        report = variant["constraint_report"]
        tallest = max((b["height_m"] for b in variant["buildings"]), default=0.0)
        # Either the generator honours the limit (lower floors) or it must report the breach —
        # never a silent pass (Principle V).
        if report["passed"]:
            assert tallest <= 8
        else:
            assert report["violations"]
            assert all(v["actual"] > v["limit"] for v in report["violations"])

    async def test_height_limit_is_honoured_when_feasible(self, client: ContractClient) -> None:
        site = site_context("GS-01")
        for constraint in site["hard_constraints"]:
            if constraint["kind"] == "height_max":
                constraint["value"] = 12
        (variant,) = await self.generate(client, seed=1, site_context=site)
        assert variant["constraint_report"]["passed"] is True
        assert max(b["height_m"] for b in variant["buildings"]) <= 12

    async def test_requires_confirmed_intent(self, client: ContractClient) -> None:
        intent = design_intent("GS-01", status="awaiting_review")
        await client.problem(
            "POST",
            "/generations",
            expect=409,
            code="INTENT_NOT_CONFIRMED",
            json={"intent_id": intent["id"], "intent": intent},
        )
        intent["status"] = "confirmed"
        await client.call(
            "POST", "/generations", expect=202, json={"intent_id": intent["id"], "intent": intent}
        )

    async def test_rejects_bad_requests(self, client: ContractClient) -> None:
        for body in (
            {"intent_id": INTENT, "n_variants": 0},
            {"intent_id": INTENT, "n_variants": 51},
            {"intent_id": "nope"},
            {"intent_id": INTENT, "locks": [{"kind": "road"}]},
        ):
            await client.problem(
                "POST", "/generations", expect=422, code="VALIDATION_FAILED", json=body
            )

    async def test_options_study_is_scored_ranked_and_reproducible(
        self, client: ContractClient
    ) -> None:
        """US4: ``strategy=options`` returns n scored options, best first, with a summary list."""
        site = site_context("GS-01")
        body = {"intent_id": INTENT, "n_variants": 4, "seed": 7, "strategy": "options"}
        job = await client.call(
            "POST", "/generations", expect=202, json={**body, "site_context": site}
        )
        done = await client.wait_for_job(f"/jobs/{job['id']}", timeout_s=60)
        assert done["status"] == "succeeded", done
        assert len(done["result_ids"]) == 4 and len(set(done["result_ids"])) == 4
        listing = await client.call("GET", f"/generations/{job['id']}/options", expect=200)
        assert listing["requested"] == listing["ready"] == 4
        assert listing["phase"] == "done"
        assert [o["variant_id"] for o in listing["options"]] == done["result_ids"]
        overall = [o["scores"]["overall"] for o in listing["options"]]
        assert overall == sorted(overall, reverse=True)
        assert sum(o["as_briefed"] for o in listing["options"]) <= 1
        for summary in listing["options"]:
            assert summary["passed"] is True and summary["violations"] == 0
            assert summary["fsi_permissible"] == 2.5
            variant = await client.call(
                "GET", f"/variants/{summary['variant_id']}", expect=200, ups="DesignVariant"
            )
            assert variant["metrics"]["block_metrics"]["option"]["label"] == summary["label"]
            check_content_hash(variant)
        again = await client.call(
            "POST", "/generations", expect=202, json={**body, "site_context": site}
        )
        again_done = await client.wait_for_job(f"/jobs/{again['id']}", timeout_s=60)
        assert again_done["result_ids"] == done["result_ids"]
        await client.problem(
            "GET", f"/generations/{fid('nope')}/options", expect=404, code="NOT_FOUND"
        )

    async def test_unknown_variant(self, client: ContractClient) -> None:
        await client.problem("GET", f"/variants/{fid('x')}", expect=404, code="NOT_FOUND")


class TestGeneratorContract(GeneratorContract):
    pass
