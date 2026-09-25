"""Distilled priors fill a gap and nothing else — the guardrail, tested at the point it applies."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pingala_intent.builder import NO_DATA, Builder
from pingala_intent.distilled import priors as pv
from pingala_intent.estimate import Estimate
from pingala_intent.signals import BriefSignals

USER = "01J000000000000000000000AA"


@pytest.fixture(autouse=True)
def _no_priors() -> Any:
    """Every test starts and ends with distillation off."""
    pv.use(None)
    yield
    pv.use(None)


def fitted(**values: Any) -> pv.Priors:
    return pv.Priors(values=values, rows=dict.fromkeys(values, 500),
                     notes={k: "Fitted as a test." for k in values},
                     student="fit/1.0.0", teacher_model="fake:teacher", teacher_prompt="p/1.0.0")


def builder() -> Builder:
    return Builder([], BriefSignals(), USER)


# ------------------------------------------------------------------------------ off by default


def test_with_no_priors_the_engine_keeps_its_own_table() -> None:
    value, prov = builder().fallback("open_space_ratio")
    assert value == NO_DATA["open_space_ratio"]
    assert prov["source"] == "default" and "Not considered: no data" in prov["note"]
    assert "distilled:" not in prov["note"]


def test_a_missing_or_broken_priors_file_leaves_the_engine_alone(tmp_path: Path) -> None:
    assert pv.load(tmp_path / "absent.json") is pv.EMPTY
    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2, 3]", encoding="utf-8")
    assert pv.load(bad) is pv.EMPTY
    worse = tmp_path / "worse.json"
    worse.write_text('{"values": "not an object"}', encoding="utf-8")
    assert pv.load(worse) is pv.EMPTY
    assert pv.load(None) is pv.EMPTY


# ------------------------------------------------------------------------------ in a gap


def test_a_prior_fills_a_gap_and_names_the_teacher() -> None:
    pv.use(fitted(open_space_ratio=0.2))
    value, prov = builder().fallback("open_space_ratio")
    assert value == 0.2
    assert "distilled:fit/1.0.0" in prov["note"]
    assert "teacher=fake:teacher" in prov["note"]
    assert "prompt=p/1.0.0" in prov["note"]
    assert "not a measurement" in prov["note"]


def test_a_prior_is_never_reached_when_something_was_measured() -> None:
    """``Builder.value`` falls back only with no estimate; with one, the measurement wins."""
    pv.use(fitted(open_space_ratio=0.9))
    measured = Estimate(value=0.05, median=0.05, q25=0.04, q75=0.06, level="local",
                        statistic="median", n=12, datasets=(),
                        note="Measured: open-space share (local; median of 12 places)")
    node, value, _ = builder().value("open_space_ratio", measured, "share", 0.0, 1.0, draw=False)
    assert value == pytest.approx(0.05)
    assert "distilled" not in json.dumps(node["provenance"])


def test_a_prior_is_clamped_to_the_schema_range() -> None:
    """A fitted value outside what UPS allows is clamped, never written as it stands."""
    pv.use(fitted(open_space_ratio=5.0))
    node, value, _ = builder().value("open_space_ratio", None, "share", 0.0, 0.95)
    assert value <= 0.95 and node["value"] <= 0.95


def test_a_prior_of_the_wrong_kind_is_ignored() -> None:
    pv.use(fitted(open_space_ratio="quite a lot"))
    value, prov = builder().fallback("open_space_ratio")
    assert value == NO_DATA["open_space_ratio"]
    assert "Not considered: no data" in prov["note"]


def test_a_label_prior_fills_the_car_access_gap() -> None:
    pv.use(fitted(car_access_level="limited"))
    label, prov = builder().fallback_enum("car_access_level", "full", "not measured")
    assert label == "limited" and "distilled:" in prov["note"]


def test_a_label_prior_that_is_not_a_string_is_ignored() -> None:
    pv.use(fitted(car_access_level=3))
    label, prov = builder().fallback_enum("car_access_level", "full", "not measured")
    assert label == "full" and "not measured" in prov["note"]


# ------------------------------------------------------------------------------ cue quantiles


def test_a_fitted_cue_quantile_replaces_the_hand_picked_one() -> None:
    from pingala_intent.estimate import CUE_QUANTILE

    assert builder().cue_quantile("green") == CUE_QUANTILE["green"]
    pv.use(fitted(**{"cue_quantile.green": 0.86}))
    assert builder().cue_quantile("green") == 0.86


@pytest.mark.parametrize("bad", [1.4, -0.2, "high", True, None])
def test_a_cue_quantile_outside_zero_to_one_is_ignored(bad: Any) -> None:
    from pingala_intent.estimate import CUE_QUANTILE

    pv.use(fitted(**{"cue_quantile.green": bad}))
    assert builder().cue_quantile("green") == CUE_QUANTILE["green"]


# ------------------------------------------------------------------------------ the file


def test_priors_round_trip(tmp_path: Path) -> None:
    got = fitted(open_space_ratio=0.2, car_access_level="limited")
    path = tmp_path / "priors.json"
    path.write_text(json.dumps(got.to_json()), encoding="utf-8")
    again = pv.load(path)
    assert again.values == got.values
    assert again.teacher_model == "fake:teacher"
    assert again.rows["open_space_ratio"] == 500


def test_use_none_goes_back_to_the_environment() -> None:
    pv.use(fitted(open_space_ratio=0.2))
    assert pv.current().has("open_space_ratio")
    pv.use(None)
    assert not pv.current().has("open_space_ratio")


# --------------------------------------------------------- the code and the user still win


def _intent_with(mode: str, height: float, prov: dict[str, Any]) -> dict[str, Any]:
    """The smallest intent `apply_limits` will work on, with one distilled height."""
    return {
        "id": "01J000000000000000000000BB",
        "mode": mode,
        "conflicts": [],
        "massing": {"height_max": {"value": height, "unit": "m", "provenance": prov},
                    "height_mean": {"value": height / 2, "unit": "m", "provenance": prov},
                    "height_min": {"value": 6.0, "unit": "m", "provenance": prov},
                    "height_variance": {"value": 3.0, "unit": "m", "provenance": prov},
                    "ground_coverage": {"value": 0.5, "unit": "share", "provenance": prov},
                    "fsi_target": {"value": 2.2, "unit": "ratio", "provenance": prov}},
        "network": {},
        "open_space": {},
    }


@pytest.mark.parametrize("mode,expected", [("comply", 30.0), ("explore", 60.0)])
def test_a_code_limit_cuts_a_distilled_height_in_comply(mode: str, expected: float) -> None:
    """The guardrail end to end: a distilled prior is a *prior*, so in Comply the code cuts it; in
    Explore it stands and the code is reported as a baseline instead (RFC-0018)."""
    from pingala_intent.conflicts import Limit, apply_limits

    prov = fitted(height_max=60.0).provenance("height_max")
    intent = _intent_with(mode, 60.0, prov)
    code = Limit(kind="height_max", value=30.0,
                 provenance={"source": "code", "code_ref": {"pack": "dcpr"}},
                 constraint_id="hc-1")
    apply_limits(intent, [code])
    assert intent["massing"]["height_max"]["value"] == expected
    if mode == "comply":
        assert intent["conflicts"], "cutting a value must be surfaced, never silent"


def test_a_user_limit_cuts_a_distilled_height_in_either_mode() -> None:
    from pingala_intent.conflicts import Limit, apply_limits

    prov = fitted(height_max=60.0).provenance("height_max")
    for mode in ("comply", "explore"):
        intent = _intent_with(mode, 60.0, prov)
        user = Limit(kind="height_max", value=24.0,
                     provenance={"source": "user", "user_ref": {"user_id": USER}},
                     constraint_id=None)
        apply_limits(intent, [user])
        assert intent["massing"]["height_max"]["value"] == 24.0, mode
        assert intent["conflicts"], mode
