"""RFC-0012 context-continuity benchmark: sites, provenance, before/after and the golden report."""

from __future__ import annotations

import json

import pytest
from pingala_schema import is_valid

from benchmarks.runner import context_continuity as cc
from benchmarks.runner import golden


@pytest.fixture(scope="module")
def sites() -> dict[str, dict]:
    return cc.load_sites()


def test_context_sites_are_valid_with_recorded_provenance(sites: dict[str, dict]) -> None:
    assert set(sites) == {"mumbai-demo", "amsterdam-jordaan", "nyc-greenwich-village"}
    for name, site in sites.items():
        assert is_valid("SiteContext", site), name
        assert len(site["context"]["streets"]) >= 50, name
        prov = json.loads((cc.SITES / name / "provenance.json").read_text(encoding="utf-8"))
        streets = [d for d in prov if d["layer"] == "streets"]
        assert streets and all(d["licence"] and d["terms_url"] and d["collected_at"] for d in prov)
        sources = {s["source"] for s in site["context"]["streets"]}
        assert sources <= {d["source_id"] for d in streets}


def test_mumbai_demo_before_and_after(sites: dict[str, dict]) -> None:
    intent = json.loads(cc.INTENT.read_text(encoding="utf-8"))
    r = cc.run_site(sites["mumbai-demo"], intent, [1])
    before, after = r["summary"]["before"], r["summary"]["after"]
    assert r["stubs"] == 12
    assert after["street_continuity"] >= 0.6 > before["street_continuity"]
    assert after["pass_rate"] == before["pass_rate"] == 1.0
    md = cc.to_markdown(
        {"generated_at": "t", "kernel": "k", "seeds": [1], "sites": {"mumbai-demo": r}}
    )
    assert "| mumbai-demo | 12 | before |" in md and "| after |" in md


def test_golden_report_carries_street_continuity() -> None:
    site = golden.discover_sites(golden.DEFAULT_SUITE, ["GS-01"])[0]
    result = golden.evaluate_site(site, golden.mock_provider)
    assert "street_continuity" in result and result["street_continuity"] is None
    report = golden.run_suite([site], golden.mock_provider, "mock")
    assert "Street continuity" in golden.to_markdown(report, [])
