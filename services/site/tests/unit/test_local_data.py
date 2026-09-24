"""T024: the site service fills ``SiteContext.local_data`` from the Data Hub (recorded fixtures).

A site placed on the map in an area without local data starts collection on confirm, reads as
collecting, then provisional with cell versions, adjacent roads (widths feed the code pack) and
neighbours. Designer roads win; constrained sites are never changed silently; an unreachable Data
Hub gives ``unavailable`` with a plain notice.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from pingala_common.config import Settings
from pingala_common.testing.contract import ContractClient, contract_client
from pingala_datahub import testing as hub_testing
from pingala_datahub.app import create_app as create_hub
from pingala_datahub.plan import recorded_stage_set
from pingala_schema import iter_errors
from pingala_site.app import create_app
from pingala_site.localdata import DataHubClient, LocalDataService

pytestmark = pytest.mark.asyncio

#: About 0.6 ha between the synthetic grid's streets (Pune coordinates, synthetic data).
SITE = {
    "type": "Polygon",
    "coordinates": [
        [
            [73.8059, 18.5193],
            [73.8066, 18.5193],
            [73.8066, 18.52],
            [73.8059, 18.52],
            [73.8059, 18.5193],
        ]
    ],
}


@pytest_asyncio.fixture
async def site_and_hub(tmp_path: Path) -> AsyncIterator[tuple[ContractClient, Any]]:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        pingala_env="test",
        data_root=tmp_path / "data",
        datahub_database_url=f"sqlite:///{(tmp_path / 'hub.db').as_posix()}",
    )
    hub = create_hub(
        settings,
        stages=recorded_stage_set(hub_testing.overpass_payload(), hub_testing.overture_features()),
    )
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=hub), base_url="http://hub.test")
    service = LocalDataService(DataHubClient(http, settings.service_secret()))
    async with contract_client(create_app(local_data=service)) as client:
        yield client, hub
        await hub.state.datahub.queue.wait_idle(30)
    await http.aclose()


async def _site(client: ContractClient, **extra: Any) -> dict[str, Any]:
    site: dict[str, Any] = await client.call(
        "POST", "/sites", expect=201, ups="SiteContext", json={"geometry": SITE}
    )
    confirmed: dict[str, Any] = await client.call(
        "POST", f"/sites/{site['id']}/confirm", expect=200, ups="SiteContext", json=extra or None
    )
    return confirmed


async def _until_ready(client: ContractClient, hub: Any, site_id: str) -> dict[str, Any]:
    await hub.state.datahub.queue.wait_idle(30)
    for _ in range(100):
        body: dict[str, Any] = await client.call(
            "GET", f"/sites/{site_id}", expect=200, ups="SiteContext"
        )
        if body["local_data"]["status"] != "collecting":
            return body
        await asyncio.sleep(0.02)
    raise AssertionError("local data never became ready")


async def test_confirm_starts_collection_then_fills_local_data(
    site_and_hub: tuple[ContractClient, Any],
) -> None:
    client, hub = site_and_hub
    confirmed = await _site(client)
    local = confirmed["local_data"]
    assert local["status"] == "collecting" and local["notice"].startswith("Getting local data")
    assert confirmed["context"]["adjacent_roads"] == []

    ready = await _until_ready(client, hub, confirmed["id"])
    local = ready["local_data"]
    assert local["status"] == "provisional"
    # the notice matches the owner attestation: validated for use, and what it is not
    assert "validated for use" in local["notice"]
    assert "two-person review" in local["notice"]
    assert "not yet been checked" not in local["notice"]
    assert local["cells"]
    assert all(c["version_id"].startswith("provisional:") for c in local["cells"])
    assert {entry["layer"] for entry in local["layers"]} == {"streets", "buildings", "land_use"}

    roads = ready["context"]["adjacent_roads"]
    assert 2 <= len(roads) <= 8
    assert any(r.get("name") == "Width Lane" for r in roads)
    assert all(r["geometry"]["coordinates"][0][0] > 1000 for r in roads)  # site CRS metres
    assert ready["context"]["neighbours"], "neighbouring footprints come from local data"

    check = await client.call("GET", f"/sites/{ready['id']}/code-check?code_pack=dcpr", expect=200)
    widest = max(r["width_m"] for r in roads)
    assert check["inputs_used"].get("road_width_m") in (None, widest)


async def test_context_streets_are_filled_for_the_kernel(
    site_and_hub: tuple[ContractClient, Any],
) -> None:
    """RFC-0012 (UPS 1.4.0): the surrounding streets reach the kernel as ``context.streets``:
    outside the site, inside the 300 m band, with class, width, source and data version."""
    from pingala_site.localdata import CONTEXT_BAND_M
    from shapely.geometry import shape

    client, hub = site_and_hub
    confirmed = await _site(client)
    assert "streets" not in confirmed["context"]
    ready = await _until_ready(client, hub, confirmed["id"])
    streets = ready["context"]["streets"]
    assert len(streets) >= 4
    boundary = shape(ready["boundary"])
    band = boundary.buffer(CONTEXT_BAND_M + 1.0)
    pinned = {c["version_id"] for c in ready["local_data"]["cells"]}
    for s in streets:
        line = shape(s["geometry"])
        assert line.geom_type == "LineString"
        assert line.intersection(boundary).length < 0.01, "context streets stay outside the site"
        assert band.contains(line)
        assert s["class"] in {"arterial", "collector", "local", "lane", "pedestrian"}
        assert s["width_m"] > 0 and s["source"] == "osm_overpass"
        assert s["version_id"] in pinned
    # the ends of the synthetic grid's streets touch the site: the kernel sees them as stubs
    assert any(shape(s["geometry"]).distance(boundary) < 1.0 for s in streets)
    assert not list(iter_errors("SiteContext", ready))
    again = await client.call("GET", f"/sites/{ready['id']}", expect=200, ups="SiteContext")
    assert again["context"]["streets"] == streets  # deterministic


async def test_designer_roads_win(site_and_hub: tuple[ContractClient, Any]) -> None:
    client, hub = site_and_hub
    own = {"adjustments": {"adjacent_roads": [{"width_m": 30, "side": "south"}]}}
    confirmed = await _site(client, **own)
    ready = await _until_ready(client, hub, confirmed["id"])
    assert [r["width_m"] for r in ready["context"]["adjacent_roads"]] == [30]
    assert ready["local_data"]["status"] == "provisional"
    assert ready["context"]["streets"], "context streets are filled even with designer roads"


async def test_constrained_site_is_not_changed_silently(
    site_and_hub: tuple[ContractClient, Any],
) -> None:
    client, hub = site_and_hub
    confirmed = await _site(client)
    constrained = await client.call(
        "POST",
        f"/sites/{confirmed['id']}/constraints",
        expect=200,
        ups="SiteContext",
        json={"code_pack": "generic", "user_limits": {"fsi_max": 2.0}},
    )
    assert constrained["status"] == "constrained"
    ready = await _until_ready(client, hub, confirmed["id"])
    assert ready["local_data"]["status"] == "provisional"  # status is still reported
    assert ready["context"]["adjacent_roads"] == []  # but the constrained context stays as it was
    assert "streets" not in ready["context"]
    assert ready["hard_constraints"] == constrained["hard_constraints"]


async def test_zone_comes_from_the_mapped_land_use(
    site_and_hub: tuple[ContractClient, Any],
) -> None:
    """W2a (RFC-0015): the DCPR zone is suggested from the land use mapped around the site and
    applied when the designer gives none, with where it came from; every zone rule is checked."""
    client, hub = site_and_hub
    ready = await _until_ready(client, hub, (await _site(client))["id"])
    # (the synthetic grid is in Pune, where DCPR is not suggested: the pack is chosen here)
    check = await client.call("GET", f"/sites/{ready['id']}/code-check?code_pack=dcpr", expect=200)
    assert "zone" not in {m["name"] for m in check["missing_inputs"]}
    site = await client.call(
        "POST",
        f"/sites/{ready['id']}/constraints",
        expect=200,
        ups="SiteContext",
        json={
            "code_pack": "dcpr",
            "inputs": {"area_type": "suburbs"},
            "brief_uses": ["commercial"],
        },
    )
    basis = site["code_pack"]["zone_basis"]
    assert site["code_pack"]["zone"] == "residential" and basis["source"] == "data"
    assert basis["shares"]["residential"] == 1.0 and "osm_overpass" in basis["datasets"]
    assert "brief's uses point to commercial" in basis["note"]
    # the designer's choice wins and says so
    chosen = await client.call(
        "POST",
        f"/sites/{ready['id']}/constraints",
        expect=200,
        ups="SiteContext",
        json={"code_pack": "dcpr", "zone": "commercial", "inputs": {"area_type": "suburbs"}},
    )
    assert chosen["code_pack"]["zone_basis"]["source"] == "user"


async def test_existing_data_is_used_without_new_collection(
    site_and_hub: tuple[ContractClient, Any],
) -> None:
    client, hub = site_and_hub
    first = await _site(client)
    await _until_ready(client, hub, first["id"])
    second = await _site(client)
    assert second["local_data"]["status"] == "provisional"
    assert second["context"]["adjacent_roads"]


async def test_unreachable_data_hub_is_plainly_unavailable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(refuse), base_url="http://hub.test")
    service = LocalDataService(DataHubClient(http, "secret"))
    async with contract_client(create_app(local_data=service)) as client:
        confirmed = await _site(client)
    await http.aclose()
    local = confirmed["local_data"]
    assert local["status"] == "unavailable" and "still design" in local["notice"]
    assert not list(iter_errors("SiteContext", confirmed))


async def test_without_data_hub_nothing_changes() -> None:
    async with contract_client(create_app(local_data=LocalDataService(None))) as client:
        confirmed = await _site(client)
    assert "local_data" not in confirmed


async def test_collection_belongs_to_the_projects_organisation(
    site_and_hub: tuple[ContractClient, Any],
) -> None:
    """The gateway passes the project's organisation through, so that organisation's validators
    see the collected area and the designer's project is registered for notices."""
    client, hub = site_and_hub
    project = "01J9PR0JECTS1TE0RG00000001"
    site: dict[str, Any] = await client.call(
        "POST",
        "/sites",
        expect=201,
        ups="SiteContext",
        json={"geometry": SITE, "project_id": project, "org_id": "org-studio-a"},
    )
    await client.call("POST", f"/sites/{site['id']}/confirm", expect=200, ups="SiteContext")
    await _until_ready(client, hub, site["id"])
    constrained = await client.call(
        "POST",
        f"/sites/{site['id']}/constraints",
        expect=200,
        json={"code_pack": "dcpr", "zone": "residential", "inputs": {"area_type": "suburbs"}},
    )
    assert constrained["status"] == "constrained"

    settings = hub.state.datahub.settings
    transport = httpx.ASGITransport(app=hub)
    async with httpx.AsyncClient(transport=transport, base_url="http://hub.test") as direct:
        mine = await direct.get(
            "/review/queue", headers=hub_testing.validator_headers(settings, "a")
        )
        assert [a["projects_waiting"] for a in mine.json()["areas"]] == [1]
        other = await direct.get(
            "/review/queue",
            headers=hub_testing.user_headers(settings, ("validator",), org_id="pingala-site"),
        )
        assert other.json() == {"areas": []}
        status = await direct.get(
            f"/projects/{project}/data-status", headers=hub_testing.service_headers(settings)
        )
        assert status.json()["status"] == "provisional"

    from pingala_datahub.models import HubState

    with hub.state.datahub.db.session() as s:
        usage = s.get(HubState, f"usage:org-studio-a:{project}")
        assert usage is not None
        assert usage.value["site_id"] == site["id"] and usage.value["code_pack"] == "dcpr"
        assert usage.value["inputs"]["area_type"] == "suburbs"
        assert usage.value["inputs"]["zone"] == "residential"
