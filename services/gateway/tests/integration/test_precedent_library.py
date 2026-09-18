"""Precedent library through the public API: ``include`` on search, the Explore-cities places list
and the lookup by id, on the mock and on the REAL knowledge module run in-process (as
``pingala preview`` does) over a fixture library in a temporary directory."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from pingala_common.config import reset_settings
from pingala_gateway.routes import library as library_routes
from pingala_gateway.testing import GatewayHarness
from pingala_knowledge.testing import write_fixture_library
from pingala_schema.factories import fid

pytestmark = pytest.mark.asyncio

NOT_KNOWLEDGE = "ingest,fabric,perception,intent,site,generator,datahub"


@pytest_asyncio.fixture
async def real_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[GatewayHarness]:
    library = write_fixture_library(tmp_path / "library")
    # The in-process knowledge app reads get_settings() itself.
    monkeypatch.setenv("LIBRARY_DIR", str(library))
    monkeypatch.setenv("KNOWLEDGE_SEED_LIBRARY", str(library / "seed.json"))
    reset_settings()
    harness = await GatewayHarness.start(
        tmp_path, pingala_mocks=NOT_KNOWLEDGE, knowledge_url="inprocess"
    )
    try:
        yield harness
    finally:
        await harness.aclose()
        monkeypatch.undo()
        reset_settings()


async def test_mock_library_places_and_lookup(gateway: GatewayHarness) -> None:
    client = gateway.client("ana@studio-a.test")
    places = await client.call("GET", "/v1/precedents", expect=200)
    assert len(places["samples"]) == 6
    assert {p["data_status"] for p in places["samples"]} == {"validated", "provisional"}
    sid = fid("sample:siena")
    detail = await client.call("GET", f"/v1/precedents/{sid}", expect=200)
    assert detail["match"]["sample_id"] == sid and detail["match"]["metrics"]
    assert detail["preview"]["buildings"]
    await client.problem("GET", f"/v1/precedents/{fid('nowhere')}", expect=404, code="NOT_FOUND")


async def test_search_include_metrics(gateway: GatewayHarness) -> None:
    client = gateway.client("ana@studio-a.test")
    body = {"query": "courtyard", "k": 2, "include": ["metrics"]}
    matches = await client.call(
        "POST", "/v1/precedents/search", expect=200, json=body, ups="PrecedentMatch", many=True
    )
    assert all(m["metrics"] for m in matches)
    await client.problem(
        "POST",
        "/v1/precedents/search",
        expect=422,
        code="VALIDATION_FAILED",
        json={"query": "x", "include": ["everything"]},
    )


async def test_real_knowledge_in_process(real_gateway: GatewayHarness) -> None:
    assert not real_gateway.app.state.gateway.modules["knowledge"].mocked
    client = real_gateway.client("ana@studio-a.test")

    places = await client.call("GET", "/v1/precedents", expect=200)
    by_key = {p["key"]: p for p in places["samples"]}
    assert len(by_key) == 6
    assert by_key["kyoto-machiya"]["data_status"] == "validated"
    assert by_key["siena"]["data_status"] == "provisional"
    assert all(p["center"] for p in by_key.values())

    matches = await client.call(
        "POST",
        "/v1/precedents/search",
        expect=200,
        json={"query": "medieval organic hill town like Siena", "k": 3, "include": ["metrics"]},
        ups="PrecedentMatch",
        many=True,
    )
    assert matches[0]["sample_id"] == fid("sample:siena")
    assert matches[0]["name"].endswith("(provisional data)") and matches[0]["metrics"]

    response = await client.http.get(f"/v1/precedents/{fid('sample:siena')}")
    assert response.status_code == 200 and len(response.content) <= 300_000
    detail = response.json()
    assert detail["place"]["display_name"] == "Siena — Terzo di Città"
    assert detail["preview"]["streets"] and detail["preview"]["buildings"]
    assert detail["match"]["headline"]["metrics"]

    fingerprint = await client.call(
        "GET",
        f"/v1/precedents/{fid('sample:kyoto-machiya')}/fingerprint",
        expect=200,
        ups="FabricFingerprint",
    )
    assert fingerprint["subject_id"] == fid("sample:kyoto-machiya")


async def test_oversized_preview_is_left_out(
    real_gateway: GatewayHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(library_routes, "MAX_PREVIEW_BYTES", 100)
    client = real_gateway.client("ana@studio-a.test")
    detail = await client.call("GET", f"/v1/precedents/{fid('sample:siena')}", expect=200)
    assert detail["preview"] is None and detail["match"]["metrics"]
    assert len(json.dumps(detail)) < 300_000
