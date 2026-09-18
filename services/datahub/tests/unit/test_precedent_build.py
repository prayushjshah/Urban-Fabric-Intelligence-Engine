"""Precedent build pieces (FR-045): place metadata, keys, official heights, licence aggregation."""

from __future__ import annotations

from typing import Any

import pytest
from pingala_datahub.models import Area
from pingala_datahub.precedents import (
    MetadataMissing,
    aggregate_attributions,
    area_metadata,
    assemble_layers,
    sample_key,
    split_name,
)

BBOX = (73.800, 18.500, 73.805, 18.505)
D = 0.00018  # ~20 m


def square(lon: float, lat: float, size: float = D) -> dict[str, Any]:
    ring = [[lon, lat], [lon + size, lat], [lon + size, lat + size], [lon, lat + size], [lon, lat]]
    return {"type": "Polygon", "coordinates": [ring]}


def feature(fid: str, geometry: dict[str, Any], source: str, **props: Any) -> dict[str, Any]:
    return {
        "type": "Feature",
        "id": fid,
        "geometry": geometry,
        "properties": {"external_ref": f"{source}:{fid}", "source_id": source, **props},
    }


def cell(layers: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    return {
        "cell_key": "g5:3700:14760",
        "version_id": "provisional:x",
        "layers": {k: {"type": "FeatureCollection", "features": v} for k, v in layers.items()},
        "sources": [],
        "corrections_applied": 0,
    }


def test_official_measured_heights_win_except_over_validator_corrections() -> None:
    lon, lat = 73.8012, 18.5012
    osm = "osm_overpass"
    street = {"type": "LineString", "coordinates": [[73.8001, 18.5010], [73.8049, 18.5010]]}
    resolved = [
        cell(
            {
                "streets": [
                    feature("w1", street, osm, **{"class": "residential"}, width_m=9.0,
                            width_estimated=True, width_source="estimate:class_default",
                            analysis=True),
                ],
                "buildings": [
                    feature("a", square(lon, lat), osm, use="apartments", height_m=9.6,
                            height_estimated=True, height_source="estimate:class_default"),
                    feature("b", square(lon + 3 * D, lat), osm, use="yes", height_m=12.0,
                            height_estimated=False, corrected=True,
                            corrected_fields=["height_m"]),
                    feature("c", square(lon + 6 * D, lat), "google_open_buildings", use="yes"),
                ],
                "heights": [
                    feature("oa", square(lon, lat), "nyc_building_footprints", height_m=31.5,
                            height_estimated=False, floors=9, official=True),
                    feature("ob", square(lon + 3 * D, lat), "nyc_building_footprints",
                            height_m=50.0, height_estimated=False, official=True),
                    feature("gap", square(lon, lat + 4 * D), "nyc_building_footprints",
                            height_m=20.0, height_estimated=False, official=True),
                    feature("g", square(lon, lat, 5 * D), "ghsl", height_m=99.0,
                            height_estimated=True),
                ],
            }
        )
    ]
    layers, extras = assemble_layers("dh-test", BBOX, resolved)
    by_ref = {b.osm_id: b for b in layers.buildings}
    a = by_ref["osm_overpass:a"]
    assert (a.height_m, a.height_estimated, a.floors) == (31.5, False, 9)
    assert a.height_source == "official:nyc_building_footprints"
    b = by_ref["osm_overpass:b"]
    assert (b.height_m, b.height_estimated, b.height_source) == (12.0, False, "validator:corrected")
    c = by_ref["google_open_buildings:c"]  # no height anywhere: modelled and flagged
    assert c.height_estimated and c.height_source.startswith("estimate")
    gap = by_ref["nyc_building_footprints:gap"]  # official footprint nothing else covers
    assert (gap.height_m, gap.height_estimated) == (20.0, False)
    assert not any(bld.height_m == 99.0 for bld in layers.buildings)  # GHSL never a height
    assert len(layers.buildings) == 4 and layers.blocks
    assert extras == {"transit": [], "plan_zones": []}
    coverage = layers.coverage()
    assert coverage["height_pct"] == 0.75


def test_features_split_across_cells_are_merged_once() -> None:
    osm = "osm_overpass"
    left = square(73.8020, 18.5020)
    right = square(73.8020 + D, 18.5020)
    a = cell({"open_space": [feature("p1", left, osm, kind="park")],
              "buildings": [feature("x", square(73.803, 18.503), osm, use="yes", height_m=6.4)]})
    b = cell({"open_space": [feature("p1", right, osm, kind="park")],
              "buildings": [feature("x", square(73.803, 18.503), osm, use="yes", height_m=6.4)]})
    layers, _ = assemble_layers("dh-test", BBOX, [a, b])
    assert len(layers.buildings) == 1  # the same OSM building stored in two cells
    assert len(layers.open_space) == 1  # a park clipped per cell is one park again
    assert layers.open_space[0].geometry.area == pytest.approx(2 * 19.0 * 20.0, rel=0.15)


def test_place_metadata_from_seed_key_city_table_and_queue_tags() -> None:
    seeded = Area(name="Barcelona - Eixample", origin="background", cells=[],
                  meta={"region": "europe", "tags": ["precedent", "barcelona-eixample"]})
    m = area_metadata(seeded)
    assert m["seed_key"] == "barcelona-eixample" and m["country"] == "ES"
    assert m["climate_zone"] == "Csa" and "perimeter-block" in m["style_tags"]
    assert m["seed_description"]

    nyc = Area(name="New York - Upper West Side grid", origin="background", cells=[],
               meta={"region": "north_america", "tags": ["usa", "nyc", "grid", "reference"]})
    m = area_metadata(nyc)
    assert (m["city"], m["neighbourhood"], m["country"], m["climate_zone"]) == (
        "New York", "Upper West Side grid", "US", "Cfa",
    )
    assert m["style_tags"] == ["grid"] and m["era_tags"] == [] and m["seed_key"] is None

    old = Area(name="Stockholm - Gamla stan", origin="background", cells=[],
               meta={"tags": ["sweden", "stockholm", "medieval", "reference"]})
    m = area_metadata(old)
    assert m["era_tags"] == ["medieval"] and m["region"] == "europe"

    with pytest.raises(MetadataMissing):
        area_metadata(Area(name="Atlantis - Old Town", origin="background", cells=[], meta={}))


def test_keys_and_names() -> None:
    area = Area(name="Copenhagen - Nørrebro", origin="background", cells=[], meta={})
    assert sample_key(area) == "dh-copenhagen-norrebro"
    area = Area(name="Barcelona - Poblenou (22@)", origin="background", cells=[], meta={})
    assert sample_key(area) == "dh-barcelona-poblenou-22"
    assert split_name("Paris \N{EM DASH} Le Marais") == ("Paris", "Le Marais")
    assert split_name("Singapore") == ("Singapore", "")


def test_attributions_aggregate_per_source_and_licence() -> None:
    def rec(source: str, kind: str, licence: str, version: str) -> dict[str, Any]:
        return {"source_id": source, "kind": kind, "licence": licence, "attribution": source,
                "terms_url": "https://example.org/terms", "source_version": version}

    out = aggregate_attributions(
        [
            rec("osm_overpass", "streets", "ODbL-1.0", "overpass/q1"),
            rec("osm_overpass", "footprints", "ODbL-1.0", "overpass/q1"),
            rec("nl_3dbag", "heights", "CC BY 4.0 (3DBAG)", "3dbag@2026-09"),
            rec("berlin_building_heights", "heights", "dl-de/zero-2.0", "berlin@2026-09"),
        ]
    )
    assert [r["source_id"] for r in out] == ["berlin_building_heights", "nl_3dbag", "osm_overpass"]
    osm = out[-1]
    assert osm["kinds"] == ["footprints", "streets"] and osm["source_versions"] == ["overpass/q1"]
