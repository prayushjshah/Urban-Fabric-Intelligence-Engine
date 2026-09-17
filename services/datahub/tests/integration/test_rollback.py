"""T040: merge writes immutable library versions; rollback moves the pointer in one call.

Two validators verify a collected area (v1), a re-collection is verified again (v2), a senior
validator rolls one place back to v1 in one call (< 1 minute), the rollback is audited, projects
are told, and v2 stays in history.
"""

from __future__ import annotations

import time
from typing import Any

import httpx
import pytest
from pingala_common.config import Settings
from pingala_datahub.models import AuditEntry, Cell, DataNotice, LibraryVersion
from pingala_datahub.testing import collect, review_and_approve, service_headers, user_headers
from sqlalchemy import select

pytestmark = pytest.mark.asyncio

PROJECT = "01J9PR0JECT000000000000001"


async def test_merge_versions_and_one_step_rollback(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    app, client = hub
    collected = await collect(client, project_id=PROJECT)
    avid = await review_and_approve(client, settings, "a")
    second = await review_and_approve(client, settings, "b", avid=avid)
    assert second["merged"] is True and len(second["library_versions"]) == len(collected["cells"])

    key = collected["cells"][0]
    state = app.state.datahub
    with state.db.session() as s:
        v1 = s.execute(select(LibraryVersion).where(LibraryVersion.cell_key == key)).scalars().one()
        assert v1.number == 1 and v1.created_by_merge_of == avid
        reviewers = [r["id"] for r in v1.provenance["reviewers"]]
        assert reviewers == ["val-a", "val-b"]
        assert v1.provenance["sources"] and all(src["licence"] for src in v1.provenance["sources"])
        cell = s.get(Cell, key)
        assert cell is not None and cell.current_version_id == v1.id and cell.status == "verified"
        v1_id = v1.id

    resolved = (await client.get(f"/cells/{key}/resolved")).json()
    assert resolved["status"] == "verified" and resolved["version_id"] == v1_id

    # a fresh collection of the same area is reviewed and merged again: v2
    request, _ = state.queue.submit(
        cells=collected["cells"], lane="on_demand", org_id="org-studio-a", name="again"
    )
    import asyncio

    assert await asyncio.to_thread(state.queue.collector.run, request.id, refresh=True) in (
        "complete",
        "partial",
    )
    queue = (
        await client.get("/review/queue", headers=user_headers(settings, ("validator",)))
    ).json()
    new_avid = queue["areas"][0]["area_version_id"]
    assert new_avid != avid
    await review_and_approve(client, settings, "a", avid=new_avid)
    merged = await review_and_approve(client, settings, "c", avid=new_avid)
    assert merged["merged"] is True
    with state.db.session() as s:
        cell = s.get(Cell, key)
        assert cell is not None
        v2_id = cell.current_version_id
        assert v2_id != v1_id

    senior = user_headers(
        settings, ("validator", "senior_validator"), user_id="senior", name="Sunil Rane"
    )
    started = time.monotonic()
    rolled = await client.post(
        f"/library/cells/{key}/rollback",
        json={"to_version_id": v1_id, "reason": "Road widths in v2 came from a bad import"},
        headers=senior,
    )
    elapsed = time.monotonic() - started
    assert rolled.status_code == 200, rolled.text
    body = rolled.json()
    assert elapsed < 60
    assert body["current_version_id"] == v1_id and body["previous_version_id"] == v2_id
    assert [v["current"] for v in body["versions"]] == [True, False]  # v2 kept in history
    assert body["notices"] >= 1

    again = await client.post(
        f"/library/cells/{key}/rollback",
        json={"to_version_id": v1_id, "reason": "x"},
        headers=senior,
    )
    assert again.status_code == 409
    missing_reason = await client.post(
        f"/library/cells/{key}/rollback",
        json={"to_version_id": v2_id, "reason": ""},
        headers=senior,
    )
    assert missing_reason.status_code == 422
    unknown = await client.post(
        f"/library/cells/{key}/rollback",
        json={"to_version_id": "01J0000000000000000000000Z", "reason": "x"},
        headers=senior,
    )
    assert unknown.status_code == 404

    resolved = (await client.get(f"/cells/{key}/resolved")).json()
    assert resolved["version_id"] == v1_id
    old = (await client.get(f"/cells/{key}/resolved", params={"version": v2_id})).json()
    assert old["status"] == "superseded"  # later versions stay readable

    with state.db.session() as s:
        entry = s.execute(select(AuditEntry).where(AuditEntry.action == "rollback")).scalars().one()
        assert entry.actor_id == "senior" and entry.entity_id == key
        assert entry.before == {"version_id": v2_id} and entry.after["version_id"] == v1_id
        assert entry.reason == "Road widths in v2 came from a bad import"
        kinds = [
            n.kind
            for n in s.execute(select(DataNotice).where(DataNotice.project_id == PROJECT)).scalars()
        ]
        assert "rolled_back" in kinds and "verified" in kinds

    # back to provisional data is also one step
    provisional = await client.post(
        f"/library/cells/{key}/rollback",
        json={"to_version_id": "provisional", "reason": "Re-check everything"},
        headers=senior,
    )
    assert provisional.status_code == 200 and provisional.json()["status"] == "provisional"
    status = (
        await client.get(f"/projects/{PROJECT}/data-status", headers=service_headers(settings))
    ).json()
    assert status["status"] == "provisional"
    history = (
        await client.get(
            f"/review/areas/{new_avid}/history", headers=user_headers(settings, ("validator",))
        )
    ).json()
    assert any(e["action"] == "Rolled the data back to an earlier version" for e in history)
