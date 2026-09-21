"""Follow-up options and the edit-feedback pool through the gateway (no real model: the intent
module's reply to a chat edit is canned where a language model would answer; picked options,
answers and Undo run through the real intent module).

Covers: a question with options (no new intent), picking an option (applied from the turn, no
model call, idempotent), stale choices (another version, already answered), the designer's own
answer with the question's options as context, Undo (outcome, the version reopened, the quiet
follow-up), kept (a later edit / export; not the edit's own regeneration), thumbs, the pool
(no raw ids, restricted without text, opted-out organisations don't contribute, project deletion
strips text but keeps the record), and the training export / stats across organisations.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pingala_common.testing.contract import ContractClient
from pingala_gateway.db.models import EditFeedback, EditTurn, Organisation, Project
from pingala_gateway.edit_feedback import UNDO_FOLLOW_UP, export_pool, pool_stats
from pingala_gateway.testing import GatewayHarness, run_journey, wait_job
from pingala_schema.factories import fid
from sqlalchemy import select

pytestmark = pytest.mark.asyncio

READER = "claude-code:test"
OPTIONS = [
    {
        "id": "a",
        "label": "Fewer, taller buildings",
        "description": "Same FSI; coverage 30% and more open ground.",
        "changes": [{"path": "/massing/ground_coverage", "op": "set", "value": 0.3}],
    },
    {
        "id": "b",
        "label": "Lower and spread out",
        "description": "Tallest buildings drop to 12 m.",
        "changes": [{"path": "/massing/height_max", "op": "set", "value": 12}],
    },
    {
        "id": "c",
        "label": "Simply less built",
        "description": "FSI drops to 1.2 with the same form.",
        "changes": [{"path": "/massing/fsi_target", "op": "set", "value": 1.2}],
    },
]
QUESTION = "Less dense in which way?"


class World:
    def __init__(self, gateway: GatewayHarness, client: ContractClient, journey: dict[str, Any]):
        self.gateway = gateway
        self.client = client
        self.journey = journey
        self.sent: list[dict[str, Any]] = []
        module = gateway.app.state.gateway.modules["intent"]
        real = module.request_with_headers
        #: text → canned (reply, reader) where a language model would read the edit
        self.readings: dict[str, tuple[dict[str, Any], str]] = {}

        async def request_with_headers(method: str, path: str, **kwargs: Any) -> Any:
            body = kwargs.get("json") or {}
            if path.endswith("/edits"):
                self.sent.append(body)
                canned = self.readings.get(body.get("text", ""))
                if canned and canned[0] and "choice" not in body and "follow_up" not in body:
                    reply, reader = canned
                    return reply, {
                        "X-Pingala-Edit-Reader": reader,
                        "X-Pingala-Edit-Class": "density",
                        "X-Pingala-Edit-Catalogue": "c0ffee",
                    }
            reply, headers = await real(method, path, **kwargs)
            if path.endswith("/edits") and body.get("text") in self.readings:
                headers = {**headers, "X-Pingala-Edit-Reader": self.readings[body["text"]][1]}
            return reply, headers

        module.request_with_headers = request_with_headers

    @property
    def project_id(self) -> str:
        return str(self.journey["project"]["id"])

    async def new_intent(self) -> str:
        intent = await self.client.call(
            "POST",
            "/v1/intents",
            expect=201,
            json={"brief_id": self.journey["brief"]["id"], "site_id": self.journey["site"]["id"]},
        )
        return str(intent["id"])

    async def edit(self, intent_id: str, expect: int, **body: Any) -> tuple[dict[str, Any], Any]:
        response = await self.client.http.post(f"/v1/intents/{intent_id}/edits", json=body)
        assert response.status_code == expect, response.text
        data: dict[str, Any] = response.json()
        return data, response.headers

    async def rows(self) -> list[EditFeedback]:
        async with self.gateway.app.state.gateway.db.session() as session:
            result = await session.execute(select(EditFeedback).order_by(EditFeedback.created_at))
            return list(result.scalars())

    async def turn(self, turn_id: str) -> EditTurn:
        async with self.gateway.app.state.gateway.db.session() as session:
            turn = await session.get(EditTurn, turn_id)
            assert turn is not None
            return turn


async def opt_in(gateway: GatewayHarness, org: str = "Studio A", value: bool = True) -> None:
    """Set the organisation's pooling flag (``False`` = the per-organisation opt-out)."""
    async with gateway.app.state.gateway.db.session() as session:
        organisation = await session.get(Organisation, fid(f"dev-org:{org}"))
        assert organisation is not None
        organisation.training_opt_in = value
        await session.commit()


async def world_for(
    gateway: GatewayHarness, email: str = "ana@studio-a.test", org: str = "Studio A"
) -> World:
    client = gateway.client(email, org=org)
    journey = await run_journey(client)
    # pooling is on by default (constitution VIII 2.1.2): no opt-in step
    async with gateway.app.state.gateway.db.session() as session:
        organisation = await session.get(Organisation, fid(f"dev-org:{org}"))
        assert organisation is not None and organisation.training_opt_in is True
    return World(gateway, client, journey)


def ask() -> tuple[dict[str, Any], str]:
    return {"question": QUESTION, "options": OPTIONS, "allow_custom": True}, READER


# --------------------------------------------------------------------------- options flow


async def test_options_then_pick_one(gateway: GatewayHarness) -> None:
    w = await world_for(gateway)
    intent_id = await w.new_intent()
    w.readings["make it less dense"] = ask()
    reply, headers = await w.edit(intent_id, 200, text="make it less dense")
    assert reply["question"] == QUESTION and [o["id"] for o in reply["options"]] == ["a", "b", "c"]
    assert reply["allow_custom"] is True
    turn_id = reply["turn_id"]
    assert headers["X-Pingala-Edit-Turn"] == turn_id
    state = await w.client.call("GET", f"/v1/projects/{w.project_id}/state", expect=200)
    assert state["intent"]["id"] != turn_id  # no new intent

    sent_before = len(w.sent)
    child, headers = await w.edit(intent_id, 201, choice={"turn_id": turn_id, "option_id": "c"})
    assert child["parent_intent_id"] == intent_id
    assert child["massing"]["fsi_target"]["value"] == 1.2
    assert child["change_summary"].startswith("Simply less built:")
    assert headers["X-Pingala-Edit-Turn"] == turn_id
    assert headers["X-Pingala-Edit-Interpreted"] == "true"
    # applied from the turn: the upstream got the pre-validated values, not a new reading
    assert w.sent[sent_before]["choice"]["changes"] == OPTIONS[2]["changes"]
    assert w.sent[sent_before]["text"] == "make it less dense"

    # the same choice again (a retried request) returns the same intent
    again, _ = await w.edit(intent_id, 201, choice={"turn_id": turn_id, "option_id": "c"})
    assert again["id"] == child["id"]
    # another option of an answered question is stale
    stale, _ = await w.edit(intent_id, 409, choice={"turn_id": turn_id, "option_id": "a"})
    assert "earlier version" in stale["message"]

    [row] = [r for r in await w.rows() if r.options_shown]
    assert row.text == "make it less dense" and row.question == QUESTION
    assert row.chosen_option_id == "c" and row.outcome == "pending"
    assert row.applied_patch == [{"path": "/massing/fsi_target", "value": 1.2}]
    assert row.reader == READER and row.interpreted and row.ambiguity_class == "density"
    assert [o["label"] for o in row.options or []] == [o["label"] for o in OPTIONS]


async def test_choice_for_another_version_is_a_plain_conflict(gateway: GatewayHarness) -> None:
    w = await world_for(gateway)
    intent_id = await w.new_intent()
    w.readings["make it less dense"] = ask()
    reply, _ = await w.edit(intent_id, 200, text="make it less dense")
    # the design moved on: a direct edit replaces this version
    await w.edit(intent_id, 201, text="fewer cars")
    stale, _ = await w.edit(intent_id, 409, choice={"turn_id": reply["turn_id"], "option_id": "a"})
    assert "replaced by a newer edit" in stale["message"]
    # options are valid for their own intent only
    other = await w.new_intent()
    wrong, _ = await w.edit(other, 409, choice={"turn_id": reply["turn_id"], "option_id": "a"})
    assert "earlier version" in wrong["message"]


async def test_own_answer_carries_the_question_and_options(gateway: GatewayHarness) -> None:
    w = await world_for(gateway)
    intent_id = await w.new_intent()
    w.readings["make it less dense"] = ask()
    reply, _ = await w.edit(intent_id, 200, text="make it less dense")
    child, _ = await w.edit(
        intent_id,
        201,
        text="fewer cars instead",
        follow_up={
            "request": "make it less dense",
            "question": QUESTION,
            "turn_id": reply["turn_id"],
        },
    )
    assert child["parent_intent_id"] == intent_id
    follow = w.sent[-1]["follow_up"]
    assert follow["question"] == QUESTION and "turn_id" not in follow
    assert [o["label"] for o in follow["options"]] == [o["label"] for o in OPTIONS]
    asked, answer = [
        r for r in await w.rows() if r.text in ("make it less dense", "fewer cars instead")
    ]
    assert asked.custom_answer == "fewer cars instead" and asked.chosen_option_id is None
    assert answer.follow_up_of == asked.id and answer.outcome == "pending"


# --------------------------------------------------------------------------- outcomes


async def test_undo_marks_undone_reopens_and_asks_for_more(gateway: GatewayHarness) -> None:
    w = await world_for(gateway)
    intent_id = await w.new_intent()
    w.readings["fewer cars"] = ({}, READER)  # read by the model (header only)
    child, headers = await w.edit(intent_id, 201, text="fewer cars")
    turn_id = headers["X-Pingala-Edit-Turn"]
    assert headers["X-Pingala-Edit-Interpreted"] == "true"
    result = await w.client.call(
        "POST", f"/v1/edit-turns/{turn_id}/feedback", expect=200, json={"outcome": "undone"}
    )
    assert result == {
        "turn_id": turn_id,
        "recorded": True,
        "intent_id": intent_id,
        "follow_up": UNDO_FOLLOW_UP,
    }
    [row] = [r for r in await w.rows() if r.text == "fewer cars" and r.reader == READER]
    assert row.outcome == "undone"
    # the version before the edit is the working one again: it can be edited
    again, _ = await w.edit(
        intent_id,
        201,
        text="more green space",
        follow_up={"request": "fewer cars", "question": UNDO_FOLLOW_UP, "turn_id": turn_id},
    )
    assert again["parent_intent_id"] == intent_id
    state = await w.client.call("GET", f"/v1/projects/{w.project_id}/state", expect=200)
    assert state["intent"]["id"] == again["id"]
    assert child["id"] != again["id"]


async def test_kept_by_a_later_edit_and_export_not_by_its_own_regeneration(
    gateway: GatewayHarness,
) -> None:
    w = await world_for(gateway)
    intent_id = await w.new_intent()
    first, _ = await w.edit(intent_id, 201, text="fewer cars")
    await w.client.call("POST", f"/v1/intents/{first['id']}/confirm", expect=200)
    job = await w.client.call(
        "POST", "/v1/generations", expect=202, json={"intent_id": first["id"]}
    )
    await wait_job(w.client, job["id"])
    [row] = [r for r in await w.rows() if r.text == "fewer cars"]
    assert row.outcome == "pending"  # its own regeneration doesn't count
    await w.edit(first["id"], 201, text="more green space")
    rows = {r.text: r for r in await w.rows() if r.text in ("fewer cars", "more green space")}
    assert rows["fewer cars"].outcome == "kept"
    assert rows["more green space"].outcome == "pending"
    await w.client.call(
        "POST",
        f"/v1/variants/{w.journey['variant']['id']}/exports",
        expect=202,
        json={"formats": ["geojson"]},
    )
    rows = {r.text: r for r in await w.rows() if r.text == "more green space"}
    assert rows["more green space"].outcome == "kept"


async def test_thumbs_are_recorded(gateway: GatewayHarness) -> None:
    w = await world_for(gateway)
    _, headers = await w.edit(await w.new_intent(), 201, text="fewer cars")
    turn_id = headers["X-Pingala-Edit-Turn"]
    result = await w.client.call(
        "POST", f"/v1/edit-turns/{turn_id}/feedback", expect=200, json={"rating": "down"}
    )
    assert result["recorded"] is True and result["follow_up"] is None
    assert [r.rating for r in await w.rows() if r.text == "fewer cars"] == ["down"]
    await w.client.call("POST", f"/v1/edit-turns/{turn_id}/feedback", expect=422, json={})
    other = gateway.client("bo@studio-b.test", org="Studio B")
    await other.call(
        "POST", f"/v1/edit-turns/{turn_id}/feedback", expect=404, json={"rating": "up"}
    )


# --------------------------------------------------------------------------- the pool


async def test_pooled_records_carry_no_raw_ids(gateway: GatewayHarness) -> None:
    w = await world_for(gateway)
    intent_id = await w.new_intent()
    w.readings["make it less dense"] = ask()
    reply, _ = await w.edit(intent_id, 200, text="make it less dense")
    child, _ = await w.edit(intent_id, 201, choice={"turn_id": reply["turn_id"], "option_id": "a"})
    raw_ids = {
        w.project_id,
        fid("dev-org:Studio A"),
        intent_id,
        child["id"],
        reply["turn_id"],
        w.journey["brief"]["id"],
        w.journey["site"]["id"],
    }
    async with gateway.app.state.gateway.db.session() as session:
        users = [row.created_by for row in (await session.execute(select(EditTurn))).scalars()]
    raw_ids |= set(users)
    for row in await w.rows():
        dumped = json.dumps(
            {c.name: getattr(row, c.name) for c in EditFeedback.__table__.columns}, default=str
        )
        for raw in raw_ids:
            assert raw not in dumped, f"{raw} is in the pool"


async def test_restricted_projects_contribute_without_text(gateway: GatewayHarness) -> None:
    w = await world_for(gateway)
    await w.client.call(
        "PATCH", f"/v1/projects/{w.project_id}", expect=200, json={"confidentiality": "restricted"}
    )
    intent_id = await w.new_intent()
    w.readings["less dense for client Zeta"] = ask()
    reply, _ = await w.edit(intent_id, 200, text="less dense for client Zeta")
    await w.edit(
        intent_id,
        201,
        text="Zeta wants fewer cars",
        follow_up={
            "request": "less dense for client Zeta",
            "question": QUESTION,
            "turn_id": reply["turn_id"],
        },
    )
    rows = [r for r in await w.rows() if r.restricted]
    assert len(rows) == 2
    asked = next(r for r in rows if r.options_shown)
    assert asked.text is None and asked.question is None and asked.custom_answer is None
    assert asked.ambiguity_class == "density" and asked.text_ref
    assert [set(o) for o in asked.options or []] == [{"id", "label", "changes"}] * 3
    dumped = json.dumps([export_row(r) for r in rows], default=str)
    assert "Zeta" not in dumped
    turn = await w.turn(reply["turn_id"])
    assert turn.request is None  # not kept operationally either


def export_row(row: EditFeedback) -> dict[str, Any]:
    return {
        c.name: getattr(row, c.name)
        for c in EditFeedback.__table__.columns
        if c.name != "created_at"
    }


async def test_opted_out_organisations_do_not_contribute(gateway: GatewayHarness) -> None:
    w = await world_for(gateway)
    await opt_in(gateway, value=False)
    before = len(await w.rows())
    intent_id = await w.new_intent()
    w.readings["make it less dense"] = ask()
    reply, _ = await w.edit(intent_id, 200, text="make it less dense")
    # the follow-up loop itself still works
    child, _ = await w.edit(intent_id, 201, choice={"turn_id": reply["turn_id"], "option_id": "c"})
    assert child["massing"]["fsi_target"]["value"] == 1.2
    assert len(await w.rows()) == before
    assert (await w.turn(reply["turn_id"])).feedback_id is None


async def test_project_deletion_strips_text_but_keeps_the_record(gateway: GatewayHarness) -> None:
    w = await world_for(gateway)
    intent_id = await w.new_intent()
    w.readings["make it less dense"] = ask()
    reply, _ = await w.edit(intent_id, 200, text="make it less dense")
    await w.edit(
        intent_id,
        201,
        text="fewer cars please",
        follow_up={
            "request": "make it less dense",
            "question": QUESTION,
            "turn_id": reply["turn_id"],
        },
    )
    count = len(await w.rows())
    async with gateway.app.state.gateway.db.session() as session:
        project = await session.get(Project, w.project_id)
        await session.delete(project)
        await session.commit()
    rows = await w.rows()
    assert len(rows) == count  # the anonymised records stay
    for row in rows:
        assert row.text is None and row.question is None and row.custom_answer is None
        assert all("description" not in o for o in row.options or [])
    asked = next(r for r in rows if r.options_shown)
    assert asked.ambiguity_class == "density" and asked.options
    async with gateway.app.state.gateway.db.session() as session:
        turns = (await session.execute(select(EditTurn))).scalars().all()
    assert turns == []  # operational turns go with the project


async def test_export_and_stats_read_across_organisations(
    gateway: GatewayHarness, tmp_path: Path
) -> None:
    ana = await world_for(gateway)
    bo = await world_for(gateway, "bo@studio-b.test", "Studio B")
    for w in (ana, bo):
        intent_id = await w.new_intent()
        w.readings["make it less dense"] = ask()
        reply, _ = await w.edit(intent_id, 200, text="make it less dense")
        await w.edit(intent_id, 201, choice={"turn_id": reply["turn_id"], "option_id": "c"})
    async with gateway.app.state.gateway.db.session() as session:
        count = await export_pool(session, tmp_path / "out")
        stats = await pool_stats(session)
    lines = (tmp_path / "out" / "edits.jsonl").read_text("utf-8").splitlines()
    assert len(lines) == count and count >= 4
    records = [json.loads(line) for line in lines]
    assert len({r["org_ref"] for r in records}) == 2
    assert all(r["schema"] == "pingala.edit-feedback/1" for r in records)
    text = "\n".join(lines)
    for raw in (ana.project_id, bo.project_id, fid("dev-org:Studio A"), fid("dev-org:Studio B")):
        assert raw not in text
    assert "`outcome`" in (tmp_path / "out" / "README.md").read_text("utf-8")
    density = stats["classes"]["density"]
    assert density["asked"] == 2 and density["pick_rate"] == 1.0 and density["picks"] == {"c": 2}
    assert stats["organisations"] == 2
    assert READER in stats["readers"] and "choice:pre-validated" not in stats["readers"]
