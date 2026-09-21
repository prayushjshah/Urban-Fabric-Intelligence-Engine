"""Spike helper: generate our kernel's design options for the Mumbai demo site and dump them.

Runs in the ROOT workspace env (it drives the real gateway/site/intent/generator in-process, like
``services/gateway/tests/integration/test_real_journey.py``), not in the opengen venv::

    uv run python services/opengen/spike/kernel_options.py D:/pingala-data/external/opengen-work/kernel

Writes ``site.json`` (confirmed + constrained SiteContext) and ``options.json`` (DesignVariants).
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SAMPLE_SITE = REPO / "samples" / "mumbai-demo-site.geojson"
BRIEF = "A medieval European city with a modern twist that supports car traffic"
ENV = {
    "PINGALA_ENV": "test",
    "PINGALA_MOCKS": "ingest,fabric,perception,knowledge",
    "INTENT_URL": "inprocess",
    "SITE_URL": "inprocess",
    "GENERATOR_URL": "inprocess",
    "LOCAL_LLM_URL": "",
    "GEMINI_API_KEY": "",  # rule-based brief reader: nothing leaves the machine
}


async def main(out: Path, n: int) -> None:
    os.environ.update(ENV)
    from pingala_common.config import reset_settings
    from pingala_gateway.testing import GatewayHarness, wait_job

    reset_settings()
    with tempfile.TemporaryDirectory() as tmp:
        h = await GatewayHarness.start(Path(tmp), pingala_mocks=ENV["PINGALA_MOCKS"],
                                       intent_url="inprocess", site_url="inprocess",
                                       generator_url="inprocess")
        try:
            c = h.client("spike@studio.test")
            pid = (await c.call("POST", "/v1/projects", expect=201, json={"name": "spike"}))["id"]
            brief = await c.call("POST", f"/v1/projects/{pid}/briefs", expect=201,
                                 json={"text": BRIEF})
            site = await c.call(
                "POST", f"/v1/projects/{pid}/sites", expect=201,
                files={"file": ("site.geojson", SAMPLE_SITE.read_bytes(), "application/json")},
                data={"adjacent_roads": json.dumps([{"width_m": 18, "side": "south"}])})
            await c.call("POST", f"/v1/sites/{site['id']}/confirm", expect=200)
            r = await c.request("POST", f"/v1/sites/{site['id']}/constraints", json={
                "code_pack": "dcpr", "zone": "residential", "inputs": {"area_type": "suburbs"}})
            assert r.status_code == 200, r.text
            site = r.json()
            intent = await c.call("POST", "/v1/intents", expect=201,
                                  json={"brief_id": brief["id"], "site_id": site["id"]})
            await c.call("POST", f"/v1/intents/{intent['id']}/confirm", expect=200)
            job = await c.call("POST", "/v1/generations", expect=202, json={
                "intent_id": intent["id"], "n_variants": n, "seed": 42, "strategy": "options"})
            done = await wait_job(c, job["id"], timeout_s=1800)
            print("job", done["status"], len(done.get("result_ids") or []), file=sys.stderr)
            variants = [await c.call("GET", f"/v1/variants/{vid}", expect=200)
                        for vid in done.get("result_ids") or []]
        finally:
            await h.aclose()
            reset_settings()
    out.mkdir(parents=True, exist_ok=True)
    (out / "site.json").write_text(json.dumps(site), encoding="utf-8")
    (out / "options.json").write_text(json.dumps(variants), encoding="utf-8")
    print(f"{len(variants)} options -> {out}")


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 10))
