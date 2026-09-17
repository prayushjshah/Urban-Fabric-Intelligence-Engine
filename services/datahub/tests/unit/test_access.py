"""T030 (Data Hub side): people without the capability, or from another organisation, get the same
404-style Problem as an unknown page and no queue data (spec US2 scenario 5, FR-030)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from pingala_common.config import Settings
from pingala_datahub.testing import collect, user_headers

pytestmark = pytest.mark.asyncio

HIDDEN = "We couldn't find what you were looking for. Check the link and try again."


async def test_validation_routes_are_hidden_without_capability(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    _, client = hub
    await collect(client)
    ok = user_headers(settings, ("validator",), user_id="val-a")
    avid = (await client.get("/review/queue", headers=ok)).json()["areas"][0]["area_version_id"]

    designer = user_headers(settings, (), user_id="designer")
    admin_only = user_headers(settings, ("data_admin",), user_id="admin")
    other_org = user_headers(settings, ("validator", "senior_validator"), org_id="org-b")
    calls = [
        ("GET", "/review/queue", None),
        ("GET", f"/review/areas/{avid}", None),
        ("POST", f"/review/areas/{avid}/claim", {"layer": "streets"}),
        ("GET", f"/review/areas/{avid}/layers/streets/items", None),
        ("GET", f"/review/areas/{avid}/layers/streets/geojson", None),
        (
            "POST",
            f"/review/areas/{avid}/actions",
            {"layer": "streets", "item_ids": ["x"], "action": "accept"},
        ),
        ("POST", f"/review/areas/{avid}/layers/streets/complete", None),
        ("POST", f"/review/areas/{avid}/reviews", {"outcome": "approved"}),
        ("GET", f"/review/areas/{avid}/history", None),
        ("GET", f"/review/areas/{avid}/imagery", None),
    ]
    for headers in (designer, admin_only):
        for method, path, body in calls:
            response = await client.request(method, path, json=body, headers=headers)
            assert response.status_code == 404, (method, path, response.text)
            assert response.json()["message"] == HIDDEN
            assert "areas" not in response.json()
    # another organisation's validators see an empty queue and nothing about the area
    queue = (await client.get("/review/queue", headers=other_org)).json()
    assert queue == {"areas": []}
    for method, path, body in calls[1:]:
        response = await client.request(method, path, json=body, headers=other_org)
        assert response.status_code == 404, (method, path)


async def test_rollback_settings_and_queue_need_their_capabilities(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    _, client = hub
    collected = await collect(client)
    cell = collected["cells"][0]
    validator = user_headers(settings, ("validator",))
    rollback = await client.post(
        f"/library/cells/{cell}/rollback",
        json={"to_version_id": "provisional", "reason": "x"},
        headers=validator,
    )
    assert rollback.status_code == 404
    for method, path in (("GET", "/settings"), ("PATCH", "/settings"), ("GET", "/queue")):
        response = await client.request(method, path, json={}, headers=validator)
        assert response.status_code == 404, path
    senior_elsewhere = user_headers(settings, ("senior_validator",), org_id="org-b")
    response = await client.post(
        f"/library/cells/{cell}/rollback",
        json={"to_version_id": "provisional", "reason": "x"},
        headers=senior_elsewhere,
    )
    assert response.status_code == 404
