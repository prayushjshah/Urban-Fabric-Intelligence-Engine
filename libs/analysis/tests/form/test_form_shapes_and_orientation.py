"""Shape, orientation and helper tests on small hand-computed fixtures."""

from __future__ import annotations

import math

import pytest
from analysis_fixtures import L_BLOCK, radial_streets
from pingala_analysis import AnalysisContext, Street, run
from pingala_analysis.form._util import weighted_mean_std, weighted_median
from pingala_analysis.form.blocks import isoperimetric_quotient
from pingala_analysis.form.network import intersection_count, orientation_entropy
from pingala_analysis.form.streets import street_width_distribution
from pingala_schema.factories import fid
from shapely.geometry import LineString, box


def test_l_block_area_and_compactness() -> None:
    assert L_BLOCK.area == pytest.approx(2000.0)
    assert L_BLOCK.length == pytest.approx(240.0)
    assert isoperimetric_quotient(L_BLOCK) == pytest.approx(4 * math.pi * 2000 / 240**2)

    ctx = AnalysisContext(
        subject_id=fid("test:l"), tile=box(0, 0, 60, 60), crs="EPSG:32643", blocks=(L_BLOCK,)
    )
    assert run("form.block.mean_area", ctx)["scalar"] == pytest.approx(2000.0)
    assert run("form.block.shape_compactness", ctx)["scalar"] == pytest.approx(
        0.436332313, abs=1e-8
    )


def test_radial_36_spokes_is_maximum_entropy() -> None:
    assert orientation_entropy(radial_streets(36)) == pytest.approx(1.0)


def test_radial_18_spokes() -> None:
    # 18 spokes at 20 degree steps fill 18 of 36 bins equally -> ln(18) / ln(36)
    assert orientation_entropy(radial_streets(18)) == pytest.approx(math.log(18) / math.log(36))


def test_single_straight_street() -> None:
    assert orientation_entropy([LineString([(0, 0), (10, 10)])]) == pytest.approx(
        math.log(2) / math.log(36)
    )


def test_empty_network() -> None:
    assert orientation_entropy([]) == 0.0
    assert intersection_count([]) == 0


def test_radial_hub_is_one_intersection() -> None:
    assert intersection_count(radial_streets(8)) == 1


def test_orientation_is_length_weighted() -> None:
    lines = [LineString([(0, 0), (0, 300)]), LineString([(0, 0), (100, 0)])]
    p = [0.75, 0.25]
    expected = -sum(x * math.log(x / 2) for x in p) / math.log(36)  # each split over 2 bins
    assert orientation_entropy(lines) == pytest.approx(expected)


def test_width_distribution_bins_and_clamping() -> None:
    streets = [
        Street(LineString([(0, 0), (100, 0)]), 3.0),
        Street(LineString([(0, 0), (0, 100)]), 4.0),
        Street(LineString([(0, 0), (200, 0)]), 150.0),  # clamps into the last bin
    ]
    shares = street_width_distribution(streets)
    assert shares[0] == pytest.approx(0.25)
    assert shares[1] == pytest.approx(0.25)
    assert shares[-1] == pytest.approx(0.5)


def test_weighted_median_and_mean() -> None:
    assert weighted_median([1, 2, 3], [1, 1, 1]) == 2
    assert weighted_median([10, 1], [1, 3]) == 1
    assert weighted_median([5, 7], [1, 1]) == 5  # lower median on exact half
    mean, std = weighted_mean_std([9, 12, 15], [1, 1, 1])
    assert mean == pytest.approx(12.0)
    assert std == pytest.approx(math.sqrt(6.0))
    with pytest.raises(ValueError):
        weighted_median([], [])


def test_context_rejects_geographic_crs() -> None:
    with pytest.raises(ValueError):
        AnalysisContext(subject_id=fid("x"), tile=box(0, 0, 1, 1), crs="EPSG:4326")


def test_streets_are_clipped_to_tile() -> None:
    ctx = AnalysisContext(
        subject_id=fid("test:clip"),
        tile=box(0, 0, 100, 100),
        crs="EPSG:32643",
        streets=(Street(LineString([(-50, 50), (150, 50)]), 8.0),),
    )
    assert sum(s.geometry.length for s in ctx.clipped_streets) == pytest.approx(100.02, abs=1e-6)


def test_grid_rotated_onto_bin_edge_matches_aligned_grid() -> None:
    # A 45-degree grid (bearings on 36-bin edges) with slight survey noise must score like an
    # aligned grid (~ln 4 / ln 36), not ~ln 8 / ln 36 as with fixed bins (analysis 0.2.0).
    def grid(angle_deg: float, jitter: float) -> list[LineString]:
        out = []
        for i in range(10):
            for base in (angle_deg, angle_deg + 90.0):
                a = math.radians(base + (jitter if i % 2 else -jitter))
                out.append(LineString([(0, 0), (100 * math.sin(a), 100 * math.cos(a))]))
        return out

    aligned = orientation_entropy(grid(0.0, 1.0))
    rotated = orientation_entropy(grid(45.0, 1.0))
    assert aligned == pytest.approx(math.log(4) / math.log(36), abs=1e-9)
    assert rotated == pytest.approx(aligned, abs=1e-9)
