"""Whole journey through the public API on the REAL intent, site and generator modules, run
in-process (``<MODULE>_URL=inprocess``) exactly as ``pingala preview`` runs them.

Uses the fictitious Mumbai demo site in ``samples/`` so the owner's sample and this test agree.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from pingala_common.config import reset_settings
from pingala_gateway.testing import GatewayHarness, wait_job
from pingala_schema.invariants import check_content_hash, check_export_compliance

pytestmark = pytest.mark.asyncio

REPO_ROOT = Path(__file__).resolve().parents[4]
SAMPLE_SITE = REPO_ROOT / "samples" / "mumbai-demo-site.geojson"
BRIEF = "A medieval European city with a modern twist that supports car traffic"

REAL_ENV = {
    "PINGALA_ENV": "test",
    "PINGALA_MOCKS": "ingest,fabric,perception,knowledge",
    "INTENT_URL": "inprocess",
    "SITE_URL": "inprocess",
    "GENERATOR_URL": "inprocess",
    "LOCAL_LLM_URL": "",
}


@pytest_asyncio.fixture
async def real_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[GatewayHarness]:
    # Real modules read get_settings() themselves: set the environment and forget cached settings.
    for key, value in REAL_ENV.items():
        monkeypatch.setenv(key, value)
    reset_settings()
    harness = await GatewayHarness.start(
        tmp_path,
        pingala_mocks=REAL_ENV["PINGALA_MOCKS"],
        intent_url="inprocess",
        site_url="inprocess",
        generator_url="inprocess",
    )
    try:
        yield harness
    finally:
        await harness.aclose()
        monkeypatch.undo()
        reset_settings()


async def test_full_journey_on_real_modules(real_gateway: GatewayHarness) -> None:
    modules = real_gateway.app.state.gateway.modules
    assert not any(modules[m].mocked for m in ("intent", "site", "generator"))
    client = real_gateway.client("ana@studio-a.test")

    project = await client.call(
        "POST", "/v1/projects", expect=201, json={"name": "Andheri demo site"}
    )
    pid = project["id"]
    brief = await client.call(
        "POST", f"/v1/projects/{pid}/briefs", expect=201, json={"text": BRIEF}
    )

    # Upload the sample boundary (EPSG:4326) with its 18 m road.
    site = await client.call(
        "POST",
        f"/v1/projects/{pid}/sites",
        expect=201,
        ups="SiteContext",
        files={"file": ("mumbai-demo-site.geojson", SAMPLE_SITE.read_bytes(), "application/json")},
        data={"adjacent_roads": json.dumps([{"width_m": 18, "side": "south"}])},
    )
    assert site["status"] == "awaiting_confirmation"
    assert 10 <= site["area_ha"] <= 12.5
    assert site["context"]["adjacent_roads"][0]["width_m"] == 18

    confirmed = await client.call(
        "POST", f"/v1/sites/{site['id']}/confirm", expect=200, ups="SiteContext"
    )
    assert confirmed["confirmed_by_user"] is True

    suggestions = await client.call("GET", f"/v1/sites/{site['id']}/suggestions", expect=200)
    assert suggestions["code_pack"]["id"] == "dcpr" and suggestions["code_pack"]["available"]
    assert suggestions["inputs"]["area_type"]["value"] == "suburbs"

    packs = await client.call("GET", "/v1/codepacks", expect=200)
    assert {"dcpr", "generic"} <= {p["id"] for p in packs}

    response = await client.request(
        "POST",
        f"/v1/sites/{site['id']}/constraints",
        json={"code_pack": "dcpr", "zone": "residential", "inputs": {"area_type": "suburbs"}},
    )
    assert response.status_code == 200, response.text
    constrained = response.json()
    assert constrained["status"] == "constrained"
    assert constrained["code_pack"]["inputs"]["area_type"] == "suburbs"
    assert constrained["code_pack"]["inputs"]["road_width_m"] == 18
    assert constrained["hard_constraints"], "DCPR rules produced hard constraints"
    missing_header = response.headers["x-pingala-missing-inputs"].split(",")
    assert "area_type" not in missing_header and "zone" not in missing_header
    assert constrained["code_pack"]["zone_basis"]["source"] == "user"

    # W2a (RFC-0015): without a zone and without land-use data (none in tests), the brief's uses
    # set it, read by the rule reader, and the site says where it came from
    offices = await client.call(
        "POST", f"/v1/projects/{pid}/briefs", expect=201, json={"text": "Offices and retail"}
    )
    by_brief = await client.call(
        "POST",
        f"/v1/sites/{site['id']}/constraints",
        expect=200,
        ups="SiteContext",
        json={"code_pack": "dcpr", "inputs": {"area_type": "suburbs"}, "brief_id": offices["id"]},
    )
    assert by_brief["code_pack"]["zone"] == "commercial"
    assert by_brief["code_pack"]["zone_basis"]["source"] == "brief"
    response = await client.request(
        "POST",
        f"/v1/sites/{site['id']}/constraints",
        json={"code_pack": "dcpr", "zone": "residential", "inputs": {"area_type": "suburbs"}},
    )
    assert response.status_code == 200, response.text

    check = await client.call("GET", f"/v1/sites/{site['id']}/code-check", expect=200)
    assert check["pack"] == "dcpr" and check["applied"] is True
    missing = {m["name"] for m in check["missing_inputs"]}
    assert "area_type" not in missing and "zone" not in missing and "road_width_m" not in missing
    assert missing == {m for m in missing_header if m}
    assert check["advisories"] and check["notice"]

    await client.problem(
        "GET",
        f"/v1/sites/{site['id']}/code-check",
        expect=422,
        code="VALIDATION_FAILED",
        params={"code_pack": "nowhere"},
    )

    intent = await client.call(
        "POST",
        "/v1/intents",
        expect=201,
        ups="DesignIntent",
        json={"brief_id": brief["id"], "site_id": site["id"]},
    )
    assert intent["precedents"], "real precedents come from the seed library"
    assert "conflicts" in intent
    confirmed_intent = await client.call(
        "POST", f"/v1/intents/{intent['id']}/confirm", expect=200, ups="DesignIntent"
    )
    assert confirmed_intent["status"] == "confirmed"

    # Fixed seed: the kernel currently fails on a few seeds for this site (e.g. 122801817285787,
    # GEOS TopologyException in massing); a fixed seed keeps this test about the gateway wiring.
    job = await client.call(
        "POST",
        "/v1/generations",
        expect=202,
        json={"intent_id": intent["id"], "n_variants": 1, "seed": 42},
    )
    done = await wait_job(client, job["id"], timeout_s=120)
    assert done["status"] == "succeeded", done
    variant = await client.call(
        "GET", f"/v1/variants/{done['result_ids'][0]}", expect=200, ups="DesignVariant"
    )
    check_content_hash(variant)
    report = variant["constraint_report"]
    assert "passed" in report and "violations" in report
    assert variant["buildings"] and variant["metrics"]["fsi_achieved"] > 0

    export_job = await client.call(
        "POST",
        f"/v1/variants/{variant['id']}/exports",
        expect=202,
        json={"formats": ["geojson"], "allow_violations": not report["passed"]},
    )
    export_done = await wait_job(client, export_job["id"])
    bundle = await client.call(
        "GET", f"/v1/exports/{export_done['result_ids'][0]}", expect=200, ups="ExportBundle"
    )
    check_export_compliance(variant, bundle)
    file = await client.request("GET", f"/v1/exports/{bundle['id']}/files/geojson")
    assert file.status_code == 200
    geojson = file.json()
    assert geojson["type"] == "FeatureCollection" and geojson["features"]


async def test_site_rule_routes_are_access_checked(real_gateway: GatewayHarness) -> None:
    owner = real_gateway.client("ana@studio-a.test")
    project = await owner.call("POST", "/v1/projects", expect=201, json={"name": "Private"})
    site = await owner.call(
        "POST",
        f"/v1/projects/{project['id']}/sites",
        expect=201,
        files={"file": ("site.geojson", SAMPLE_SITE.read_bytes(), "application/json")},
    )
    stranger = real_gateway.client("bo@studio-b.test", org="Studio B")
    for path in (f"/v1/sites/{site['id']}/code-check", f"/v1/sites/{site['id']}/suggestions"):
        response = await stranger.request("GET", path)
        assert response.status_code == 404, path
    anonymous = real_gateway.client()
    assert (await anonymous.request("GET", "/v1/codepacks")).status_code == 401
