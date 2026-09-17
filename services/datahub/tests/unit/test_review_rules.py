"""T029: review rules through the Data Hub routes (recorded OSM + Overture fixtures, no network).

Leases (one holder per layer, 15-minute expiry, renew), actions need the lease, flagged items first
with value / evidence shapes, corrections recorded with before/after and as training examples,
layers complete only when warn/high flags are decided, a first review needs every layer.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import httpx
import pytest
from pingala_common.config import Settings
from pingala_datahub.models import AreaVersion, AuditEntry, QualityFlag, TrainingExample, utcnow
from pingala_datahub.testing import collect, user_headers
from sqlalchemy import select

pytestmark = pytest.mark.asyncio

LAYERS = ("streets", "buildings", "land_use", "code")


def validator(settings: Settings, who: str = "a", *caps: str) -> dict[str, str]:
    names = {"a": "Anil Joshi", "b": "Farah Shaikh", "c": "Leela Menon"}
    return user_headers(
        settings, ("validator", *caps), user_id=f"val-{who}", name=names.get(who, who)
    )


async def area_id(client: httpx.AsyncClient, settings: Settings) -> str:
    queue = (await client.get("/review/queue", headers=validator(settings))).json()
    assert queue["areas"], queue
    return str(queue["areas"][0]["area_version_id"])


async def items(
    client: httpx.AsyncClient, settings: Settings, avid: str, layer: str, who: str = "a"
) -> list[dict[str, Any]]:
    response = await client.get(
        f"/review/areas/{avid}/layers/{layer}/items", headers=validator(settings, who)
    )
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


async def decide_blocking(
    client: httpx.AsyncClient, settings: Settings, avid: str, layer: str, who: str = "a"
) -> None:
    """Accept every item with a warn/high flag that has no decision yet."""
    todo = [
        i["id"]
        for i in await items(client, settings, avid, layer, who)
        if i["resolution"] is None and any(f["severity"] in ("warn", "high") for f in i["flags"])
    ]
    if todo:
        response = await client.post(
            f"/review/areas/{avid}/actions",
            json={"layer": layer, "item_ids": todo, "action": "accept"},
            headers=validator(settings, who),
        )
        assert response.status_code == 200, response.text


async def review_all_layers(
    client: httpx.AsyncClient, settings: Settings, avid: str, who: str = "a"
) -> None:
    for layer in LAYERS:
        claimed = await client.post(
            f"/review/areas/{avid}/claim", json={"layer": layer}, headers=validator(settings, who)
        )
        assert claimed.status_code == 200, claimed.text
        await decide_blocking(client, settings, avid, layer, who)
        done = await client.post(
            f"/review/areas/{avid}/layers/{layer}/complete", headers=validator(settings, who)
        )
        assert done.status_code == 200, done.text


async def test_queue_row_and_area_detail_shapes(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    _, client = hub
    await collect(client)
    queue = (await client.get("/review/queue", headers=validator(settings))).json()
    row = queue["areas"][0]
    assert set(row) >= {
        "area_version_id",
        "area_id",
        "name",
        "status",
        "flags_by_layer",
        "flags_total",
        "projects_waiting",
        "reviews_done",
        "reviews_required",
        "reviewers",
        "max_reviewers",
        "mine",
        "can_review",
        "created_at",
    }
    assert row["status"] == "awaiting_first_review" and row["can_review"] is True
    assert set(row["flags_by_layer"]) == set(LAYERS)
    assert row["reviews_required"] == 2 and row["max_reviewers"] == 5

    detail = (
        await client.get(f"/review/areas/{row['area_version_id']}", headers=validator(settings))
    ).json()
    assert detail["my_role"] == "first_review"
    assert [layer["layer"] for layer in detail["layers"]] == list(LAYERS)
    assert detail["layers"][0]["label"] == "Streets" and detail["layers"][0]["items"] > 0
    assert detail["boundary"]["type"] == "Polygon" and len(detail["bbox"]) == 4


async def test_leases_one_holder_expiry_and_renewal(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    app, client = hub
    await collect(client)
    avid = await area_id(client, settings)
    first = await client.post(
        f"/review/areas/{avid}/claim", json={"layer": "streets"}, headers=validator(settings, "a")
    )
    assert first.status_code == 200, first.text
    lease = first.json()
    assert lease["holder"] == {"id": "val-a", "name": "Anil Joshi"}

    taken = await client.post(
        f"/review/areas/{avid}/claim", json={"layer": "streets"}, headers=validator(settings, "b")
    )
    assert taken.status_code == 409
    assert "Anil Joshi is reviewing Streets" in taken.json()["message"]

    # other layers are free for B
    other = await client.post(
        f"/review/areas/{avid}/claim", json={"layer": "buildings"}, headers=validator(settings, "b")
    )
    assert other.status_code == 200

    renewed = await client.post(
        f"/review/areas/{avid}/claim", json={"layer": "streets"}, headers=validator(settings, "a")
    )
    assert renewed.status_code == 200 and renewed.json()["expires_at"] >= lease["expires_at"]

    detail = (await client.get(f"/review/areas/{avid}", headers=validator(settings, "b"))).json()
    streets = next(layer for layer in detail["layers"] if layer["layer"] == "streets")
    assert streets["lease_holder"]["name"] == "Anil Joshi"

    # 15 minutes later the lease has expired: B may take the layer
    with app.state.datahub.db.session() as s:
        version = s.get(AreaVersion, avid)
        assert version is not None
        layers = [dict(e) for e in version.layers]
        for entry in layers:
            if entry["layer"] == "streets":
                entry["lease_expires_at"] = (utcnow() - timedelta(seconds=1)).isoformat()
        version.layers = layers
    expired = await client.post(
        f"/review/areas/{avid}/claim", json={"layer": "streets"}, headers=validator(settings, "b")
    )
    assert expired.status_code == 200, expired.text

    released = await client.delete(
        f"/review/areas/{avid}/claim/streets", headers=validator(settings, "b")
    )
    assert released.json() == {"layer": "streets", "released": True}


async def test_actions_need_the_lease(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    _, client = hub
    await collect(client)
    avid = await area_id(client, settings)
    street = (await items(client, settings, avid, "streets"))[0]
    body = {"layer": "streets", "item_ids": [street["id"]], "action": "accept"}
    no_lease = await client.post(
        f"/review/areas/{avid}/actions", json=body, headers=validator(settings, "a")
    )
    assert no_lease.status_code == 409 and "Open Streets" in no_lease.json()["message"]
    await client.post(
        f"/review/areas/{avid}/claim", json={"layer": "streets"}, headers=validator(settings, "a")
    )
    other = await client.post(
        f"/review/areas/{avid}/actions", json=body, headers=validator(settings, "b")
    )
    assert other.status_code == 409 and "Anil Joshi" in other.json()["message"]


async def test_items_flagged_first_with_value_and_evidence(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    _, client = hub
    await collect(client)
    avid = await area_id(client, settings)
    streets = await items(client, settings, avid, "streets")
    ranks = [
        0
        if not i["flags"]
        else min({"high": 0, "warn": 1, "info": 2}[f["severity"]] for f in i["flags"]) - 3
        for i in streets
    ]
    assert ranks == sorted(ranks), "flagged items must come first (high, warn, info, rest)"
    street = streets[0]
    assert street["value"]["key"] == "width_m" and street["value"]["unit"] == "m"
    assert isinstance(street["value"]["value"], float)
    assert street["evidence"]["sources"][0]["source"] == "OpenStreetMap"
    assert street["evidence"]["sources"][0]["licence"] == "ODbL-1.0"
    assert street["evidence"]["photos"] == []
    assert street["geometry"]["type"] == "LineString" and street["resolution"] is None
    refs = [i["external_ref"] for i in streets]
    assert len(refs) == len(set(refs)), "a feature stored in two cells is one review item"

    buildings = await items(client, settings, avid, "buildings")
    assert buildings[0]["value"]["key"] == "floors" and buildings[0]["value"]["unit"] == "floors"
    outlier = next(b for b in buildings if any(f["kind"] == "outlier" for f in b["flags"]))
    assert any(
        c["source"] == "Plausible building heights"
        for c in outlier["evidence"]["conflicting_values"]
    )

    land = await items(client, settings, avid, "land_use")
    assert land and land[0]["value"]["key"] == "zone" and "options" in land[0]["value"]

    code = await items(client, settings, avid, "code")
    assert [c["value"]["key"] for c in code] == ["code_pack", "area_type"]
    assert "UDCPR 2020" in code[0]["value"]["options"]  # Pune fixture coordinates: Maharashtra
    assert code[0]["value"]["value"] == "UDCPR 2020"


async def test_correction_is_recorded_and_becomes_training_data(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    app, client = hub
    collected = await collect(client)
    avid = await area_id(client, settings)
    await client.post(
        f"/review/areas/{avid}/claim", json={"layer": "streets"}, headers=validator(settings)
    )
    street = next(
        i for i in await items(client, settings, avid, "streets") if i["label"] == "Width Lane"
    )
    before = street["value"]["value"]
    response = await client.post(
        f"/review/areas/{avid}/actions",
        json={
            "layer": "streets",
            "item_ids": [street["id"]],
            "action": "correct",
            "after": {"width_m": 12},
            "reason": "Measured between compound walls",
        },
        headers=validator(settings),
    )
    assert response.status_code == 200, response.text
    action = response.json()
    assert action["before"]["width_m"] == before and action["after"]["width_m"] == 12
    assert action["training_example_id"]

    corrected = next(
        i for i in await items(client, settings, avid, "streets") if i["id"] == street["id"]
    )
    assert corrected["value"]["value"] == 12 and corrected["value"]["estimated"] is False
    assert corrected["resolution"]["action"] == "correct"
    assert corrected["resolution"]["by"]["name"] == "Anil Joshi"
    assert corrected["resolution"]["reason"] == "Measured between compound walls"

    bad = await client.post(
        f"/review/areas/{avid}/actions",
        json={
            "layer": "streets",
            "item_ids": [street["id"]],
            "action": "correct",
            "after": {"width_m": 500},
        },
        headers=validator(settings),
    )
    assert bad.status_code == 422 and "1 to 120" in bad.json()["message"]

    with app.state.datahub.db.session() as s:
        example = s.execute(select(TrainingExample)).scalars().one()
        assert example.task == "street_width" and example.label == {"width_m": 12.0}
        assert example.previous_estimate["width_m"] == before
        assert example.features["class"] == "residential" and example.validator_id == "val-a"
        entry = s.execute(select(AuditEntry).where(AuditEntry.action == "correct")).scalars().one()
        assert entry.actor_id == "val-a" and entry.reason == "Measured between compound walls"
        assert entry.before["width_m"] == before and entry.after["width_m"] == 12
        open_flags = s.execute(
            select(QualityFlag).where(
                QualityFlag.item_id.in_(action["item_ids"]),
                QualityFlag.resolved_by_action_id.is_(None),
            )
        ).all()
        assert open_flags == []

    # every stored copy of the street (in each cell) is corrected in the resolved layers
    widths = set()
    for key in collected["cells"]:
        resolved = (await client.get(f"/cells/{key}/resolved", params={"layers": "streets"})).json()
        widths |= {
            f["properties"]["width_m"]
            for f in resolved["layers"]["streets"]["features"]
            if f["id"] in action["item_ids"]
        }
    assert widths == {12}

    history = await client.get(f"/review/areas/{avid}/history", headers=validator(settings))
    entries = history.json()
    fix = next(e for e in entries if e["action"] == "Corrected width")
    assert fix["actor"] == "Anil Joshi" and fix["entity"] == "Streets: Width Lane"
    assert fix["before"] == f"{before:g} m" and fix["after"] == "12 m"


async def test_layer_completion_and_first_approval_rules(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    _, client = hub
    await collect(client)
    avid = await area_id(client, settings)
    await client.post(
        f"/review/areas/{avid}/claim", json={"layer": "buildings"}, headers=validator(settings)
    )
    blocked = await client.post(
        f"/review/areas/{avid}/layers/buildings/complete", headers=validator(settings)
    )
    assert blocked.status_code == 409 and "still need" in blocked.json()["message"]

    early = await client.post(
        f"/review/areas/{avid}/reviews", json={"outcome": "approved"}, headers=validator(settings)
    )
    assert early.status_code == 409 and "Mark every layer reviewed" in early.json()["message"]

    await review_all_layers(client, settings, avid)
    detail = (await client.get(f"/review/areas/{avid}", headers=validator(settings))).json()
    assert all(layer["review_state"] == "reviewed" for layer in detail["layers"])
    approved = await client.post(
        f"/review/areas/{avid}/reviews", json={"outcome": "approved"}, headers=validator(settings)
    )
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["status"] == "awaiting_reviews" and body["merged"] is False
    assert "different validator (1 of 2 reviews)" in body["message"]


async def test_accept_all_unflagged_in_one_action(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    _, client = hub
    await collect(client)
    avid = await area_id(client, settings)
    await client.post(
        f"/review/areas/{avid}/claim", json={"layer": "buildings"}, headers=validator(settings)
    )
    unflagged = [
        i["id"] for i in await items(client, settings, avid, "buildings") if not i["flags"]
    ]
    assert unflagged
    response = await client.post(
        f"/review/areas/{avid}/actions",
        json={"layer": "buildings", "item_ids": unflagged, "action": "accept"},
        headers=validator(settings),
    )
    assert response.status_code == 200 and response.json()["actions"] == 1
    after = await items(client, settings, avid, "buildings")
    assert all(i["resolution"]["action"] == "accept" for i in after if i["id"] in unflagged)
