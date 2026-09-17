from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio
from pingala_gateway.testing import GatewayHarness


@pytest_asyncio.fixture
async def gateway(tmp_path: Path) -> AsyncIterator[GatewayHarness]:
    harness = await GatewayHarness.start(tmp_path)
    try:
        yield harness
    finally:
        await harness.aclose()
