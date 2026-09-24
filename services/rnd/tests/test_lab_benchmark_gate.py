"""The frozen benchmark, the regression gate, and the oracle distillation.

Nothing here calls a model: the oracle answers are literals shaped like the cached ones.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pingala_rnd.conformance import distil as cd
from pingala_rnd.lab import benchmark as bm
from pingala_rnd.lab import gate as gt
from pingala_rnd.lab.records import ExperimentStore, make_record

CITIES = {
    "mumbai": ["Mumbai"],
    "india_other": ["Pune", "Ahmedabad", "Delhi"],
    "europe": ["Paris", "London", "Berlin"],
    "us": ["New York", "Savannah"],
}


def a_scenario(i: int, *, city: str, tier: str, split: str = "heldout",
               stated: dict[str, Any] | None = None, mode: str = "explore") -> dict[str, Any]:
    return {
        "id": f"C{i:04d}",
        "tier": tier,
        "split": split,
        "mode": mode,
        "city": city,
        "area": {"key": f"area-{city.lower().replace(' ', '-')}"},
        "site": {"geometry": {"type": "Polygon", "coordinates": [[[i, 0], [i + 1, 0], [i, 1],
                                                                 [i, 0]]]},
                 "area_ha": 5.0 + i % 7, "kind": "parcel", "ring_coverage": 0.9},
        "code": {"pack": "dcpr" if city == "Mumbai" else "generic"},
        "brief": {"text": f"Brief {i} in {city}.", "stated": dict(stated or {}), "place": None,
                  "feel": [], "contradiction": None},
        "edit": {"type": "more_green", "text": "more green", "params": {}},
    }


def a_set(n_per: int = 30) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    i = 1
    for bucket, cities in CITIES.items():
        for k in range(n_per):
            city = cities[k % len(cities)]
            tier = "numbers" if k % 2 else "place"
            stated = {"fsi": 2.0 + (k % 5)} if tier == "numbers" else {}
            out.append(a_scenario(i, city=city, tier=tier, stated=stated,
                                  mode="comply" if bucket == "mumbai" and k % 3 == 0
                                  else "explore"))
            i += 1
    for k in range(n_per):  # edge cases
        out.append(a_scenario(i, city="Paris",
                              tier="contradiction" if k % 2 else "site_only"))
        i += 1
    for k in range(20):  # training scenarios the benchmark must never touch
        out.append(a_scenario(i + k, city="Paris", tier="numbers", split="train"))
    return out


# ------------------------------------------------------------------------------ the benchmark


def test_the_benchmark_fills_the_consultants_quotas_from_the_held_out_split() -> None:
    payload = bm.build(a_set())
    assert len(payload["briefs"]) == 100
    counts = bm.describe(payload)["by_region"]
    assert counts == {"mumbai": 20, "india_other": 20, "europe": 20, "us": 20, "edge": 20}
    assert len(payload["sites"]) == 50
    assert payload["coverage_notes"] == []


def test_the_benchmark_is_held_out_only() -> None:
    scenarios = a_set()
    training = {s["id"] for s in scenarios if s["split"] == "train"}
    payload = bm.build(scenarios)
    assert not (set(bm.training_exclusions(payload)) & training)


def test_sites_are_distinct_from_the_briefs_so_150_scenarios_are_frozen() -> None:
    payload = bm.build(a_set())
    briefs, sites = set(bm.brief_ids(payload)), set(bm.site_ids(payload))
    assert not (briefs & sites)
    assert len(bm.training_exclusions(payload)) == 150
    assert len({s["site_hash"] for s in payload["sites"]}) == 50


def test_the_benchmark_is_deterministic_and_hash_verified(tmp_path: Path) -> None:
    one, two = bm.build(a_set()), bm.build(a_set())
    assert one["hash"] == two["hash"]
    assert bm.verify(one)
    path = tmp_path / "frozen.json"
    bm.save(one, path)
    assert bm.load(path)["hash"] == one["hash"]


def test_a_tampered_benchmark_is_refused(tmp_path: Path) -> None:
    payload = bm.build(a_set())
    payload["briefs"] = payload["briefs"][:-1]  # someone quietly drops a hard case
    path = tmp_path / "frozen.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="hash does not match"):
        bm.load(path)


def test_an_edge_tier_counts_as_an_edge_case_whatever_its_city() -> None:
    assert bm.region_of({"tier": "contradiction", "city": "Mumbai"}) == "edge"
    assert bm.region_of({"tier": "site_only", "city": "New York"}) == "edge"
    assert bm.region_of({"tier": "numbers", "city": "Mumbai"}) == "mumbai"
    assert bm.region_of({"tier": "numbers", "city": "Atlantis"}) == "other"


def test_a_quota_that_cannot_be_met_is_said_not_hidden() -> None:
    thin = [s for s in a_set() if s["city"] != "New York" and s["city"] != "Savannah"]
    payload = bm.build(thin)
    assert any("us:" in note for note in payload["coverage_notes"])
    assert len(payload["briefs"]) < 100


# ------------------------------------------------------------------------------ the gate


def a_run(store: ExperimentStore, group: str, scenarios: list[dict[str, Any]], *,
          fsi_factor: float = 1.0, violations: float = 0.0, realism: float = 0.50,
          wall: float = 19.0, spacing: float = 0.0, design_salt: str = "a") -> None:
    writer = store.writer(group, "s0")
    for s in scenarios:
        target = (s["brief"]["stated"] or {}).get("fsi")
        writer.write(make_record(
            source="conformance", run_group=group, status="shown", seed=1,
            brief_hash="b", site_hash="s", kernel_version="0.9.0", schema_version="1.10.0",
            scenario_id=s["id"], view="original_top",
            geometry_metrics={"fsi": (float(target) * fsi_factor) if target else 1.5,
                              "spacing_violations": spacing},
            code_metrics={"mode": s["mode"], "violations": violations,
                          "compliant": violations == 0},
            judge_scores={"realism": realism},
            wall_time_s=wall,
            design_hash=f"sha256:{design_salt}-{s['id']}",
        ))
    store.compact(group)


def test_the_gate_passes_an_unchanged_engine(tmp_path: Path) -> None:
    scenarios = a_set()
    payload = bm.build(scenarios)
    ids = bm.brief_ids(payload)
    by_id = {s["id"]: s for s in scenarios}
    with ExperimentStore(tmp_path) as store:
        a_run(store, "old", [by_id[i] for i in ids])
        a_run(store, "new", [by_id[i] for i in ids])
        before = gt.measure(store, "old", scenario_ids=ids, scenarios=by_id)
        after = gt.measure(store, "new", scenario_ids=ids, scenarios=by_id)
        determinism, differing = gt.determinism_rate(store, "old", "new", ids)
        assert gt.determinism_rate(store, "new", "new", ids) == (None, [])  # itself proves nothing
    assert determinism == 1.0 and differing == []
    result = gt.evaluate(before, after, fidelity_old=0.93, fidelity_new=0.93,
                         determinism=determinism, fuzz_failures=0)
    assert result["decision"] == gt.PASS and result["ships"]
    assert result["not_measured"] == []


def test_compliance_falling_in_comply_rejects_the_build(tmp_path: Path) -> None:
    scenarios = a_set()
    payload = bm.build(scenarios)
    ids = bm.brief_ids(payload)
    by_id = {s["id"]: s for s in scenarios}
    with ExperimentStore(tmp_path) as store:
        a_run(store, "old", [by_id[i] for i in ids])
        a_run(store, "new", [by_id[i] for i in ids], violations=1.0)
        before = gt.measure(store, "old", scenario_ids=ids, scenarios=by_id)
        after = gt.measure(store, "new", scenario_ids=ids, scenarios=by_id)
    assert before["comply_compliance"] == 1.0
    assert after["comply_compliance"] == 0.0
    result = gt.evaluate(before, after, fidelity_old=0.9, fidelity_new=0.9, determinism=1.0,
                         fuzz_failures=0)
    assert result["decision"] == gt.REJECT
    row = next(r for r in result["rows"] if r["name"] == "comply_hard_compliance")
    assert row["verdict"] == gt.REJECT


def test_a_determinism_failure_rejects_and_names_the_scenarios(tmp_path: Path) -> None:
    scenarios = a_set()
    ids = bm.brief_ids(bm.build(scenarios))
    by_id = {s["id"]: s for s in scenarios}
    with ExperimentStore(tmp_path) as store:
        a_run(store, "new", [by_id[i] for i in ids], design_salt="a")
        a_run(store, "new-again", [by_id[i] for i in ids[:1]], design_salt="b")
        rate, differing = gt.determinism_rate(store, "new", "new-again", ids)
    assert rate == 0.0 and differing == ids[:1]
    result = gt.evaluate({"records": 1}, {"records": 1}, determinism=rate,
                         determinism_differing=differing, fuzz_failures=0)
    assert result["decision"] == gt.REJECT
    row = next(r for r in result["rows"] if r["name"] == "determinism")
    assert ids[0] in row["detail"]


def test_a_two_point_drop_in_fidelity_or_fsi_hit_rate_rejects(tmp_path: Path) -> None:
    scenarios = a_set()
    ids = bm.brief_ids(bm.build(scenarios))
    by_id = {s["id"]: s for s in scenarios}
    with ExperimentStore(tmp_path) as store:
        a_run(store, "old", [by_id[i] for i in ids], fsi_factor=1.0)
        a_run(store, "new", [by_id[i] for i in ids], fsi_factor=0.5)
        before = gt.measure(store, "old", scenario_ids=ids, scenarios=by_id)
        after = gt.measure(store, "new", scenario_ids=ids, scenarios=by_id)
    assert before["fsi_hit_rate"] == 1.0 and after["fsi_hit_rate"] == 0.0
    assert gt.evaluate(before, after, determinism=1.0, fuzz_failures=0)["decision"] == gt.REJECT
    small = gt.evaluate(before, before, fidelity_old=0.930, fidelity_new=0.915,
                        determinism=1.0, fuzz_failures=0)
    assert small["decision"] == gt.PASS  # 1.5 points is inside the 2-point rule
    big = gt.evaluate(before, before, fidelity_old=0.930, fidelity_new=0.900,
                      determinism=1.0, fuzz_failures=0)
    assert big["decision"] == gt.REJECT


def test_a_wall_time_rise_is_flagged_not_rejected(tmp_path: Path) -> None:
    scenarios = a_set()
    ids = bm.brief_ids(bm.build(scenarios))
    by_id = {s["id"]: s for s in scenarios}
    with ExperimentStore(tmp_path) as store:
        a_run(store, "old", [by_id[i] for i in ids], wall=19.0)
        a_run(store, "new", [by_id[i] for i in ids], wall=26.0)
        before = gt.measure(store, "old", scenario_ids=ids, scenarios=by_id)
        after = gt.measure(store, "new", scenario_ids=ids, scenarios=by_id)
    result = gt.evaluate(before, after, fidelity_old=0.9, fidelity_new=0.9, determinism=1.0,
                         fuzz_failures=0)
    assert result["decision"] == gt.INVESTIGATE
    assert not result["ships"]
    row = next(r for r in result["rows"] if r["name"] == "wall_time_mean_s")
    assert row["verdict"] == gt.INVESTIGATE


def test_an_unmeasured_row_is_never_a_pass() -> None:
    result = gt.evaluate({"records": 1}, {"records": 1})
    assert "determinism" in result["not_measured"]
    assert "fuzz_properties" in result["not_measured"]
    assert result["decision"] != gt.REJECT  # nothing regressed
    assert not result["ships"] or result["decision"] == gt.PASS
    table = gt.markdown(result)
    assert "not_measured" in table


def test_a_new_spacing_violation_rejects(tmp_path: Path) -> None:
    scenarios = a_set()
    ids = bm.brief_ids(bm.build(scenarios))
    by_id = {s["id"]: s for s in scenarios}
    with ExperimentStore(tmp_path) as store:
        a_run(store, "old", [by_id[i] for i in ids], spacing=0.0)
        a_run(store, "new", [by_id[i] for i in ids], spacing=2.0)
        before = gt.measure(store, "old", scenario_ids=ids, scenarios=by_id)
        after = gt.measure(store, "new", scenario_ids=ids, scenarios=by_id)
    result = gt.evaluate(before, after, determinism=1.0, fuzz_failures=0)
    assert result["decision"] == gt.REJECT
    assert next(r for r in result["rows"] if r["name"] == "spacing_safe")["verdict"] == gt.REJECT


def test_fidelity_comes_from_the_hard_checks() -> None:
    report = {"summary": {"top": {"all_hard": {"rate": 0.9296}}}}
    assert gt.fidelity_from_report(report) == 0.9296
    assert gt.fidelity_from_report(None) is None
    assert gt.fidelity_from_report({}) is None


# ------------------------------------------------------------------------------ distillation


def an_answer(**over: Any) -> dict[str, Any]:
    base = {
        "key": "s1",
        "fsi": {"expected": 3.0, "lo": 2.0, "hi": 4.0, "why": "x"},
        "height_max_m": {"expected": 20.0, "lo": 15.0, "hi": 25.0, "why": "x"},
        "block_area_m2": {"expected": 9000.0, "lo": 7000.0, "hi": 12000.0, "why": "x"},
        "open_share": {"expected": 0.2, "lo": 0.1, "hi": 0.3, "why": "x"},
        "pedestrian_share": {"expected": 0.1, "lo": 0.0, "hi": 0.3, "why": "x"},
        "typology": {"primary": "closed_perimeter_block", "acceptable": ["terrace_row"],
                     "why": "x"},
        "street_pattern": {"value": "grid", "why": "x"},
        "car_access": {"value": "limited", "why": "x"},
        "edit": {"effects": [{"metric": "open_share", "direction": "up", "ratio_lo": 1.1,
                              "ratio_hi": 1.5, "why": "x"}],
                 "typology_after": None, "street_pattern_after": None, "why": "x"},
        "unmeasured": [],
    }
    base.update(over)
    return base


def place_scenarios(n: int, place: str = "barcelona_eixample") -> list[dict[str, Any]]:
    out = []
    for i in range(1, n + 1):
        s = a_scenario(i, city="Barcelona", tier="place")
        s["brief"]["place"] = place
        out.append(s)
    return out


def test_a_place_rule_is_built_only_with_enough_evidence() -> None:
    scenarios = place_scenarios(6)
    answers = {s["id"]: an_answer() for s in scenarios[:3]}
    thin = cd.distil(scenarios, answers)
    assert "place:barcelona_eixample" not in thin["rules"]  # 3 < MIN_EVIDENCE
    answers = {s["id"]: an_answer() for s in scenarios}
    rich = cd.distil(scenarios, answers)
    rule = rich["rules"]["place:barcelona_eixample"]
    assert rule["metrics"]["block_area_m2"]["lo"] == 7000.0
    assert rule["metrics"]["block_area_m2"]["hi"] == 12000.0
    assert rule["metrics"]["block_area_m2"]["n"] == 6
    assert rule["evidence"]["n"] == 6
    assert rule["evidence"]["from"][:2] == ["C0001", "C0002"]
    assert rule["metrics"]["typology"]["primary"] == "closed_perimeter_block"
    assert "terrace_row" in rule["metrics"]["typology"]["acceptable"]


def test_the_median_keeps_one_odd_answer_from_opening_the_band() -> None:
    scenarios = place_scenarios(5)
    answers = {s["id"]: an_answer() for s in scenarios}
    answers["C0005"] = an_answer(block_area_m2={"expected": 90000.0, "lo": 1.0, "hi": 99999.0,
                                                "why": "an outlier"})
    rule = cd.distil(scenarios, answers)["rules"]["place:barcelona_eixample"]
    assert rule["metrics"]["block_area_m2"]["lo"] == 7000.0
    assert rule["metrics"]["block_area_m2"]["hi"] == 12000.0


def test_a_cached_answer_beats_a_rule_and_a_new_scenario_gets_the_rule() -> None:
    scenarios = place_scenarios(8)
    answers = {s["id"]: an_answer() for s in scenarios[:6]}
    distilled = cd.distil(scenarios, answers)
    cached, source = cd.expectation_for(scenarios[0], answers, distilled)
    assert source["source"] == "cached" and cached is not None
    fresh, source = cd.expectation_for(scenarios[7], answers, distilled)
    assert source["source"] == "distilled"
    assert fresh is not None
    assert fresh["block_area_m2"]["lo"] == 7000.0
    assert "distilled from 6 cached oracle answers" in fresh["block_area_m2"]["why"]
    assert source["keys"]["block_area_m2"] == "place:barcelona_eixample"


def test_a_metric_no_rule_covers_is_absent_not_guessed() -> None:
    scenarios = place_scenarios(6)
    answers = {s["id"]: an_answer(block_area_m2=None) for s in scenarios}
    distilled = cd.distil(scenarios, answers)
    fresh, _ = cd.expectation_for(a_scenario(99, city="Barcelona", tier="place"), answers,
                                  distilled)
    assert fresh is not None
    assert "block_area_m2" not in fresh
    assert "fsi" in fresh


def test_a_stated_fsi_is_its_own_shape() -> None:
    lo = a_scenario(1, city="Paris", tier="numbers", stated={"fsi": 1.0})
    hi = a_scenario(2, city="Paris", tier="numbers", stated={"fsi": 7.0})
    assert cd.shape_keys(lo)[0] == "fsi_band:lo"
    assert cd.shape_keys(hi)[0] == "fsi_band:very_high"
    assert cd.fsi_band(2.0) == "mid" and cd.fsi_band(4.0) == "high"


def test_a_site_only_brief_is_keyed_by_its_city() -> None:
    s = a_scenario(1, city="Singapore", tier="site_only")
    assert cd.shape_keys(s)[0] == "city:Singapore"
    assert cd.shape_keys(s)[-2:] == ["tier:site_only", "all"]


def test_a_place_and_a_feel_word_together_are_a_narrower_shape() -> None:
    s = a_scenario(1, city="Siena", tier="mix")
    s["brief"]["place"] = "siena"
    s["brief"]["feel"] = ["cozy"]
    assert cd.shape_keys(s)[0] == "place+feel:siena+cozy"
    assert cd.shape_keys(s)[1] == "place:siena"


def test_edit_effects_need_an_agreed_direction() -> None:
    scenarios = place_scenarios(8)
    up = an_answer()
    down = an_answer(edit={"effects": [{"metric": "open_share", "direction": "down",
                                        "ratio_lo": 0.5, "ratio_hi": 0.9, "why": "x"}],
                           "typology_after": None, "street_pattern_after": None, "why": "x"})
    mixed = {s["id"]: (up if i % 2 else down) for i, s in enumerate(scenarios)}
    assert "edit:more_green" not in cd.distil(scenarios, mixed)["edit_rules"]
    agreed = {s["id"]: up for s in scenarios}
    rule = cd.distil(scenarios, agreed)["edit_rules"]["edit:more_green"]
    assert rule["effects"][0]["direction"] == "up"
    assert rule["effects"][0]["ratio_lo"] == 1.1


def test_gaps_are_reported_and_the_oracle_budget_is_spent_on_them() -> None:
    covered = place_scenarios(6)
    new_city = [a_scenario(100 + i, city="Singapore", tier="site_only") for i in range(30)]
    scenarios = [*covered, *new_city]
    answers = {s["id"]: an_answer() for s in covered}
    distilled = cd.distil(scenarios, answers)
    thin = cd.thin_shapes(scenarios, answers, distilled)
    assert any(g["shape"] == "city:Singapore" for g in thin)
    picked = cd.pick_for_oracle(scenarios, answers, distilled, max_calls=2, batch=10)
    assert 0 < len(picked) <= 20
    assert all(p.startswith("C0") for p in picked)
    assert picked == sorted(picked)
    assert not (set(picked) & set(answers))  # never asks about something already cached


def test_coverage_counts_cached_and_distilled() -> None:
    covered = place_scenarios(6)
    extra = place_scenarios(10)[6:]
    scenarios = [*covered, *extra]
    answers = {s["id"]: an_answer() for s in covered}
    distilled = cd.distil(scenarios, answers)
    out = cd.coverage(scenarios, answers, distilled)
    assert out["by_source"]["cached"] == 6
    assert out["by_source"]["distilled"] == len(extra)
    assert out["metric_coverage"]["fsi"] == len(scenarios)


def test_distilled_rules_round_trip(tmp_path: Path) -> None:
    scenarios = place_scenarios(6)
    answers = {s["id"]: an_answer() for s in scenarios}
    distilled = cd.distil(scenarios, answers)
    digest = cd.save(distilled, tmp_path / "d.json")
    assert len(digest) == 64
    assert cd.load(tmp_path / "d.json") == distilled
