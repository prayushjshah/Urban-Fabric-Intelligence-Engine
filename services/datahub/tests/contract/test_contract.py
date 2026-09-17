"""T007: Data Hub contract (contracts/datahub-api.md) against the stand-in and the real service.

Coverage, collections, resolved layers, sources, the background queue, the review workflow
(queue, area detail, claims, items, reviews, history), library rollback, settings and the
designer-facing data status run against both the stand-in and the real service.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, ClassVar

import pytest
import pytest_asyncio
from pingala_common.config import Settings
from pingala_common.testing.contract import (
    ContractClient,
    ContractSuite,
    assert_schema,
    contract_client,
)
from pingala_datahub import shapes, testing
from pingala_datahub.plan import recorded_stage_set

BBOX = ",".join(map(str, testing.GRID_BBOX))


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        pingala_env="test",
        data_root=tmp_path / "data",
        datahub_database_url=f"sqlite:///{(tmp_path / 'datahub.db').as_posix()}",
    )


class DataHubContract(ContractSuite):
    targets: ClassVar[dict[str, str]] = {
        "mock": "pingala_datahub.mock:create_app",
        "real": "pingala_datahub.app:create_app",
    }

    @pytest_asyncio.fixture
    async def client(  # type: ignore[override]
        self, target: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> AsyncIterator[ContractClient]:
        settings = _settings(tmp_path)
        # The stand-in reads get_settings() for the signing secret: use the same one.
        monkeypatch.setattr("pingala_datahub.mock.get_settings", lambda: settings)
        if target == "real":
            from pingala_datahub.app import create_app

            app = create_app(
                settings,
                stages=recorded_stage_set(testing.overpass_payload(), testing.overture_features()),
            )
        else:
            app = self.make_app(target)
        async with contract_client(app, headers=testing.service_headers(settings)) as client:
            client.settings = settings  # type: ignore[attr-defined]
            yield client
            if target == "real":
                await app.state.datahub.queue.wait_idle(30)

    async def _collect(self, client: ContractClient) -> dict[str, Any]:
        accepted: dict[str, Any] = await client.call(
            "POST",
            "/collections",
            expect=202,
            schema=shapes.COLLECTION_ACCEPTED_SCHEMA,
            json={"bbox": list(testing.GRID_BBOX), "context_band_m": 0},
        )
        for _ in range(500):
            body: dict[str, Any] = await client.call(
                "GET",
                f"/collections/{accepted['collection_id']}",
                expect=200,
                schema=shapes.COLLECTION_SCHEMA,
            )
            if body["status"] not in ("queued", "running"):
                return {**accepted, "final": body}
            await asyncio.sleep(0.02)
        raise AssertionError("collection did not finish")

    # -- coverage and on-demand ------------------------------------------------------------

    async def test_coverage_of_unknown_area(self, client: ContractClient) -> None:
        body = await client.call(
            "GET", "/coverage", expect=200, schema=shapes.COVERAGE_SCHEMA, params={"bbox": BBOX}
        )
        assert body["status"] == "none" and body["cells"]
        assert {"streets", "buildings", "land_use"} <= set(body["missing_layers"])

    async def test_coverage_rejects_bad_bbox(self, client: ContractClient) -> None:
        await client.problem(
            "GET", "/coverage", expect=422, code="VALIDATION_FAILED", params={"bbox": "1,2,3"}
        )

    async def test_collection_lifecycle_and_plain_labels(self, client: ContractClient) -> None:
        result = await self._collect(client)
        assert result["lane"] == "on_demand"
        final = result["final"]
        assert final["status"] in ("complete", "partial")
        labels = {s["label"] for s in final["stages"]}
        assert {"Getting streets", "Getting buildings", "Getting land use"} <= labels
        assert all(s["status_label"] for s in final["stages"])
        coverage = await client.call(
            "GET", "/coverage", expect=200, schema=shapes.COVERAGE_SCHEMA, params={"bbox": BBOX}
        )
        assert coverage["status"] == "provisional"

    async def test_unknown_collection_is_plain_404(self, client: ContractClient) -> None:
        await client.problem(
            "GET", "/collections/01J0000000000000000000000Z", expect=404, code="NOT_FOUND"
        )

    async def test_collection_body_is_validated(self, client: ContractClient) -> None:
        await client.problem(
            "POST", "/collections", expect=422, code="VALIDATION_FAILED", json={"bbox": "x"}
        )

    async def test_resolved_layers_for_services(self, client: ContractClient) -> None:
        result = await self._collect(client)
        key = result["cells"][0]
        body = await client.call(
            "GET", f"/cells/{key}/resolved", expect=200, schema=shapes.RESOLVED_SCHEMA
        )
        assert body["status"] == "provisional"
        assert body["version_id"] == f"provisional:{result['collection_id']}"
        assert set(body["layers"]) == {"streets", "buildings", "land_use"}

    async def test_resolved_layers_hidden_from_people(self, client: ContractClient) -> None:
        settings = client.settings  # type: ignore[attr-defined]
        await self._collect(client)
        await client.problem(
            "GET",
            "/cells/g5:3703:14761/resolved",
            expect=404,
            code="NOT_FOUND",
            headers=testing.user_headers(settings, ("validator", "data_admin")),
        )

    async def test_requires_signed_actor(self, client: ContractClient) -> None:
        await client.problem(
            "GET",
            "/coverage",
            expect=401,
            code="UNAUTHENTICATED",
            params={"bbox": BBOX},
            headers={"x-pingala-actor": "e30", "x-pingala-actor-signature": "0" * 64},
        )

    async def test_sources_carry_licence_records(self, client: ContractClient) -> None:
        body = await client.call(
            "GET", "/sources", expect=200, schema=shapes.SOURCE_SCHEMA, many=True
        )
        ids = {s["id"] for s in body}
        assert {"osm_overpass", "overture_buildings"} <= ids

    # -- background queue (T052) -------------------------------------------------------------

    async def test_queue_list(self, client: ContractClient) -> None:
        admin = testing.user_headers(client.settings, ("data_admin",))  # type: ignore[attr-defined]
        body = await client.call(
            "GET", "/queue", expect=200, schema=shapes.QUEUE_LIST_SCHEMA, headers=admin
        )
        assert body["lanes"]["background"]["paused"] is False
        await client.problem(
            "GET",
            "/queue",
            expect=404,
            code="NOT_FOUND",
            headers=testing.user_headers(client.settings, ("validator",)),  # type: ignore[attr-defined]
        )

    async def test_queue_add_is_idempotent(self, client: ContractClient) -> None:
        admin = testing.user_headers(client.settings, ("data_admin",))  # type: ignore[attr-defined]
        body = {"name": "Mumbai G/North", "bbox": BBOX, "priority": 5, "region": "south_asia"}
        first = await client.call(
            "POST",
            "/queue",
            expect=202,
            json=body,
            schema=shapes.QUEUE_ACCEPTED_SCHEMA,
            headers=admin,
        )
        second = await client.call("POST", "/queue", expect=202, json=body, headers=admin)
        assert first["area_id"] == second["area_id"]
        listed = await client.call("GET", "/queue", expect=200, headers=admin)
        assert [i["area_id"] for i in listed["items"] if i["lane"] == "background"] == [
            first["area_id"]
        ]
        paused = await client.call(
            "PATCH",
            f"/queue/{first['area_id']}",
            expect=200,
            json={"paused": True},
            headers=admin,
        )
        assert paused["paused"] is True

    # -- review (T031-T034, T041-T044) -------------------------------------------------------

    async def test_review_queue(self, client: ContractClient) -> None:
        settings = client.settings  # type: ignore[attr-defined]
        await self._collect(client)
        queue = await client.call(
            "GET",
            "/review/queue",
            expect=200,
            schema=shapes.REVIEW_QUEUE_SCHEMA,
            headers=testing.validator_headers(settings, "a"),
        )
        row = queue["areas"][0]
        assert row["status"] == "awaiting_first_review" and row["can_review"] is True
        detail = await client.call(
            "GET",
            f"/review/areas/{row['area_version_id']}",
            expect=200,
            schema=shapes.AREA_DETAIL_SCHEMA,
            headers=testing.validator_headers(settings, "a"),
        )
        assert detail["my_role"] == "first_review"
        await client.problem(
            "GET",
            "/review/queue",
            expect=404,
            code="NOT_FOUND",
            headers=testing.user_headers(settings, ()),
        )

    async def test_review_claim(self, client: ContractClient) -> None:
        settings = client.settings  # type: ignore[attr-defined]
        await self._collect(client)
        a = testing.validator_headers(settings, "a")
        avid = (await client.call("GET", "/review/queue", expect=200, headers=a))["areas"][0][
            "area_version_id"
        ]
        lease = await client.call(
            "POST",
            f"/review/areas/{avid}/claim",
            expect=200,
            json={"layer": "streets"},
            schema=shapes.LEASE_SCHEMA,
            headers=a,
        )
        assert lease["holder"]["id"] == "val-a"
        await client.problem(
            "POST",
            f"/review/areas/{avid}/claim",
            expect=409,
            code="CONFLICT",
            json={"layer": "streets"},
            headers=testing.validator_headers(settings, "b"),
        )
        page = await client.call(
            "GET",
            f"/review/areas/{avid}/layers/streets/items",
            expect=200,
            schema=shapes.ITEMS_PAGE_SCHEMA,
            headers=a,
        )
        assert page["items"] and page["items"][0]["value"]["key"] == "width_m"

    async def test_review_merge_history_and_library_rollback(self, client: ContractClient) -> None:
        settings = client.settings  # type: ignore[attr-defined]
        collected = await self._collect(client)
        avid = await testing.review_and_approve(client.http, settings, "a")
        again = await client.problem(
            "POST",
            f"/review/areas/{avid}/reviews",
            expect=409,
            code="CONFLICT",
            json={"outcome": "approved"},
            headers=testing.validator_headers(settings, "a"),
        )
        assert "already reviewed" in again["message"]
        merged = await testing.review_and_approve(client.http, settings, "b", avid=avid)
        assert_schema(merged, schema=shapes.REVIEW_OUTCOME_SCHEMA)
        assert merged["merged"] is True and merged["status"] == "merged"
        await client.call(
            "GET",
            f"/review/areas/{avid}/history",
            expect=200,
            schema=shapes.HISTORY_SCHEMA,
            many=True,
            headers=testing.validator_headers(settings, "a"),
        )
        senior = testing.user_headers(settings, ("validator", "senior_validator"))
        key = collected["cells"][0]
        rolled = await client.call(
            "POST",
            f"/library/cells/{key}/rollback",
            expect=200,
            json={"to_version_id": "provisional", "reason": "Re-check"},
            schema=shapes.ROLLBACK_SCHEMA,
            headers=senior,
        )
        assert rolled["current_version_id"] is None and rolled["previous_version_id"]
        await client.problem(
            "POST",
            f"/library/cells/{key}/rollback",
            expect=404,
            code="NOT_FOUND",
            json={"to_version_id": "01J0000000000000000000000Z", "reason": "test"},
            headers=senior,
        )

    async def test_library_rollback(self, client: ContractClient) -> None:
        settings = client.settings  # type: ignore[attr-defined]
        await client.problem(
            "POST",
            "/library/cells/g5:3703:14761/rollback",
            expect=404,
            code="NOT_FOUND",
            json={"to_version_id": "01J0000000000000000000000Z", "reason": "test"},
            headers=testing.user_headers(settings, ("senior_validator",)),
        )

    async def test_settings(self, client: ContractClient) -> None:
        settings = client.settings  # type: ignore[attr-defined]
        admin = testing.user_headers(settings, ("data_admin",))
        body = await client.call(
            "GET", "/settings", expect=200, schema=shapes.SETTINGS_SCHEMA, headers=admin
        )
        assert body["required_reviews"] == 2
        changed = await client.call(
            "PATCH",
            "/settings",
            expect=200,
            json={"required_reviews": 3},
            schema=shapes.SETTINGS_SCHEMA,
            headers=admin,
        )
        assert changed["required_reviews"] == 3
        await client.problem(
            "PATCH",
            "/settings",
            expect=422,
            code="VALIDATION_FAILED",
            json={"required_reviews": 6},
            headers=admin,
        )

    # -- designer status (T048) -------------------------------------------------------------

    async def test_project_data_status(self, client: ContractClient) -> None:
        project = "01J9PR0JECTC0NTRACT0000001"
        empty = await client.call(
            "GET",
            f"/projects/{project}/data-status",
            expect=200,
            schema=shapes.DATA_STATUS_SCHEMA,
        )
        assert empty["status"] == "none"
        accepted = await client.call(
            "POST",
            "/collections",
            expect=202,
            json={"bbox": list(testing.GRID_BBOX), "context_band_m": 0, "project_id": project},
        )
        for _ in range(500):
            state = await client.call(
                "GET", f"/collections/{accepted['collection_id']}", expect=200
            )
            if state["status"] not in ("queued", "running"):
                break
            await asyncio.sleep(0.02)
        status = await client.call(
            "GET",
            f"/projects/{project}/data-status",
            expect=200,
            schema=shapes.DATA_STATUS_SCHEMA,
        )
        assert status["status"] == "provisional" and status["notices"] == []
        await client.call(
            "POST",
            "/usage",
            expect=200,
            json={"project_id": project, "site_id": "site-1", "bbox": list(testing.GRID_BBOX)},
        )
        await client.problem(
            "POST",
            f"/projects/{project}/notices/01J0000000000000000000000Z/seen",
            expect=404,
            code="NOT_FOUND",
        )


class TestDataHubContract(DataHubContract):
    pass
