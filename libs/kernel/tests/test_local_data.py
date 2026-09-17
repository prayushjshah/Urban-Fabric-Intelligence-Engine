"""T025: the kernel pins local data versions and labels rules made on provisional data."""

from __future__ import annotations

import copy
from typing import Any

from pingala_kernel import generate
from pingala_kernel.rules import PROVISIONAL_DATA_NOTE
from pingala_schema import factories as f
from pingala_schema import iter_errors
from pingala_schema.invariants import has_provisional_data


def test_provisional_local_data_is_pinned_and_noted(
    intent: dict[str, Any], site: dict[str, Any]
) -> None:
    plain = generate(intent, site, seed=7)
    provisional_site = copy.deepcopy(site)
    provisional_site["local_data"] = f.local_data("provisional")
    variant = generate(intent, provisional_site, seed=7)

    assert not list(iter_errors("DesignVariant", variant))
    cells = provisional_site["local_data"]["cells"]
    assert variant["version_stamp"]["data_versions"] == sorted(cells, key=lambda c: c["cell_key"])
    assert has_provisional_data(variant) and not has_provisional_data(plain)
    assert all(PROVISIONAL_DATA_NOTE in r["provenance"]["note"] for r in variant["rules"])
    notes = [r["provenance"].get("note", "") for r in plain["rules"]]
    assert not any(PROVISIONAL_DATA_NOTE in note for note in notes)
    # local data status never changes geometry; the same inputs stay byte-identical
    assert variant["content_hash"] == plain["content_hash"]
    assert generate(intent, provisional_site, seed=7) == variant


def test_verified_local_data_is_pinned_without_notice(
    intent: dict[str, Any], site: dict[str, Any]
) -> None:
    verified_site = copy.deepcopy(site)
    verified_site["local_data"] = f.local_data("verified")
    variant = generate(intent, verified_site, seed=7)
    versions = variant["version_stamp"]["data_versions"]
    assert versions and not any(v["version_id"].startswith("provisional:") for v in versions)
    notes = [r["provenance"].get("note", "") for r in variant["rules"]]
    assert not any(PROVISIONAL_DATA_NOTE in note for note in notes)


def test_unavailable_local_data_pins_nothing(intent: dict[str, Any], site: dict[str, Any]) -> None:
    no_data = copy.deepcopy(site)
    no_data["local_data"] = {
        "status": "unavailable",
        "layers": [],
        "notice": "We couldn't get local data for this place right now.",
    }
    variant = generate(intent, no_data, seed=7)
    assert "data_versions" not in variant["version_stamp"]
