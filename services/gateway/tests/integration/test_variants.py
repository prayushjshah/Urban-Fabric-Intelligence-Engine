"""US4 through the gateway: options study, progressive gallery listing, promote (T135)."""

from __future__ import annotations

from typing import Any

import pytest
from pingala_gateway.testing import GatewayHarness, run_journey, wait_job
from pingala_schema.invariants import check_content_hash

pytestmark = pytest.mark.asyncio


async def _options(client: Any, intent_id: str, n: int = 5, seed: int = 3) -> dict[str, Any]:
    job = await client.call(
        "POST",
        "/v1/generations",
        expect=202,
        json={"intent_id": intent_id, "n_variants": n, "seed": seed, "strategy": "options"},
    )
    done = await wait_job(client, job["id"])
    assert done["status"] == "succeeded", done
    listing: dict[str, Any] = await client.call(
        "GET", f"/v1/generations/{job['id']}/options", expect=200
    )
    return {"job": done, "listing": listing}


async def test_options_are_listed_best_first_and_fetchable(gateway: GatewayHarness) -> None:
    client = gateway.client("designer@studio-a.test")
    world = await run_journey(client)
    study = await _options(client, world["intent"]["id"])
    listing = study["listing"]
    assert listing["requested"] == listing["ready"] == 5 and listing["phase"] == "done"
    ids = [o["variant_id"] for o in listing["options"]]
    assert ids == study["job"]["result_ids"]
    keys = [(not o["passed"], o["violations"], -o["scores"]["overall"]) for o in listing["options"]]
    assert keys == sorted(keys)
    assert [o["label"] for o in listing["options"]].count("As briefed") == 1
    for option in listing["options"]:
        variant = await client.call("GET", f"/v1/variants/{option['variant_id']}", expect=200)
        check_content_hash(variant)
        assert variant["scores"]["overall"] == option["scores"]["overall"]
        assert variant["constraint_report"]["passed"] is option["passed"]
    # Same seed, same options (Principle IV).
    again = await _options(client, world["intent"]["id"])
    assert again["job"]["result_ids"] == ids


def _value(intent: dict[str, Any], path: str) -> Any:
    group, name = path.strip("/").split("/")
    return intent[group][name]["value"]


async def test_promote_writes_the_option_into_a_confirmed_child_intent(
    gateway: GatewayHarness,
) -> None:
    client = gateway.client("designer@studio-a.test")
    world = await run_journey(client)
    base = world["intent"]
    study = await _options(client, base["id"])
    option = next(o for o in study["listing"]["options"] if o["changes"])
    promoted = await client.call("POST", f"/v1/variants/{option['variant_id']}/promote", expect=200)
    intent, variant = promoted["intent"], promoted["variant"]
    assert variant["id"] == option["variant_id"] and variant["status"] == "promoted"
    assert intent["status"] == "confirmed"
    assert intent["parent_intent_id"] == base["id"]
    for change in option["changes"]:
        group, name = change["path"].strip("/").split("/")
        assert intent[group][name]["value"] == change["value"]
        assert option["label"] in intent[group][name]["provenance"]["note"]
    versions = await client.call(
        "GET", f"/v1/projects/{world['project']['id']}/versions", expect=200
    )
    assert any(v["label"] == f"Chose {option['label']}" for v in versions)

    # The options' own intent is now superseded: say so plainly instead of editing it.
    await client.problem(
        "POST", f"/v1/variants/{option['variant_id']}/promote", expect=409, code="CONFLICT"
    )


async def test_switching_between_options_of_one_set(gateway: GatewayHarness) -> None:
    client = gateway.client("designer@studio-a.test")
    world = await run_journey(client)
    base = world["intent"]
    options = (await _options(client, base["id"]))["listing"]["options"]
    first, second = [o for o in options if o["changes"]][:2]
    briefed = next(o for o in options if o["as_briefed"])
    current = (
        await client.call("POST", f"/v1/variants/{first['variant_id']}/promote", expect=200)
    )["intent"]

    # Choose another option from the same set: the working intent becomes that option's intent.
    switched = await client.call(
        "POST",
        f"/v1/variants/{second['variant_id']}/promote",
        expect=200,
        json={"intent_id": current["id"]},
    )
    intent = switched["intent"]
    assert intent["parent_intent_id"] == current["id"] and intent["status"] == "confirmed"
    for change in second["changes"]:
        assert _value(intent, change["path"]) == change["value"]

    # Back to the design as briefed: every parameter the options moved is the brief's again.
    back = await client.call(
        "POST",
        f"/v1/variants/{briefed['variant_id']}/promote",
        expect=200,
        json={"intent_id": intent["id"]},
    )
    for change in [*first["changes"], *second["changes"]]:
        assert _value(back["intent"], change["path"]) == _value(base, change["path"])


async def test_promoting_the_design_as_briefed_keeps_the_intent(gateway: GatewayHarness) -> None:
    client = gateway.client("designer@studio-a.test")
    world = await run_journey(client)
    study = await _options(client, world["intent"]["id"])
    briefed = next(o for o in study["listing"]["options"] if o["as_briefed"])
    promoted = await client.call(
        "POST", f"/v1/variants/{briefed['variant_id']}/promote", expect=200
    )
    assert promoted["intent"]["id"] == world["intent"]["id"]


async def test_options_are_tenant_scoped(gateway: GatewayHarness) -> None:
    owner = gateway.client("designer@studio-a.test")
    world = await run_journey(owner)
    study = await _options(owner, world["intent"]["id"], n=3)
    outsider = gateway.client("someone@studio-b.test", org="Studio B")
    job_id = study["job"]["id"]
    await outsider.problem("GET", f"/v1/generations/{job_id}/options", expect=404)
    option_id = study["listing"]["options"][0]["variant_id"]
    await outsider.problem("POST", f"/v1/variants/{option_id}/promote", expect=404)
