"""``/v1/precedents/search`` sends only UPS 1.3.0 ``PrecedentMatch`` objects (RFC-0004)."""

from __future__ import annotations

from typing import Any

import pytest
from pingala_common.errors import PingalaError
from pingala_gateway.routes.library import checked_matches
from pingala_gateway.testing import GatewayHarness

pytestmark = [pytest.mark.contract]


def match(**extra: Any) -> dict[str, Any]:
    return {
        "sample_id": "5ADP5KHJM2XEDG2V7TFSBVKH5D",
        "name": "Siena",
        "similarity": 0.8,
        "headline": {
            "metrics": [
                {
                    "analysis_id": "form.fsi",
                    "label": "Built intensity (FSI)",
                    "value": 2.1,
                    "unit": "",
                    "estimated": False,
                }
            ],
            "analysis_versions": {"form.fsi": "0.2.0"},
        },
        **extra,
    }


@pytest.mark.asyncio
async def test_search_returns_validated_precedent_matches(gateway: GatewayHarness) -> None:
    client = gateway.client("ana@studio-a.test")
    matches = await client.call(
        "POST",
        "/v1/precedents/search",
        expect=200,
        json={"query": "courtyard pol houses", "k": 3},
        ups="PrecedentMatch",
        many=True,
    )
    assert len(matches) == 3
    for m in matches:
        assert len(m["headline"]["metrics"]) <= 4
        assert set(m["headline"]["analysis_versions"]) >= {
            h["analysis_id"] for h in m["headline"]["metrics"]
        }
        assert m["vector_origins"]["feel"] == "synthetic-seed"  # placeholder feel is labelled
        assert set(m.get("components", {})) <= {"text"} and "metrics" not in m


def test_checked_matches_rejects_invalid_or_unversioned_matches() -> None:
    assert checked_matches([match()]) == [match()]
    assert checked_matches({"modalities": ["text"], "matches": [match()]}) == [match()]
    old_shape = {k: v for k, v in match().items() if k != "headline"}
    old_shape["headline_metrics"] = {}
    unversioned = match()
    unversioned["headline"]["analysis_versions"] = {}
    for bad in (old_shape, unversioned, match(similarity=1.5)):
        with pytest.raises(PingalaError) as err:
            checked_matches([bad])
        assert err.value.code == "INTERNAL" and "couldn't check" in err.value.message
