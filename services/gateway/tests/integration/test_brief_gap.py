"""Asked vs delivered for a variant, and the brief-reading fallback reason relayed to the client
(``X-Pingala-Reading-Fallback``: the designer is told when the language model was not used)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pingala_gateway.testing import GatewayHarness, run_journey
from pingala_intent import mock as intent_mock

pytestmark = pytest.mark.asyncio

HEADER = "x-pingala-reading-fallback"


async def test_brief_gap_for_a_variant(gateway: GatewayHarness) -> None:
    client = gateway.client("ana@studio-a.test")
    world = await run_journey(client)
    variant = world["variant"]
    gap = await client.call("GET", f"/v1/variants/{variant['id']}/brief-gap", expect=200)
    assert gap["variant_id"] == variant["id"] and gap["intent_id"] == variant["intent_id"]
    assert isinstance(gap["items"], list) and gap["limited"] == len(
        [i for i in gap["items"] if i["status"] == "limited"]
    )

    stranger = gateway.client("bo@studio-b.test", org="Studio B")
    response = await stranger.request("GET", f"/v1/variants/{variant['id']}/brief-gap")
    assert response.status_code == 404


async def test_reading_fallback_is_relayed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original = intent_mock.mock_interpret

    async def quota(body: intent_mock.CreateIntentRequest) -> intent_mock.Interpreted:
        intent: dict[str, Any] = await original(body)
        return intent_mock.Interpreted(intent, "quota")

    monkeypatch.setattr(intent_mock, "mock_interpret", quota)
    harness = await GatewayHarness.start(tmp_path)
    try:
        client = harness.client("ana@studio-a.test")
        world = await run_journey(client)
        response = await client.request(
            "POST",
            "/v1/intents",
            json={"brief_id": world["brief"]["id"], "site_id": world["site"]["id"]},
        )
        assert response.status_code == 201, response.text
        assert response.headers[HEADER] == "quota"
        again = await client.request("GET", f"/v1/intents/{response.json()['id']}")
        assert again.status_code == 200 and again.headers[HEADER] == "quota"
    finally:
        await harness.aclose()


async def test_no_fallback_header_when_the_model_read_it(gateway: GatewayHarness) -> None:
    client = gateway.client("ana@studio-a.test")
    world = await run_journey(client)
    response = await client.request(
        "POST",
        "/v1/intents",
        json={"brief_id": world["brief"]["id"], "site_id": world["site"]["id"]},
    )
    assert response.status_code == 201 and HEADER not in response.headers
