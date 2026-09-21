"""RFC-0018: option ranking scores yield as closeness to the density hierarchy's FSI target.

W3 found the medieval demo brief's winner at FSI 1.09 while a 1.44 option lost against a data
target of 2.25: yield weighed only one default unit and was the design's FSI position among
comparable places. Now the target always carries a unit of weight (with its tier) and yield is
closeness to the target; in Explore mode the code does not cap it. Fixture places only.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from pingala_generator.scoring import ranking as rk
from pingala_generator.scoring import reference as R
from pingala_generator.scoring import score_option
from pingala_generator.scoring.objectives import binding_fsi_cap, fsi_goal
from pingala_kernel import generate
from pingala_kernel.typology import site_lonlat
from pingala_schema.factories import design_intent, fid, site_context

TARGET = 2.25


def _places(centre: tuple[float, float]) -> tuple[R.Place, ...]:
    out = []
    for i in range(8):
        values = {
            "fsi": (0.6 + 0.4 * i, 1.0),
            "coverage": (0.25 + 0.04 * i, 1.0),
            "intersection_density": (60.0 + 25 * i, 1.0),
            "block_area_m2": (9_000.0 - 700 * i, 1.0),
            "open_share": (0.04 + 0.02 * i, 1.0),
            "orientation_entropy": (0.5 + 0.05 * i, 1.0),
            "height_mean_m": (8.0 + 3 * i, 1.0),
            "height_max_m": (14.0 + 6 * i, 1.0),
            "height_std_m": (1.0 + 0.5 * i, 1.0),
            "pedestrian_share": (0.02 * i, 1.0),
        }
        out.append(
            R.Place(
                f"p{i}",
                f"P{i}",
                "Testcity",
                "south_asia",
                "Aw",
                (centre[0] + 0.001 * i, centre[1]),
                values,
            )
        )
    return tuple(out)


def _medieval(intent: dict[str, Any], mode: str) -> dict[str, Any]:
    out = copy.deepcopy(intent)
    out["mode"] = mode
    out["brief_reading"] = {
        "brief_id": str(fid("brief:medieval")),
        "signals": {"style_keywords": ["medieval"], "car_access": "full", "through_traffic": True},
        "reader": "rules:brief-reader-v1",
    }
    out["massing"]["fsi_target"]["value"] = TARGET
    out["massing"]["fsi_basis"] = {
        "tier": "secondary",
        "chain": [
            {
                "tier": "secondary",
                "key": "character",
                "status": "used",
                "value": TARGET,
                "unit": "ratio",
                "note": "The brief's character (medieval) matched to measured places.",
            }
        ],
    }
    return out


def _option(variant: dict[str, Any], fsi: float, junctions: float) -> dict[str, Any]:
    v = copy.deepcopy(variant)
    v["metrics"]["fsi_achieved"] = fsi
    v["metrics"]["block_metrics"]["intersections_per_km2"] = junctions
    return v


@pytest.fixture(scope="module")
def setup() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], R.Reference]:
    intent, site = design_intent("GS-01", "confirmed"), site_context("GS-01")
    centre = site_lonlat(site)
    assert centre is not None
    variant = generate(intent, site, 5)
    return intent, site, variant, R.locate(_places(centre), site)


def test_medieval_winner_moves_toward_the_target(
    setup: tuple[dict[str, Any], dict[str, Any], dict[str, Any], R.Reference],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    intent, site, variant, ref = setup
    intent = _medieval(intent, "explore")
    # W3's case: a lower-FSI option with better junctions against a denser one
    low = _option(variant, 1.09, 250.0)
    high = _option(variant, 1.44, 120.0)

    def best(options: list[dict[str, Any]]) -> dict[str, Any]:
        scored = [(score_option(o, intent, site, reference=ref), o) for o in options]
        return max(scored, key=lambda t: t[0]["scores"]["overall"])[1]

    now = best([low, high])
    with monkeypatch.context() as m:  # W3's ranking: yield = FSI position, no target weight
        m.setattr(rk, "fsi_target", lambda _intent: None)
        before = best([low, high])
    assert before["metrics"]["fsi_achieved"] == 1.09
    assert now["metrics"]["fsi_achieved"] == 1.44
    assert abs(now["metrics"]["fsi_achieved"] - TARGET) < abs(
        before["metrics"]["fsi_achieved"] - TARGET
    )
    ranking = score_option(high, intent, site, reference=ref)["ranking"]
    w = ranking["weights"]["yield"]
    assert w["source"] == "data" and w["units"] == 2
    assert any("secondary tier" in b for b in w["because"])
    detail = ranking["detail"]["yield"]
    assert detail["target"]["fsi"] == TARGET and detail["target"]["tier"] == "secondary"
    assert ranking["scores"]["yield"] == pytest.approx(1 - abs(1.44 - TARGET) / TARGET, abs=1e-3)


def test_explore_mode_never_caps_the_target_with_the_code() -> None:
    site = {
        "hard_constraints": [
            {
                "id": str(fid("hc:fsi")),
                "kind": "fsi_max",
                "value": 2.4,
                "provenance": {"source": "code", "code_ref": {"pack": "dcpr", "clause": "x"}},
            }
        ]
    }
    intent = {"massing": {"fsi_target": {"value": 3.5}}}
    assert fsi_goal({**intent, "mode": "comply"}, site) == 2.4
    assert binding_fsi_cap(site, {"mode": "explore"}) is None
    assert fsi_goal({**intent, "mode": "explore"}, site) == 3.5
    # a user's own FSI limit binds in both modes
    user = copy.deepcopy(site)
    user["hard_constraints"].append(
        {
            "id": str(fid("hc:user")),
            "kind": "fsi_max",
            "value": 3.0,
            "provenance": {"source": "user", "user_ref": {"user_id": str(fid("u"))}},
        }
    )
    assert fsi_goal({**intent, "mode": "explore"}, user) == 3.0
