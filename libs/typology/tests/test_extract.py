"""Extraction: blocks, inferred and official plots, setbacks, block metrics, determinism."""

from __future__ import annotations

import json

import pytest
from pingala_typology import geometry
from pingala_typology.extract import AreaInput, extract_area
from shapely.geometry import MultiLineString, box

BLOCK = box(0, 0, 60, 40)


def one_block(result, **match):  # type: ignore[no-untyped-def]
    whole = [r for r in result.blocks if not r["edge"] and r["area_m2"] > 1000]
    assert len(whole) == 1, [(r["block_id"], r["area_m2"], r["edge"]) for r in result.blocks]
    return whole[0]


# --------------------------------------------------------------------------- setbacks (synthetic)


def test_setbacks_on_a_rectangular_plot() -> None:
    plot = box(0, 0, 10, 30)
    street_zone = box(-50, -10, 50, 0).buffer(geometry.STREET_TOL_M)
    edges = geometry.classify_edges(plot, street_zone, None)
    assert edges.frontage_m == pytest.approx(10.0)
    assert edges.depth_max == pytest.approx(30.0, abs=0.5)
    sb = geometry.setbacks(box(2, 5, 8, 20), edges)
    assert sb.front == pytest.approx(5.0)
    assert sb.side_a == pytest.approx(2.0) and sb.side_b == pytest.approx(2.0)
    assert sb.rear == pytest.approx(10.0)


def test_setbacks_asymmetric_sides_and_zero_front() -> None:
    plot = box(0, 0, 12, 20)
    street_zone = box(-50, -10, 50, 0).buffer(geometry.STREET_TOL_M)
    edges = geometry.classify_edges(plot, street_zone, None)
    sb = geometry.setbacks(box(0, 0, 9, 14), edges)
    assert sb.front == pytest.approx(0.0)
    assert sb.side_min == pytest.approx(0.0) and sb.side_max == pytest.approx(3.0)
    assert sb.rear == pytest.approx(6.0)


def test_corner_plot_front_is_the_shorter_street_line() -> None:
    plot = box(0, 0, 12, 30)  # 12 m on the bottom street, 30 m on the left street
    zone = (box(-50, -10, 50, 0).union(box(-10, -50, 0, 50))).buffer(geometry.STREET_TOL_M)
    edges = geometry.classify_edges(plot, zone, None)
    assert edges.corner and edges.front_runs == 2
    assert edges.frontage_m == pytest.approx(12.0)
    assert edges.street_m == pytest.approx(42.0)
    sb = geometry.setbacks(box(3, 4, 10, 20), edges)
    assert sb.front == pytest.approx(4.0)
    assert sb.street_side == pytest.approx(3.0)
    assert sb.side_min == pytest.approx(2.0)  # the only non-street side
    assert sb.rear == pytest.approx(10.0)


def test_cut_edges_are_never_measured() -> None:
    plot = box(0, 0, 10, 30)
    street_zone = box(-50, -10, 50, 0).buffer(geometry.STREET_TOL_M)
    cut = MultiLineString([[(10, -5), (10, 40)]]).buffer(geometry.CUT_TOL_M)
    edges = geometry.classify_edges(plot, street_zone, cut)
    assert edges.cut_m == pytest.approx(30.0, abs=0.6)
    assert not any(s.distance(box(10, 0, 10.01, 30)) < 0.1 for s in edges.side_b)


def test_voronoi_partition_splits_on_the_party_wall() -> None:
    cells = geometry.voronoi_partition(
        BLOCK, [("a", box(0, 0, 30, 15)), ("b", box(30, 0, 60, 15))], 1.0
    )
    assert cells["a"].area == pytest.approx(1200.0, rel=0.02)
    assert cells["b"].area == pytest.approx(1200.0, rel=0.02)
    assert cells["a"].contains(box(1, 1, 29, 14))


# --------------------------------------------------------------------------- inferred plots


def test_terrace_rows_give_one_plot_per_house(terrace_area: AreaInput) -> None:
    result = extract_area(terrace_area)
    blk = one_block(result)
    plots = [p for p in result.plots if p["block_id"] == blk["block_id"]]
    assert len(plots) == 16
    assert all(p["plots_inferred"] and p["plot_origin"] == "inferred_voronoi" for p in plots)
    assert all(p["setbacks_basis"] == "voronoi_midline" for p in plots)
    assert all(p["building_count"] == 1 for p in plots)
    fronts = sorted(p["setback_front_m"] for p in plots)
    assert fronts[0] == pytest.approx(2.0, abs=0.05) and fronts[-1] == pytest.approx(2.0, abs=0.05)
    middle = [p for p in plots if p["attached_sides"] == 2]
    assert len(middle) >= 12  # the end houses of each row have one free side
    assert blk["party_wall_2_share"] >= 0.7
    assert blk["frontage_continuity"] is not None
    assert blk["typology"] == "terrace_row"
    assert blk["data_status"] == "provisional" and blk["source"] == "datahub:01TESTAREA"
    assert blk["licence_refs"] == ["osm_overpass"] and blk["extraction_version"]
    assert {p["typology"] for p in middle} == {"terrace_row"}


def test_detached_houses_have_setbacks_all_round(detached_area: AreaInput) -> None:
    result = extract_area(detached_area)
    blk = one_block(result)
    plots = [p for p in result.plots if p["block_id"] == blk["block_id"]]
    assert len(plots) == 6
    for p in plots:
        assert p["attached_sides"] == 0
        assert p["setback_front_m"] == pytest.approx(5.0, abs=0.05)
        assert p["setback_side_min_m"] >= 4.9  # half of the 10 m gap, or 5 m to the street side
    assert blk["gap_median_m"] == pytest.approx(10.0)
    assert blk["party_wall_share"] == 0.0
    assert blk["typology"] == "detached_pavilion"
    assert blk["coverage"] == pytest.approx(600 / 2400, abs=0.01)


def test_buildings_rows_link_plots(terrace_area: AreaInput) -> None:
    result = extract_area(terrace_area)
    plot_ids = {p["plot_id"] for p in result.plots}
    assert len(result.buildings) == 16
    assert all(r["plot_id"] in plot_ids for r in result.buildings)
    assert all(r["height_m"] == pytest.approx(9.6) for r in result.buildings)


# --------------------------------------------------------------------------- official lots


def test_official_lot_points_reconstruct_lots(lot_point_area: AreaInput) -> None:
    result = extract_area(lot_point_area)
    blk = one_block(result)
    plots = sorted(
        (p for p in result.plots if p["block_id"] == blk["block_id"]), key=lambda p: p["lot_id"]
    )
    assert [p["lot_id"] for p in plots] == ["L1", "L2"]
    assert all(p["plot_origin"] == "official_lot_points" and not p["plots_inferred"] for p in plots)
    assert all(p["setbacks_basis"] == "reconstructed_lot_line" for p in plots)
    assert all(p["lot_area_error"] == pytest.approx(0.0, abs=0.02) for p in plots)
    assert all(p["far_official"] == 2.0 and p["lot_source"] == "nyc_pluto" for p in plots)
    assert all(p["coverage"] == pytest.approx(450 / 1200, abs=0.01) for p in plots)
    assert all(p["attached_sides"] == 1 for p in plots)  # the shared party wall


def test_official_parcels_are_used_as_plots(parcel_area: AreaInput) -> None:
    result = extract_area(parcel_area)
    blk = one_block(result)
    plots = [p for p in result.plots if p["block_id"] == blk["block_id"]]
    assert sorted(p["lot_id"] for p in plots) == ["P1", "P2"]
    assert all(p["plot_origin"] == "official_parcels" for p in plots)
    for p in plots:  # corner + through parcels: front on the shorter street line
        assert p["corner"] and p["through"]
        assert p["setback_front_m"] == pytest.approx(10.0, abs=0.05)
        assert p["setback_street_side_m"] == pytest.approx(10.0, abs=0.05)
        assert p["setback_side_min_m"] == pytest.approx(10.0, abs=0.05)
        assert p["setback_rear_m"] == pytest.approx(15.0, abs=0.05)
        assert p["far_max_official"] == 2.8
        assert p["typology"] == "tower_in_park"


def test_building_across_two_lots_is_split(lot_point_area: AreaInput) -> None:
    from pingala_typology.extract import BuildingIn

    one = BuildingIn(box(0, 0, 60, 15), 20.0, False, "official:test", None, "yes", "big")
    lot_point_area.buildings = [one]
    result = extract_area(lot_point_area)
    plots = [p for p in result.plots if p["lot_id"]]
    assert len(plots) == 2 and all(p["building_count"] == 1 for p in plots)


# --------------------------------------------------------------------------- determinism


def test_extraction_is_deterministic(terrace_area: AreaInput) -> None:
    a = extract_area(terrace_area)
    b = extract_area(terrace_area)
    dump = lambda rows: json.dumps(rows, sort_keys=True, default=lambda v: v.hex())  # noqa: E731
    assert dump(a.blocks) == dump(b.blocks)
    assert dump(a.plots) == dump(b.plots)
    assert dump(a.buildings) == dump(b.buildings)


def test_extraction_ignores_input_order(detached_area: AreaInput) -> None:
    a = extract_area(detached_area)
    detached_area.buildings = list(reversed(detached_area.buildings))
    b = extract_area(detached_area)
    assert [p["plot_id"] for p in a.plots] == [p["plot_id"] for p in b.plots]
    assert [p["area_m2"] for p in a.plots] == [p["area_m2"] for p in b.plots]
