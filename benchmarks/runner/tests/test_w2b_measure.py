"""The W2b runner measures a variant from its geometry (committed Mumbai demo fixtures only)."""

from __future__ import annotations

import json
from pathlib import Path

from pingala_kernel import generate

from benchmarks.runner.w2b_briefs import measure

FIXTURES = Path(__file__).resolve().parents[3] / "libs" / "kernel" / "tests" / "fixtures"


def test_measure_reads_uses_open_space_parking_and_bare_land() -> None:
    site = json.loads((FIXTURES / "mumbai_demo_site.json").read_text(encoding="utf-8"))
    intent = json.loads((FIXTURES / "mumbai_demo_intent.json").read_text(encoding="utf-8"))
    v = generate(intent, site, 1)
    got = measure(v, site)
    assert got["fsi"] == v["metrics"]["fsi_achieved"]
    assert abs(sum(got["uses"].values()) - 1.0) < 0.01
    assert 0 < got["public"] <= 1 and got["served"] is not None
    assert got["empty_silent"] == 0
    blocks = sum(1 for _ in v["blocks"])
    assert blocks and got["bare_m2"] < 0.01 * site["area_ha"] * 1e4
    assert set(got["parking"]) == {"on_street", "podium", "basement"}
    assert got["broken"] == len(v["constraint_report"]["violations"])
