"""Shared fixtures for M1 ingest tests. No network: Overpass is replaced by ``httpx.MockTransport``
serving a SYNTHETIC Overpass-format fixture (``fixtures/overpass_grid.json``, not OSM data).

Live tests are marked ``network`` and skipped unless ``PINGALA_NETWORK_TESTS=1``.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from pingala_common.config import Settings
from pingala_common.storage import LocalStorage
from pingala_ingest.adapters import OsmOverpassAdapter, OverpassClient, Tile

FIXTURES = Path(__file__).parent / "fixtures"
GRID_BBOX = "73.805361,18.5187757,73.8081839,18.5215045"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("PINGALA_NETWORK_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="network test (set PINGALA_NETWORK_TESTS=1 to run)")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _fresh_client_state() -> Iterator[None]:
    OverpassClient._last_request_at = None
    yield
    OverpassClient._last_request_at = None


@pytest.fixture(scope="session")
def grid_payload() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / "overpass_grid.json").read_text("utf-8"))
    return data


@pytest.fixture
def grid_tile() -> Tile:
    return Tile.parse("pune-kasba", GRID_BBOX)


class Recorder:
    """Mock Overpass endpoint: serves queued responses (default: the grid fixture)."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.requests: list[httpx.Request] = []
        self.queue: list[httpx.Response] = []
        self.sleeps: list[float] = []
        self.now = 1000.0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.queue:
            return self.queue.pop(0)
        return httpx.Response(200, content=json.dumps(self.payload).encode())

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def clock(self) -> float:
        return self.now

    def client(self, **kw: Any) -> OverpassClient:
        return OverpassClient(
            "https://overpass.test/api/interpreter",
            kw.pop("user_agent", "Pingala-test/0.1 (+tests)"),
            transport=httpx.MockTransport(self.handler),
            sleep=self.sleep,
            clock=self.clock,
            **kw,
        )


@pytest.fixture
def recorder(grid_payload: dict[str, Any]) -> Recorder:
    return Recorder(grid_payload)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        raw_data_root=tmp_path / "raw",
        library_dir=tmp_path / "library",
        reports_dir=tmp_path / "reports",
    )


@pytest.fixture
def make_adapter(recorder: Recorder, settings: Settings) -> Callable[..., OsmOverpassAdapter]:
    def make(refresh: bool = False, max_request_km2: float = 1.0) -> OsmOverpassAdapter:
        return OsmOverpassAdapter(
            LocalStorage(settings.raw_data_root),
            recorder.client(),
            max_request_km2=max_request_km2,
            refresh=refresh,
        )

    return make
