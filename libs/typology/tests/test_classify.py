"""Rule thresholds: memberships, labels, mixed / undeveloped, missing evidence, plot labels."""

from __future__ import annotations

import pytest
from pingala_typology.classify import (
    BLOCK_RULES,
    TYPOLOGIES,
    Cond,
    classify_block,
    classify_plot,
    grain,
)

BASE = {
    "building_count": 20,
    "coverage": 0.5,
    "height_measured_share": 1.0,
    "area_m2": 8000.0,
}


def test_membership_ramps_between_thresholds() -> None:
    up = Cond("coverage", ">=", 0.2, 0.4)
    assert up.membership(0.1) == 0.0 and up.membership(0.5) == 1.0
    assert up.membership(0.3) == pytest.approx(0.5)
    down = Cond("coverage", "<=", 0.2, 0.4)
    assert down.membership(0.1) == 1.0 and down.membership(0.5) == 0.0
    assert down.membership(0.3) == pytest.approx(0.5)
    assert up.membership(None) is None


def test_every_rule_names_a_known_typology() -> None:
    assert set(BLOCK_RULES) <= set(TYPOLOGIES)
    assert all(any(c.required for c in conds) for conds in BLOCK_RULES.values())


@pytest.mark.parametrize(
    ("features", "expected"),
    [
        (  # Barcelona-like: continuous walls on all sides around a courtyard
            {
                "frontage_continuity": 0.92,
                "sides_walled": 4,
                "coverage": 0.6,
                "edge_building_share": 0.85,
                "interior_open_share": 0.2,
                "height_median_m": 21.0,
                "footprint_median_m2": 400.0,
                "party_wall_2_share": 0.8,
                "gap_median_m": 0.0,
            },
            "closed_perimeter_block",
        ),
        (  # London terraces: rows on two sides, fine grain
            {
                "frontage_continuity": 0.5,
                "frontage_built_share_10m": 0.8,
                "sides_walled": 2,
                "party_wall_2_share": 0.8,
                "footprint_median_m2": 90.0,
                "height_median_m": 10.0,
                "gap_median_m": 0.0,
                "coverage": 0.45,
            },
            "terrace_row",
        ),
        (  # Chandigarh villas
            {
                "party_wall_share": 0.05,
                "party_wall_1_share": 0.05,
                "party_wall_2_share": 0.0,
                "gap_median_m": 6.0,
                "coverage": 0.3,
                "height_median_m": 7.0,
                "frontage_continuity": 0.2,
                "footprint_median_m2": 180.0,
            },
            "detached_pavilion",
        ),
        (  # towers in a park
            {
                "height_median_m": 60.0,
                "coverage": 0.15,
                "frontage_continuity": 0.1,
                "gap_median_m": 25.0,
                "party_wall_share": 0.0,
            },
            "tower_in_park",
        ),
        (  # slabs
            {
                "slab_share": 0.8,
                "height_median_m": 15.0,
                "coverage": 0.25,
                "frontage_continuity": 0.2,
                "gap_median_m": 20.0,
                "party_wall_share": 0.3,
            },
            "slab",
        ),
        (  # informal fine grain
            {
                "footprint_median_m2": 35.0,
                "building_density_per_ha": 250.0,
                "coverage": 0.7,
                "orientation_dispersion": 0.35,
                "height_median_m": 6.0,
                "gap_median_m": 0.5,
                "party_wall_share": 0.6,
                "party_wall_1_share": 0.3,
                "party_wall_2_share": 0.3,
            },
            "informal_organic",
        ),
    ],
)
def test_reference_fabrics_get_their_label(features: dict[str, float], expected: str) -> None:
    label = classify_block({**BASE, **features})
    assert label.typology == expected
    assert 0.0 < label.confidence <= 1.0
    assert label.reasons  # explainable: the conditions and measured values


def test_empty_block_is_undeveloped() -> None:
    assert classify_block({"building_count": 0, "coverage": 0.0}).typology == (
        "open_or_undeveloped"
    )


def test_weak_evidence_is_mixed() -> None:
    label = classify_block({**BASE, "height_median_m": 12.0})
    assert label.typology == "mixed" and label.secondary is not None


def test_missing_required_evidence_rules_the_typology_out() -> None:
    # OpenGen-like row: no party-wall evidence at all
    row = {
        **BASE,
        "gap_median_m": 8.0,
        "coverage": 0.2,
        "height_median_m": 8.0,
        "frontage_continuity": 0.1,
        "footprint_median_m2": 150.0,
    }
    label = classify_block(row)
    assert label.typology != "detached_pavilion"


def test_confidence_drops_with_estimated_heights() -> None:
    row = {
        **BASE,
        "height_median_m": 60.0,
        "coverage": 0.15,
        "frontage_continuity": 0.1,
        "gap_median_m": 25.0,
    }
    measured = classify_block({**row, "height_measured_share": 1.0}).confidence
    estimated = classify_block({**row, "height_measured_share": 0.0}).confidence
    assert estimated < measured


def test_plot_labels_use_plot_evidence_and_block_context() -> None:
    row = {
        "building_count": 1,
        "height_m": 9.0,
        "coverage": 0.6,
        "attached_sides": 2,
        "main_building_area_m2": 80.0,
    }
    assert classify_plot(row, "detached_pavilion")[0] == "terrace_row"
    assert classify_plot(row, "closed_perimeter_block")[0] == "closed_perimeter_block"
    assert classify_plot({**row, "attached_sides": 1}, "detached_pavilion")[0] == "semi_detached"
    assert classify_plot({**row, "attached_sides": 0}, "detached_pavilion")[0] == (
        "detached_pavilion"
    )
    tower = {**row, "attached_sides": 0, "height_m": 80.0, "coverage": 0.2}
    assert classify_plot(tower, "mixed")[0] == "tower_in_park"
    assert classify_plot({"building_count": 0}, "mixed")[0] == "open_or_undeveloped"


def test_grain_bands() -> None:
    assert grain(None) is None
    assert grain(80.0) == "fine" and grain(300.0) == "medium" and grain(2000.0) == "coarse"
