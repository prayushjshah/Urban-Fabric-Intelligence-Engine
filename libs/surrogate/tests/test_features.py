"""The surrogate input contract: objective, complete, stable, and missing means missing."""

from __future__ import annotations

import pytest
from pingala_schema.factories import design_intent, site_context
from pingala_surrogate import features


def test_feature_names_are_unique_and_hashed() -> None:
    assert len(features.FEATURE_NAMES) == len(set(features.FEATURE_NAMES))
    assert features.features_hash() == features.features_hash()
    assert len(features.features_hash()) == 16


def test_nothing_subjective_is_a_feature() -> None:
    """Feel targets and judge scores must not appear under any spelling."""
    banned = (
        "feel", "enclosure", "complexity", "legibility", "human_scale", "transparency",
        "liveliness", "judge", "realism", "fidelity", "preference", "reward", "beauty",
        "character", "overall", "score",
    )
    for name in features.FEATURE_NAMES:
        for word in banned:
            assert word not in name, f"{name} looks subjective ({word})"
    assert "/feel_targets/*" in features.EXCLUDED_PARAMS


def test_feature_row_reads_intent_and_site() -> None:
    row = features.feature_row(design_intent(), site_context())
    assert set(row) == set(features.FEATURE_NAMES)
    assert row["p_massing_fsi_target"] == pytest.approx(2.3)
    assert row["site_area_m2"] == pytest.approx(120_000.0)
    assert row["cap_fsi_max"] == pytest.approx(2.5)
    assert row["pack_udcpr"] == 1.0
    assert row["mode_comply"] == 0.0


def test_a_number_the_site_does_not_have_stays_none() -> None:
    """Missing data is never filled in; the trees see NaN and treat it as its own branch."""
    row = features.feature_row(design_intent(), site_context())
    assert row["cap_coverage_max"] is None
    assert row["ring_mean_height_m"] is None


def test_matrix_turns_none_into_nan() -> None:
    import numpy as np

    row = features.feature_row(design_intent(), site_context())
    matrix = features.matrix([row, row])
    assert matrix.shape == (2, len(features.FEATURE_NAMES))
    index = features.FEATURE_NAMES.index("cap_coverage_max")
    assert np.isnan(matrix[0, index])


def test_row_is_deterministic() -> None:
    intent, site = design_intent(), site_context()
    assert features.feature_row(intent, site) == features.feature_row(intent, site)


def test_site_cache_matches_a_fresh_read() -> None:
    """The search shares the site half across candidates; it must equal a fresh computation."""
    intent, site = design_intent(), site_context()
    cached = features.site_features(site, mode=str(intent.get("mode") or "explore"))
    assert features.feature_row(intent, site, site_cache=cached) == features.feature_row(
        intent, site
    )


def test_mode_comply_follows_the_intent_not_the_cache() -> None:
    intent, site = design_intent(), site_context()
    cached = features.site_features(site, mode="explore")
    comply = {**intent, "mode": "comply"}
    assert features.feature_row(comply, site, site_cache=cached)["mode_comply"] == 1.0


def test_locked_and_user_parameters_are_still_features() -> None:
    """A designer's own value is objective input: the surrogate must see it, not ignore it."""
    intent = design_intent()
    intent["massing"]["fsi_target"]["locked"] = True
    intent["massing"]["fsi_target"]["provenance"] = {"source": "user"}
    assert features.feature_row(intent, site_context())["p_massing_fsi_target"] == pytest.approx(
        2.3
    )
