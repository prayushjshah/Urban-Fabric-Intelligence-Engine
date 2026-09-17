"""T021 quality checks v1 and T020 footprint deduplication (pure functions)."""

from __future__ import annotations

from pingala_datahub.dedupe import dedupe_footprints, iou
from pingala_datahub.quality import (
    check_buildings,
    check_land_use,
    check_missing,
    check_sparse,
    check_streets,
)
from shapely.geometry import box


def _poly(minx: float, miny: float, maxx: float, maxy: float) -> dict[str, object]:
    return {"type": "Polygon", "coordinates": [list(box(minx, miny, maxx, maxy).exterior.coords)]}


def test_street_estimated_and_outlier_flags_are_plain_with_evidence() -> None:
    items = [
        {
            "external_ref": "osm:way/1",
            "attributes": {"class": "residential", "width_m": 8.0, "width_estimated": True,
                           "width_source": "estimate:class_default:residential", "name": "MG Road"},
        },
        {
            "external_ref": "osm:way/2",
            "attributes": {"class": "residential", "width_m": 40.0, "width_estimated": False,
                           "width_source": "tag:width"},
        },
        {"external_ref": "osm:way/3", "attributes": {"class": "primary", "width_m": 20.0}},
    ]
    flags = check_streets(items)
    by_ref = {(f.item_ref, f.kind): f for f in flags}
    estimated = by_ref[("osm:way/1", "estimated")]
    assert estimated.severity == "info"
    assert "assumed from the street type" in estimated.message and "MG Road" in estimated.message
    outlier = by_ref[("osm:way/2", "outlier")]
    assert "40 m" in outlier.message and outlier.evidence["band_m"] == [3.0, 24.0]
    assert not any(f.item_ref == "osm:way/3" for f in flags)


def test_building_flags() -> None:
    items = [
        {"external_ref": "a", "attributes": {"height_m": 9.6, "height_estimated": True,
                                             "height_source": "estimate:tile_median"}},
        {"external_ref": "b", "attributes": {"height_m": 1.0, "height_estimated": False}},
        {"external_ref": "c", "attributes": {"height_m": 30.0}},
    ]
    flags = check_buildings(items, conflicts={"c": {"ref": "osm:way/9", "iou": 0.42}})
    kinds = {(f.item_ref, f.kind) for f in flags}
    assert kinds == {("a", "estimated"), ("b", "outlier"), ("c", "conflict")}
    conflict = next(f for f in flags if f.kind == "conflict")
    assert "42%" in conflict.message and conflict.evidence["other_ref"] == "osm:way/9"


def test_land_use_missing_and_conflict() -> None:
    missing = check_land_use([], cell_key="g5:1:1")
    assert [f.kind for f in missing] == ["missing"] and missing[0].item_ref is None
    def zone(ref: str, kind: str, *bounds: float) -> dict[str, object]:
        return {"external_ref": ref, "geometry": _poly(*bounds), "attributes": {"kind": kind}}

    items = [
        zone("r", "residential", 0, 0, 10, 10),
        zone("c", "commercial", 5, 0, 15, 10),
        zone("r2", "residential", 20, 20, 30, 30),
    ]
    flags = check_land_use(items, cell_key="g5:1:1")
    assert len(flags) == 1 and flags[0].kind == "conflict"
    assert "residential" in flags[0].message and "commercial" in flags[0].message


def test_missing_and_sparse_cells() -> None:
    flag = check_missing("g5:1:1", "streets", "OpenStreetMap")
    assert flag.severity == "warn" and "No streets came from OpenStreetMap" in flag.message
    counts = {"g5:1:1": 120, "g5:1:2": 140, "g5:1:3": 5, "g5:1:4": 0}
    flags = check_sparse(counts, {"g5:1:4": 10})
    assert [f.evidence["cell_key"] for f in flags] == ["g5:1:3", "g5:1:4"]
    assert all(f.kind == "sparse" for f in flags)
    assert check_sparse({"g5:1:1": 3, "g5:1:2": 2}, {}) == []  # a quiet village is not "sparse"


def test_dedupe_by_record_and_overlap_with_conflicts() -> None:
    base = 0.0001
    refs = [
        {"external_ref": "osm:way/1", "geometry": _poly(73.0, 19.0, 73.0 + base, 19.0 + base)},
        {"external_ref": "osm:way/2", "geometry": _poly(73.001, 19.0, 73.001 + base, 19.0 + base)},
    ]
    candidates = [
        {"external_ref": "o:a", "geometry": _poly(73.002, 19.0, 73.0021, 19.0001),
         "attributes": {"osm_ref": "osm:way/1"}},  # same OSM record, different place
        {"external_ref": "o:b", "geometry": _poly(73.00001, 19.0, 73.00011, 19.0001),
         "attributes": {}},  # ~0.8 IoU with way 1
        {"external_ref": "o:c", "geometry": _poly(73.00105, 19.0, 73.00115, 19.0001),
         "attributes": {}},  # ~0.33 IoU with way 2
        {"external_ref": "o:d", "geometry": _poly(73.005, 19.0, 73.0051, 19.0001),
         "attributes": {}},
    ]
    result = dedupe_footprints(candidates, refs)
    assert set(result.duplicates) == {0, 1}
    assert result.duplicates[0]["basis"] == "same OSM record"
    assert result.kept == [2, 3]
    assert set(result.conflicts) == {2} and result.conflicts[2]["ref"] == "osm:way/2"
    assert dedupe_footprints([], refs).kept == []
    assert iou(box(0, 0, 1, 1), box(2, 2, 3, 3)) == 0.0
