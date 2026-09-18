"""Shared fixtures for Data Hub tests. No network: Overpass is served from the SYNTHETIC grid
fixture of feature 001 (``services/ingest/tests/fixtures/overpass_grid.json``) and Overture from
``fixtures/overture_buildings.json`` (synthetic, Overture-shaped). Live tests are marked
``network`` and skipped unless ``PINGALA_NETWORK_TESTS=1``.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from pingala_common.config import Settings
from pingala_datahub import testing
from pingala_datahub.app import create_app
from pingala_datahub.db import Database
from pingala_datahub.plan import StageSet, recorded_stage_set


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("PINGALA_NETWORK_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="network test (set PINGALA_NETWORK_TESTS=1 to run)")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def overpass_payload() -> dict[str, Any]:
    return testing.overpass_payload()


@pytest.fixture(scope="session")
def overture_features() -> list[dict[str, Any]]:
    return testing.overture_features()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        pingala_env="test",
        data_root=tmp_path / "data",
        library_dir=tmp_path / "library",  # precedent refresh after merge writes here
        datahub_database_url=f"sqlite:///{(tmp_path / 'datahub.db').as_posix()}",
        dev_auth_secret="test-secret-0123456789-0123456789",
    )


@pytest.fixture
def stages(overpass_payload: dict[str, Any], overture_features: list[dict[str, Any]]) -> StageSet:
    return recorded_stage_set(overpass_payload, overture_features)


@pytest.fixture
def database(settings: Settings) -> Iterator[Database]:
    db = Database(settings.datahub_db_url)
    db.migrate()
    yield db
    db.dispose()


@pytest_asyncio.fixture
async def hub(
    settings: Settings, stages: StageSet, database: Database
) -> AsyncIterator[tuple[Any, httpx.AsyncClient]]:
    app = create_app(settings, stages=stages, database=database, migrate=False)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://datahub.test",
        headers=testing.service_headers(settings),
    ) as client:
        yield app, client
        await app.state.datahub.queue.wait_idle(30)
