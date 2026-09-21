"""RFC-0018: Explore vs Comply in the kernel (constitution V scoped to Comply mode).

On the Mumbai demo fixture (DCPR 2034): in Comply mode the code binds and violations fail the
design; in Explore mode the design is made without the code's limits, then measured against them
(``constraint_report.baseline``): every rule it goes beyond is listed with the delta and it is
never labelled compliant with the code. Safety floors and the user's own limits bind in both.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from pingala_kernel import generate
from pingala_kernel.core import binding_site, design_mode
from pingala_schema import validate

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(scope="module")
def mumbai() -> tuple[dict[str, Any], dict[str, Any]]:
    site = json.loads((FIXTURES / "mumbai_demo_site.json").read_text(encoding="utf-8"))
    intent = json.loads((FIXTURES / "mumbai_demo_intent.json").read_text(encoding="utf-8"))
    return intent, site


def _mode(intent: dict[str, Any], mode: str) -> dict[str, Any]:
    out = copy.deepcopy(intent)
    out["mode"] = mode
    return out


def test_binding_site_drops_only_the_code(mumbai: tuple[dict[str, Any], dict[str, Any]]) -> None:
    _, site = mumbai
    user = {
        "id": "01J00000000000000000000USR",
        "kind": "height_max",
        "value": 40.0,
        "unit": "m",
        "provenance": {"source": "user", "user_ref": {"user_id": "01J00000000000000000000USR"}},
    }
    site = {**site, "hard_constraints": [*site["hard_constraints"], user]}
    free = binding_site(site)
    assert "code_pack" not in free
    assert free["hard_constraints"] == [user]
    assert site["code_pack"]["id"] == "dcpr"  # the full site is untouched
    assert design_mode({}) == "comply" and design_mode({"mode": "explore"}) == "explore"


def test_comply_is_unchanged_and_explore_reports_the_baseline(
    mumbai: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    intent, site = mumbai
    legacy = generate(intent, site, 3)  # an intent from before UPS 1.9.0: Comply, no mode
    comply = generate(_mode(intent, "comply"), site, 3)
    explore = generate(_mode(intent, "explore"), site, 3)
    for v in (legacy, comply, explore):
        validate("DesignVariant", v)
    assert "mode" not in legacy and comply["mode"] == "comply" and explore["mode"] == "explore"
    # Comply: the same geometry as before (the mode is only recorded)
    assert [b["footprint"] for b in comply["buildings"]] == [
        b["footprint"] for b in legacy["buildings"]
    ]
    assert comply["constraint_report"] == legacy["constraint_report"]
    assert "baseline" not in comply["constraint_report"]
    # Explore: the design's own report has no code violation; the code is the baseline
    report = explore["constraint_report"]
    assert all(v.get("source") != "code" for v in report["violations"])
    base = report["baseline"]
    assert base["pack"] == "dcpr" and base["label"] == "DCPR 2034"
    assert base["status"] == ("exceeds" if base["items"] else "within")
    for item in base["items"]:
        assert item["delta"] == pytest.approx(item["actual"] - item["limit"], abs=1e-3)
        assert item["code_ref"]["pack"] == "dcpr"
    assert base["fsi_permissible"] > 0


def test_explore_exceeding_fsi_states_the_delta(
    mumbai: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    from pingala_codepacks.baseline import baseline_fsi

    intent, site = mumbai
    # a site whose code allows very little FSI: the design goes beyond it and says by how much
    tight = copy.deepcopy(site)
    for hc in tight["hard_constraints"]:
        if hc["kind"] == "fsi_max":
            hc["value"] = 0.2
    base = baseline_fsi(tight)  # the seam: the pack's evaluation, else the site's evaluated value
    assert base is not None
    v = generate(_mode(intent, "explore"), tight, 3)
    report = v["constraint_report"]["baseline"]
    assert report["fsi_permissible"] == pytest.approx(base["value"], abs=1e-3)
    items = {i["kind"]: i for i in report["items"]}
    if v["metrics"]["fsi_achieved"] > base["value"]:
        assert report["status"] == "exceeds"
        fsi = items["fsi_max"]
        assert fsi["limit"] == pytest.approx(base["value"], abs=1e-3)
        assert fsi["delta_share"] == pytest.approx(
            v["metrics"]["fsi_achieved"] / base["value"] - 1, abs=1e-2
        )
        assert "not yet evaluated" in fsi["message"] and "DCPR 2034 allows FSI" in fsi["message"]


def test_switching_modes_never_relabels_a_design(
    mumbai: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    """FR-003: a variant carries its own mode and report; nothing is recomputed on read."""
    intent, site = mumbai
    comply = generate(_mode(intent, "comply"), site, 5)
    before = json.dumps(comply["constraint_report"], sort_keys=True)
    generate(_mode(intent, "explore"), site, 5)  # the project switches to Explore
    assert json.dumps(comply["constraint_report"], sort_keys=True) == before
    assert comply["mode"] == "comply"


def test_explore_is_deterministic(mumbai: tuple[dict[str, Any], dict[str, Any]]) -> None:
    intent, site = mumbai
    a = generate(_mode(intent, "explore"), site, 7)
    b = generate(_mode(intent, "explore"), site, 7)
    assert a["content_hash"] == b["content_hash"]
