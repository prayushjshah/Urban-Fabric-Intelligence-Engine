"""Form metrics on the hand-computed 3x3 grid fixture (see analysis_fixtures.py for the maths)."""

from __future__ import annotations

import math

import pytest
from analysis_fixtures import GRID_SUBJECT, GRID_TILE_AREA, grid_context, grid_streets
from pingala_analysis import AnalysisContext, run, run_many
from pingala_analysis.form.network import intersection_count
from pingala_schema import is_valid


@pytest.fixture(scope="module")
def ctx() -> AnalysisContext:
    return grid_context()


def scalar(analysis_id: str, ctx: AnalysisContext) -> float:
    mv = run(analysis_id, ctx)
    assert is_valid("MetricValue", mv)
    assert mv["subject_id"] == GRID_SUBJECT
    return float(mv["scalar"])


def test_block_mean_area(ctx: AnalysisContext) -> None:
    assert scalar("form.block.mean_area", ctx) == pytest.approx(10_000.0)


def test_block_shape_compactness_square(ctx: AnalysisContext) -> None:
    assert scalar("form.block.shape_compactness", ctx) == pytest.approx(math.pi / 4, abs=1e-9)


def test_street_median_width(ctx: AnalysisContext) -> None:
    assert scalar("form.street.median_width", ctx) == pytest.approx(10.0)


def test_street_width_distribution(ctx: AnalysisContext) -> None:
    mv = run("form.street.width_distribution", ctx)
    assert is_valid("MetricValue", mv)
    dist = mv["distribution"]
    assert len(dist["bin_edges"]) == len(dist["counts"]) + 1
    # 10 m falls in the right-open bin [10, 12)
    idx = dist["bin_edges"].index(10.0)
    assert dist["counts"][idx] == pytest.approx(1.0)
    assert sum(dist["counts"]) == pytest.approx(1.0)


def test_intersection_density(ctx: AnalysisContext) -> None:
    # 4x4 = 16 nodes: 4 corners (degree 2), 8 edge T-junctions (3), 4 interior crossings (4).
    assert intersection_count([s.geometry for s in grid_streets()]) == 12
    expected = 12 / (GRID_TILE_AREA / 1e6)
    assert scalar("form.network.intersection_density", ctx) == pytest.approx(expected)


def test_building_coverage(ctx: AnalysisContext) -> None:
    assert scalar("form.building.coverage", ctx) == pytest.approx(9 * 6400 / GRID_TILE_AREA)


def test_fsi(ctx: AnalysisContext) -> None:
    gfa = 6400 * 3 * (3 + 4 + 5)
    assert scalar("form.fsi", ctx) == pytest.approx(gfa / GRID_TILE_AREA)


def test_height_stats(ctx: AnalysisContext) -> None:
    assert scalar("form.height.mean", ctx) == pytest.approx(12.0)
    assert scalar("form.height.std", ctx) == pytest.approx(math.sqrt(6.0))
    assert scalar("form.height.max", ctx) == pytest.approx(15.0)


def test_open_space_ratio(ctx: AnalysisContext) -> None:
    assert scalar("form.open_space.ratio", ctx) == pytest.approx(1600 / GRID_TILE_AREA)


def test_hw_ratio(ctx: AnalysisContext) -> None:
    # Per street (median fronting height / 10 m): x=0 -> 0.9, x=110 -> 1.05, x=220 -> 1.35,
    # x=330 -> 1.5; every horizontal street fronts all three columns -> 1.2. Equal lengths, so
    # the lower weighted median of [0.9, 1.05, 1.2, 1.2, 1.2, 1.2, 1.35, 1.5] is 1.2.
    assert scalar("form.street.hw_ratio", ctx) == pytest.approx(1.2)


def test_orientation_entropy_grid(ctx: AnalysisContext) -> None:
    assert scalar("form.network.orientation_entropy", ctx) == pytest.approx(
        math.log(4) / math.log(36)
    )


def test_measured_inputs_are_not_estimated(ctx: AnalysisContext) -> None:
    for mv in run_many(ctx).values():
        assert mv["estimated"] is False
        assert mv["confidence"] == 1.0


def test_estimated_heights_propagate() -> None:
    ctx = grid_context(height_estimated=True)
    for analysis_id in (
        "form.height.mean",
        "form.height.std",
        "form.height.max",
        "form.street.hw_ratio",
    ):
        mv = run(analysis_id, ctx)
        assert mv["estimated"] is True, analysis_id
        assert mv["confidence"] == pytest.approx(0.5)
    # Floors were recorded, so FSI itself is measured; coverage never depends on heights.
    assert run("form.fsi", ctx)["estimated"] is False
    assert run("form.building.coverage", ctx)["estimated"] is False


def test_missing_floors_make_fsi_estimated() -> None:
    ctx = grid_context(with_floors=False)
    mv = run("form.fsi", ctx)
    assert mv["estimated"] is True
    # floors derived as round(h / 3.2): 9 -> 3, 12 -> 4, 15 -> 5, so the value is unchanged
    assert mv["scalar"] == pytest.approx(6400 * 3 * 12 / GRID_TILE_AREA)


def test_estimated_street_widths_propagate() -> None:
    base = grid_context()
    ctx = AnalysisContext(
        subject_id=base.subject_id,
        tile=base.tile,
        crs=base.crs,
        streets=tuple(grid_streets(estimated=True)),
        blocks=base.blocks,
        buildings=base.buildings,
    )
    for analysis_id in (
        "form.street.median_width",
        "form.street.width_distribution",
        "form.street.hw_ratio",
    ):
        assert run(analysis_id, ctx)["estimated"] is True, analysis_id
    assert run("form.block.mean_area", ctx)["estimated"] is False


def test_fsi_uses_floors_and_skips_podiums() -> None:
    """RFC-0007: floors count above the podium base; parking podiums earn no FSI."""
    from pingala_analysis import Building
    from shapely.geometry import box

    tile = box(0, 0, 100, 100)
    tower = Building(box(40, 40, 60, 60), 3.2 + 6 * 3.2, floors=6, structure="building", base_m=3.2)
    ring = box(30, 30, 70, 70).difference(box(40, 40, 60, 60))
    podium = Building(ring, 3.2, floors=1, use="parking", structure="podium")
    ctx = AnalysisContext(
        subject_id=GRID_SUBJECT, tile=tile, crs="EPSG:32643", buildings=(tower, podium)
    )
    assert scalar("form.fsi", ctx) == pytest.approx(400 * 6 / 10_000)
    assert run("form.fsi", ctx)["analysis_version"] == "0.2.0"
    # Without recorded floors: derived from the height above the base, not the full height.
    unrecorded = Building(tower.footprint, tower.height_m, floors=None, base_m=3.2)
    assert unrecorded.floor_count() == 6 and not podium.counts_in_fsi
    # The podium still covers ground.
    assert scalar("form.building.coverage", ctx) == pytest.approx(1600 / 10_000)
