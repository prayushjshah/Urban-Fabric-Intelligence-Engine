"""Scenario generator: deterministic 2-15 ha sites, briefs with ground truth, fixed held-out set."""

from __future__ import annotations

import json
from collections import Counter

import numpy as np
from pingala_rnd import scenarios as sc
from pingala_rnd.briefs import TYPOLOGIES, draw_asks, make_brief
from pingala_rnd.geometry import MAX_HA, MIN_HA, cut_site
from pingala_rnd.scenarios import GENERIC_LIMITS


def test_generation_is_deterministic(mumbai_area, paris_area) -> None:
    a = sc.generate([mumbai_area, paris_area], 30)
    b = sc.generate([mumbai_area, paris_area], 30)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    c = sc.generate([mumbai_area, paris_area], 30, master_seed=99)
    assert json.dumps(a, sort_keys=True) != json.dumps(c, sort_keys=True)


def test_sites_are_2_to_15_ha_inside_the_tile(mumbai_area, paris_area) -> None:
    items = sc.generate([mumbai_area, paris_area], 40)
    assert len(items) == 40
    for s in items:
        assert MIN_HA <= s["site"]["area_ha"] <= MAX_HA
        assert s["site"]["kind"] in ("blocks", "parcel", "lshape")
        assert 0 < s["site"]["ring_coverage"] <= 1


def test_code_context_dcpr_only_for_mumbai(mumbai_area, paris_area) -> None:
    for s in sc.generate([mumbai_area, paris_area], 40):
        if s["city"] == "Mumbai":
            assert s["code"]["pack"] == "dcpr" and "user_limits" not in s["code"]
        else:
            assert s["code"] == {**s["code"], "pack": "generic", "user_limits": GENERIC_LIMITS}


def test_held_out_set_is_fixed_and_stratified(mumbai_area, paris_area) -> None:
    items = sc.generate([mumbai_area, paris_area], 50)
    evals = [s for s in items if s["split"] == "eval"]
    assert len(evals) == 10
    assert len({s["brief"]["typology"] for s in evals}) == len(TYPOLOGIES)
    rounds = Counter(s["round"] for s in items if s["split"] == "train")
    assert sorted(rounds) == [1, 2, 3, 4] and sum(rounds.values()) == 40


def test_block_assembled_site(mumbai_area) -> None:
    rng = np.random.default_rng(5)
    site = cut_site(mumbai_area, rng, 4.0, "blocks")
    assert site is not None and site.is_valid
    assert MIN_HA * 10_000 <= site.area <= MAX_HA * 10_000


def test_briefs_carry_ground_truth_and_tags() -> None:
    rng = np.random.default_rng(1)
    brief = make_brief(rng, "towers", language="en", over_ambitious=True)
    assert brief.asks["typology"] == "towers"
    assert "over_ambitious" in brief.tags and "lang:en" in brief.tags
    assert brief.asks.get("density", {}).get("value", 0) >= 6 or (
        brief.asks.get("height", {}).get("value", 0) >= 40
    )


def test_contradictory_briefs_state_both_sides() -> None:
    for seed in range(40):
        rng = np.random.default_rng(seed)
        asks = draw_asks(rng, "grid", contradictory=True, over_ambitious=False)
        kind = asks["contradiction"]
        if kind == "low_dense":
            assert asks["height"]["value"] <= 3 and asks["density"]["value"] >= 3.5
        if kind == "carfree_traffic":
            assert asks["cars"] == "none" and asks["through_traffic"]


def test_hindi_and_marathi_briefs_are_devanagari() -> None:
    for lang in ("hi", "mr"):
        brief = make_brief(np.random.default_rng(2), "tod", language=lang)
        assert any("ऀ" <= ch <= "ॿ" for ch in brief.text)
        assert brief.language == lang


def test_scenarios_round_trip_as_jsonl(tmp_path, paris_area) -> None:
    items = sc.generate([paris_area], 5)
    path = tmp_path / "s.jsonl"
    sc.save(items, path)
    assert sc.load(path) == items
