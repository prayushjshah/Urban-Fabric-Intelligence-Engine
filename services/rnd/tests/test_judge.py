"""Judge: per-ask scores, silent vs explained gaps, context metrics, gating, diversity."""

from __future__ import annotations

import math

import numpy as np
from pingala_rnd import judge as J
from pingala_rnd.geometry import Massing, fit_error, region_metrics, street_continuity
from shapely.geometry import LineString, Point, box

GOT = {
    "floors_max": 6.0,
    "floors_mean": 4.0,
    "height_mean_m": 14.0,
    "height_max_m": 20.0,
    "fsi": 2.0,
    "open_space_ratio": 0.15,
    "tree_cover": 0.1,
    "central_park_m2": 0.0,
    "pedestrian_share": 0.1,
    "on_street_parking": 12.0,
    "orientation_entropy": 0.9,
    "coverage": 0.4,
    "buildings": 20.0,
}


def test_storey_ask_met_and_exceeded() -> None:
    met = J.ask_scores({"height": {"kind": "storeys", "value": 6}}, GOT, 5.0)
    assert met["height"] == 1.0
    over = J.ask_scores({"height": {"kind": "storeys", "value": 4}}, GOT, 5.0)
    assert over["height"] < 0.5


def test_density_open_space_trees_and_cars() -> None:
    s = J.ask_scores(
        {
            "density": {"kind": "fsi", "value": 4.0},
            "open_space": {"kind": "share", "value": 0.3},
            "trees": True,
            "cars": "none",
            "typology": "medieval_organic",
        },
        GOT,
        5.0,
    )
    assert s["density"] == 0.5
    assert s["open_space"] == 0.5
    assert math.isclose(s["trees"], 1 / 3, abs_tol=1e-9)
    assert s["cars"] == 0.1  # little pedestrian network, parking on streets
    assert s["form"] == 1.0  # winding streets (high orientation entropy)


def test_silent_gap_loses_half_explained_keeps_a_floor() -> None:
    scores = {"density": 0.3, "height": 0.2, "cars": 0.9}
    gap = {
        "items": [
            {"topic": "density", "status": "limited", "reason": {"kind": "fsi_max"}},
            {"topic": "cars", "status": "met"},
        ]
    }
    value, status, silent = J.fidelity(scores, gap)
    assert status == {"cars": "met", "density": "explained", "height": "silent"}
    assert silent == 1
    assert math.isclose(value, (0.9 + 0.5 + 0.1) / 3)


def test_non_compliant_options_are_gated_to_zero() -> None:
    result = {"passed": False, "fidelity": 1, "context": 1, "realism": 1, "liveability": 1,
              "diversity": 1}
    assert J.total(result) == (1.0, 0.0)
    result["passed"] = True
    result["context"] = None  # not measurable: left out, weights renormalised
    assert J.total(result) == (1.0, 1.0)


def test_diversity_is_distance_to_nearest_sibling() -> None:
    same = [[0.5] * 22, [0.5] * 22]
    assert J.diversity(same) == [0.0, 0.0]
    apart = [[0.0] * 22, [1.0] * 22]
    assert J.diversity(apart) == [1.0, 1.0]
    assert J.diversity([[0.2] * 22]) == [0.0]


def test_realism_is_high_near_real_samples(reference) -> None:
    near = reference.samples[0].vector
    score, keys = reference.score(list(near) + [0.0] * 10, "organic", "Paris")
    assert score > 0.5 and keys[0] == reference.samples[0].key
    far, _ = reference.score([5.0] * 22, "organic", "Paris")
    assert far < 0.01


def test_region_metrics_on_a_simple_region() -> None:
    region = box(0, 0, 100, 100)
    m = Massing(
        footprints=[(box(0, 0, 50, 20), 12.0)],
        green=[box(60, 60, 100, 100)],
        streets=[(LineString([(0, 50), (100, 50)]), 10.0)],
    )
    r = region_metrics(m, region)
    assert math.isclose(r["coverage"], 0.1)
    assert math.isclose(r["green"], 0.16)
    assert math.isclose(r["street"], 0.1)
    assert math.isclose(r["height_m"], 12.0)
    assert math.isclose(r["far"], 1000 * 12 / 3 / 10_000)
    assert math.isclose(r["bsize_m"], 4 * 1000 / 140)
    assert fit_error(r, r) == 0.0


def test_street_continuity_counts_stubs_carried_on() -> None:
    stubs = [Point(0, 50), Point(100, 50), Point(50, 100)]
    edges = [LineString([(0, 50), (100, 50)])]
    c = street_continuity(stubs, edges)
    assert (c["stubs"], c["continued"]) == (3, 2)
    assert math.isnan(street_continuity([], edges)["continuity"])


def test_llm_judge_is_disabled() -> None:
    llm = J.DisabledLLMJudge()
    assert llm.enabled is False and llm.judge({"anything": 1}) is None


def test_reference_tau_calibration(reference) -> None:
    assert reference.tau > 0
    m = np.array([s.vector for s in reference.samples])
    assert m.shape == (12, 12)


def test_breathability_is_read_from_the_kernel_metrics() -> None:
    """RFC-0013: liveability weighs the kernel's breathability when it measured it."""
    assert J.breathability({"metrics": {}}) is None
    assert J.breathability({"metrics": {"buildable": {"breathability": 0.8}}}) == 0.8
    assert J.breathability({"metrics": {"buildable": {"breathability": 1.4}}}) == 1.0
