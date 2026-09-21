"""Chat edits that ask instead of guessing (constitution 2.1.1): the gateway relays the intent
module's clarifying question as ``200`` without registering a new intent, and the answer travels
back with ``follow_up``."""

from __future__ import annotations

from typing import Any

import pytest
from pingala_gateway.testing import GatewayHarness, run_journey

pytestmark = pytest.mark.asyncio


async def test_question_is_relayed_and_the_answer_carries_follow_up(
    gateway: GatewayHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    ana = gateway.client("ana@studio-a.test")
    world = await run_journey(ana)
    intent_id = world["intent"]["id"]
    module = gateway.app.state.gateway.modules["intent"]
    real = module.request_with_headers
    sent: list[dict[str, Any]] = []

    async def request_with_headers(method: str, path: str, **kwargs: Any) -> Any:
        if path.endswith("/edits"):
            sent.append(kwargs["json"])
            if "follow_up" not in kwargs["json"]:
                return {"question": "Greener, lower or quieter?"}, {}
        return await real(method, path, **kwargs)

    monkeypatch.setattr(module, "request_with_headers", request_with_headers)
    reply = await ana.call(
        "POST", f"/v1/intents/{intent_id}/edits", expect=200, json={"text": "make it better"}
    )
    assert reply["question"] == "Greener, lower or quieter?" and reply["turn_id"]
    project_id = world["project"]["id"]
    state = await ana.call("GET", f"/v1/projects/{project_id}/state", expect=200)
    assert state["intent"]["id"] == intent_id  # no child intent was made

    follow_up = {"request": "make it better", "question": "Greener, lower or quieter?"}
    child = await ana.call(
        "POST",
        f"/v1/intents/{intent_id}/edits",
        expect=201,
        json={"text": "fewer cars", "follow_up": follow_up},
    )
    assert child["parent_intent_id"] == intent_id
    assert sent[-1]["follow_up"] == follow_up


async def test_follow_up_needs_text(gateway: GatewayHarness) -> None:
    ana = gateway.client("ana@studio-a.test")
    world = await run_journey(ana)
    await ana.call(
        "POST",
        f"/v1/intents/{world['intent']['id']}/edits",
        expect=422,
        json={"patch": [], "follow_up": {"request": "a", "question": "b"}},
    )
