"""Full journey on mocks through the public API (Quickstart V0, backend half)."""

from __future__ import annotations

import json

import pytest
from pingala_common.testing.contract import EXPLANATION_SCHEMA
from pingala_gateway.testing import GatewayHarness, rect, run_journey, wait_job
from pingala_schema.invariants import check_content_hash, check_export_compliance

pytestmark = pytest.mark.asyncio


def parse_sse(text: str) -> list[tuple[str, dict[str, object]]]:
    events = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        name, data = "message", ""
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data += line.split(":", 1)[1].strip()
        if data:
            events.append((name, json.loads(data)))
    return events


async def test_happy_path(gateway: GatewayHarness) -> None:
    client = gateway.client("ana@studio-a.test")
    world = await run_journey(client)

    assert world["site"]["status"] == "constrained"
    assert world["intent"]["status"] == "confirmed" and world["intent"]["parent_intent_id"]
    job = world["generation_job"]
    assert job["status"] == "succeeded" and len(job["result_ids"]) == 2
    variant = world["variant"]
    check_content_hash(variant)
    assert variant["constraint_report"]["passed"]
    bundle = world["export"]
    assert bundle["status"] == "ready" and bundle["compliant"]
    check_export_compliance(variant, bundle)
    assert bundle["simplifications"], "simplifications are declared"
    assert not any("Placeholder" in s for s in bundle["simplifications"]), "every writer is real"

    file = await client.request("GET", f"/v1/exports/{bundle['id']}/files/geojson")
    assert file.status_code == 200
    geojson = file.json()
    assert geojson["type"] == "FeatureCollection" and geojson["features"]

    # Same seed, same design (Principle IV) through the gateway.
    again = await client.call(
        "POST",
        "/v1/generations",
        expect=202,
        json={"intent_id": world["intent"]["id"], "n_variants": 1, "seed": 42},
    )
    again_job = await wait_job(client, again["id"])
    same = await client.call("GET", f"/v1/variants/{again_job['result_ids'][0]}", expect=200)
    assert same["content_hash"] == variant["content_hash"]

    versions = await client.call(
        "GET", f"/v1/projects/{world['project']['id']}/versions", expect=200
    )
    assert len(versions) == 2 and versions[0]["snapshot"]["intent_id"] == world["intent"]["id"]

    building = variant["buildings"][0]["id"]
    explained = await client.call(
        "GET",
        f"/v1/variants/{variant['id']}/explain",
        expect=200,
        schema=EXPLANATION_SCHEMA,
        params={"element": building},
    )
    assert explained["statement"]
    await client.call(
        "GET",
        f"/v1/variants/{variant['id']}/explain",
        expect=200,
        schema=EXPLANATION_SCHEMA,
        params={"path": "/open_space/ratio"},
    )
    await client.problem(
        "GET", f"/v1/variants/{variant['id']}/explain", expect=422, code="VALIDATION_FAILED"
    )


async def test_event_stream_reports_progress_and_results(gateway: GatewayHarness) -> None:
    client = gateway.client("ana@studio-a.test")
    world = await run_journey(client)
    response = await client.request(
        "GET",
        f"/v1/projects/{world['project']['id']}/events",
        params={"until_idle": "true", "interval_s": "0"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(response.text)
    names = [name for name, _ in events]
    assert "stage_progress" in names and "variant_ready" in names and "export_ready" in names
    assert names[-1] == "idle"
    ready = {data["variant_id"] for name, data in events if name == "variant_ready"}
    assert ready == set(world["generation_job"]["result_ids"])


async def test_generation_requires_confirmed_intent(gateway: GatewayHarness) -> None:
    client = gateway.client("ana@studio-a.test")
    world = await run_journey(client)
    unconfirmed = await client.call(
        "POST",
        f"/v1/intents/{world['intent']['id']}/edits",
        expect=201,
        json={"text": "make the buildings taller"},
    )
    problem = await client.problem(
        "POST",
        "/v1/generations",
        expect=409,
        code="INTENT_NOT_CONFIRMED",
        json={"intent_id": unconfirmed["id"]},
    )
    assert "confirm" in problem["message"].lower()


async def test_non_compliant_variant_needs_allow_violations(gateway: GatewayHarness) -> None:
    client = gateway.client("ana@studio-a.test")
    # An 8 m cap is below the lowest buildable block (3 floors): the variant cannot comply.
    world = await run_journey(client, height_limit_m=8)
    variant = world["variant"]
    assert variant["constraint_report"]["passed"] is False
    assert "export" not in world
    problem = await client.problem(
        "POST",
        f"/v1/variants/{variant['id']}/exports",
        expect=409,
        code="CONSTRAINT_VIOLATION",
        json={"formats": ["geojson"]},
    )
    assert "not compliant" in problem["message"]

    job = await client.call(
        "POST",
        f"/v1/variants/{variant['id']}/exports",
        expect=202,
        json={"formats": ["geojson"], "allow_violations": True},
    )
    done = await wait_job(client, job["id"])
    bundle = await client.call(
        "GET", f"/v1/exports/{done['result_ids'][0]}", expect=200, ups="ExportBundle"
    )
    assert bundle["compliant"] is False and bundle["violation_label"].startswith("NOT COMPLIANT")
    check_export_compliance(variant, bundle)


async def test_site_upload_errors_are_plain(gateway: GatewayHarness) -> None:
    client = gateway.client("ana@studio-a.test")
    project = await client.call("POST", "/v1/projects", expect=201, json={"name": "Tiny"})
    feature = json.dumps({"type": "Feature", "geometry": rect(40, 40)}).encode()
    problem = await client.problem(
        "POST",
        f"/v1/projects/{project['id']}/sites",
        expect=422,
        code="SITE_OUT_OF_RANGE",
        files={"file": ("tiny.geojson", feature, "application/geo+json")},
    )
    assert "ha" in problem["message"]
    await client.problem(
        "POST",
        f"/v1/projects/{project['id']}/sites",
        expect=422,
        code="BOUNDARY_UNREADABLE",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    await client.problem(
        "POST",
        f"/v1/projects/{project['id']}/sites",
        expect=422,
        code="VALIDATION_FAILED",
        json={"shape": "square"},
    )
    site = await client.call(
        "POST",
        f"/v1/projects/{project['id']}/sites",
        expect=201,
        files={"file": ("site.geojson", json.dumps(rect(300, 300)).encode(), "application/json")},
    )
    brief = await client.call(
        "POST", f"/v1/projects/{project['id']}/briefs", expect=201, json={"text": "Homes"}
    )
    await client.problem(
        "POST",
        "/v1/intents",
        expect=409,
        code="CONFLICT",
        json={"brief_id": brief["id"], "site_id": site["id"]},
    )


async def test_fingerprint_and_precedents(gateway: GatewayHarness) -> None:
    client = gateway.client("ana@studio-a.test")
    matches = await client.call(
        "POST", "/v1/precedents/search", expect=200, json={"query": "courtyard pol houses", "k": 3}
    )
    assert len(matches) == 3
    await client.call(
        "GET",
        f"/v1/precedents/{matches[0]['sample_id']}/fingerprint",
        expect=200,
        ups="FabricFingerprint",
    )
    job = await client.call(
        "POST", "/v1/fingerprints", expect=202, json={"geometry": rect(300, 300)}
    )
    done = await wait_job(client, job["id"])
    await client.call(
        "GET", f"/v1/fingerprints/{done['result_ids'][0]}", expect=200, ups="FabricFingerprint"
    )


async def test_share_link_and_cors_and_tracing(gateway: GatewayHarness) -> None:
    client = gateway.client("ana@studio-a.test")
    project = await client.call("POST", "/v1/projects", expect=201, json={"name": "Shared"})
    link = await client.call("POST", f"/v1/projects/{project['id']}/share-links", expect=201)
    assert link["permission"] == "view" and len(link["token"]) > 30

    preflight = await client.request(
        "OPTIONS",
        "/v1/projects",
        headers={"origin": "http://localhost:5173", "access-control-request-method": "POST"},
    )
    assert preflight.headers["access-control-allow-origin"] == "http://localhost:5173"

    traced = await client.request(
        "GET",
        "/v1/projects",
        headers={"traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"},
    )
    assert traced.headers["x-trace-id"] == "4bf92f3577b34da6a3ce929d0e0e4736"
