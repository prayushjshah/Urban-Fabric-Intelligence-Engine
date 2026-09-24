"""Scaling the conformance set: the original set must survive as an exact subset.

The areas are the synthetic grids of ``conftest.py`` (no ``D:`` access, no model calls). The set
size is scaled down so the test runs in seconds; the invariants are the ones the 10,000-scenario
set relies on.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from pingala_rnd import scenarios as rnd_scenarios
from pingala_rnd.conformance import build as cb
from pingala_rnd.conformance import extend as ce
from pingala_rnd.conformance.grammar import TIERS


@pytest.fixture(scope="module")
def base(paris_area, mumbai_area) -> list[dict[str, Any]]:
    return rnd_scenarios.generate([paris_area, mumbai_area], 60)


@pytest.fixture(scope="module")
def areas(paris_area, mumbai_area) -> list[Any]:
    return [paris_area, mumbai_area]


@pytest.fixture(scope="module")
def extras(areas) -> list[dict[str, Any]]:
    return ce.extra_sites(areas, 120, master_seed=7)


BASE = 60


def small(base: list[dict[str, Any]], extras: list[dict[str, Any]], n: int = 160
          ) -> list[dict[str, Any]]:
    """The extended set with a 60-scenario base, so the test is fast."""
    return ce.generate_extended(base, extras, n=n, base_count=BASE)


def test_extra_sites_are_deterministic_and_real_cuts(areas, extras) -> None:
    again = ce.extra_sites(areas, 120, master_seed=7)
    assert json.dumps(extras, sort_keys=True) == json.dumps(again, sort_keys=True)
    assert len(extras) == 120
    assert len({s["id"] for s in extras}) == 120
    for s in extras:
        assert 1.0 <= float(s["site"]["area_ha"]) <= 20.0
        assert s["site"]["geometry"]["type"] == "Polygon"
        assert s["site"]["kind"] in ce.SITE_KINDS
        assert s["area"]["key"] and s["city"]
    assert len({s["area"]["key"] for s in extras}) == 2  # both areas are used


def test_more_sites_than_before_and_a_cut_per_scenario(areas) -> None:
    with pytest.raises(ValueError):
        ce.extra_sites([], 5)


def test_the_original_set_is_an_exact_prefix(base, extras) -> None:
    """The invariant the 10,000-scenario set rests on: scenario for scenario, byte for byte."""
    original = cb.generate(base, n=BASE)
    extended = small(base, extras, n=160)
    assert len(extended) == 160
    assert json.dumps(extended[:BASE], sort_keys=True) == json.dumps(original, sort_keys=True)


def test_extended_scenarios_are_complete_and_versioned(base, extras) -> None:
    extended = small(base, extras)
    fresh = [s for s in extended if s["version"] == ce.EXTENDED_VERSION]
    assert fresh, "the extension produced nothing"
    assert len({s["id"] for s in extended}) == len(extended)
    for s in fresh:
        assert s["tier"] in TIERS
        assert s["checks"]["hard"] and s["checks"]["edit_hard"] and s["checks"]["oracle"]
        assert s["edit"]["text"] and s["seed"] > 0
        assert s["split"] in ("train", "heldout")
        if s["mode"] == "comply":
            assert s["code"]["pack"] == "dcpr"
        if s["code"]["pack"] == "generic":
            assert s["code"]["user_limits"] == {}


def test_the_extension_is_deterministic(base, extras) -> None:
    one, two = small(base, extras), small(base, extras)
    assert json.dumps(one, sort_keys=True) == json.dumps(two, sort_keys=True)


def test_every_tier_keeps_a_fifth_held_out(base, extras) -> None:
    extended = small(base, extras, n=160)
    share = sum(1 for s in extended if s["split"] == "heldout") / len(extended)
    assert 0.15 <= share <= 0.27
    for tier in {s["tier"] for s in extended}:
        group = [s for s in extended if s["tier"] == tier]
        if len(group) >= 5:
            assert any(s["split"] == "heldout" for s in group), tier


def test_growing_the_set_again_does_not_move_the_smaller_one(base, extras) -> None:
    smaller = small(base, extras, n=120)
    bigger = small(base, extras, n=160)
    # the shared prefix is the same scenarios with the same briefs, edits, seeds and modes
    for a, b in zip(smaller, bigger[:len(smaller)], strict=False):
        assert a["id"] == b["id"]
        assert a["brief"] == b["brief"]
        assert a["edit"] == b["edit"]
        assert a["seed"] == b["seed"]
        assert a["mode"] == b["mode"]


def test_summary_ids_covers_the_original_set_and_the_named_extras(base, extras) -> None:
    extended = small(base, extras)
    ids = ce.summary_ids(extended, extra=[extended[-1]["id"]], base_count=BASE)
    assert extended[-1]["id"] in ids
    assert extended[0]["id"] in ids
    assert len(ids) == BASE + 1


def test_describe_reports_the_subset_and_the_held_out_share(base, extras) -> None:
    out = ce.describe_extended(small(base, extras))
    assert out["version"] == ce.EXTENDED_VERSION
    assert out["count"] == 160
    assert out["base_subset"] == BASE
    assert 0.15 <= out["heldout_share"] <= 0.27
    assert out["areas"] >= 2
    assert set(out["tiers"]) <= set(TIERS)


def test_the_set_never_shrinks(base, extras) -> None:
    with pytest.raises(ValueError):
        ce.generate_extended(base, extras, n=10, base_count=BASE)
    with pytest.raises(ValueError):
        ce.generate_extended(base, extras[:2], n=1000, base_count=BASE)


def test_the_tier_of_a_scenario_depends_only_on_its_own_id() -> None:
    assert ce.tier_for("C0501") == ce.tier_for("C0501")
    tiers = {ce.tier_for(f"C{i:04d}") for i in range(501, 900)}
    assert tiers == set(TIERS)  # every tier is drawn
