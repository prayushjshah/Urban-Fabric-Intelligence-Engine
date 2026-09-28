"""Fitting the option ranking: preference pairs, the Bradley-Terry fit, the report.

No model is called and no kernel runs: the teacher's expectations and the option sets are made up,
so the right answer is known in advance. The synthetic teacher prefers **open space** (every
scenario's expectation is met exactly by the option with the largest open share), so a fit that
works must raise the open-space weight and must not raise the others.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pingala_rnd.rank import fit as ft
from pingala_rnd.rank import pairs as P
from pingala_rnd.rank import report as R

OBJ = list(ft.ORDER)


def band(value: float, width: float = 0.1) -> dict[str, Any]:
    return {"expected": value, "lo": value * (1 - width), "hi": value * (1 + width), "why": "fake"}


def answer(**over: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "fsi": band(2.0),
        "height_max_m": band(20.0),
        "block_area_m2": band(5000.0),
        "open_share": {"expected": 0.30, "lo": 0.28, "hi": 0.32, "why": "fake"},
        "pedestrian_share": {"expected": 0.20, "lo": 0.18, "hi": 0.22, "why": "fake"},
        "typology": {"primary": "closed_perimeter_block", "acceptable": ["terrace_row"]},
        "street_pattern": {"value": "grid"},
        "car_access": {"value": "limited"},
    }
    out.update(over)
    return out


def measured(**over: Any) -> dict[str, Any]:
    out = {"fsi": 2.0, "height_max_m": 20.0, "block_area_m2": 5000.0, "open_share": 0.30,
           "pedestrian_share": 0.20, "street_pattern": "grid", "coverage": 0.3,
           "orientation_entropy": 0.5, "height_mean_m": 14.0, "tower_share": 0.0,
           "court_blocks": 0.5, "typology_dominant": "closed_perimeter_block",
           "typology": "closed_perimeter_block", "plots_at_cap": {}, "passed": True,
           "violations": 0, "spacing_violations": 0, "street_issues": 0, "narrow_edges": 0,
           "heights_ok": True, "buildings": 20, "blocks": 6, "floors_max": 6, "edges": 8,
           "on_street_parking": 0, "tree_cover": 0.2, "built_area_m2": 10_000.0}
    out.update(over)
    return out


def scenario(sid: str, split: str = "train", stated: dict[str, Any] | None = None
             ) -> dict[str, Any]:
    """A conformance scenario with the checks the harness would have built."""
    from pingala_rnd.conformance.checks import hard_checks, oracle_families

    base = {"id": sid, "split": split, "tier": "site_only", "mode": "explore",
            "seed": 1, "code": {"pack": "generic"},
            "brief": {"text": "Design this site.", "stated": stated or {}, "feel": [],
                      "place": None, "contradiction": None, "tier": "site_only"},
            "edit": {"type": "more_green", "text": "more green", "params": {}}}
    base["checks"] = {"hard": hard_checks(base), "edit_hard": [],
                      "oracle": oracle_families(base)}
    return base


def option(sid: str, i: int, *, open_share: float, scores: dict[str, float] | None = None,
           passed: bool = True, decoy: bool = False) -> dict[str, Any]:
    """One option: its open share is what the teacher judges, its scores what the fit reads.

    With ``decoy``, ``realism`` moves *against* the open share and further, so today's equal
    weighting orders every pair the wrong way and only a change of weights can fix it."""
    s = {k: 0.5 for k in OBJ}
    s["open_space"] = open_share  # the objective that tracks what the teacher wants
    if decoy:
        s["realism"] = max(0.0, min(1.0, round(1.5 * (0.62 - open_share), 4)))
    s.update(scores or {})
    return {
        "variant_id": f"{sid}-v{i}", "place": i, "label": f"Option {i}", "index": i,
        "origin": "explore", "seed": str(100 + i), "passed": passed,
        "violations": 0 if passed else 1, "method": "data-positioned-v1",
        "character_method": "brief-fidelity-on-measured-form", "objectives": list(OBJ),
        "scores": s, "overall": sum(s.values()) / len(s),
        "ask_units": dict.fromkeys(OBJ, 0.0), "weight_source": dict.fromkeys(OBJ, "default"),
        "units": dict.fromkeys(OBJ, 1.0),
        "measured": measured(open_share=open_share),
    }


def dump(sid: str, shares: list[float], decoy: bool = False, **over: Any) -> dict[str, Any]:
    options = [option(sid, i, open_share=v, decoy=decoy) for i, v in enumerate(shares)]
    for i, extra in (over.get("options") or {}).items():
        options[i].update(extra)
    return {"id": sid, "status": "done", "split": over.get("split", "train"),
            "tier": "site_only", "mode": "explore", "site_caps": {"site_area_m2": 30_000.0},
            "n_options": len(options),
            "studies": {"original": {"intent": {"mode": "explore", "signals": {}},
                                     "engine_top": options[0]["variant_id"],
                                     "options": options}}}


# ------------------------------------------------------------------------------ closeness


def test_closeness_is_one_inside_the_bands_the_oracle_itself_uses() -> None:
    exp = band(2.0)  # lo 1.8, hi 2.2, widened by the oracle's 10% to 1.62 - 2.42
    assert P._closeness_number("fsi", exp, 2.0)[0] == 1.0
    assert P._closeness_number("fsi", exp, 2.42)[0] == 1.0
    assert P._closeness_number("fsi", exp, 4.84)[0] == pytest.approx(0.0)  # a factor of 2 out
    mid = P._closeness_number("fsi", exp, 3.0)[0]
    assert 0.0 < mid < 1.0
    assert P._closeness_number("fsi", exp, 3.5)[0] < mid  # further is worse
    assert P._closeness_number("fsi", exp, None)[0] == 0.0
    share = {"expected": 0.3, "lo": 0.28, "hi": 0.32}
    assert P._closeness_number("open_share", share, 0.30)[0] == 1.0
    assert P._closeness_number("open_share", share, 0.62)[0] == 0.0
    # 0.45 is 0.08 past the widened edge (0.37), and 0.25 out scores 0: 1 - 0.08 / 0.25
    assert P._closeness_number("open_share", share, 0.45)[0] == pytest.approx(0.68, abs=0.01)


def test_confidence_follows_the_room_the_teacher_left_itself() -> None:
    narrow = P._closeness_number("fsi", band(2.0, 0.05), 2.0)[1]
    wide = P._closeness_number("fsi", band(2.0, 0.6), 2.0)[1]
    assert narrow > wide >= 0.2
    sure = P._closeness_typology({"primary": "a", "acceptable": []}, "a")
    unsure = P._closeness_typology({"primary": "a", "acceptable": ["b", "c"]}, "a")
    assert sure == (1.0, 1.0) and unsure[1] == pytest.approx(1 / 3)
    assert P._closeness_typology({"primary": "a", "acceptable": ["b"]}, "b")[0] == 0.75
    assert P._closeness_typology({"primary": "a", "acceptable": ["b"]}, "z")[0] == 0.0
    assert P._closeness_pattern({"value": "grid"}, "mixed") == (0.5, 1.0)
    assert P._closeness_pattern({"value": "grid"}, "organic") == (0.0, 1.0)


def test_a_metric_the_brief_states_is_left_to_the_hard_check() -> None:
    s = scenario("C0001", stated={"fsi": 4.0})
    assert "fsi" in P.covered_metrics(s)
    agree = P.option_agreement(answer(), P.covered_metrics(s), measured(fsi=9.0))
    assert "fsi" not in agree["metrics"]  # the teacher does not judge a stated value
    assert agree["agreement"] == 1.0  # everything else matches exactly


# ------------------------------------------------------------------------------ pairs


def test_pairs_are_decisive_or_ties_and_only_decisive_ones_train(tmp_path: Path) -> None:
    rows = P.scenario_rows(scenario("C0001"), answer(), dump("C0001", [0.30, 0.30, 0.60, 0.05]))
    assert [o["agreement"] for o in rows["options"]][:2] == [1.0, 1.0]
    assert rows["best_agreement"] == 1.0
    assert [o["teacher_best"] for o in rows["options"]] == [True, True, False, False]
    pairs = P.scenario_pairs(rows)
    kinds = [p["kind"] for p in pairs]
    assert kinds.count("tie") == 1  # options 0 and 1 are the same design
    assert kinds.count("decisive") == 5
    # the decisive pairs point at the option with the open share the teacher expects
    got = next(p for p in pairs if p["a"].endswith("v0") and p["b"].endswith("v3"))
    assert got["winner"] == "a" and got["ds"]["open_space"] == pytest.approx(0.25)


def test_a_pair_the_compliance_gate_decides_is_not_a_weight_pair() -> None:
    d = dump("C0002", [0.30, 0.05])
    d["studies"]["original"]["options"][1].update(passed=False, violations=1)
    pairs = P.scenario_pairs(P.scenario_rows(scenario("C0002"), answer(), d))
    assert [p["kind"] for p in pairs] == ["gated"]  # the engine decides it before any weight


def test_the_hard_and_oracle_checks_are_the_harness_own(tmp_path: Path) -> None:
    rows = P.scenario_rows(scenario("C0003"), answer(), dump("C0003", [0.30, 0.90]))
    good, bad = rows["options"]
    assert good["hard_fail"] == [] and good["hard_judged"] >= 3  # the safety floors
    assert good["oracle_pass"] > bad["oracle_pass"]
    assert good["oracle_judged"] == bad["oracle_judged"]


# ------------------------------------------------------------------------------ the fit


#: the synthetic teacher wants a lot of open space, so that more of it is always better over the
#: range the options cover (the objective score has to be monotone in what the teacher wants, or no
#: linear weighting could fit it — which is itself the honest limit of this model)
WANTS_OPEN = {"expected": 0.60, "lo": 0.55, "hi": 0.65, "why": "fake"}


def built(n: int = 60, *, heldout_every: int = 5, spoil_heldout: bool = False) -> dict[str, Any]:
    """Scenarios whose teacher wants ``open_share`` 0.60; option i has less of it than option 0."""
    rows: dict[str, Any] = {}
    pairs: list[dict[str, Any]] = []
    for i in range(n):
        sid = f"C{i:04d}"
        split = "heldout" if i % heldout_every == 0 else "train"
        shares = [0.60, 0.50, 0.42, 0.35, 0.28, 0.20]
        if spoil_heldout and split == "heldout":
            shares = list(reversed(shares))  # the opposite preference, to catch a peek
        row = P.scenario_rows(scenario(sid, split), answer(open_share=WANTS_OPEN),
                              dump(sid, shares, decoy=True, split=split))
        row["split"] = split
        row["excluded_from_training"] = False
        rows[sid] = row
        for pair in P.scenario_pairs(row):
            pair["split"] = split
            pair["trainable"] = pair["kind"] == "decisive" and split == "train"
            pairs.append(pair)
    return {"version": P.PAIRS_VERSION, "label": "test", "study": "original",
            "teacher_prompt": "abc123", "teacher_model": "fake:teacher",
            "margin": P.MARGIN, "metrics": list(P.METRICS),
            "summary": P.summarise(rows, pairs, {}), "scenarios": rows, "pairs": pairs}


def test_the_fit_finds_the_objective_the_teacher_actually_cares_about() -> None:
    fitted = ft.fit_weights(built())
    units = fitted["units"]
    assert fitted["fit"]["ok"] and fitted["provenance"]["source"] == "fitted"
    assert units["open_space"] == max(units.values())
    assert units["open_space"] > 1.0 > min(units.values())
    # mean 1 (to the 4 decimals they are stored at): the brief's asks keep their force
    assert sum(units.values()) == pytest.approx(len(units), abs=1e-3)
    assert all(ft.UNIT_MIN <= u <= ft.UNIT_MAX for u in units.values())
    assert fitted["fit"]["pair_accuracy_train"] > fitted["fit"]["equal_weight_accuracy_train"]
    assert fitted["provenance"]["pairs"] > 0 and fitted["provenance"]["scenarios"] > 0
    assert fitted["provenance"]["teacher_prompt"] == "abc123"


def test_the_held_out_split_is_never_read_by_the_fit() -> None:
    """Spoiling the held-out labels must not move a single weight."""
    honest = ft.fit_weights(built())["units"]
    spoiled = ft.fit_weights(built(spoil_heldout=True))["units"]
    assert honest == spoiled


def test_the_fit_is_deterministic() -> None:
    a, b = ft.fit_weights(built()), ft.fit_weights(built())
    assert a["units"] == b["units"] and a["fit"]["descent"] == b["fit"]["descent"]


def test_the_ridge_strength_is_chosen_on_a_tuning_slice_of_the_training_split() -> None:
    fitted = ft.fit_weights(built())
    assert fitted["fit"]["lambda"] in ft.LAMBDAS
    assert fitted["fit"]["pairs"] in ft.PAIR_SETS
    assert len(fitted["fit"]["tuning"]["tried"]) == len(ft.LAMBDAS) * len(ft.PAIR_SETS)
    train = [sid for sid, r in built()["scenarios"].items() if r["split"] == "train"]
    tune = ft.tuning_ids(train)
    assert 0 < len(tune) < len(train)
    assert ft.tuning_ids(train) == tune  # stable, no seed state
    heldout = [sid for sid, r in built()["scenarios"].items() if r["split"] == "heldout"]
    assert not (tune & set(heldout))


def test_no_pairs_leaves_the_weights_alone() -> None:
    empty = {"pairs": [], "scenarios": {}, "version": P.PAIRS_VERSION}
    fitted = ft.fit_weights(empty)
    assert set(fitted["units"].values()) == {1.0}


# ------------------------------------------------------------------------------ the report


def test_re_ranking_with_equal_units_reproduces_the_engine_order() -> None:
    """The offline re-ranking must be the engine's own: equal units -> the stored order."""
    rows = P.scenario_rows(scenario("C0001"), answer(), dump("C0001", [0.9, 0.5, 0.3, 0.1]))
    # the stored places came from the engine's rank_key on the same scores
    assert R.shown(rows["options"], R.EQUAL_UNITS)["place"] == 0
    heavier = {**R.EQUAL_UNITS, "open_space": 3.0}
    assert R.shown(rows["options"], heavier)["place"] == 0  # already the highest open space
    lighter = dict.fromkeys(OBJ, 3.0)
    lighter["open_space"] = 0.25
    assert R.shown(rows["options"], lighter)["variant_id"] in {o["variant_id"]
                                                              for o in rows["options"]}


def test_the_report_shows_before_and_after_per_split_with_diversity(tmp_path: Path) -> None:
    b = built()
    fitted = ft.fit_weights(b)

    class WS:
        root = tmp_path

    rep = R.build_report(WS(), "test", b, fitted)
    assert set(rep["splits"]) == {"train", "heldout", "all"}
    heldout = rep["splits"]["heldout"]
    assert heldout["after"]["agreement"] >= heldout["before"]["agreement"]
    assert heldout["after"]["hard"]["rate"] == 1.0  # the ranking never breaks a hard check here
    assert rep["summary"]["units"] == fitted["units"]
    assert rep["units"]["before"] == R.EQUAL_UNITS
    div = heldout["after"]["diversity"]
    assert div["within_set_rank"]["open_share"]["mean"] is not None
    assert div["labels"]["street_pattern"]["kinds"] == 1
    tables = R.tables(rep)
    assert "Objective | Default unit before | Fitted" in tables["rank:weights"]
    out = tmp_path / "README.md"
    out.write_text("<!-- rank:results -->\nold\n<!-- /rank:results -->\n", "utf-8")
    R.write_markdown(rep, out)
    assert "Top-ranked option" in out.read_text("utf-8")


def test_a_ranking_that_collapses_onto_one_shape_is_reported_as_such() -> None:
    """A weighting that always picks the same morphology must show a zero diversity index."""
    rows = []
    for i in range(10):
        sid = f"C{i:04d}"
        d = dump(sid, [0.30, 0.60])
        # option 1 is the same shape in every scenario; make it the only one a weighting picks
        for j, o in enumerate(d["studies"]["original"]["options"]):
            o["scores"] = {**o["scores"], "realism": float(j)}
            o["measured"] = measured(open_share=0.3 + 0.3 * j, fsi=2.0 + j)
            o["form"] = None
        rows.append(P.scenario_rows(scenario(sid), answer(), d))
    collapsed = {**R.EQUAL_UNITS, "realism": 3.0}
    got = R.measure(rows, collapsed)
    assert got["diversity"]["within_set_rank"]["fsi"]["mean"] == 1.0
    assert got["diversity"]["within_set_rank"]["fsi"]["sd"] == 0.0
    assert got["diversity"]["index"] == 0.0  # every scenario shows the same extreme


def test_the_orchestrator_keeps_every_shard_busy_and_restarts_a_dead_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One worker per shard, restarted as soon as *it* ends — never waiting for another shard.

    A conformance site can take 7 minutes where the median takes 30 seconds, so a round that waits
    for every shard leaves most workers idle. No kernel runs here: the worker is a fake that writes
    one dump per launch."""
    import types

    from pingala_rnd.rank import dump as D

    ws = types.SimpleNamespace(root=tmp_path, source=tmp_path, logs=tmp_path / "logs")
    ids = [f"C{i:04d}" for i in range(6)]
    launched: list[int] = []

    class FakePopen:
        def __init__(self, cmd: list[str], env: Any = None) -> None:
            shard = int(cmd[cmd.index("--shard") + 1])
            shards = int(cmd[cmd.index("--shards") + 1])
            launched.append(shard)
            todo = [s for s in D.pending(ws, "t", ids) if D.shard_of(s, shards) == shard]
            if todo:  # one scenario per launch, so the loop has to relaunch this shard
                D._write(D.options_dir(ws, "t") / f"{todo[0]}.json.gz",
                         {"id": todo[0], "status": "done"})
            self.returncode = 1 if len(launched) == 1 else 0  # the first one dies

        def poll(self) -> int:
            return self.returncode

    monkeypatch.setattr(D.subprocess, "Popen", FakePopen)
    counts = D.run_label(ws, "t", ids, workers=2, batch=1, poll_s=0.0)
    assert counts == {"done": 6, "pending": 0}
    assert len(launched) >= 6 and set(launched) == {0, 1}
    assert "restarting" in (tmp_path / "logs" / "rank-dump.log").read_text("utf-8")


def test_the_deadline_stops_launching_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import types

    from pingala_rnd.rank import dump as D

    ws = types.SimpleNamespace(root=tmp_path, source=tmp_path, logs=tmp_path / "logs")
    monkeypatch.setattr(D.subprocess, "Popen", lambda *a, **k: pytest.fail("past the deadline"))
    counts = D.run_label(ws, "t", ["C0001"], workers=1, deadline_s=-1.0, poll_s=0.0)
    assert counts["pending"] == 1  # resumable: it simply covers fewer scenarios
    assert "deadline reached" in (tmp_path / "logs" / "rank-dump.log").read_text("utf-8")


def test_the_pairs_file_round_trips(tmp_path: Path) -> None:
    path = P.save_pairs(built(10), tmp_path / "pairs.json")
    again = json.loads(path.read_text("utf-8"))
    assert again["summary"]["scenarios"] == 10
    assert again["summary"]["pairs"]["decisive"] > 0
    assert ft.fit_weights(again)["units"] == ft.fit_weights(built(10))["units"]
