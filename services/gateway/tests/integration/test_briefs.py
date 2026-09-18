"""Briefs as UPS objects (RFC-0003): confidentiality, the stored reading, retention."""

from __future__ import annotations

from typing import Any

import pytest
from pingala_common.testing.contract import ContractClient
from pingala_gateway.db.models import Brief, Project
from pingala_gateway.testing import GatewayHarness, rect
from pingala_schema.invariants import check_brief, check_intent_brief_reading
from sqlalchemy import select

pytestmark = pytest.mark.asyncio

#: Names no character or place, so every reader adds a free-text note about it.
VAGUE_BRIEF = "Something nice for families, near the old station"


async def _project(client: ContractClient, **settings: Any) -> dict[str, Any]:
    project: dict[str, Any] = await client.call(
        "POST", "/v1/projects", expect=201, json={"name": "Retention"}
    )
    if settings:
        project = await client.call(
            "PATCH", f"/v1/projects/{project['id']}", expect=200, json=settings
        )
    return project


async def _brief(client: ContractClient, pid: str, **extra: Any) -> dict[str, Any]:
    brief: dict[str, Any] = await client.call(
        "POST",
        f"/v1/projects/{pid}/briefs",
        expect=201,
        ups="Brief",
        json={"text": VAGUE_BRIEF, **extra},
    )
    return brief


async def _interpret(client: ContractClient, pid: str, brief_id: str) -> dict[str, Any]:
    site = await client.call(
        "POST", f"/v1/projects/{pid}/sites", expect=201, json={"geometry": rect(300, 300)}
    )
    await client.call("POST", f"/v1/sites/{site['id']}/confirm", expect=200)
    intent: dict[str, Any] = await client.call(
        "POST",
        "/v1/intents",
        expect=201,
        ups="DesignIntent",
        json={"brief_id": brief_id, "site_id": site["id"]},
    )
    return intent


async def _stored(client: ContractClient, pid: str) -> dict[str, Any]:
    briefs: list[dict[str, Any]] = await client.call(
        "GET", f"/v1/projects/{pid}/briefs", expect=200
    )
    assert len(briefs) == 1
    return briefs[0]


async def test_confidentiality_defaults_and_inheritance(gateway: GatewayHarness) -> None:
    client = gateway.client("rui@studio-a.test")
    standard = await _project(client)
    assert standard["confidentiality"] == "standard"
    assert (await _brief(client, standard["id"]))["confidentiality"] == "standard"
    marked = await _brief(client, standard["id"], confidentiality="restricted")
    assert marked["confidentiality"] == "restricted"

    restricted = await _project(client, confidentiality="restricted")
    assert restricted["confidentiality"] == "restricted"
    # a brief can never be less restricted than its project
    loose = await _brief(client, restricted["id"], confidentiality="standard")
    assert loose["confidentiality"] == "restricted"
    listed = await client.call("GET", "/v1/projects", expect=200)
    assert {p["id"]: p["confidentiality"] for p in listed}[restricted["id"]] == "restricted"

    await client.problem(
        "POST",
        f"/v1/projects/{standard['id']}/briefs",
        expect=422,
        code="VALIDATION_FAILED",
        json={"text": "x", "confidentiality": "secret"},
    )
    await client.problem(
        "POST",
        f"/v1/projects/{standard['id']}/briefs",
        expect=422,
        code="VALIDATION_FAILED",
        json={"text": "x", "language": "English"},
    )


async def test_reading_is_stored_on_the_brief(gateway: GatewayHarness) -> None:
    client = gateway.client("rui@studio-a.test")
    project = await _project(client)
    brief = await _brief(client, project["id"])
    assert "reading" not in brief
    intent = await _interpret(client, project["id"], brief["id"])
    check_intent_brief_reading(intent)

    stored = await _stored(client, project["id"])
    check_brief(stored)
    reading = stored["reading"]
    assert reading["reader"] == intent["version_stamp"]["intent_model"]
    assert reading["signals"] == intent["brief_reading"]["signals"]
    assert reading["confidentiality"] == "standard" and reading["signals"]["notes"]


async def test_restricted_brief_keeps_no_free_text(gateway: GatewayHarness) -> None:
    client = gateway.client("rui@studio-a.test")
    project = await _project(client, confidentiality="restricted")
    brief = await _brief(client, project["id"])
    intent = await _interpret(client, project["id"], brief["id"])
    # the intent service was told, so its own snapshot has no free text either
    assert intent["brief_reading"]["confidentiality"] == "restricted"
    assert "notes" not in intent["brief_reading"]["signals"]

    stored = await _stored(client, project["id"])
    check_brief(stored)
    assert stored["reading"]["confidentiality"] == "restricted"
    assert "notes" not in stored["reading"]["signals"]


async def test_restricting_a_project_strips_stored_readings(gateway: GatewayHarness) -> None:
    owner = gateway.client("rui@studio-a.test")
    project = await _project(owner)
    brief = await _brief(owner, project["id"])
    await _interpret(owner, project["id"], brief["id"])
    assert (await _stored(owner, project["id"]))["reading"]["signals"]["notes"]

    viewer = gateway.client("vic@studio-a.test", role="viewer")
    await viewer.problem(
        "PATCH",
        f"/v1/projects/{project['id']}",
        expect=403,
        code="FORBIDDEN",
        json={"confidentiality": "restricted"},
    )
    outsider = gateway.client("eve@studio-b.test", org="Studio B")
    await outsider.problem(
        "PATCH",
        f"/v1/projects/{project['id']}",
        expect=404,
        code="NOT_FOUND",
        json={"confidentiality": "restricted"},
    )

    await owner.call(
        "PATCH", f"/v1/projects/{project['id']}", expect=200, json={"confidentiality": "restricted"}
    )
    stored = await _stored(owner, project["id"])
    check_brief(stored)
    assert stored["confidentiality"] == stored["reading"]["confidentiality"] == "restricted"
    assert "notes" not in stored["reading"]["signals"]

    # lifting the restriction re-marks the briefs; the dropped free text does not come back
    await owner.call(
        "PATCH", f"/v1/projects/{project['id']}", expect=200, json={"confidentiality": "standard"}
    )
    stored = await _stored(owner, project["id"])
    check_brief(stored)
    assert stored["reading"]["confidentiality"] == "standard"
    assert "notes" not in stored["reading"]["signals"]


async def test_deleting_a_project_deletes_its_briefs_and_readings(
    gateway: GatewayHarness,
) -> None:
    client = gateway.client("rui@studio-a.test")
    project = await _project(client)
    brief = await _brief(client, project["id"])
    await _interpret(client, project["id"], brief["id"])
    keep = await _project(client)
    kept = await _brief(client, keep["id"])

    db = gateway.app.state.gateway.db
    async with db.session() as session:
        row = await session.get(Brief, brief["id"])
        assert row is not None and row.reading is not None
        await session.delete(await session.get(Project, project["id"]))
        await session.commit()
    async with db.session() as session:
        remaining = (await session.execute(select(Brief.id))).scalars().all()
    # the database cascade removed the brief row, and its reading with it
    assert remaining == [kept["id"]]
