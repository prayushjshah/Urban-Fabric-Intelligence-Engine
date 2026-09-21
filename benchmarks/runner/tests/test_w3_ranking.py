"""The W3 runner judges an option's brief fidelity on its measured form (fixtures only)."""

from __future__ import annotations

import json
from pathlib import Path

from pingala_generator.scoring.reference import METRICS, Place, locate
from pingala_kernel import generate
from pingala_kernel.typology import site_lonlat
from pingala_rnd.judge import judge_asks

from benchmarks.runner.w3_ranking import ASKS, judge_fidelity

FIXTURES = Path(__file__).resolve().parents[3] / "libs" / "kernel" / "tests" / "fixtures"


def test_demo_brief_asks_and_judge_fidelity() -> None:
    assert [a.topic for a in judge_asks(ASKS["medieval"])] == [
        "cars",
        "street_pattern",
        "grain",
    ]
    assert [a.topic for a in judge_asks(ASKS["towers"])] == [
        "height",
        "height_min",
        "open_space",
        "typology",
        "uses",
    ]
    assert [a.topic for a in judge_asks(ASKS["courtyard"])] == [
        "height",
        "cars",
        "grain",
        "courtyards",
    ]
    site = json.loads((FIXTURES / "mumbai_demo_site.json").read_text(encoding="utf-8"))
    intent = json.loads((FIXTURES / "mumbai_demo_intent.json").read_text(encoding="utf-8"))
    centre = site_lonlat(site)
    assert centre is not None
    places = tuple(
        Place(
            f"p{i}",
            f"P{i}",
            "Testcity",
            "south_asia",
            "Aw",
            (centre[0] + 0.001 * i, centre[1]),
            {m: (1.0 + i, 1.0) for m in [*METRICS, "pedestrian_share"]},
        )
        for i in range(6)
    )
    v = generate(intent, site, 1)
    got = judge_fidelity("medieval", intent, v, site, locate(places, site))
    assert 0.0 <= got["fidelity"] <= 1.0
    assert set(got["asks"]) == {"cars", "street_pattern", "grain"}
    assert got["form"]["fsi"] == round(v["metrics"]["fsi_achieved"], 3)
