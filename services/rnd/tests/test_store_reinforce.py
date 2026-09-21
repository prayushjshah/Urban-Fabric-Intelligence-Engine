"""Checkpoint store (atomic, crash-twice skip) and the reinforcement model built from it."""

from __future__ import annotations

import numpy as np
from pingala_rnd.memory import BRIEF_FEATURES, CONTEXT_FEATURES
from pingala_rnd.reinforce import fit, param_shift_by_typology, training_records
from pingala_rnd.runner import schedule
from pingala_rnd.store import Store, run_key


def _option(rank: int, total: float, height: float) -> dict:
    return {
        "rank": rank,
        "variant_id": f"v{rank}",
        "genome": {"height": 0.5},
        "params": {"/massing/height_mean": height},
        "judge": {"gated_total": total},
    }


def _record(i: int) -> dict:
    brief = [0.0] * len(BRIEF_FEATURES)
    brief[i % len(BRIEF_FEATURES)] = 1.0
    return {"brief_vec": brief, "context_vec": [0.0] * len(CONTEXT_FEATURES),
            "as_briefed": {"/massing/height_mean": 12.0}}


def test_crash_twice_is_skipped(tmp_path) -> None:
    store = Store(tmp_path / "runs.db")
    store.ensure("train", 1, 0, ["S1"])
    key = run_key("train", 1, "S1")
    assert store.begin(key)  # attempt 1 ... process dies (status stays running)
    assert store.pending("train", 1) == ["S1"]
    assert store.begin(key)  # attempt 2 ... dies again
    assert not store.begin(key)
    assert store.status(key) == ("skipped_crash", 2)
    assert store.pending("train", 1) == []


def test_finish_is_atomic_and_done_runs_are_not_rerun(tmp_path) -> None:
    store = Store(tmp_path / "runs.db")
    store.ensure("train", 1, 0, ["S1", "S2"])
    key = run_key("train", 1, "S1")
    assert store.begin(key)
    store.finish(key, _record(0), [_option(0, 0.7, 20.0), _option(1, 0.6, 15.0)], {"total": 1.0})
    assert not store.begin(key)
    [(run, _record_out, options)] = store.results("train", [1])
    assert run["scenario_id"] == "S1" and [o["rank"] for o in options] == [0, 1]
    store.fail(run_key("train", 1, "S2"), "ValueError: boom")
    assert store.status(run_key("train", 1, "S2")) == ("failed", 0)


def test_fit_learns_from_training_rounds_only(tmp_path) -> None:
    store = Store(tmp_path / "runs.db")
    for phase, rnd, ids in (("train", 1, ["S1", "S2"]), ("eval", 1, ["S9"])):
        store.ensure(phase, rnd, 0, ids)
        for i, sid in enumerate(ids):
            key = run_key(phase, rnd, sid)
            store.begin(key)
            store.finish(key, _record(i), [_option(0, 0.8, 30.0 + i), _option(1, 0.0, 99.0)],
                         {"total": 1.0})
    assert fit(store, 0) is None
    records = training_records(store, [1])
    assert {r["scenario_id"] for r in records} == {"S1", "S2"}  # never the held-out S9
    model = fit(store, 1)
    assert model is not None and len(model) == 2
    brief = np.zeros(len(BRIEF_FEATURES))
    brief[1] = 1.0
    prior = model.predict(brief, np.zeros(len(CONTEXT_FEATURES)))
    assert prior is not None and 30.0 <= prior.params["/massing/height_mean"] <= 31.0
    shift = param_shift_by_typology(store.results("train", [1]), {"S1": "grid", "S2": "grid"})
    assert shift["grid"]["/massing/height_mean"]["as_briefed"] == 12.0


def test_schedule_is_baseline_then_train_eval_pairs() -> None:
    assert schedule(2) == [("eval", 0, 0), ("train", 1, 0), ("eval", 1, 1), ("train", 2, 1),
                           ("eval", 2, 2)]
