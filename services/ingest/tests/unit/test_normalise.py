"""Normalisation: tag parsing, width/height estimation, UTM projection, layers and blocks."""

from __future__ import annotations

from typing import Any

import pytest
from pingala_ingest.adapters import Tile
from pingala_ingest.normalise import (
    NormalisedLayers,
    Projector,
    estimate_building_height,
    estimate_street_width,
    is_analysis_street,
    layers_to_json,
    normalise,
    parse_length_m,
    utm_epsg,
)
from shapely.geometry import Point, shape


@pytest.mark.parametrize(
    ("raw", "metres"),
    [
        ("12", 12.0),
        ("12 m", 12.0),
        ("12,5", 12.5),
        ("7.5m", 7.5),
        ("40'", 12.192),
        ("12'6\"", 3.81),
        ("30 ft", 9.144),
        ("12;15", 12.0),
        ("", None),
        ("wide", None),
        ("-3", None),
        ("12 storeys", None),
    ],
)
def test_parse_length(raw: str, metres: float | None) -> None:
    assert parse_length_m(raw) == (pytest.approx(metres) if metres is not None else None)


def test_width_from_width_tag_is_carriageway_plus_footpaths() -> None:
    w = estimate_street_width({"highway": "residential", "width": "6", "sidewalk": "both"})
    assert (w.width_m, w.estimated, w.source) == (9.0, False, "tag:width")
    w = estimate_street_width({"highway": "primary", "width": "15"})
    assert w.width_m == 20.0 and w.estimated and "assumed_footpaths" in w.source
    w = estimate_street_width({"highway": "living_street", "width": "5"})
    assert (w.width_m, w.estimated) == (5.0, False)  # no footpaths expected on this class


def test_width_from_lanes_and_class_defaults() -> None:
    w = estimate_street_width({"highway": "secondary", "lanes": "4", "sidewalk": "no"})
    assert w.width_m == 13.0 and w.estimated
    w = estimate_street_width({"highway": "tertiary"})
    assert (w.width_m, w.estimated, w.source) == (12.0, True, "estimate:class_default:tertiary")
    assert estimate_street_width({"highway": "primary_link"}).width_m == 20.0


def test_analysis_street_selection() -> None:
    assert is_analysis_street({"highway": "residential"})
    assert is_analysis_street({"highway": "service"})
    assert is_analysis_street({"highway": "pedestrian"})
    assert not is_analysis_street({"highway": "footway"})
    assert not is_analysis_street({"highway": "service", "service": "parking_aisle"})
    assert not is_analysis_street({"highway": "residential", "tunnel": "yes"})
    assert not is_analysis_street({"highway": "pedestrian", "area": "yes"})


def test_height_rules() -> None:
    h = estimate_building_height({"building": "yes", "height": "14.5"})
    assert (h.height_m, h.estimated, h.floors) == (14.5, False, None)
    h = estimate_building_height({"building": "yes", "building:levels": "4"})
    assert (h.height_m, h.estimated, h.floors) == (12.8, False, 4)
    h = estimate_building_height({"building": "yes"}, tile_median_levels=5)
    assert (h.height_m, h.estimated, h.source) == (16.0, True, "estimate:tile_median")
    h = estimate_building_height({"building": "shed"}, tile_median_levels=5)
    assert (h.height_m, h.source) == (3.2, "estimate:class_default:shed")
    h = estimate_building_height({"building": "apartments"})
    assert (h.height_m, h.estimated) == (16.0, True)


def test_utm_zones_and_projection_round_trip() -> None:
    assert utm_epsg(73.857, 18.519) == 32643  # Pune
    assert utm_epsg(72.835, 18.933) == 32643  # Mumbai
    assert utm_epsg(2.163, 41.390) == 32631  # Barcelona
    assert utm_epsg(-58.38, -34.60) == 32721  # Buenos Aires (south)
    proj = Projector(32643)
    x, y = proj.xy([(73.857, 18.519)])[0]
    assert 370_000 < x < 380_000 and 2_040_000 < y < 2_060_000
    back = proj.geometry(Point(x, y), inverse=True)
    assert back.x == pytest.approx(73.857, abs=1e-9) and back.y == pytest.approx(18.519, abs=1e-9)


@pytest.fixture
def layers(grid_payload: dict[str, Any], grid_tile: Tile) -> NormalisedLayers:
    return normalise(grid_payload, grid_tile)


def test_tile_is_projected_to_metres(layers: NormalisedLayers) -> None:
    assert layers.crs == "EPSG:32643"
    assert layers.area_ha == pytest.approx(9.0, rel=0.01)  # 300 m x 300 m


def test_streets_layer(layers: NormalisedLayers) -> None:
    analysis = [s for s in layers.streets if s.analysis]
    display = [s for s in layers.streets if not s.analysis]
    assert len(analysis) == 9
    assert sorted(s.street_class for s in display) == [
        "footway",
        "footway",
        "residential",
        "service",
    ]
    assert not any(s.street_class == "proposed" for s in layers.streets)
    by_name = {s.name: s for s in analysis if s.name}
    assert by_name["Width Lane"].width_m == 9.0 and not by_name["Width Lane"].width_estimated
    assert by_name["Lanes Road"].lanes == 2 and by_name["Lanes Road"].width_estimated
    # a separately mapped sidewalk 6 m from the centreline -> right-of-way measured from geometry
    sidewalk = by_name["Sidewalk Street"]
    assert sidewalk.width_source == "geometry:separate_sidewalks"
    assert sidewalk.width_m == pytest.approx(14.0, abs=0.1) and sidewalk.width_estimated
    assert any(s.oneway for s in analysis)


def test_buildings_layer(layers: NormalisedLayers) -> None:
    b = {x.osm_id: x for x in layers.buildings}
    assert b["w115"].height_m == 12.0 and not b["w115"].height_estimated
    assert b["w116"].floors == 4 and b["w116"].height_source == "tag:building:levels"
    assert b["w117"].height_estimated and b["w117"].height_source.startswith("estimate:")
    assert b["w119"].height_m == 3.2  # shed
    assert b["w120"].height_m == pytest.approx(12.192)  # 40 ft, crosses the tile edge (kept)
    # invalid bow-tie repaired into two valid triangles
    assert {"w118#0", "w118#1"} <= set(b) and layers.repairs == 1
    assert all(x.footprint.is_valid for x in layers.buildings)
    school = b["r9001"]
    assert school.footprint.area == pytest.approx(3200, rel=0.01)
    assert len(school.footprint.interiors) == 1


def test_blocks_open_space_trees_pois(layers: NormalisedLayers) -> None:
    interior = [bl for bl in layers.blocks if not bl.edge and not bl.sliver]
    assert len(interior) == 4
    # block between x=50 (9 m) and x=150 (10.5 m), y=50 (8 m) and y=150 (8 m)
    assert min(abs(bl.area_m2 - 90.25 * 92) for bl in interior) < 60
    assert all(bl.geometry.is_valid for bl in layers.blocks)
    kinds = sorted(a.kind for a in layers.open_space)
    assert kinds == ["leisure=park", "plaza"]
    assert [a.kind for a in layers.land_use] == ["residential"]
    assert sorted(t.kind for t in layers.trees) == ["tree", "tree_row"]
    assert [p.kind for p in layers.pois] == ["amenity=cafe"]  # the bakery lies outside the tile


def test_coverage_and_serialisation(layers: NormalisedLayers) -> None:
    cov = layers.coverage()
    assert cov["buildings"] == 8 and cov["height_pct"] == pytest.approx(3 / 8)
    assert cov["height_sources"]["estimate:class_default"] == 5
    bundle = layers_to_json(layers)
    assert bundle["format"] == "pingala-layers/0.1" and bundle["crs"] == "EPSG:32643"
    assert len(bundle["buildings"]) == 8 and len(bundle["streets"]) == 13
    street = shape(bundle["streets"][0]["geometry"])
    assert street.geom_type == "LineString"
    coords = bundle["buildings"][0]["geometry"]["coordinates"][0][0]
    assert all(round(c, 2) == c for c in coords)


def test_tile_median_applies_when_enough_buildings_are_tagged(grid_payload: dict[str, Any]) -> None:
    payload = {"elements": list(grid_payload["elements"])}
    base = next(e for e in payload["elements"] if e.get("tags", {}).get("building") == "shed")
    for i in range(6):  # six tagged 5-storey buildings: >= 5 tagged and >= 10 % of all buildings
        payload["elements"].append(
            {**base, "id": 90_000 + i, "tags": {"building": "yes", "building:levels": "5"}}
        )
    tile = Tile.parse("pune-kasba", "73.805361,18.5187757,73.8081839,18.5215045")
    untagged = next(b for b in normalise(payload, tile).buildings if b.osm_id == "w117")
    assert untagged.height_source == "estimate:tile_median" and untagged.height_m == 16.0
    assert untagged.height_estimated
