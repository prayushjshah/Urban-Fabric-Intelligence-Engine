"""Test helpers shared by Data Hub tests and callers' tests (signed headers, recorded fixtures)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pingala_common.config import Settings

from pingala_datahub.actor import Actor, sign_actor

REPO = Path(__file__).resolve().parents[4]
OVERPASS_FIXTURE = REPO / "services" / "ingest" / "tests" / "fixtures" / "overpass_grid.json"
OVERTURE_FIXTURE = REPO / "services" / "datahub" / "tests" / "fixtures" / "overture_buildings.json"
#: Bbox of the synthetic Overpass grid (Pune coordinates; the data is synthetic, not OSM data).
GRID_BBOX = (73.805361, 18.5187757, 73.8081839, 18.5215045)
ORG = "org-studio-a"


def overpass_payload() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(OVERPASS_FIXTURE.read_text("utf-8"))
    return data


def overture_features() -> list[dict[str, Any]]:
    features: list[dict[str, Any]] = json.loads(OVERTURE_FIXTURE.read_text("utf-8"))["features"]
    return features


def service_headers(settings: Settings, org_id: str = ORG, service: str = "site") -> dict[str, str]:
    actor = Actor(kind="service", id=f"service:{service}", org_id=org_id, service=service)
    return sign_actor(actor, settings.service_secret())


def user_headers(
    settings: Settings,
    capabilities: tuple[str, ...] = (),
    org_id: str = ORG,
    user_id: str = "user-1",
    name: str | None = None,
) -> dict[str, str]:
    actor = Actor(
        kind="user", id=user_id, org_id=org_id, capabilities=frozenset(capabilities), name=name
    )
    return sign_actor(actor, settings.service_secret())


async def collect(
    client: Any, bbox: tuple[float, float, float, float] = GRID_BBOX, **extra: Any
) -> dict[str, Any]:
    """POST /collections and wait until it finishes (recorded stages in tests)."""
    import asyncio

    accepted = await client.post(
        "/collections", json={"bbox": list(bbox), "context_band_m": 0, **extra}
    )
    assert accepted.status_code == 202, accepted.text
    body: dict[str, Any] = accepted.json()
    for _ in range(1500):
        state = (await client.get(f"/collections/{body['collection_id']}")).json()
        if state["status"] not in ("queued", "running"):
            return {**body, "final": state}
        await asyncio.sleep(0.02)
    raise AssertionError("collection did not finish")


REVIEW_LAYERS = ("streets", "buildings", "land_use", "code")
VALIDATOR_NAMES = {"a": "Anil Joshi", "b": "Farah Shaikh", "c": "Leela Menon", "d": "Vikram Patil"}


def validator_headers(
    settings: Settings, who: str = "a", *extra: str, org_id: str = ORG
) -> dict[str, str]:
    """Signed headers for validator ``val-<who>`` (with a display name)."""
    return user_headers(
        settings,
        ("validator", *extra),
        user_id=f"val-{who}",
        org_id=org_id,
        name=VALIDATOR_NAMES.get(who, who),
    )


async def review_and_approve(
    client: Any,
    settings: Settings,
    who: str,
    *,
    avid: str | None = None,
    outcome: str = "approved",
    notes: str | None = None,
    before_complete: Any = None,
    org_id: str = ORG,
    limit: int = 2000,
) -> Any:
    """Act as a validator in the validation window: open each layer, accept the flagged items that
    block it (after ``before_complete(layer)`` had its say), mark it reviewed, then submit.

    Returns the review outcome body; with ``avid=None`` the most urgent queued area is used and
    its id returned instead."""
    headers = validator_headers(settings, who, org_id=org_id)
    queue_pick = avid is None
    if avid is None:
        queue = (await client.get("/review/queue", headers=headers)).json()
        avid = str(queue["areas"][0]["area_version_id"])
    for layer in REVIEW_LAYERS:
        claimed = await client.post(
            f"/review/areas/{avid}/claim", json={"layer": layer}, headers=headers
        )
        assert claimed.status_code == 200, claimed.text
        if before_complete is not None:
            await before_complete(layer, avid, headers)
        page = (
            await client.get(
                f"/review/areas/{avid}/layers/{layer}/items",
                params={"limit": limit},
                headers=headers,
            )
        ).json()
        todo = [
            i["id"]
            for i in page["items"]
            if i["resolution"] is None
            and any(f["severity"] in ("warn", "high") for f in i["flags"])
        ]
        if todo:
            acted = await client.post(
                f"/review/areas/{avid}/actions",
                json={"layer": layer, "item_ids": todo, "action": "accept"},
                headers=headers,
            )
            assert acted.status_code == 200, acted.text
        done = await client.post(f"/review/areas/{avid}/layers/{layer}/complete", headers=headers)
        assert done.status_code == 200, done.text
    body = {"outcome": outcome, **({"notes": notes} if notes else {})}
    response = await client.post(f"/review/areas/{avid}/reviews", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return avid if queue_pick else response.json()
