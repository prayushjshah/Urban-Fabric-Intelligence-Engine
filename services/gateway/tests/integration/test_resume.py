"""T043: a project reopens where the designer left it; the server is the source of truth."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pingala_common.errors import PingalaError
from pingala_common.testing.contract import ContractClient
from pingala_gateway.documents import document_key
from pingala_gateway.routes.projects import name_from_brief
from pingala_gateway.testing import GatewayHarness, rect, run_journey, wait_job

pytestmark = pytest.mark.asyncio

BRIEF = "A walkable, medieval-feeling neighbourhood with small squares and shops."


async def state_of(client: ContractClient, pid: str) -> dict[str, Any]:
    body: dict[str, Any] = await client.call("GET", f"/v1/projects/{pid}/state", expect=200)
    return body


async def test_new_project_resumes_at_each_step(gateway: GatewayHarness) -> None:
    ana = gateway.client("ana@studio-a.test")
    project = await ana.call("POST", "/v1/projects", expect=201, json={"name": "Untitled project"})
    pid = project["id"]

    empty = await state_of(ana, pid)
    assert empty["step"] == "describe"
    assert empty["brief"] is None and empty["site"] is None and empty["intent"] is None
    assert empty["current_variant_id"] is None and empty["generation"] is None
    assert empty["exports"] == [] and empty["intent_ids"] == []

    world = await untitled_journey_on(ana, pid)
    review = await state_of(ana, pid)
    assert review["step"] == "review"
    assert review["brief"]["id"] == world["brief"]["id"] and review["brief"]["text"] == BRIEF
    assert "reading" in review["brief"]
    assert review["site"]["id"] == world["site"]["id"] and review["site"]["confirmed_by_user"]
    assert review["site"]["hard_constraints"]
    assert review["intent"]["id"] == world["intent"]["id"]
    assert review["intent"]["status"] == "awaiting_review"
    # the unnamed project took its name from the brief
    assert review["project"]["name"] == "Walkable, medieval-feeling neighbourhood"
    assert review["project"]["status_label"] == "Reviewing the brief"

    child = await ana.call(
        "POST", f"/v1/intents/{world['intent']['id']}/edits", expect=201, json={"text": "taller"}
    )
    await ana.call("POST", f"/v1/intents/{child['id']}/confirm", expect=200)
    confirmed = await state_of(ana, pid)
    assert confirmed["intent"]["id"] == child["id"]
    assert confirmed["intent"]["status"] == "confirmed"
    assert confirmed["intent_ids"] == [child["id"], world["intent"]["id"]]

    job = await ana.call(
        "POST", "/v1/generations", expect=202, json={"intent_id": child["id"], "seed": 7}
    )
    done = await wait_job(ana, job["id"])
    # nobody told the server which design is current: the finished generation's first result
    resumed = await state_of(ana, pid)
    assert resumed["step"] == "refine"
    assert resumed["current_variant_id"] == done["result_ids"][0]
    assert resumed["generation"]["job"]["id"] == job["id"]
    assert resumed["generation"]["strategy"] == "seeds"


async def untitled_journey_on(client: ContractClient, pid: str) -> dict[str, Any]:
    brief = await client.call(
        "POST", f"/v1/projects/{pid}/briefs", expect=201, json={"text": BRIEF}
    )
    site = await client.call(
        "POST", f"/v1/projects/{pid}/sites", expect=201, json={"geometry": rect(400, 300)}
    )
    await client.call("POST", f"/v1/sites/{site['id']}/confirm", expect=200)
    site = await client.call(
        "POST",
        f"/v1/sites/{site['id']}/constraints",
        expect=200,
        json={"code_pack": "dcpr", "zone": "residential", "inputs": {"area_type": "suburbs"}},
    )
    intent = await client.call(
        "POST", "/v1/intents", expect=201, json={"brief_id": brief["id"], "site_id": site["id"]}
    )
    return {"brief": brief, "site": site, "intent": intent}


async def test_full_journey_then_promote_undo_and_resume(gateway: GatewayHarness) -> None:
    ana = gateway.client("ana@studio-a.test")
    world = await run_journey(ana)
    pid = world["project"]["id"]
    first_variant = world["variant"]["id"]

    state = await state_of(ana, pid)
    assert state["project"]["name"] == "Kasba Peth infill"  # a named project keeps its name
    assert state["step"] == "refine"
    assert state["intent"]["id"] == world["intent"]["id"]
    assert state["current_variant_id"] == first_variant
    assert [b["id"] for b in state["exports"]] == [world["export"]["id"]]

    # the web records where the designer is
    put = await ana.call(
        "PUT",
        f"/v1/projects/{pid}/state",
        expect=200,
        json={"step": "export", "intent_id": world["intent"]["id"], "variant_id": first_variant},
    )
    assert put["step"] == "export" and put["variant_id"] == first_variant
    listed = await ana.call("GET", "/v1/projects", expect=200)
    assert listed[0]["status_label"] == "Exporting the design" and listed[0]["updated_at"]

    # an options set leaves the working design alone ...
    options = await ana.call(
        "POST",
        "/v1/generations",
        expect=202,
        json={"intent_id": world["intent"]["id"], "n_variants": 3, "strategy": "options"},
    )
    await wait_job(ana, options["id"])
    listing = await ana.call("GET", f"/v1/generations/{options['id']}/options", expect=200)
    state = await state_of(ana, pid)
    assert state["current_variant_id"] == first_variant
    assert state["generation"]["job"]["id"] == options["id"]
    assert state["generation"]["strategy"] == "options"

    # ... promoting an option makes it the working design
    option_id = next(o["variant_id"] for o in listing["options"] if o["changes"])
    promotion = await ana.call(
        "POST",
        f"/v1/variants/{option_id}/promote",
        expect=200,
        json={"intent_id": world["intent"]["id"]},
    )
    state = await state_of(ana, pid)
    assert state["step"] == "refine"
    assert state["current_variant_id"] == option_id
    assert state["intent"]["id"] == promotion["intent"]["id"]

    # Undo happens in the browser: the web records the previous design
    await ana.call(
        "PUT",
        f"/v1/projects/{pid}/state",
        expect=200,
        json={"step": "refine", "intent_id": world["intent"]["id"], "variant_id": first_variant},
    )
    state = await state_of(ana, pid)
    assert state["current_variant_id"] == first_variant
    assert state["intent"]["id"] == world["intent"]["id"]

    # only the fields sent change
    await ana.call("PUT", f"/v1/projects/{pid}/state", expect=200, json={"step": "review"})
    state = await state_of(ana, pid)
    assert state["step"] == "review" and state["current_variant_id"] == first_variant


async def test_state_is_tenant_scoped_and_role_checked(gateway: GatewayHarness) -> None:
    ana = gateway.client("ana@studio-a.test", org="Studio A")
    world = await run_journey(ana)
    pid = world["project"]["id"]
    body = {"step": "refine", "variant_id": world["variant"]["id"]}

    bob = gateway.client("bob@studio-b.test", org="Studio B")
    await bob.problem("GET", f"/v1/projects/{pid}/state", expect=404, code="NOT_FOUND")
    await bob.problem("PUT", f"/v1/projects/{pid}/state", expect=404, code="NOT_FOUND", json=body)

    viewer = gateway.client("vic@studio-a.test", org="Studio A", role="viewer")
    assert (await state_of(viewer, pid))["current_variant_id"] == world["variant"]["id"]
    await viewer.problem(
        "PUT", f"/v1/projects/{pid}/state", expect=403, code="FORBIDDEN", json=body
    )

    # a design of another project is refused
    other = await run_journey(ana)
    await ana.problem(
        "PUT",
        f"/v1/projects/{pid}/state",
        expect=422,
        code="VALIDATION_FAILED",
        json={"variant_id": other["variant"]["id"]},
    )
    await ana.problem(
        "PUT",
        f"/v1/projects/{pid}/state",
        expect=422,
        code="VALIDATION_FAILED",
        json={"intent_id": world["variant"]["id"]},  # a variant is not an intent
    )
    await ana.call("PUT", f"/v1/projects/{pid}/state", expect=422, json={"step": "somewhere"})


async def test_resume_after_the_modules_restart(gateway: GatewayHarness, tmp_path: Path) -> None:
    """The preview restarts: modules forget their objects, the gateway keeps the working design."""
    ana = gateway.client("ana@studio-a.test")
    world = await run_journey(ana)
    pid = world["project"]["id"]
    variant_id = world["variant"]["id"]
    await ana.call(
        "PUT",
        f"/v1/projects/{pid}/state",
        expect=200,
        json={"step": "refine", "intent_id": world["intent"]["id"], "variant_id": variant_id},
    )

    intent_path = f"/intents/{world['intent']['id']}"
    restarted = await GatewayHarness.start(tmp_path)  # same database and object store
    try:
        again = restarted.client("ana@studio-a.test")
        modules = restarted.app.state.gateway.modules
        for module, path in (("generator", f"/variants/{variant_id}"), ("intent", intent_path)):
            with pytest.raises(PingalaError):  # the restarted modules forgot the design
                await modules[module].get(path)
        state = await state_of(again, pid)
        assert state["step"] == "refine"
        assert state["intent"]["id"] == world["intent"]["id"]
        assert state["site"]["id"] == world["site"]["id"]
        assert state["current_variant_id"] == variant_id
        variant = await again.call(
            "GET", f"/v1/variants/{variant_id}", expect=200, ups="DesignVariant"
        )
        assert variant["buildings"] == world["variant"]["buildings"]
        await again.call("GET", f"/v1/intents/{world['intent']['id']}", expect=200)
        # the same seed makes the same design again (the generator gets the kept documents)
        job = await again.call(
            "POST",
            "/v1/generations",
            expect=202,
            json={"intent_id": world["intent"]["id"], "seed": 42},
        )
        assert (await wait_job(again, job["id"]))["status"] == "succeeded"
    finally:
        await restarted.aclose()


async def test_restricted_projects_keep_no_copies(gateway: GatewayHarness) -> None:
    ana = gateway.client("ana@studio-a.test")
    world = await run_journey(ana)
    pid = world["project"]["id"]
    storage = gateway.app.state.gateway.storage
    await ana.call(
        "PUT",
        f"/v1/projects/{pid}/state",
        expect=200,
        json={"intent_id": world["intent"]["id"], "variant_id": world["variant"]["id"]},
    )
    kept = [
        document_key("intent", world["intent"]["id"]),
        document_key("site", world["site"]["id"]),
        document_key("variant", world["variant"]["id"]),
    ]
    assert all(storage.exists(key) for key in kept)

    await ana.call(
        "PATCH", f"/v1/projects/{pid}", expect=200, json={"confidentiality": "restricted"}
    )
    assert not any(storage.exists(key) for key in kept)
    await ana.call("PUT", f"/v1/projects/{pid}/state", expect=200, json={"step": "refine"})
    await state_of(ana, pid)
    assert not any(storage.exists(key) for key in kept)


async def test_restricted_brief_does_not_name_the_project(gateway: GatewayHarness) -> None:
    ana = gateway.client("ana@studio-a.test")
    project = await ana.call("POST", "/v1/projects", expect=201, json={"name": "Untitled project"})
    await ana.call(
        "POST",
        f"/v1/projects/{project['id']}/briefs",
        expect=201,
        json={"text": BRIEF, "confidentiality": "restricted"},
    )
    listed = await ana.call("GET", "/v1/projects", expect=200)
    assert listed[0]["name"] == "Untitled project"


@pytest.mark.parametrize(
    ("text", "name"),
    [
        (BRIEF, "Walkable, medieval-feeling neighbourhood"),
        (
            "A medieval European town with a modern twist — narrow lanes and small squares.",
            "Medieval European town",
        ),
        ("Homes around a small square", "Homes around a small square"),
        ("Dense towers; lots of parks", "Dense towers"),
        ("   ", None),
    ],
)
async def test_name_from_brief(text: str, name: str | None) -> None:
    assert name_from_brief(text) == name
