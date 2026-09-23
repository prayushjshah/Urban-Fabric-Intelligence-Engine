"""Conformance harness: scenarios, checks, oracle (fake transport), report, edit path, runner.

No test calls a real model: the oracle uses a fake transport and the Claude edit reader a fake
async reader. Areas are the synthetic grids of ``conftest.py`` (no D: access).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from pingala_rnd import scenarios as rnd_scenarios
from pingala_rnd.conformance import build as cb
from pingala_rnd.conformance import checks as ck
from pingala_rnd.conformance.grammar import TIER_COUNTS, draw_numbers, make_brief, make_edit
from pingala_rnd.conformance.oracle import (
    BATCH,
    Ledger,
    Oracle,
    batch_prompt,
    parse_batch,
    scenario_payload,
)
from pingala_rnd.conformance.report import build_report, cluster_key, delta, evaluate_scenario
from pingala_rnd.conformance.rootcause import root_cause
from pingala_rnd.conformance.runner import Workspace


@pytest.fixture(scope="module")
def base(paris_area, mumbai_area) -> list[dict[str, Any]]:
    return rnd_scenarios.generate([paris_area, mumbai_area], 60)


@pytest.fixture(scope="module")
def conf(base) -> list[dict[str, Any]]:
    return cb.generate(base, n=60)


# ------------------------------------------------------------------------------ scenarios


def test_generate_is_deterministic_and_complete(base, conf) -> None:
    again = cb.generate(base, n=60)
    assert json.dumps(conf, sort_keys=True) == json.dumps(again, sort_keys=True)
    assert len(conf) == 60 and len({s["id"] for s in conf}) == 60
    tiers = {s["tier"] for s in conf}
    assert tiers == set(TIER_COUNTS)
    heldout = [s for s in conf if s["split"] == "heldout"]
    assert 0.15 <= len(heldout) / len(conf) <= 0.3
    for s in conf:
        assert s["checks"]["hard"] and s["checks"]["edit_hard"] and s["checks"]["oracle"]
        assert s["edit"]["text"]
        if s["mode"] == "comply":
            assert s["code"]["pack"] == "dcpr"
        if s["code"]["pack"] == "generic":
            assert s["code"]["user_limits"] == {}
    assert any(s["area"]["key"] == cb.DEMO_KEY for s in conf)


def test_stated_numbers_are_consistent() -> None:
    rng = np.random.default_rng(1)
    for _ in range(300):
        st = draw_numbers(rng, 5.0)
        assert not ({"fsi", "units", "population", "bua_m2"} & set(st)) or len(
            {"fsi", "units", "population", "bua_m2"} & set(st)) == 1
        assert not ("height_max_m" in st and "storeys_max" in st)
        if "fsi" in st:
            assert 0.8 <= st["fsi"] <= 8.0
            if "height_max_m" in st:
                assert st["height_max_m"] >= 3.2 * np.ceil(st["fsi"] / 0.3) - 2
        if "height_max_m" in st:
            assert 12 <= st["height_max_m"] <= 250


def test_edit_is_never_a_noop_on_the_brief() -> None:
    rng = np.random.default_rng(7)
    for _ in range(200):
        brief = make_brief("numbers", rng, 4.0)
        edit = make_edit(rng, brief)
        if brief.stated.get("car_free"):
            assert edit.type != "car_free"
        if edit.type == "set_fsi" and "fsi" in brief.stated:
            assert abs(edit.params["fsi"] - brief.stated["fsi"]) >= 0.9


def test_contradiction_checks_surface(conf) -> None:
    for s in conf:
        ids = {c["id"] for c in s["checks"]["hard"]}
        assert ("contradiction.surfaced" in ids) == bool(s["brief"]["contradiction"])


# ------------------------------------------------------------------------------ checks


def _m(**over: Any) -> dict[str, Any]:
    m = {"fsi": 3.0, "built_area_m2": 30000.0, "height_max_m": 40.0, "floors_max": 12,
         "open_share": 0.25, "block_area_m2": 4000.0, "street_pattern": "grid",
         "pedestrian_share": 0.1, "on_street_parking": 0, "typology_dominant": "slab",
         "typology": "slab", "spacing_violations": 0, "street_issues": 0, "edges": 10,
         "narrow_edges": 0, "buildings": 20, "heights_ok": True, "passed": True, "violations": 0,
         "baseline": None, "fsi_goal": 3.0, "shortfall_text": None, "plots_at_cap": {}}
    m.update(over)
    return m


def _run(orig: dict[str, Any], intent: dict[str, Any] | None = None,
         edit: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"id": "C0001", "status": "done",
            "site_caps": {"code_fsi": 2.2, "code_height_m": 32.0, "code_height_fixed_m": None,
                          "site_area_m2": 10000.0},
            "original": {"intent": intent or {"fsi_target": 3.0, "fsi_source": "user"},
                         "top": orig, "briefed": orig},
            "edit": edit or {"status": "not_understood"}}


SCEN = {"mode": "explore", "code": {"pack": "generic"}}


def test_fsi_check_pass_explained_and_engine_cap() -> None:
    check = ck._c("stated.fsi", "original", "fsi_target", target=3.0, basis="fsi")
    assert ck.evaluate_hard(check, _run(_m(fsi=2.9)), SCEN)["status"] == "pass"
    legit = _m(fsi=2.0, shortfall_text="caps bind", plots_at_cap={"brief_height": 8,
                                                                    "intent_height": 2})
    r = ck.evaluate_hard(check, _run(legit), SCEN)
    assert r["status"] == "pass" and r["reason"] == "explained"
    engine = _m(fsi=2.0, shortfall_text="caps bind", plots_at_cap={"intent_height": 9,
                                                                     "plot_size": 1})
    r = ck.evaluate_hard(check, _run(engine), SCEN)
    assert r["status"] == "fail" and r["reason"] == "short:intent_height"
    missed = ck.evaluate_hard(check, _run(_m(fsi=1.0), {"fsi_target": 1.2, "fsi_source": "data"}),
                              SCEN)
    assert missed["reason"] == "not_read"
    assert ck.evaluate_hard(check, _run(_m(fsi=3.5)), SCEN)["reason"] == "overshoot"


def test_comply_caps_the_stated_fsi_at_the_code() -> None:
    check = ck._c("stated.fsi", "original", "fsi_target", target=5.0, basis="fsi")
    comply = {"mode": "comply", "code": {"pack": "dcpr"}}
    assert ck.evaluate_hard(check, _run(_m(fsi=2.2)), comply)["status"] == "pass"
    code = ck._c("mode.comply_code_fsi", "original", "comply_code_fsi")
    assert ck.evaluate_hard(code, _run(_m(fsi=2.6)), comply)["status"] == "fail"
    height = ck._c("mode.comply_code_height", "original", "comply_code_height")
    assert ck.evaluate_hard(height, _run(_m(height_max_m=64.0)), comply)["status"] == "na"
    fixed = _run(_m(height_max_m=64.0))
    fixed["site_caps"]["code_height_fixed_m"] = 32.0
    assert ck.evaluate_hard(height, fixed, comply)["status"] == "fail"
    honest = ck._c("mode.comply_honest", "original", "comply_honest")
    assert ck.evaluate_hard(honest, _run(_m(passed=True, violations=2)), comply)["status"] == "fail"


def test_height_cap_and_reach() -> None:
    cap = ck._c("stated.height_cap", "original", "height_cap", target_m=30.0)
    reach = ck._c("stated.height_reach", "original", "height_reach", target_m=30.0)
    assert ck.evaluate_hard(cap, _run(_m(height_max_m=30.3)), SCEN)["status"] == "pass"
    over = ck.evaluate_hard(cap, _run(_m(height_max_m=45.0),
                                      {"height_max_m": 51.0, "height_max_source": "data"}), SCEN)
    assert over["status"] == "fail" and over["reason"] == "not_read"
    read = _run(_m(height_max_m=45.0), {"height_max_m": 51.0, "signals": {"storeys_max": 9}})
    assert ck.evaluate_hard(cap, read, SCEN)["reason"] == "intent_above"
    assert ck.evaluate_hard(reach, _run(_m(fsi=3.0, fsi_goal=3.0)), SCEN)["status"] == "na"
    short = _m(fsi=1.5, fsi_goal=3.0, height_max_m=18.0, plots_at_cap={"intent_height": 5})
    r = ck.evaluate_hard(reach, _run(short), SCEN)
    assert r["status"] == "fail" and r["reason"] == "tallest_short:intent_height"


def test_reach_allows_a_floor_of_granularity_and_a_legitimate_cap() -> None:
    """Checks 1.1.0. Evidence from the 2026-09-23 baseline: a stated 18 m cap gives 5 whole
    floors = 16.0 m and the sixth (19.2 m) would break the cap, yet the check asked for 16.2 m;
    and a safety floor that stops the FSI short (``plot_size``, ``plate_shrinks_with_height``)
    is the same reason ``fsi_target`` already accepts. An engine cap still fails."""
    reach = ck._c("edit.height_reach", "original", "height_reach", target_m=18.0)
    at_cap = _m(fsi=1.5, fsi_goal=3.0, height_max_m=16.0, plots_at_cap={"brief_height": 6})
    r = ck.evaluate_hard(reach, _run(at_cap), SCEN)
    assert r["status"] == "pass" and r["reason"] == "at_cap_within_a_floor"
    tall = ck._c("stated.height_reach", "original", "height_reach", target_m=160.0)
    safety = _m(fsi=0.6, fsi_goal=4.2, height_max_m=48.0, shortfall_text="caps bind",
                plots_at_cap={"plate_shrinks_with_height": 2})
    r = ck.evaluate_hard(tall, _run(safety), SCEN)
    assert r["status"] == "pass" and r["reason"] == "explained:plate_shrinks_with_height"
    engine = _m(fsi=0.6, fsi_goal=4.2, height_max_m=48.0, shortfall_text="caps bind",
                plots_at_cap={"intent_height": 5, "plot_size": 1})
    r = ck.evaluate_hard(tall, _run(engine), SCEN)
    assert r["status"] == "fail" and r["reason"] == "tallest_short:intent_height"
    # a storey reach is granular by one whole floor, not by 3.2 m
    st = ck._c("stated.storeys_reach", "original", "storeys_reach", floors=5)
    on_cap = _m(fsi=1.5, fsi_goal=3.0, floors_max=5, plots_at_cap={"brief_height": 3})
    assert ck.evaluate_hard(st, _run(on_cap), SCEN)["status"] == "pass"
    low = _m(fsi=1.5, fsi_goal=3.0, floors_max=2, plots_at_cap={"intent_height": 3})
    assert ck.evaluate_hard(st, _run(low), SCEN)["status"] == "fail"


def test_a_capped_amount_still_counts_as_read() -> None:
    """Checks 1.1.0. "1,320 housing units" on a Comply site: the amount was read (the density
    chain says ``primary:homes=used``) and the code then capped the converted FSI, so the
    provenance is ``code``. The old check called that ``not_read``."""
    check = ck._c("stated.units", "original", "fsi_target", amount=1320, basis="units")
    comply = {"mode": "comply", "code": {"pack": "dcpr"}}
    capped = {"fsi_target": 2.4, "fsi_source": "code",
              "fsi_chain": ["primary:homes=used", "primary:homes_fsi=used",
                            "statutory:code_fsi=cap"]}
    run = _run(_m(fsi=2.398), capped)
    run["site_caps"]["code_fsi"] = 2.4
    r = ck.evaluate_hard(check, run, comply)
    assert r["status"] == "pass", r
    never = {"fsi_target": 1.1, "fsi_source": "data", "fsi_chain": ["context:surroundings=used"]}
    assert ck.evaluate_hard(check, _run(_m(fsi=1.1), never), comply)["reason"] == "not_read"


def test_car_free_open_space_and_floors() -> None:
    car = ck._c("stated.car_free", "original", "car_free")
    ok = _run(_m(on_street_parking=0), {"car_access": "none"})
    assert ck.evaluate_hard(car, ok, SCEN)["status"] == "pass"
    park = _run(_m(on_street_parking=12), {"car_access": "none"})
    assert ck.evaluate_hard(car, park, SCEN)["reason"] == "on_street_parking"
    opn = ck._c("stated.open", "original", "open_min", share=0.3)
    assert ck.evaluate_hard(opn, _run(_m(open_share=0.29)), SCEN)["status"] == "pass"
    assert ck.evaluate_hard(opn, _run(_m(open_share=0.2)), SCEN)["status"] == "fail"
    for op in ("safety_spacing", "safety_streets", "safety_heights"):
        c = ck._c(op, "original", op)
        assert ck.evaluate_hard(c, _run(_m()), SCEN)["status"] == "pass"
    bad = _m(spacing_violations=2, narrow_edges=1, heights_ok=False)
    for op in ("safety_spacing", "safety_streets", "safety_heights"):
        assert ck.evaluate_hard(ck._c(op, "original", op), _run(bad), SCEN)["status"] == "fail"


def test_edit_checks_and_direction() -> None:
    applied = {"status": "applied", "intent": {"car_access": "full"},
               "top": _m(open_share=0.30), "briefed": _m(open_share=0.30)}
    run = _run(_m(open_share=0.25), edit=applied)
    d = ck._c("edit.direction.open_share", "edit", "direction", metric="open_share", sign=1)
    assert ck.evaluate_hard(d, run, SCEN)["status"] == "pass"
    down = ck._c("edit.direction.fsi", "edit", "direction", metric="fsi", sign=-1)
    assert ck.evaluate_hard(down, run, SCEN)["reason"] == "too_small"
    not_applied = _run(_m())
    app = ck._c("edit.applied", "edit", "edit_applied")
    r = ck.evaluate_hard(app, not_applied, SCEN)
    assert r["status"] == "fail" and r["reason"] == "edit_not_understood"
    blocked = ck.evaluate_hard(d, not_applied, SCEN)
    assert blocked["status"] == "na" and blocked["reason"] == "edit_not_applied"


def test_edit_keeps_stated_values_it_does_not_replace(conf) -> None:
    for s in conf:
        ids = {c["id"] for c in s["checks"]["edit_hard"]}
        stated = s["brief"]["stated"]
        if s["edit"]["type"] == "more_green" and "height_max_m" in stated:
            assert "edit.keep.height_cap" in ids
        if s["edit"]["type"] == "set_fsi":
            assert "edit.keep.fsi" not in ids and "edit.fsi" in ids


# ------------------------------------------------------------------------------ oracle


def _answer(key: str, **over: Any) -> dict[str, Any]:
    a = {
        "key": key,
        "fsi": {"expected": 3.0, "lo": 2.5, "hi": 3.5, "why": "x"},
        "height_max_m": {"expected": 40, "lo": 30, "hi": 50, "why": "x"},
        "block_area_m2": {"expected": 4000, "lo": 3000, "hi": 6000, "why": "x"},
        "open_share": {"expected": 0.25, "lo": 0.2, "hi": 0.3, "why": "x"},
        "pedestrian_share": {"expected": 0.1, "lo": 0.0, "hi": 0.2, "why": "x"},
        "typology": {"primary": "slab", "acceptable": ["tower_in_park"], "why": "x"},
        "street_pattern": {"value": "grid", "why": "x"},
        "car_access": {"value": "full", "why": "x"},
        "edit": {"effects": [{"metric": "open_share", "direction": "up", "ratio_lo": 1.1,
                              "ratio_hi": 1.4, "why": "x"}], "why": "x"},
        "unmeasured": [],
    }
    a.update(over)
    return a


def test_payload_sends_no_ids_or_geometry(conf) -> None:
    s = {**conf[0], "site_summary": {"city": "Paris", "area_ha": 3.0}}
    payload = scenario_payload(s, "s1")
    assert set(payload) == {"key", "brief", "site", "edit"}
    text, keys = batch_prompt([s])
    assert keys == ["s1"] and s["id"] not in text and "coordinates" not in text
    assert str(s["seed"]) not in text


def test_parse_batch_validates_and_cleans() -> None:
    bad_effect = _answer("s2")
    bad_effect["edit"]["effects"].append({"metric": "units", "direction": "up"})
    pct = _answer("s3", open_share={"expected": 25, "lo": 20, "hi": 30, "why": "percent"})
    text = "```json\n" + json.dumps({"answers": [_answer("s1"), bad_effect, pct,
                                                  {"key": "s4"}]}) + "\n```"
    got, problems = parse_batch(text, ["s1", "s2", "s3", "s4"])
    assert set(got) == {"s1", "s2", "s3"}
    assert len(got["s2"]["edit"]["effects"]) == 1
    assert got["s3"]["open_share"]["hi"] == pytest.approx(0.3)
    assert any("s4" in p for p in problems) and any("dropped" in p for p in problems)


def test_oracle_batches_caches_and_respects_budget(tmp_path: Path, conf) -> None:
    calls: list[str] = []

    async def fake(stdin: str, system: str) -> tuple[str | None, str | None]:
        calls.append(stdin)
        n = stdin.count('"key"')
        return json.dumps({"answers": [_answer(f"s{i + 1}") for i in range(n)]}), None

    scen = conf[:25]
    oracle = Oracle(tmp_path, fake, "fake", budget=2)
    status = oracle.run(scen, log=lambda _: None)
    assert len(calls) == 2 and status["stopped"] == "budget"
    assert len(oracle.answers()) == 2 * BATCH
    oracle.ledger.budget = 10
    status = oracle.run(scen, log=lambda _: None)
    assert len(calls) == 3 and status["answered"] == 25
    assert Oracle(tmp_path, fake, "fake", 10).run(scen, log=lambda _: None)["calls"] == 0
    assert Ledger(tmp_path / "oracle" / "calls.jsonl").used() == 3


def test_oracle_stops_cleanly_on_quota(tmp_path: Path, conf) -> None:
    async def quota(stdin: str, system: str) -> tuple[str | None, str | None]:
        return None, "quota"

    status = Oracle(tmp_path, quota, "fake").run(conf[:12], log=lambda _: None)
    assert status["stopped"] == "cli:quota" and status["stopped_at"] == conf[0]["id"]


def test_oracle_checks_band_and_stage() -> None:
    fam = {"id": "oracle.fsi", "kind": "oracle", "subject": "original", "metric": "fsi"}
    ans = _answer("s1")
    assert ck.evaluate_oracle(fam, ans, _run(_m(fsi=3.8)))["status"] == "pass"  # +10% band
    low = ck.evaluate_oracle(fam, ans, _run(_m(fsi=1.0), {"fsi_target": 3.0}))
    assert low["reason"] == "kernel_low"
    low = ck.evaluate_oracle(fam, ans, _run(_m(fsi=1.0), {"fsi_target": 1.2}))
    assert low["reason"] == "intent_low"
    typ = {"id": "oracle.typology", "kind": "oracle", "subject": "original", "metric": "typology"}
    assert ck.evaluate_oracle(typ, ans, _run(_m(typology_dominant="tower_in_park")))[
        "status"] == "pass"
    assert ck.evaluate_oracle(typ, None, _run(_m()))["status"] == "na"


def test_edit_oracle_direction_and_magnitude() -> None:
    ans = _answer("s1")
    up = {"status": "applied", "intent": {}, "top": _m(open_share=0.30)}
    r = ck.evaluate_edit_oracle(ans, _run(_m(open_share=0.25), edit=up))
    assert r[0]["status"] == "pass"
    big = {"status": "applied", "intent": {}, "top": _m(open_share=0.60)}
    assert ck.evaluate_edit_oracle(ans, _run(_m(open_share=0.25), edit=big))[0]["reason"] == (
        "magnitude:too_big")
    same = {"status": "applied", "intent": {}, "top": _m(open_share=0.25)}
    assert ck.evaluate_edit_oracle(ans, _run(_m(open_share=0.25), edit=same))[0][
        "reason"].startswith("direction:")


# ------------------------------------------------------------------------------ report


def test_report_rates_clusters_and_delta(tmp_path: Path, conf) -> None:
    ws = Workspace(tmp_path, tmp_path)
    cb.save(conf, ws.scenarios)
    ws.runs("base").mkdir(parents=True)
    for s in conf[:20]:
        rec = _run(_m(fsi=1.0, shortfall_text="caps", plots_at_cap={"intent_height": 5}),
                   {"fsi_target": 3.0, "fsi_source": "user", "car_access": "full"})
        rec["id"] = s["id"]
        (ws.runs("base") / f"{s['id']}.json").write_text(json.dumps(rec), encoding="utf-8")
    Oracle(tmp_path, None)._save_answers({s["id"]: _answer("s1") for s in conf[:10]})
    rep = build_report(ws, "base", claude_label=None)
    assert rep["summary"]["runs"]["done"] == 20
    assert rep["summary"]["top"]["hard_original"]["rate"] is not None
    assert set(rep["per_tier"]) == set(TIER_COUNTS)
    assert rep["clusters"] and all("root_cause" in c for c in rep["clusters"])
    assert (ws.reports / "checks-base.jsonl").is_file()
    d = delta(rep, rep)
    assert all(v["change"] in (0.0, None) for v in d.values())


def test_missing_run_is_not_counted_and_error_is(conf) -> None:
    s = conf[0]
    assert evaluate_scenario(s, None, None)[0]["status"] == "na"
    assert evaluate_scenario(s, {"status": "error", "error": "x"}, None)[0]["status"] == "fail"


def test_root_cause_points_at_code() -> None:
    rc = root_cause("hard:original:fsi_target:short:intent_height")
    assert rc["stage"].startswith("builder") and any(":" in w for w in rc["where"])
    assert any("s4_massing.py:" in w for w in rc["where"])
    rc = root_cause("hard:edit:edit_applied:edit_not_understood")
    assert any("mock.py:" in w for w in rc["where"])
    key = cluster_key({"kind": "oracle", "subject": "edit", "id": "oracle.edit.fsi", "op": "fsi",
                       "reason": "direction:same_not_up"})
    assert key == "oracle:edit:edit.fsi:direction:same_not_up"
    assert root_cause(key)["stage"] == "edit reader + kernel"


# ------------------------------------------------------------------------------ edit path + run


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    from pingala_rnd.library import open_store

    return open_store(tmp_path_factory.mktemp("library"))  # seed library only


def _paris(conf, tier: str = "numbers") -> dict[str, Any]:
    return next(s for s in conf if s["city"] == "Paris" and s["tier"] == tier)


def test_edit_path_rules_and_fake_model(conf, paris_area, store) -> None:
    from pingala_intent.edits import EditChange, EditOption, EditReading
    from pingala_rnd.conformance.editpath import EditPath
    from pingala_rnd.pipeline import build_intent, build_site

    s = _paris(conf)
    site = build_site(s, paris_area)
    intent = build_intent(s, site, store)
    rules = EditPath()
    taller = rules.apply(intent, site, "make it taller")
    assert taller["status"] == "applied" and "/massing/height_max" in taller["changed"]
    # RFC-0020: a stated value in an edit binds without a model (``stated_edits.py``)
    stated = rules.apply(intent, site, "make it FSI 7")
    assert stated["status"] == "applied" and stated["changed"]["/massing/fsi_target"] == 7
    assert rules.apply(intent, site, "make it feel like Siena")["status"] in (
        "applied", "not_understood", "no_change")

    async def fake(prompt: Any, *, cache: bool = True) -> EditReading:
        assert "Designer's request" in prompt.user_text()
        return EditReading(question="Which?", options=[
            EditOption(id="a", label="More parks", changes=[
                EditChange(path="/open_space/ratio", op="increase", value=0.1)]),
            EditOption(id="b", label="More trees", changes=[
                EditChange(path="/open_space/tree_cover_target", op="increase", value=0.1)]),
        ])

    model = EditPath(fake, "fake-model")
    out = model.apply(intent, site, "greener")
    assert out["status"] == "options_chosen" and "/open_space/ratio" in out["changed"]
    assert out["options"] == ["More parks", "More trees"]


def test_run_scenario_end_to_end(conf, paris_area, store) -> None:
    from pingala_rnd.conformance.editpath import EditPath
    from pingala_rnd.conformance.runner import run_scenario

    s = _paris(conf)
    s = {**s, "edit": {"type": "taller", "text": "make it taller", "params": {}}}
    rec = run_scenario(s, paris_area, store, EditPath(), n_options=2)
    again = run_scenario(s, paris_area, store, EditPath(), n_options=2)
    assert rec["status"] == "done" and rec["edit"]["status"] == "applied"
    assert rec["original"]["top"]["content_hash"] == again["original"]["top"]["content_hash"]
    for part in ("original", "edit"):
        m = rec[part]["top"]
        assert m["fsi"] > 0 and m["buildings"] > 0 and m["street_pattern"] in (
            "grid", "mixed", "organic")
    rows = evaluate_scenario(s, rec, _answer("s1"))
    assert {r["status"] for r in rows} <= {"pass", "fail", "na"}
