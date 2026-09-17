"""Test harness for the gateway: an in-process app on SQLite + all mocks, dev-token clients and
the reference happy-path journey (brief → site → confirm → constraints → intent → edit → confirm
→ generate → variant → export)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from pingala_common.config import Settings
from pingala_common.testing.contract import ContractClient

from pingala_gateway.app import create_app
from pingala_gateway.auth.tokens import issue_dev_token

X0, Y0 = 373_000.0, 2_046_000.0


def rect(w: float, h: float) -> dict[str, Any]:
    ring = [[X0, Y0], [X0 + w, Y0], [X0 + w, Y0 + h], [X0, Y0 + h], [X0, Y0]]
    return {"type": "Polygon", "coordinates": [ring]}


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "pingala_env": "test",
        "pingala_mocks": "all",
        "dev_auth": True,
        "database_url": f"sqlite+aiosqlite:///{(tmp_path / 'gateway.db').as_posix()}",
        "storage_root": tmp_path / "objects",
        "mock_stage_delay_s": 0.0,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


class GatewayHarness:
    def __init__(self, app: FastAPI, settings: Settings) -> None:
        self.app = app
        self.settings = settings
        self._clients: list[httpx.AsyncClient] = []

    @classmethod
    async def start(cls, tmp_path: Path, **overrides: Any) -> GatewayHarness:
        settings = make_settings(tmp_path, **overrides)
        app = create_app(settings)
        await app.state.gateway.db.create_all()
        return cls(app, settings)

    def token(
        self,
        email: str,
        org: str = "Studio A",
        role: str = "owner",
        capabilities: tuple[str, ...] = (),
    ) -> str:
        return issue_dev_token(
            self.settings, email=email, org=org, role=role, capabilities=capabilities
        )

    def client(
        self,
        email: str | None = None,
        org: str = "Studio A",
        role: str = "owner",
        capabilities: tuple[str, ...] = (),
    ) -> ContractClient:
        headers = (
            {"authorization": f"Bearer {self.token(email, org, role, capabilities)}"}
            if email
            else {}
        )
        http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False),
            base_url="http://gateway.test",
            headers=headers,
        )
        self._clients.append(http)
        return ContractClient(http)

    async def aclose(self) -> None:
        for http in self._clients:
            await http.aclose()
        state = self.app.state.gateway
        await state.modules.aclose()
        await state.db.dispose()


async def wait_job(client: ContractClient, job_id: str, timeout_s: float = 10.0) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + timeout_s
    while True:
        job: dict[str, Any] = await client.call("GET", f"/v1/jobs/{job_id}", expect=200)
        if job["status"] in ("succeeded", "failed", "cancelled"):
            return job
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"job {job_id} did not finish: {job}")
        await asyncio.sleep(0.01)


async def run_journey(
    client: ContractClient,
    *,
    height_limit_m: float | None = None,
    allow_violations: bool = False,
) -> dict[str, Any]:
    """Drive the full Gate 0 journey on mocks and return every created object."""
    world: dict[str, Any] = {}
    world["project"] = await client.call(
        "POST", "/v1/projects", expect=201, json={"name": "Kasba Peth infill"}
    )
    pid = world["project"]["id"]
    world["brief"] = await client.call(
        "POST",
        f"/v1/projects/{pid}/briefs",
        expect=201,
        json={"text": "A walkable, medieval-feeling neighbourhood with small squares and shops."},
    )
    site = await client.call(
        "POST",
        f"/v1/projects/{pid}/sites",
        expect=201,
        ups="SiteContext",
        json={"geometry": rect(400, 300)},
    )
    await client.call("POST", f"/v1/sites/{site['id']}/confirm", expect=200, ups="SiteContext")
    limits = {"height_max_m": height_limit_m} if height_limit_m is not None else None
    constraints: dict[str, Any] = {
        "code_pack": "dcpr",
        "zone": "residential",
        "inputs": {"area_type": "suburbs", "road_width_m": 18},
    }
    if limits:
        constraints["user_limits"] = limits
    world["site"] = await client.call(
        "POST",
        f"/v1/sites/{site['id']}/constraints",
        expect=200,
        ups="SiteContext",
        json=constraints,
    )
    intent = await client.call(
        "POST",
        "/v1/intents",
        expect=201,
        ups="DesignIntent",
        json={"brief_id": world["brief"]["id"], "site_id": site["id"]},
    )
    world["first_intent"] = intent
    child = await client.call(
        "POST",
        f"/v1/intents/{intent['id']}/edits",
        expect=201,
        ups="DesignIntent",
        json={"text": "more green space"},
    )
    world["intent"] = await client.call(
        "POST", f"/v1/intents/{child['id']}/confirm", expect=200, ups="DesignIntent"
    )
    job = await client.call(
        "POST",
        "/v1/generations",
        expect=202,
        json={"intent_id": child["id"], "n_variants": 2, "seed": 42},
    )
    world["generation_job"] = await wait_job(client, job["id"])
    variant_id = world["generation_job"]["result_ids"][0]
    world["variant"] = await client.call(
        "GET", f"/v1/variants/{variant_id}", expect=200, ups="DesignVariant"
    )
    if world["variant"]["constraint_report"]["passed"] or allow_violations:
        export_job = await client.call(
            "POST",
            f"/v1/variants/{variant_id}/exports",
            expect=202,
            json={"formats": ["geojson", "3dm"], "allow_violations": allow_violations},
        )
        world["export_job"] = await wait_job(client, export_job["id"])
        world["export"] = await client.call(
            "GET",
            f"/v1/exports/{world['export_job']['result_ids'][0]}",
            expect=200,
            ups="ExportBundle",
        )
    return world
