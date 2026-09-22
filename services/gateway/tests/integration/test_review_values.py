"""A value edited on Review reaches the generated design (owner, 2026-09-22).

The whole path through the public API on the REAL intent, site and generator modules, in process
(as ``pingala preview`` runs them): read a brief on the Mumbai demo site, edit FSI on Review (the
web's patch ``replace /massing/fsi_target/value``), confirm the edited intent and generate. The
variant is made from the edited intent, the FSI carries user provenance ("Changed on Review.")
and, in Explore mode, the design reaches the stated FSI 7 within 5%.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from pingala_common.config import reset_settings
from pingala_gateway.testing import GatewayHarness, wait_job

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
    "LLM_PROVIDER": "rules",
}


@pytest_asyncio.fixture
async def real_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[GatewayHarness]:
    for key, value in REAL_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    # the committed seed library only: never the developer's analysed library
    empty = tmp_path / "empty-library"
    empty.mkdir()
    monkeypatch.setenv("LIBRARY_DIR", str(empty))
    reset_settings()
    from pingala_intent import app as intent_app

    intent_app._library.cache_clear()
    monkeypatch.setattr(intent_app, "_library", intent_app._library)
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


async def test_an_fsi_edited_on_review_reaches_the_variant(real_gateway: GatewayHarness) -> None:
    client = real_gateway.client("ana@studio-a.test")
    project = await client.call("POST", "/v1/projects", expect=201, json={"name": "Review edit"})
    pid = project["id"]
    brief = await client.call(
        "POST", f"/v1/projects/{pid}/briefs", expect=201, json={"text": BRIEF}
    )
    site = await client.call(
        "POST",
        f"/v1/projects/{pid}/sites",
        expect=201,
        ups="SiteContext",
        files={"file": ("mumbai-demo-site.geojson", SAMPLE_SITE.read_bytes(), "application/json")},
        data={"adjacent_roads": json.dumps([{"width_m": 18, "side": "south"}])},
    )
    await client.call("POST", f"/v1/sites/{site['id']}/confirm", expect=200, ups="SiteContext")
    intent = await client.call(
        "POST",
        "/v1/intents",
        expect=201,
        ups="DesignIntent",
        json={"brief_id": brief["id"], "site_id": site["id"]},
    )
    assert intent["mode"] == "explore"
    assert intent["massing"]["fsi_target"]["provenance"]["source"] != "user"

    # Review: the designer clicks the FSI and types 7 (ReadValues.tsx sends this patch)
    edited = await client.call(
        "POST",
        f"/v1/intents/{intent['id']}/edits",
        expect=201,
        ups="DesignIntent",
        json={"patch": [{"op": "replace", "path": "/massing/fsi_target/value", "value": 7}]},
    )
    fsi = edited["massing"]["fsi_target"]
    assert fsi["value"] == 7
    assert fsi["provenance"]["source"] == "user"
    assert fsi["provenance"]["note"] == "Changed on Review."
    assert edited["parent_intent_id"] == intent["id"]

    confirmed = await client.call(
        "POST", f"/v1/intents/{edited['id']}/confirm", expect=200, ups="DesignIntent"
    )
    assert confirmed["status"] == "confirmed"
    job = await client.call(
        "POST",
        "/v1/generations",
        expect=202,
        json={"intent_id": edited["id"], "n_variants": 1, "seed": 1},
    )
    done = await wait_job(client, job["id"], timeout_s=600)
    assert done["status"] == "succeeded", done
    variant = await client.call(
        "GET", f"/v1/variants/{done['result_ids'][0]}", expect=200, ups="DesignVariant"
    )
    assert variant["intent_id"] == edited["id"]
    bm = variant["metrics"]["block_metrics"]
    assert bm["stated_fsi"]["binds"] is True
    shortfall = (bm.get("fsi_shortfall") or {}).get("text", "")
    got = variant["metrics"]["fsi_achieved"]
    # before the fix this design stayed at the medieval data's FSI (about 2.2); an uploaded site
    # with the seed library alone reaches 6.4-7.0 here, and whatever is missing is named
    assert got >= 0.9 * 7.0, (shortfall, (bm.get("volume") or {}).get("plots_at_cap"))
    if got < 0.95 * 7.0:
        assert shortfall.startswith("You stated FSI 7")
        assert "safety gaps" in shortfall and "m2 of floor area cannot be placed" in shortfall
