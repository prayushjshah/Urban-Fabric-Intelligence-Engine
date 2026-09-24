"""Fitting the engine's free parameters: only gaps, only the training split, never a search.

No model is called. The "teacher" labels are made up so the right answer is known in advance.
"""

from __future__ import annotations

from typing import Any

import pytest
from pingala_intent.builder import NO_DATA
from pingala_rnd.distil import fit as ft


def rng(v: float) -> dict[str, Any]:
    return {"expected": v, "lo": v * 0.9, "hi": v * 1.1, "why": "fake"}


def corpus(n: int = 200, *, train_value: float = 0.30,
           heldout_value: float = 0.90) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Items whose teacher expects ``train_value`` on the training rows and something very
    different on the held-out rows, so a fit that peeked would be obvious."""
    items: list[dict[str, Any]] = []
    labels: dict[str, Any] = {}
    for i in range(n):
        split = "heldout" if i % 5 == 0 else "train"
        cid = f"E{i:04d}"
        items.append({"id": cid, "split": split, "tier": "site_only",
                      "brief": {"text": "Design this site.", "stated": {}},
                      "site": {"city": "Pune", "mode": "explore"}, "site_ref": f"C{i:04d}"})
        value = heldout_value if split == "heldout" else train_value
        labels[cid] = {
            "open_share": rng(value), "pedestrian_share": rng(value),
            "fsi": rng(3.0 if split == "train" else 9.0),
            "height_max_m": rng(30.0 if split == "train" else 200.0),
            "block_area_m2": rng(6000.0 if split == "train" else 90_000.0),
            "car_access": {"value": "limited" if split == "train" else "full"},
            "street_pattern": {"value": "grid"},
            "teacher_model": "fake:teacher", "teacher_prompt": "p/1.0.0",
        }
    return items, labels


def test_a_fit_uses_the_training_split_only() -> None:
    """The held-out rows expect wildly different numbers; none of them may reach a prior."""
    items, labels = corpus()
    priors, report = ft.fit(items, labels)
    assert priors.get("open_space_ratio") == pytest.approx(0.30)
    assert priors.get("fsi_target") == pytest.approx(3.0)
    assert priors.get("height_max") == pytest.approx(30.0)
    assert priors.get("car_access_level") == "limited"
    assert report["heldout_rows_untouched"] == 40
    assert report["train_rows"] == 160


def test_a_row_whose_brief_states_the_value_is_not_fitted() -> None:
    """A stated value is the brief's answer, not the teacher's, so it is left out of the prior."""
    items, labels = corpus()
    for item in items:
        if item["split"] == "train":
            item["brief"]["stated"] = {"open_space_min": 0.05}
    _, report = ft.fit(items, labels)
    assert "skipped" in report["parameters"]["open_space_ratio"]
    # the pedestrian share does not care about a stated open space, so it is still fitted
    assert "after" in report["parameters"]["pedestrian_only_share"]


def test_too_few_labelled_rows_keeps_the_engines_own_number() -> None:
    items, labels = corpus(30)
    priors, report = ft.fit(items, labels)
    assert not priors.has("open_space_ratio")
    got = report["parameters"]["open_space_ratio"]
    assert "skipped" in got and got["engine_keeps"] == NO_DATA["open_space_ratio"]


def test_every_prior_says_which_teacher_and_prompt(tmp_path: Any) -> None:
    items, labels = corpus()
    priors, _ = ft.fit(items, labels, teacher_model="fake:teacher", teacher_prompt="p/1.0.0")
    for key in priors.values:
        prov = priors.provenance(key)
        assert prov["source"] == "default"
        assert "teacher=fake:teacher" in prov["note"]
        assert "prompt=p/1.0.0" in prov["note"]
        assert "starting point, not a measurement" in priors.why(key)


def test_a_fit_is_deterministic() -> None:
    items, labels = corpus()
    a, _ = ft.fit(items, labels)
    b, _ = ft.fit(items, labels)
    assert a.to_json() == b.to_json()


def test_the_report_says_what_changed_and_why() -> None:
    items, labels = corpus()
    _, report = ft.fit(items, labels)
    got = report["parameters"]["fsi_target"]
    assert got["before"] == NO_DATA["fsi_target"]
    assert got["after"] == pytest.approx(3.0)
    assert got["rows"] > 0 and got["label"] == "fsi"
    assert got["how"].startswith("the median FSI")


def test_the_block_size_prior_brackets_the_expected_block_area() -> None:
    items, labels = corpus()
    priors, _ = ft.fit(items, labels)
    lo, hi = priors.get("size_min"), priors.get("size_max")
    assert lo is not None and hi is not None and lo <= 6000 <= hi


def test_organicness_follows_the_mixture_of_expected_patterns() -> None:
    """All-grid and all-organic expectations must not give the same organicness."""
    items, labels = corpus()
    for cid in labels:
        labels[cid]["street_pattern"] = {"value": "grid"}
    grid, _ = ft.fit(items, labels)
    for cid in labels:
        labels[cid]["street_pattern"] = {"value": "organic"}
    organic, _ = ft.fit(items, labels)
    assert grid.get("organicness") != organic.get("organicness")
    assert organic.get("organicness") > grid.get("organicness")


def test_a_cue_quantile_is_carried_over_not_copied() -> None:
    """A cue's quantile is a *position* in the distribution, so it stays inside 0-1."""
    items, labels = corpus(400)
    for i, item in enumerate(items):
        if item["split"] == "train" and i % 2 == 0:
            item["brief"]["text"] = "A car-free neighbourhood."
            item["brief"]["stated"] = {"car_free": True}
            labels[item["id"]]["pedestrian_share"] = rng(0.9)
    priors, report = ft.fit(items, labels)
    got = report["cue_quantiles"]["car-free"]
    assert got["quantile"] is not None and 0.0 <= got["quantile"] <= 1.0
    assert got["quantile"] > 0.5, "a car-free brief asks for the top of the distribution"
    assert priors.get("cue_quantile.car-free") == got["quantile"]


def test_percentile_rank_is_a_share() -> None:
    assert ft.percentile_rank([1, 2, 3, 4], 4) == pytest.approx(0.875)
    assert ft.percentile_rank([1, 2, 3, 4], 1) == pytest.approx(0.125)
    assert ft.percentile_rank([], 1) is None


def test_silent_about_reads_the_briefs_own_ground_truth() -> None:
    assert ft.silent_about({"brief": {"stated": {}}}, "fsi")
    assert not ft.silent_about({"brief": {"stated": {"fsi": 3.0}}}, "fsi")
    assert ft.silent_about({"brief": {"stated": {"fsi": 3.0}}}, "open_space_min")
