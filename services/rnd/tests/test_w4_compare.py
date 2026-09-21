"""W4 tooling: Explore by default, sharded workers, recorded facts and the before/after compare."""

from __future__ import annotations

import json

from pingala_rnd.compare import compare, like_for_like_fidelity
from pingala_rnd.pipeline import option_facts, provenance_counts, scenario_mode
from pingala_rnd.runner import shard_of
from pingala_rnd.store import Store, run_key


def test_scenarios_run_in_explore_unless_they_set_comply() -> None:
    assert scenario_mode({"code": {"pack": "dcpr"}}) == "explore"
    assert scenario_mode({"mode": "comply"}) == "comply"
    assert scenario_mode({"code": {"pack": "dcpr", "mode": "comply"}}) == "comply"


def test_shards_are_disjoint_and_cover_every_scenario() -> None:
    ids = [f"S{i:04d}" for i in range(1, 201)]
    shards = [{s for s in ids if shard_of(s, 3) == k} for k in range(3)]
    assert set().union(*shards) == set(ids)
    assert sum(len(s) for s in shards) == len(ids)
    assert all(shards)
    assert all(shard_of(s, 1) == 0 for s in ids)


def test_provenance_counts_and_facts() -> None:
    intent = {
        "mode": "explore",
        "massing": {
            "fsi_target": {"value": 2.1, "provenance": {"source": "data"}},
            "height_mean": {"value": 14.0, "provenance": {"source": "user"}},
        },
        "facade": {"bay_width": {"value": 4.5, "provenance": {"source": "default"}}},
        "brief_reading": {"x": {"value": 1, "provenance": {"source": "default"}}},
    }
    assert provenance_counts(intent) == {"data": 1, "user": 1, "default": 1}
    variant = {
        "mode": "explore",
        "metrics": {"fsi_achieved": 1.8, "block_metrics": {"volume": {
            "goal_m2": 100.0, "built_m2": 90.0, "shortfall_m2": 10.0, "plots_at_cap": {"a": 2}}}},
        "previews": {"as_designed": {"spacing_violations": 0}},
    }
    facts = option_facts(variant)
    assert facts["fsi"] == 1.8 and facts["shortfall_m2"] == 10.0
    assert facts["spacing_violations"] == 0 and facts["plots_at_cap"] == {"a": 2}


def _delivered(fsi: float) -> dict[str, float]:
    return {"floors_max": 5.0, "floors_mean": 4.0, "height_mean_m": 13.0, "height_max_m": 16.0,
            "fsi": fsi, "open_space_ratio": 0.3, "tree_cover": 0.2, "central_park_m2": 0.0,
            "pedestrian_share": 0.1, "on_street_parking": 0.0, "orientation_entropy": 0.5,
            "coverage": 0.3, "buildings": 40.0}


def _store(path, judge_version: str, fsi: float, with_target: bool) -> None:
    store = Store(path)
    store.ensure("eval", 0, 0, ["S1"])
    key = run_key("eval", 0, "S1")
    store.begin(key)
    record = {"versions": {"kernel": "k"}, "mode": "explore" if with_target else None}
    if with_target:
        record["fsi_target"] = {"value": 2.0, "source": "brief", "tier": "primary"}
    option = {"rank": 0, "judge": {"judge_version": judge_version, "gated_total": 0.6,
                                   "passed": True, "violations": 0, "fidelity": 0.7,
                                   "realism": 0.5, "delivered": _delivered(fsi)}}
    if with_target:
        option["facts"] = {"spacing_violations": 0, "plots_at_cap": {"party_wall": 3}}
    store.finish(key, record, [option], {"total": 1.0})
    store.close()


def test_compare_uses_the_same_ruler_on_both_eras(tmp_path) -> None:
    scenario = {"id": "S1", "site": {"area_ha": 3.0}, "code": {"pack": "generic"},
                "brief": {"asks": {"density": {"kind": "fsi", "value": 2.0}}}}
    scen = tmp_path / "scenarios.jsonl"
    scen.write_text(json.dumps(scenario) + "\n", encoding="utf-8")
    _store(tmp_path / "before.db", "0.1.0", 1.0, with_target=False)
    _store(tmp_path / "after.db", "0.2.0", 1.9, with_target=True)
    out = compare(tmp_path / "before.db", tmp_path / "after.db", scen, rounds=(0,))
    r0 = out["rounds"]["0"]
    assert r0["shared_scenarios"] == 1
    assert r0["before"]["like_for_like"]["fidelity_top_by_ask"]["density"] == 0.5
    assert r0["after"]["like_for_like"]["fidelity_top_by_ask"]["density"] == 0.95
    assert r0["before"]["fsi_vs_brief_ask"]["reached_share"] == 0.0
    assert r0["after"]["fsi_vs_brief_ask"]["reached_share"] == 1.0
    assert r0["after"]["fsi_vs_intent_target"]["plots_at_cap_top"] == {"party_wall": 3}
    assert r0["before"]["spacing"]["options_recorded"] == 0
    assert like_for_like_fidelity(scenario, {"judge": {}}) == {}
