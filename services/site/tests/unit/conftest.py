from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest
import pytest_asyncio
from pingala_common.testing.contract import ContractClient, contract_client
from pingala_site.app import create_app
from pyproj import Transformer

#: Andheri (Mumbai Suburbs), UTM 43N metres.
MUMBAI_X, MUMBAI_Y = 283_000.0, 2_116_000.0
#: Kasba Peth (Pune), UTM 43N metres — the canonical fixture origin.
PUNE_X, PUNE_Y = 373_000.0, 2_046_000.0


def rect(
    w: float, h: float, x0: float = PUNE_X, y0: float = PUNE_Y, *, closed: bool = True
) -> dict[str, Any]:
    ring = [[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]]
    if closed:
        ring.append([x0, y0])
    return {"type": "Polygon", "coordinates": [ring]}


def to_lonlat(geometry: dict[str, Any], crs: str = "EPSG:32643") -> dict[str, Any]:
    t = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    rings = [[list(t.transform(x, y)) for x, y in ring] for ring in geometry["coordinates"]]
    return {"type": "Polygon", "coordinates": rings}


@pytest.fixture
def make_rect() -> Callable[..., dict[str, Any]]:
    return rect


@pytest.fixture
def lonlat() -> Callable[..., dict[str, Any]]:
    return to_lonlat


@pytest.fixture
def confirm() -> Callable[..., Any]:
    return confirmed_site


@pytest_asyncio.fixture
async def client() -> AsyncIterator[ContractClient]:
    async with contract_client(create_app()) as c:
        yield c


async def confirmed_site(client: ContractClient, geometry: dict[str, Any], **extra: Any) -> dict:
    site = await client.call(
        "POST", "/sites", expect=201, ups="SiteContext", json={"geometry": geometry, **extra}
    )
    await client.call("POST", f"/sites/{site['id']}/confirm", expect=200, json={})
    return dict(site)
