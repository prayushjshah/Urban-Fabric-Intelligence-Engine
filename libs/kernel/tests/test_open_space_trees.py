"""Brief drives the open space: a central park when the hierarchy is led by "green", and trees
planted to the intent's tree-cover target, deterministic per seed (Constitution IV)."""

from __future__ import annotations

import copy
import json
import math
import statistics
from typing import Any

import pytest
from pingala_kernel import generate
from shapely.geometry import LineString, Point, shape


def _with(
    intent: dict[str, Any], *, hierarchy: list[str], ratio: float, trees: float
) -> dict[str, Any]:
    out = copy.deepcopy(intent)
    out["open_space"]["hierarchy"] = hierarchy
    out["open_space"]["ratio"]["value"] = ratio
    out["open_space"]["tree_cover_target"]["value"] = trees
    return out


@pytest.fixture
def park_intent(intent: dict[str, Any]) -> dict[str, Any]:
    return _with(intent, hierarchy=["green", "plaza", "pocket"], ratio=0.38, trees=0.45)


@pytest.fixture
def plain_intent(intent: dict[str, Any]) -> dict[str, Any]:
    return _with(intent, hierarchy=["plaza", "pocket"], ratio=0.12, trees=0.1)


def _trees(variant: dict[str, Any]) -> list[list[float]]:
    rule = next(r for r in variant["rules"] if r["id"] == "R-OS-TREES")
    trees: list[list[float]] = rule["diagram_spec"]["trees"]
    return trees


def test_central_park_sits_in_the_middle_of_the_site(
    park_intent: dict[str, Any], plain_intent: dict[str, Any], site: dict[str, Any]
) -> None:
    park = generate(park_intent, site, seed=42)
    plain = generate(plain_intent, site, seed=42)
    bm = park["metrics"]["block_metrics"]
    assert bm["central_park_m2"] > 0 and plain["metrics"]["block_metrics"]["central_park_m2"] == 0
    assert park["metrics"]["open_space_ratio"] > plain["metrics"]["open_space_ratio"] + 0.1

    boundary = shape(site["boundary"])
    greens = [shape(o["geometry"]) for o in park["open_spaces"] if o["kind"] == "green"]
    assert greens
    # the green nearest the centre is closer to it than any building
    centre = boundary.centroid
    nearest_green = min(g.distance(centre) for g in greens)
    nearest_building = min(shape(b["footprint"]).distance(centre) for b in park["buildings"])
    assert nearest_green <= nearest_building
    ratio_rule = next(r for r in park["rules"] if r["id"] == "R-OS-RATIO")
    assert "central park" in ratio_rule["statement"]


def test_tree_cover_follows_the_target(
    park_intent: dict[str, Any], plain_intent: dict[str, Any], site: dict[str, Any]
) -> None:
    leafy = generate(park_intent, site, seed=42)["metrics"]["block_metrics"]
    sparse = generate(plain_intent, site, seed=42)["metrics"]["block_metrics"]
    assert leafy["tree_count"] > sparse["tree_count"] > 0
    assert leafy["tree_cover_ratio"] > sparse["tree_cover_ratio"] + 0.1
    assert leafy["tree_cover_ratio"] >= 0.3


def test_trees_are_listed_and_never_stand_on_buildings(
    park_intent: dict[str, Any], site: dict[str, Any]
) -> None:
    variant = generate(park_intent, site, seed=42)
    trees = _trees(variant)
    assert len(trees) == variant["metrics"]["block_metrics"]["tree_count"]
    boundary = shape(site["boundary"])
    footprints = [shape(b["footprint"]) for b in variant["buildings"]]
    for x, y, canopy in trees:
        pt = Point(x, y)
        assert canopy > 0 and boundary.contains(pt)
        assert all(not f.contains(pt) for f in footprints)
    assert trees == sorted(trees)


def test_no_trees_when_the_target_is_zero(intent: dict[str, Any], site: dict[str, Any]) -> None:
    bare = _with(intent, hierarchy=["plaza"], ratio=0.1, trees=0.0)
    variant = generate(bare, site, seed=42)
    assert variant["metrics"]["block_metrics"]["tree_count"] == 0
    assert not [r for r in variant["rules"] if r["id"] == "R-OS-TREES"]


def test_park_and_trees_are_deterministic_per_seed(
    park_intent: dict[str, Any], site: dict[str, Any]
) -> None:
    a = generate(park_intent, site, seed=7)
    b = generate(copy.deepcopy(park_intent), copy.deepcopy(site), seed=7)
    assert a["content_hash"] == b["content_hash"]
    assert json.dumps(_trees(a)) == json.dumps(_trees(b))
    assert [o["id"] for o in a["open_spaces"]] == [o["id"] for o in b["open_spaces"]]


# ------------------------------------------------------------------ natural park planting


def _park_trees(variant: dict[str, Any]) -> tuple[list[list[float]], Any]:
    from shapely.ops import unary_union

    greens = [shape(o["geometry"]) for o in variant["open_spaces"] if o["kind"] == "green"]
    park = unary_union(greens)
    inside = park.buffer(0.01)
    return [t for t in _trees(variant) if inside.contains(Point(t[0], t[1]))], park


def test_park_is_groves_and_lawns_not_an_orchard(
    park_intent: dict[str, Any], site: dict[str, Any]
) -> None:
    from pingala_kernel.stages.s7_open_space import MAX_TREES

    variant = generate(park_intent, site, seed=42)
    bm = variant["metrics"]["block_metrics"]
    trees, park = _park_trees(variant)
    assert len(trees) > 50 and bm["tree_count"] <= MAX_TREES
    # 30-50% of the large parks stays open lawn (plus clear paths), measured on the crowns
    assert 0.3 <= bm["park_open_ratio"] <= 0.5
    # varied crowns, not one size
    canopies = sorted({round(c, 1) for _, _, c in trees})
    assert len(canopies) >= 10 and canopies[0] <= 3.5 and canopies[-1] >= 6.0
    # no lattice: nearest-neighbour distances spread out (a grid gives one value)
    pts = [(x, y) for x, y, _ in trees]
    nn = [min(math.dist(p, q) for q in pts if q is not p) for p in pts]
    assert len({round(d) for d in nn}) >= 6
    assert statistics.pstdev(nn) / statistics.fmean(nn) > 0.1  # a lattice gives ~0
    # blue noise: park trees are never crammed together
    assert min(nn) >= 3.0
    # clearings: some lawn point in the park is far from every tree
    far = max(
        min(math.dist((x, y), p) for p in pts)
        for x in range(int(park.bounds[0]), int(park.bounds[2]), 4)
        for y in range(int(park.bounds[1]), int(park.bounds[3]), 4)
        if park.buffer(-6).contains(Point(x, y))
    )
    assert far >= 12.0


def test_park_paths_stay_clear_and_have_rows(
    park_intent: dict[str, Any], site: dict[str, Any]
) -> None:
    from pingala_kernel.stages.s7_open_space import PATH_CLEAR_M, PATH_ROW_OFFSET_M

    variant = generate(park_intent, site, seed=42)
    rule = next(r for r in variant["rules"] if r["id"] == "R-OS-TREES")
    paths = [LineString(p) for p in rule["diagram_spec"]["paths"]]
    assert paths
    trees, _ = _park_trees(variant)
    for x, y, _ in trees:
        assert all(p.distance(Point(x, y)) >= PATH_CLEAR_M - 1e-6 for p in paths)
    # footpaths are lined with trees on both sides
    lining = [
        t
        for t in trees
        if any(abs(p.distance(Point(t[0], t[1])) - PATH_ROW_OFFSET_M) < 2.0 for p in paths)
    ]
    assert len(lining) >= len(paths) * 2


def test_park_planting_changes_with_the_seed_only(
    park_intent: dict[str, Any], site: dict[str, Any]
) -> None:
    a = _trees(generate(park_intent, site, seed=1))
    b = _trees(generate(park_intent, site, seed=2))
    again = _trees(generate(copy.deepcopy(park_intent), copy.deepcopy(site), seed=1))
    assert a == again and a != b


@pytest.mark.parametrize("ratio", [0.4, 0.5, 0.6])
def test_a_high_open_space_share_is_delivered(
    intent: dict[str, Any], site: dict[str, Any], ratio: float
) -> None:
    """The fill used to give up when what was still needed was more than one carve could take,
    and the design landed points below the share the brief stated (conformance C0113, C0142,
    C0174, 2026-09-23). It now takes what a carve may take and comes back for the rest."""
    variant = generate(_with(intent, hierarchy=["plaza", "pocket"], ratio=ratio, trees=0.1), site,
                       seed=42)
    assert variant["metrics"]["open_space_ratio"] >= ratio - 0.02
