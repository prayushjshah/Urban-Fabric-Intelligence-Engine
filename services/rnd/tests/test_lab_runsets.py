"""Frozen run sets, the stratified order, and the report document.

A run set is what makes a before/after real: the same scenarios, in the same order, on two engines.
The properties tested here are the ones that claim rests on.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from pingala_rnd.lab import runsets as rs


def a_set(n: int = 1000) -> list[dict[str, Any]]:
    """A scenario set with the real one's proportions: 30% numbers, 22% place, ... 16% Comply,
    20% held out."""
    tiers = (["numbers"] * 30 + ["place"] * 22 + ["mix"] * 16 + ["feel"] * 15
             + ["contradiction"] * 9 + ["site_only"] * 8)
    out = []
    for i in range(1, n + 1):
        out.append({
            "id": f"C{i:04d}",
            "tier": tiers[i % len(tiers)],
            "split": "heldout" if i % 5 == 0 else "train",
            "mode": "comply" if i % 6 == 0 else "explore",
            "city": f"City{i % 40}",
        })
    return out


def shares(scenarios: list[dict[str, Any]], ids: list[str], key: str) -> dict[str, float]:
    by_id = {s["id"]: s for s in scenarios}
    counts = Counter(by_id[i][key] for i in ids)
    return {k: v / len(ids) for k, v in counts.items()}


# ------------------------------------------------------------------ the stratified order


def test_the_order_is_proportional_at_every_prefix() -> None:
    scenarios = a_set(1000)
    ids = [s["id"] for s in scenarios]
    order = rs.stratified_order(scenarios, ids)
    assert sorted(order) == sorted(ids)
    whole = shares(scenarios, ids, "split")
    for prefix in (50, 100, 300, 700):
        got = shares(scenarios, order[:prefix], "split")
        assert abs(got.get("heldout", 0) - whole["heldout"]) < 0.06, (prefix, got)
        modes = shares(scenarios, order[:prefix], "mode")
        assert abs(modes.get("comply", 0) - shares(scenarios, ids, "mode")["comply"]) < 0.06
        tiers = shares(scenarios, order[:prefix], "tier")
        for tier, share in shares(scenarios, ids, "tier").items():
            assert abs(tiers.get(tier, 0) - share) < 0.07, (prefix, tier)


def test_a_round_robin_would_over_sample_the_rare_strata() -> None:
    """The reason the order is proportional and not a round-robin: the regression this replaced
    drove the held-out share from 20% to 45%."""
    scenarios = a_set(1000)
    ids = [s["id"] for s in scenarios]
    groups = rs.strata(scenarios, ids)
    round_robin: list[str] = []
    index = 0
    while len(round_robin) < 300:
        moved = False
        for key in sorted(groups):
            if index < len(groups[key]):
                round_robin.append(groups[key][index])
                moved = True
        if not moved:
            break
        index += 1
    naive = shares(scenarios, round_robin[:300], "split")["heldout"]
    proportional = shares(scenarios, rs.stratified_order(scenarios, ids)[:300], "split")["heldout"]
    assert naive > 0.30  # the bug
    assert abs(proportional - 0.20) < 0.05  # the fix


def test_the_order_is_deterministic() -> None:
    scenarios = a_set(300)
    ids = [s["id"] for s in scenarios]
    assert rs.stratified_order(scenarios, ids) == rs.stratified_order(scenarios, ids)


def test_an_unknown_id_is_dropped_not_fatal() -> None:
    scenarios = a_set(20)
    order = rs.stratified_order(scenarios, ["C0001", "NOPE", "C0002"])
    assert sorted(order) == ["C0001", "C0002"]


# ------------------------------------------------------------------ freezing


def test_core_1500_pins_the_history_and_stays_representative() -> None:
    scenarios = a_set(1000)
    frozen = rs.freeze(scenarios, name="core-300", size=300,
                       must_include=rs.history_ids(scenarios, 100))
    assert frozen["size"] == 300 and frozen["pinned"] == 100
    ids = list(frozen["scenario_ids"])
    for pinned in rs.history_ids(scenarios, 100):
        assert pinned in ids
    assert frozen["describe"]["includes_history"] is False  # only 100 of the default 500 pinned
    whole = shares(scenarios, [s["id"] for s in scenarios], "split")
    got = shares(scenarios, ids, "split")
    assert abs(got["heldout"] - whole["heldout"]) < 0.06
    assert len(frozen["run_order"]) == 300
    assert sorted(frozen["run_order"]) == sorted(ids)


def test_the_whole_history_can_be_pinned() -> None:
    scenarios = a_set(1000)
    frozen = rs.freeze(scenarios, name="core", size=500)
    assert frozen["describe"]["includes_history"] is True
    assert frozen["pinned"] == rs.HISTORY_PREFIX


def test_freezing_is_deterministic_and_hash_verified(tmp_path: Path) -> None:
    scenarios = a_set(400)
    one = rs.freeze(scenarios, name="c", size=200, must_include=["C0001"])
    two = rs.freeze(scenarios, name="c", size=200, must_include=["C0001"])
    assert one["hash"] == two["hash"]
    assert one["run_order"] == two["run_order"]
    assert rs.verify(one)
    path = rs.path_for(tmp_path, "c")
    rs.save(one, path)
    assert rs.load(path)["hash"] == one["hash"]


def test_a_tampered_run_set_is_refused(tmp_path: Path) -> None:
    import json

    scenarios = a_set(200)
    frozen = rs.freeze(scenarios, name="c", size=100, must_include=["C0001"])
    frozen["scenario_ids"] = frozen["scenario_ids"][:-1]
    path = tmp_path / "c.json"
    path.write_text(json.dumps(frozen), encoding="utf-8")
    with pytest.raises(ValueError, match="hash does not match"):
        rs.load(path)


def test_a_set_that_cannot_be_built_is_refused() -> None:
    scenarios = a_set(100)
    with pytest.raises(ValueError):
        rs.freeze(scenarios, name="c", size=0)
    with pytest.raises(ValueError):
        rs.freeze(scenarios, name="c", size=500)
    with pytest.raises(ValueError, match="not in the set"):
        rs.freeze(scenarios, name="c", size=50, must_include=["C9999"])
    with pytest.raises(ValueError, match="more than the size"):
        rs.freeze(scenarios, name="c", size=3, must_include=["C0001", "C0002", "C0003", "C0004"])


def test_a_bigger_set_contains_the_smaller_one() -> None:
    """So a re-measurement can grow without losing the scenarios already measured."""
    scenarios = a_set(1000)
    pins = rs.history_ids(scenarios, 50)
    small = set(rs.freeze(scenarios, name="a", size=200, must_include=pins)["scenario_ids"])
    big = set(rs.freeze(scenarios, name="b", size=400, must_include=pins)["scenario_ids"])
    assert small <= big
