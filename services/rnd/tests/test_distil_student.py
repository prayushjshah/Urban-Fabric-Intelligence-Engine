"""Features, the boosted trees, student 2 and the distillation guardrail.

No model of any kind is called here: the "teacher" labels are made up in the test.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from pingala_rnd.distil import expectation as ex
from pingala_rnd.distil import features as ft
from pingala_rnd.distil import provenance as pv
from pingala_rnd.distil import trees as tr

# ------------------------------------------------------------------------------ features


def test_the_feature_list_is_the_input_contract() -> None:
    names = ft.feature_names()
    assert len(names) == ft.N_FEATURES == len(set(names))
    assert names == ft.feature_names()  # stable between calls


def test_a_value_the_brief_did_not_state_stays_missing() -> None:
    """Not said must not look like zero: the trees give ``nan`` its own bin and learn from it."""
    # every "has_" flag is a real 0/1; the number behind it is nan
    empty = ft.row({}, None)
    names = ft.feature_names()
    assert empty[names.index("has_fsi")] == 0.0
    assert math.isnan(empty[names.index("fsi_target")])
    assert math.isnan(empty[names.index("green")])  # a flag not said is nan, not False
    assert empty[names.index("brief_empty")] == 1.0
    said = ft.row({"green": False}, None)
    assert said[names.index("green")] == -1.0


def test_features_read_the_reading_and_the_site() -> None:
    names = ft.feature_names()
    signals = {
        "fsi_target": 4.0, "height_max_m": 60.0, "car_access": "none",
        "precedent_places": ["Barcelona Eixample"],
        "feel": [{"dimension": "green", "direction": "up"},
                 {"dimension": "intensity", "direction": "down"}],
        "quantities": [{"kind": "homes", "value": 800.0}],
        "uses": ["residential"],
    }
    site = {"area_ha": 4.0, "dimensions": "about 130 m x 260 m", "adjacent_roads": 3,
            "widest_adjacent_road_m": 18.0, "mode": "comply",
            "code": "DCPR 2034 (Mumbai) applies; base permissible FSI about 3; "
                    "height limited to about 70 m by street widths",
            "surroundings": {"buildings": 40, "mean_height_m": 16.0, "tallest_m": 40.0,
                             "coverage": 0.35, "street_pattern": "grid"}}
    got = ft.row(signals, site)
    pick = {n: got[names.index(n)] for n in names}
    assert pick["fsi_target"] == 4.0 and pick["has_fsi"] == 1.0
    assert pick["car_none"] == 1.0 and pick["car_full"] == 0.0
    assert pick["place_barcelona_eixample"] == 1.0 and pick["place_other"] == 0.0
    assert pick["feel_green"] == 1.0 and pick["feel_intensity"] == -1.0
    assert pick["qty_homes"] == 800.0
    assert pick["use_residential"] == 1.0 and pick["use_civic"] == 0.0
    assert pick["site_long_m"] == 260.0 and pick["site_short_m"] == 130.0
    assert pick["site_elongation"] == pytest.approx(2.0)
    assert pick["mode_comply"] == 1.0 and pick["has_code_pack"] == 1.0
    assert pick["code_fsi"] == 3.0 and pick["code_height_m"] == 70.0
    assert pick["ctx_implied_floors"] == pytest.approx(5.0)
    assert pick["ctx_pattern_grid"] == 1.0


def test_a_place_nobody_measured_lands_in_other() -> None:
    names = ft.feature_names()
    got = ft.row({"precedent_places": ["Chandigarh Sector 17"]}, None)
    assert got[names.index("place_other")] == 1.0
    assert ft.place_slug("Eixample-style chamfered blocks") == "barcelona_eixample"
    assert ft.place_slug("Haussmannian") == "paris_haussmann"


def test_no_code_pack_is_zero_not_missing() -> None:
    names = ft.feature_names()
    got = ft.row({}, {"code": "no local code pack and no user limits", "mode": "explore"})
    assert got[names.index("has_code_pack")] == 0.0
    assert math.isnan(got[names.index("code_fsi")])


# ------------------------------------------------------------------------------ the trees


def _grid(x: np.ndarray) -> tuple[tr.Binner, tr.Grid]:
    binner = tr.Binner.fit(x)
    return binner, tr.Grid.of(binner.apply(x), binner.n_bins)


def test_a_booster_learns_a_signal_and_is_deterministic() -> None:
    n = 400
    x = np.column_stack([np.linspace(0, 1, n), np.linspace(1, 0, n)])
    y = 3.0 * x[:, 0] + 0.5
    binner, grid = _grid(x)
    first, _ = tr.fit_booster(grid, y, rounds=60, rate=0.2)
    second, _ = tr.fit_booster(grid, y, rounds=60, rate=0.2)
    assert first.to_json() == second.to_json(), "the same rows must give the same trees"
    got = first.predict(binner.apply(x))
    assert float(np.mean(np.abs(got - y))) < 0.1
    flat = float(np.mean(np.abs(y.mean() - y)))
    assert float(np.mean(np.abs(got - y))) < flat / 3


def test_a_classifier_separates_two_classes() -> None:
    n = 300
    x = np.column_stack([np.linspace(-1, 1, n), np.zeros(n)])
    labels = ["left" if v < 0 else "right" for v in x[:, 0]]
    binner, grid = _grid(x)
    clf, info = tr.fit_classifier(grid, labels, rounds=40, rate=0.2)
    assert info["classes"] == 2
    got = clf.predict(binner.apply(x))
    hits = sum(1 for a, b in zip(got, labels, strict=True) if a == b)
    assert hits / n > 0.95


def test_a_missing_value_gets_its_own_bucket() -> None:
    x = np.array([[1.0], [2.0], [3.0], [math.nan], [math.nan]])
    binner = tr.Binner.fit(x)
    bins = binner.apply(x)
    assert bins[3, 0] == bins[4, 0] == 0  # nan goes left of every edge
    assert bins[2, 0] > bins[0, 0]


def test_a_saved_booster_predicts_the_same_after_a_round_trip(tmp_path: Path) -> None:
    x = np.column_stack([np.linspace(0, 1, 120), np.linspace(2, 0, 120)])
    y = x[:, 0] ** 2
    binner, grid = _grid(x)
    boost, _ = tr.fit_booster(grid, y, rounds=25, rate=0.2)
    path = tmp_path / "m.json"
    tr.save_model(boost.to_json(), path)
    again = tr.Booster.from_json(tr.load_model(path))
    xb = binner.apply(x)
    assert np.allclose(boost.predict(xb), again.predict(xb))


def test_one_class_gives_a_classifier_that_answers_that_class() -> None:
    x = np.zeros((30, 2))
    binner, grid = _grid(x)
    clf, info = tr.fit_classifier(grid, ["only"] * 30, rounds=5)
    assert info["classes"] == 1
    assert clf.predict(binner.apply(x)) == ["only"] * 30


# ------------------------------------------------------------------------------ student 2


def fake_items(n: int = 260) -> list[dict[str, Any]]:
    """Items whose expected FSI really is a function of the brief, so a student can learn it."""
    out = []
    for i in range(n):
        fsi = 1.0 + (i % 8)
        out.append({
            "id": f"E{i:04d}", "task": "expectation",
            "split": "heldout" if i % 5 == 0 else "train",
            "tier": "numbers",
            "brief": {"text": f"FSI {fsi}.", "stated": {"fsi": fsi}},
            "site": {"area_ha": 2.0 + (i % 5), "mode": "explore",
                     "dimensions": "about 100 m x 200 m",
                     "code": "no local code pack and no user limits",
                     "surroundings": {"buildings": 20 + i % 30, "mean_height_m": 9.0 + i % 11,
                                      "coverage": 0.3, "street_pattern": "grid"}},
            "site_ref": f"C{i:04d}",
        })
    return out


def fake_labels(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The "teacher": the expected FSI follows the brief, the height follows the FSI."""
    out = {}
    for item in items:
        fsi = float(item["brief"]["stated"]["fsi"])
        def rng(v: float) -> dict[str, Any]:
            return {"expected": v, "lo": v * 0.9, "hi": v * 1.1, "why": "fake"}

        out[item["id"]] = {
            "fsi": rng(fsi), "height_max_m": rng(8.0 * fsi),
            "block_area_m2": rng(9000.0 - 500 * fsi),
            "open_share": {"expected": 0.3 - 0.02 * fsi, "lo": 0.1, "hi": 0.5, "why": ""},
            "pedestrian_share": {"expected": 0.1 + 0.02 * fsi, "lo": 0.0, "hi": 0.4, "why": ""},
            "typology": {"primary": "tower_in_park" if fsi > 4 else "terrace_row"},
            "street_pattern": {"value": "grid"},
            "car_access": {"value": "none" if fsi > 6 else "full"},
            "teacher_model": "fake:teacher", "teacher_prompt": "p1",
        }
    return out


def _read(text: str) -> dict[str, Any]:
    """A stand-in rule reader: enough to expose the stated FSI as a feature."""
    import re

    got = re.search(r"FSI (\d+(?:\.\d+)?)", text)
    return {"fsi_target": float(got.group(1))} if got else {}


def test_student_2_learns_the_teacher_and_beats_the_median(tmp_path: Path) -> None:
    items = fake_items()
    table = ex.build_table(items, fake_labels(items), _read)
    assert len(table.ids) == len(items)
    model, info = ex.train(table, teacher_model="fake:teacher", teacher_prompt="p1",
                           rounds=60, rate=0.2)
    assert info["rows"]["train"] > 0 and info["rows"]["heldout"] > 0
    held = ex.score(model, table, "heldout")
    for name in ("fsi", "height_max_m"):
        got = held["numeric"][name]
        assert got["mdlr"] < got["mdlr_median_baseline"], name
    for name in ("typology", "car_access"):
        got = held["labels"][name]
        assert got["agreement"] >= got["commonest_baseline"], name


def test_student_2_trains_only_on_the_training_split() -> None:
    """Held-out rows must not move a leaf: dropping their labels must not change the model."""
    items = fake_items()
    labels = fake_labels(items)
    a, _ = ex.train(ex.build_table(items, labels, _read), rounds=30, rate=0.2)
    spoiled = {k: v for k, v in labels.items()}
    for item in items:
        if item["split"] == "heldout":
            spoiled[item["id"]] = {**spoiled[item["id"]],
                                   "fsi": {"expected": 99.0, "lo": 98.0, "hi": 100.0}}
    b, _ = ex.train(ex.build_table(items, spoiled, _read), rounds=30, rate=0.2)
    assert a.numeric["fsi"].to_json() == b.numeric["fsi"].to_json()


def test_student_2_is_deterministic_and_survives_a_round_trip(tmp_path: Path) -> None:
    items = fake_items()
    table = ex.build_table(items, fake_labels(items), _read)
    first, _ = ex.train(table, rounds=40, rate=0.2)
    second, _ = ex.train(table, rounds=40, rate=0.2)
    assert first.to_json() == second.to_json()
    path = tmp_path / "expectation.json"
    ex.save(first, path)
    again = ex.load(path)
    pairs = [({"fsi_target": 3.0}, items[0]["site"])]
    assert first.predict(pairs) == again.predict(pairs)


def test_predictions_stay_inside_the_plausible_range() -> None:
    items = fake_items()
    model, _ = ex.train(ex.build_table(items, fake_labels(items), _read), rounds=40, rate=0.2)
    got = model.predict_one({"fsi_target": 500.0}, items[0]["site"])
    for name, (lo, hi) in ex.BOUNDS.items():
        if name in got:
            assert lo <= got[name] <= hi, name


def test_a_model_trained_on_other_features_is_refused(tmp_path: Path) -> None:
    items = fake_items()
    model, _ = ex.train(ex.build_table(items, fake_labels(items), _read), rounds=10)
    doc = model.to_json()
    doc["features"] = ["something", "else"]
    path = tmp_path / "stale.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="different feature list"):
        ex.load(path)


def test_a_target_with_too_few_labels_is_skipped_not_guessed() -> None:
    items = fake_items()
    labels = fake_labels(items)  # none of them carries block_aspect
    _, info = ex.train(ex.build_table(items, labels, _read), rounds=10)
    assert "skipped" in info["numeric"]["block_aspect"]


# ------------------------------------------------------------------------------ the guardrail


def test_the_stamp_names_the_teacher_and_the_prompt() -> None:
    got = pv.stamp("expectation/1.0.0", "claude-code:default", "distil-expectation/1.0.0")
    assert got["source"] == "default"
    assert pv.is_distilled(got)
    assert pv.describe(got) == {"student": "expectation/1.0.0", "teacher": "claude-code:default",
                               "prompt": "distil-expectation/1.0.0"}


def test_an_ordinary_default_is_not_mistaken_for_a_distilled_one() -> None:
    assert not pv.is_distilled({"source": "default"})
    assert not pv.is_distilled({"source": "default", "note": "the typology's usual value"})
    assert pv.describe({"source": "default"}) is None


@pytest.mark.parametrize("source", sorted(pv.BINDING_SOURCES))
def test_a_measurement_a_user_or_the_code_always_wins(source: str) -> None:
    """The guardrail: distillation sets priors, it never overrides a measured or stated value."""
    assert not pv.may_distil({"value": 3.0, "provenance": {"source": source}})


def test_a_gap_a_lock_a_safety_floor_and_comply() -> None:
    assert pv.may_distil(None)
    assert pv.may_distil({"value": 3.0, "provenance": {"source": "default"}})
    assert not pv.may_distil({"value": 3.0, "provenance": {"source": "default"}, "locked": True})
    assert not pv.may_distil(None, safety_floor=True)
    coded = {"value": 3.0, "provenance": {"source": "default", "code_ref": {"pack": "dcpr"}}}
    assert pv.may_distil(coded, mode="explore")
    assert not pv.may_distil(coded, mode="comply")


def test_a_distilled_value_may_be_replaced_by_a_newer_distilled_value() -> None:
    old = {"value": 2.0, "provenance": pv.stamp("expectation/1.0.0", "t", "p")}
    assert pv.may_distil(old)


def test_a_note_part_may_not_break_the_shape() -> None:
    with pytest.raises(ValueError, match="may not contain"):
        pv.note("student", "teacher;sneaky=1", "prompt")
