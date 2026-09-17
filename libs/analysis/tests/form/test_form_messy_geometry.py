"""Robustness on real, messy survey geometry (OSM): invalid footprints, overlaps, disconnected
networks, degenerate inputs, and estimated block geometry."""

from __future__ import annotations

import pytest
from pingala_analysis import AnalysisContext, Building, Street, form_vector, run, run_many
from pingala_analysis.form._util import valid_areal
from pingala_schema import is_valid
from pingala_schema.factories import fid
from shapely.geometry import LineString, MultiPolygon, Polygon, box

TILE = box(0, 0, 200, 200)
BOWTIE = Polygon([(10, 10), (30, 30), (30, 10), (10, 30), (10, 10)])  # self-intersecting


def test_valid_areal_repairs_bow_ties_and_drops_non_areal_parts() -> None:
    assert not BOWTIE.is_valid
    repaired = valid_areal(BOWTIE)
    assert repaired.is_valid and isinstance(repaired, MultiPolygon)
    assert repaired.area == pytest.approx(200.0)
    assert valid_areal(Polygon()).is_empty
    spike = Polygon([(0, 0), (10, 0), (10, 10), (0, 10), (0, 0), (-5, 0), (0, 0)])
    assert valid_areal(spike).area == pytest.approx(100.0)


def messy_context(**kw: object) -> AnalysisContext:
    buildings = (
        Building(BOWTIE, 9.6, height_estimated=True),
        Building(box(50, 50, 70, 70), 12.0, floors=4),
        Building(box(60, 60, 80, 80), 15.0, floors=5),  # overlaps the previous footprint
        Building(box(190, 190, 230, 230), 20.0, floors=6),  # crosses the tile edge
        Building(box(100, 100, 100, 120), 6.0, floors=2),  # zero-area sliver
    )
    streets = (
        Street(LineString([(0, 40), (200, 40)]), 8.0, True),
        Street(LineString([(40, 0), (40, 200)]), 8.0, False),
        Street(LineString([(150, 150), (180, 170)]), 4.0, True),  # disconnected fragment
        Street(LineString([(120, 20), (120, 20.0000001)]), 3.0, True),  # near-degenerate
        Street(LineString([(0, 40), (200, 40)]), 8.0, True),  # duplicate way
    )
    open_space = (Polygon([(0, 0), (20, 20), (20, 0), (0, 20), (0, 0)]),)  # bow-tie park
    return AnalysisContext(
        subject_id=fid("test:messy"),
        tile=TILE,
        crs="EPSG:32643",
        streets=streets,
        blocks=(box(44, 44, 196, 196), box(0, 0, 36, 36)),
        buildings=buildings,
        open_space=open_space,
        **kw,  # type: ignore[arg-type]
    )


def test_every_metric_survives_messy_geometry() -> None:
    ctx = messy_context()
    metrics = run_many(ctx)
    for mv in metrics.values():
        assert is_valid("MetricValue", mv)
    coverage = metrics["form.building.coverage"]["scalar"]
    # union: bow-tie 200 + two overlapping boxes 700 + tile-clipped corner 100
    assert coverage == pytest.approx((200 + 700 + 100) / 40_000)
    assert metrics["form.open_space.ratio"]["scalar"] == pytest.approx(200 / 40_000)
    assert metrics["form.network.intersection_density"]["scalar"] >= 25  # one crossing per 0.04 km2
    fv = form_vector(ctx)
    assert is_valid("FormVector", fv)


def test_block_metrics_inherit_estimated_street_widths() -> None:
    measured = messy_context()
    assert not run("form.block.mean_area", measured)["estimated"]
    estimated = messy_context(blocks_estimated_share=0.6)
    mv = run("form.block.mean_area", estimated)
    assert mv["estimated"] and mv["confidence"] == pytest.approx(0.7)
    assert run("form.block.shape_compactness", estimated)["estimated"]
    idx = form_vector(estimated)["estimated_mask"]
    assert idx[0] and idx[1]  # block features flagged in the FormVector
    with pytest.raises(ValueError):
        messy_context(blocks_estimated_share=1.5)


def test_empty_layers_give_zero_confidence_not_errors() -> None:
    ctx = AnalysisContext(subject_id=fid("test:empty"), tile=TILE, crs="EPSG:32643")
    metrics = run_many(ctx)
    assert metrics["form.block.mean_area"]["scalar"] == 0.0
    assert metrics["form.block.mean_area"]["confidence"] == 0.0
    assert not metrics["form.block.mean_area"]["estimated"]
    assert is_valid("FormVector", form_vector(ctx))
