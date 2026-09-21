"""Public API contract (T035): every operation in public-api.openapi.yaml is exercised and its
status code and body are checked against the spec.

Why not Schemathesis: the spec references UPS objects as ``ups:Name`` (not resolvable by OpenAPI
tooling), documents no 401/403/404 responses, and most operations need prior state (a confirmed
intent before a generation). Schemathesis would report those as failures without testing the
contract. Instead this test resolves ``ups:`` refs to the UPS JSON Schemas, drives each operation
from a real journey on mocks, and fails when the spec gains an operation without a scenario.
"""

from __future__ import annotations

import copy
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from pingala_common.schemas import has_ups_schema, schema_validator, ups_schema_ref
from pingala_gateway.testing import GatewayHarness, rect, run_journey, wait_job

pytestmark = [pytest.mark.contract]

SPEC_PATH = (
    Path(__file__).resolve().parents[4]
    / "specs/001-urban-fabric-engine/contracts/public-api.openapi.yaml"
)
METHODS = ("get", "post", "put", "patch", "delete")

#: ``ups:`` names used by the spec that UPS v1 does not define. The gateway returns the shape
#: below; remove an entry once the schema package adds the object (the test then fails loudly).
#: (``Brief`` left this list in UPS 1.3.0, RFC-0003: responses now validate against ``ups:Brief``.)
MISSING_UPS: dict[str, dict[str, Any]] = {}


def load_spec() -> dict[str, Any]:
    spec: dict[str, Any] = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
    return spec


def resolve_ups_refs(node: Any, unresolved: set[str]) -> Any:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("ups:"):
            name = ref.removeprefix("ups:")
            if has_ups_schema(name):
                return ups_schema_ref(name)
            unresolved.add(name)
            return copy.deepcopy(MISSING_UPS.get(name, {}))
        return {k: resolve_ups_refs(v, unresolved) for k, v in node.items()}
    if isinstance(node, list):
        return [resolve_ups_refs(v, unresolved) for v in node]
    return node


def test_spec_ups_references_resolve() -> None:
    unresolved: set[str] = set()
    resolve_ups_refs(load_spec(), unresolved)
    assert unresolved == set(MISSING_UPS), (
        "UPS objects referenced by the public API changed; update MISSING_UPS: "
        f"{sorted(unresolved)}"
    )


def check_response(spec: dict[str, Any], method: str, path: str, response: httpx.Response) -> None:
    operation = spec["paths"][path][method]
    responses = operation["responses"]
    status = str(response.status_code)
    assert status in responses, (
        f"{method.upper()} {path}: status {status} is not documented "
        f"({sorted(responses)}): {response.text[:300]}"
    )
    documented = responses[status]
    if "$ref" in documented:
        documented = spec["components"]["responses"][documented["$ref"].rsplit("/", 1)[-1]]
    content = documented.get("content")
    if not content:
        return
    media = response.headers.get("content-type", "").split(";")[0].strip()
    assert media in content, f"{method.upper()} {path}: media type {media} not in {list(content)}"
    schema = content[media].get("schema")
    if not schema or media == "text/event-stream":
        return
    validator = schema_validator({"components": spec["components"], **schema})
    errors = [
        f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}"
        for e in validator.iter_errors(response.json())
    ]
    assert not errors, f"{method.upper()} {path} {status} body violates spec:\n  " + "\n  ".join(
        errors[:10]
    )


Call = Callable[[], Awaitable[httpx.Response]]


@pytest.mark.asyncio
async def test_every_operation_matches_spec(gateway: GatewayHarness) -> None:
    unresolved: set[str] = set()
    spec = resolve_ups_refs(load_spec(), unresolved)
    client = gateway.client("contract@studio-a.test")
    http = client.http
    world = await run_journey(client)
    pid = world["project"]["id"]
    site_id = world["site"]["id"]
    variant_id = world["variant"]["id"]

    async def new_intent() -> str:
        intent = await client.call(
            "POST",
            "/v1/intents",
            expect=201,
            json={"brief_id": world["brief"]["id"], "site_id": site_id},
        )
        return str(intent["id"])

    async def fresh_site() -> str:
        site = await client.call(
            "POST", f"/v1/projects/{pid}/sites", expect=201, json={"geometry": rect(300, 300)}
        )
        return str(site["id"])

    confirm_site_id = await fresh_site()
    confirm_intent_id = await new_intent()
    edit_intent_id = await new_intent()
    turn_edit = await http.post(
        f"/v1/intents/{await new_intent()}/edits", json={"text": "more green space"}
    )
    turn_id = turn_edit.headers["X-Pingala-Edit-Turn"]
    options_job = await client.call(
        "POST",
        "/v1/generations",
        expect=202,
        json={"intent_id": world["intent"]["id"], "n_variants": 3, "strategy": "options"},
    )
    await wait_job(client, options_job["id"])
    listing = await client.call("GET", f"/v1/generations/{options_job['id']}/options", expect=200)
    option_id = next(o["variant_id"] for o in listing["options"] if o["changes"])

    scenarios: dict[tuple[str, str], list[Call]] = {
        ("get", "/projects"): [lambda: http.get("/v1/projects")],
        ("post", "/projects"): [lambda: http.post("/v1/projects", json={"name": "Contract"})],
        ("post", "/projects/{projectId}/briefs"): [
            lambda: http.post(f"/v1/projects/{pid}/briefs", json={"text": "Mixed-use streets"})
        ],
        ("post", "/projects/{projectId}/sites"): [
            lambda: http.post(f"/v1/projects/{pid}/sites", json={"geometry": rect(250, 250)}),
            lambda: http.post(f"/v1/projects/{pid}/sites", json={"geometry": rect(10, 10)}),
        ],
        ("post", "/sites/{siteId}/confirm"): [
            lambda: http.post(f"/v1/sites/{confirm_site_id}/confirm")
        ],
        ("post", "/sites/{siteId}/constraints"): [
            lambda: http.post(f"/v1/sites/{site_id}/constraints", json={"code_pack": "gdcr"})
        ],
        ("post", "/intents"): [
            lambda: http.post(
                "/v1/intents", json={"brief_id": world["brief"]["id"], "site_id": site_id}
            )
        ],
        ("post", "/intents/{intentId}/edits"): [
            lambda: http.post(f"/v1/intents/{edit_intent_id}/edits", json={"text": "fewer cars"})
        ],
        ("post", "/intents/{intentId}/confirm"): [
            lambda: http.post(f"/v1/intents/{confirm_intent_id}/confirm")
        ],
        ("post", "/edit-turns/{turnId}/feedback"): [
            lambda: http.post(f"/v1/edit-turns/{turn_id}/feedback", json={"rating": "up"}),
            lambda: http.post(f"/v1/edit-turns/{turn_id}/feedback", json={}),  # 422
            lambda: http.post("/v1/edit-turns/unknown/feedback", json={"rating": "up"}),  # 404
        ],
        ("post", "/generations"): [
            lambda: http.post("/v1/generations", json={"intent_id": world["intent"]["id"]}),
            lambda: http.post("/v1/generations", json={"intent_id": edit_intent_id}),  # 409
        ],
        ("get", "/generations/{jobId}/options"): [
            lambda: http.get(f"/v1/generations/{options_job['id']}/options"),
            lambda: http.get(f"/v1/generations/{world['export_job']['id']}/options"),  # 404
        ],
        ("get", "/variants/{variantId}"): [lambda: http.get(f"/v1/variants/{variant_id}")],
        ("post", "/variants/{variantId}/promote"): [
            lambda: http.post(f"/v1/variants/{option_id}/promote"),
            # 409: the options' own intent was replaced by the promotion above
            lambda: http.post(f"/v1/variants/{option_id}/promote", json={}),
        ],
        ("get", "/variants/{variantId}/explain"): [
            lambda: http.get(
                f"/v1/variants/{variant_id}/explain",
                params={"element": world["variant"]["buildings"][0]["id"]},
            ),
            lambda: http.get(
                f"/v1/variants/{variant_id}/explain", params={"path": "/massing/fsi_target"}
            ),
        ],
        ("get", "/variants/{variantId}/brief-gap"): [
            lambda: http.get(f"/v1/variants/{variant_id}/brief-gap")
        ],
        ("post", "/variants/{variantId}/exports"): [
            lambda: http.post(f"/v1/variants/{variant_id}/exports", json={"formats": ["geojson"]})
        ],
        ("get", "/exports/{exportId}"): [lambda: http.get(f"/v1/exports/{world['export']['id']}")],
        ("post", "/precedents/search"): [
            lambda: http.post("/v1/precedents/search", json={"query": "grid", "k": 2}),
            lambda: http.post(
                "/v1/precedents/search", json={"query": "grid", "k": 1, "include": ["metrics"]}
            ),
        ],
        ("get", "/precedents"): [lambda: http.get("/v1/precedents")],
        ("get", "/precedents/{sampleId}"): [
            lambda: http.get(f"/v1/precedents/{world['intent']['precedents'][0]['sample_id']}")
        ],
        ("get", "/precedents/{sampleId}/fingerprint"): [
            lambda: http.get(
                f"/v1/precedents/{world['intent']['precedents'][0]['sample_id']}/fingerprint"
            )
        ],
        ("post", "/fingerprints"): [
            lambda: http.post("/v1/fingerprints", json={"geometry": rect(300, 300)})
        ],
        ("get", "/jobs/{jobId}"): [lambda: http.get(f"/v1/jobs/{world['generation_job']['id']}")],
        ("get", "/projects/{projectId}/events"): [
            lambda: http.get(
                f"/v1/projects/{pid}/events", params={"until_idle": "true", "interval_s": "0"}
            )
        ],
        ("get", "/projects/{projectId}/state"): [lambda: http.get(f"/v1/projects/{pid}/state")],
        ("put", "/projects/{projectId}/state"): [
            lambda: http.put(
                f"/v1/projects/{pid}/state",
                json={
                    "step": "refine",
                    "intent_id": world["intent"]["id"],
                    "variant_id": variant_id,
                },
            ),
            # 422: not a design of this project
            lambda: http.put(f"/v1/projects/{pid}/state", json={"variant_id": "NOPE"}),
        ],
        ("get", "/projects/{projectId}/versions"): [
            lambda: http.get(f"/v1/projects/{pid}/versions")
        ],
        ("post", "/projects/{projectId}/share-links"): [
            lambda: http.post(f"/v1/projects/{pid}/share-links")
        ],
    }

    operations = {(m, p) for p, item in spec["paths"].items() for m in item if m in METHODS}
    assert operations == set(scenarios), (
        f"missing scenarios: {sorted(operations - set(scenarios))}; "
        f"stale scenarios: {sorted(set(scenarios) - operations)}"
    )
    for (method, path), calls in sorted(scenarios.items()):
        for call in calls:
            check_response(spec, method, path, await call())

    # Documented 409 for exports of a non-compliant variant.
    bad = gateway.client("strict@studio-c.test", org="Studio C")
    strict = await run_journey(bad, height_limit_m=8)
    response = await bad.http.post(
        f"/v1/variants/{strict['variant']['id']}/exports", json={"formats": ["geojson"]}
    )
    assert response.status_code == 409
    check_response(spec, "post", "/variants/{variantId}/exports", response)
    job = await bad.call(
        "POST",
        f"/v1/variants/{strict['variant']['id']}/exports",
        expect=202,
        json={"formats": ["geojson"], "allow_violations": True},
    )
    await wait_job(bad, job["id"])
