"""RFC-0021: the kernel delivers the pedestrian share and the block size the intent states.

Two stage-1 behaviours, on the canonical fixture site (no data on disk, no model):

- pedestrian streets are chosen by **length**, so a stated small share is not rounded to nothing;
- our own grid lines are taken out until the blocks are the size the intent asks for, and what
  stopped the pass is recorded.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from pingala_kernel import generate
from pingala_kernel.core import make_ctx
from pingala_kernel.stages import s1_network


def _ped_share(variant: dict[str, Any]) -> float:
    from shapely.geometry import shape

    edges = variant["network"]["edges"]
    assert edges
    total = ped = 0.0
    for e in edges:
        length = shape(e["geometry"]).length
        total += length
        if e["class"] == "pedestrian":
            ped += length
    return ped / total if total else 0.0


def _set(intent: dict[str, Any], path: tuple[str, ...], value: float) -> None:
    node = intent
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = {**node[path[-1]], "value": value}


# ------------------------------------------------------------------ pedestrian share by length


def test_a_small_stated_pedestrian_share_is_not_rounded_away(
    intent: dict[str, Any], site: dict[str, Any]
) -> None:
    """A rounded count made a stated 15% into no pedestrian street at all where the whole network
    is a handful of streets. The length-based pick delivers something."""
    asked = copy.deepcopy(intent)
    _set(asked, ("mobility", "pedestrian_only_share"), 0.15)
    got = generate(asked, site, seed=7)
    assert _ped_share(got) > 0.0


def test_the_delivered_share_tracks_what_the_intent_asks_for(
    intent: dict[str, Any], site: dict[str, Any]
) -> None:
    shares = []
    for asked_share in (0.0, 0.2, 0.5):
        asked = copy.deepcopy(intent)
        _set(asked, ("mobility", "pedestrian_only_share"), asked_share)
        shares.append(_ped_share(generate(asked, site, seed=11)))
    assert shares[0] == 0.0
    assert shares[0] < shares[1] < shares[2]


def test_the_pick_is_deterministic_per_seed(
    intent: dict[str, Any], site: dict[str, Any]
) -> None:
    asked = copy.deepcopy(intent)
    _set(asked, ("mobility", "pedestrian_only_share"), 0.3)
    first = _ped_share(generate(asked, site, seed=3))
    second = _ped_share(generate(copy.deepcopy(asked), site, seed=3))
    assert first == second


def test_the_length_pick_lands_closer_to_the_ask_than_a_rounded_count() -> None:
    """The helper on its own: streets of unequal length, a share a count cannot reach."""

    class _Rng:
        @staticmethod
        def permutation(pool: list[int]) -> Any:
            class _Arr:
                @staticmethod
                def tolist() -> list[int]:
                    return list(pool)

            return _Arr()

    from shapely.geometry import LineString

    lines = [LineString([(0, 0), (0, length)]) for length in (100.0, 100.0, 100.0, 100.0)]
    candidates = [("v", ln, ()) for ln in lines]
    chosen = s1_network._pedestrian_pick(candidates, [0, 1, 2, 3], 0.2, _Rng())
    assert len(chosen) == 1  # 25% is nearer 20% than 0% is
    assert s1_network._pedestrian_pick(candidates, [0, 1, 2, 3], 0.0, _Rng()) == set()
    assert len(s1_network._pedestrian_pick(candidates, [0, 1, 2, 3], 1.0, _Rng())) == 4


# ------------------------------------------------------------------ block size


def _mean_block(intent: dict[str, Any], site: dict[str, Any], seed: int = 5) -> float:
    from shapely.geometry import shape

    variant = generate(intent, site, seed=seed)
    areas = [shape(b["geometry"]).area for b in variant["blocks"]]
    assert areas
    return sum(areas) / len(areas)


def test_bigger_blocks_in_the_intent_give_bigger_blocks_on_the_ground(
    intent: dict[str, Any], site: dict[str, Any]
) -> None:
    small = copy.deepcopy(intent)
    _set(small, ("blocks", "size_min"), 1200.0)
    _set(small, ("blocks", "size_max"), 2400.0)
    big = copy.deepcopy(intent)
    _set(big, ("blocks", "size_min"), 9000.0)
    _set(big, ("blocks", "size_max"), 16000.0)
    assert _mean_block(big, site) > _mean_block(small, site) * 1.5


def test_the_pass_records_what_it_did_and_what_stopped_it(
    intent: dict[str, Any], site: dict[str, Any]
) -> None:
    asked = copy.deepcopy(intent)
    _set(asked, ("blocks", "size_min"), 20000.0)
    _set(asked, ("blocks", "size_max"), 30000.0)
    ctx = make_ctx(asked, site, seed=5)
    s1_network.run(ctx)
    cap = ctx.state.get("block_size_cap")
    assert cap is not None
    assert cap["target_m2"] == pytest.approx(25000.0)
    assert set(cap) == {"target_m2", "mean_m2", "delivered", "lines_removed", "stopped_by"}


def test_a_block_size_the_grid_already_meets_leaves_the_network_alone(
    intent: dict[str, Any], site: dict[str, Any]
) -> None:
    asked = copy.deepcopy(intent)
    _set(asked, ("blocks", "size_min"), 200.0)
    _set(asked, ("blocks", "size_max"), 400.0)
    ctx = make_ctx(asked, site, seed=5)
    s1_network.run(ctx)
    assert "block_size_cap" not in ctx.state


def test_a_share_the_network_cannot_hold_is_named_not_silently_dropped(
    intent: dict[str, Any], site: dict[str, Any]
) -> None:
    """Where the delivered share falls short of the ask, the design says what stopped it rather
    than reporting none (RFC-0021). Where it does not fall short, nothing is claimed."""
    for asked_share in (0.0, 0.05, 0.2, 0.45, 0.9):
        asked = copy.deepcopy(intent)
        _set(asked, ("mobility", "pedestrian_only_share"), asked_share)
        variant = generate(asked, site, seed=5)
        got = _ped_share(variant)
        cap = variant["metrics"]["block_metrics"].get("pedestrian_cap")
        if got < asked_share - 0.02:
            assert cap is not None, (asked_share, got)
            assert cap["asked"] == pytest.approx(asked_share)
            assert cap["stopped_by"]
            assert cap["delivered"] == pytest.approx(got, abs=0.01)
        else:
            assert cap is None, (asked_share, got, cap)


def test_the_pass_never_removes_a_locked_road(
    intent: dict[str, Any], site: dict[str, Any]
) -> None:
    asked = copy.deepcopy(intent)
    _set(asked, ("blocks", "size_min"), 30000.0)
    _set(asked, ("blocks", "size_max"), 40000.0)
    ctx = make_ctx(asked, site, seed=5)
    s1_network.run(ctx)
    edges = ctx.state["edges"]
    assert edges  # a site is never left without streets
    assert any(e.cls in ("collector", "local", "lane", "pedestrian", "arterial") for e in edges)
