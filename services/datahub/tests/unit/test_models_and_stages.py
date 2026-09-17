"""T010 models + migration, T019/T020 stages against recorded fixtures, T022 corrections overlay."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from pingala_datahub.cells import Cell, cells_for_bbox
from pingala_datahub.db import Database
from pingala_datahub.library import apply_corrections, weakest
from pingala_datahub.models import (
    Area,
    AreaVersion,
    Base,
    ImmutableRowError,
    OrgDataSettings,
    Review,
    SourceDataset,
)
from pingala_datahub.plan import FAST_PLAN, StageSet
from pingala_datahub.stages.base import Stage
from pingala_datahub.stages.osm import cell_tile
from pingala_datahub.stages.overture import OvertureBuildingsStage, make_duckdb_reader
from pingala_datahub.testing import GRID_BBOX
from sqlalchemy.exc import IntegrityError


def test_migration_matches_models(database: Database) -> None:
    with database.engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def _area(s: Any) -> AreaVersion:
    area = Area(org_id="org", name="A", cells=["g5:1:1"], origin="on_demand", project_ids=[])
    s.add(area)
    s.flush()
    version = AreaVersion(area_id=area.id, number=1, required_reviews=2, layers=[])
    s.add(version)
    s.flush()
    return version


@pytest.mark.parametrize("required", [1, 6])
def test_required_reviews_must_be_2_to_5(database: Database, required: int) -> None:
    with pytest.raises(IntegrityError), database.session() as s:
        version = _area(s)
        version.required_reviews = required
        s.flush()
    with pytest.raises(IntegrityError), database.session() as s:
        s.add(OrgDataSettings(org_id="o", required_reviews=required, source_switches={}))
        s.flush()


def test_reviews_unique_per_reviewer_and_at_most_five(database: Database) -> None:
    with pytest.raises(IntegrityError), database.session() as s:
        version = _area(s)
        s.add_all(
            [
                Review(area_version_id=version.id, reviewer_id="v1", ordinal=1),
                Review(area_version_id=version.id, reviewer_id="v1", ordinal=2),
            ]
        )
        s.flush()
    with pytest.raises(IntegrityError), database.session() as s:
        version = _area(s)
        s.add(Review(area_version_id=version.id, reviewer_id="v6", ordinal=6))
        s.flush()
    with pytest.raises(IntegrityError), database.session() as s:
        version = _area(s)
        version.max_reviewers = 6
        s.flush()


def test_raw_rows_are_immutable(database: Database) -> None:
    from pingala_datahub.models import Cell as CellRow

    with database.session() as s:
        s.add(CellRow(key="g5:1:1", bbox=[0, 0, 1, 1], utm_epsg=32643, layers_available=[]))
        s.flush()
        s.add(
            SourceDataset(
                id="01J00000000000000000000000",
                cell_key="g5:1:1",
                layer="streets",
                source_id="osm_overpass",
                source_version="v",
                access_mode="official_api",
                licence="ODbL-1.0",
                terms_url="https://www.openstreetmap.org/copyright",
                attribution="© OpenStreetMap contributors",
                checksum="sha256:" + "0" * 64,
                storage_uri="file:///x",
            )
        )
    with pytest.raises(ImmutableRowError), database.session() as s:
        row = s.get(SourceDataset, "01J00000000000000000000000")
        assert row is not None
        row.licence = "CC0"
    with pytest.raises(ImmutableRowError), database.session() as s:
        row = s.get(SourceDataset, "01J00000000000000000000000")
        s.delete(row)
    with database.session() as s:
        row = s.get(SourceDataset, "01J00000000000000000000000")
        assert row is not None and row.licence == "ODbL-1.0"


def test_licence_must_be_recorded(database: Database) -> None:
    from pingala_datahub.models import Cell as CellRow

    with pytest.raises(IntegrityError), database.session() as s:
        s.add(CellRow(key="g5:1:1", bbox=[0, 0, 1, 1], utm_epsg=32643, layers_available=[]))
        s.flush()
        s.add(
            SourceDataset(
                cell_key="g5:1:1", layer="streets", source_id="x", source_version="v",
                access_mode="official_api", licence="", terms_url="https://t",
                attribution="a", checksum="sha256:" + "0" * 64, storage_uri="file:///x",
            )
        )
        s.flush()


def test_fast_plan_order_and_stage_contract(stages: StageSet) -> None:
    assert [p.layer for p in FAST_PLAN[:3]] == ["streets", "buildings", "land_use"]
    assert FAST_PLAN[-1].source_id == "overture_buildings"  # slow source lands last
    for planned in FAST_PLAN:
        stage = stages.get(planned.layer, planned.source_id)
        assert isinstance(stage, Stage)
        assert stage.speed == "fast" and stage.licence and stage.terms_url and stage.attribution


def test_osm_stage_items_in_wgs84_with_estimation(stages: StageSet, tmp_path: Path) -> None:
    cell = cells_for_bbox(*GRID_BBOX)[0]
    streets = stages.get("streets", "osm_overpass")
    assert streets is not None
    first = streets.run(cell, cache_dir=str(tmp_path))
    again = streets.run(cell, cache_dir=str(tmp_path))
    assert first.checksum == again.checksum and first.checksum.startswith("sha256:")
    assert [i.external_ref for i in first.items] == [i.external_ref for i in again.items]
    assert first.licence == "ODbL-1.0" and not first.missing
    estimated = [i for i in first.items if i.attributes["width_estimated"]]
    assert estimated and all(i.estimation and i.estimation["method"] for i in estimated)
    lon, lat = first.items[0].geometry["coordinates"][0]  # type: ignore[index]
    assert 73.7 < lon < 73.9 and 18.4 < lat < 18.6
    transit = stages.get("transit", "osm_overpass")
    assert transit is not None
    empty = transit.run(cell, cache_dir=str(tmp_path))
    assert empty.missing and "No transit stops" in empty.message
    assert cell_tile(Cell(-5, -7)).key == "g5-m5-m7"


def test_overture_duckdb_reader_on_local_geoparquet(
    tmp_path: Path, overture_features: list[dict[str, Any]]
) -> None:
    duckdb = pytest.importorskip("duckdb")
    from shapely.geometry import shape

    path = tmp_path / "buildings.parquet"
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE b (id VARCHAR, geometry BLOB, height DOUBLE, num_floors INTEGER, "
        "class VARCHAR, subtype VARCHAR, "
        "sources STRUCT(dataset VARCHAR, record_id VARCHAR)[], "
        "bbox STRUCT(xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE))"
    )
    for f in overture_features:
        g = shape(f["geometry"])
        minx, miny, maxx, maxy = g.bounds
        con.execute(
            "INSERT INTO b VALUES (?, ?, ?, ?, ?, ?, ?, "
            "{'xmin': ?, 'xmax': ?, 'ymin': ?, 'ymax': ?})",
            [f["id"], g.wkb, f["height"], f["num_floors"], f["class"], f["subtype"],
             f["sources"], minx, maxx, miny, maxy],
        )
    con.execute(f"COPY b TO '{path.as_posix()}' (FORMAT PARQUET)")
    con.close()

    reader = make_duckdb_reader(path.as_posix(), remote=False)
    near_115 = reader((73.8060, 18.5194, 73.8062, 18.5196), "test")
    assert "08b-dup-osm-115" in {f["id"] for f in near_115}
    assert len(reader((0.0, 0.0, 1.0, 1.0), "test")) == 0

    stage = OvertureBuildingsStage("test", reader=reader)
    cell = Cell.containing(73.8061, 18.5195)
    result = stage.run(cell, cache_dir=str(tmp_path / "cache"))
    assert result.source_version == "overture/test" and result.licence == "ODbL-1.0"
    by_ref = {i.external_ref: i for i in result.items}
    assert by_ref["overture:08b-dup-osm-115"].attributes["osm_ref"] == "osm:way/115"
    tall = by_ref.get("overture:08b-tall-outlier")
    if tall is not None:
        assert tall.attributes["height_m"] == 300.0 and not tall.attributes["height_estimated"]


def test_corrections_overlay_and_weakest_status() -> None:
    features = [
        {"type": "Feature", "id": "s1", "geometry": None,
         "properties": {"width_m": 9.0, "width_estimated": True}},
        {"type": "Feature", "id": "s2", "geometry": None, "properties": {"width_m": 6.0}},
    ]
    actions = [
        {"id": "a1", "action": "correct", "item_ids": ["s1"], "after": {"width_m": 12.0}},
        {"id": "a2", "action": "reject", "item_ids": ["s2"], "after": None},
        {"id": "a3", "action": "correct", "item_ids": ["s2"],
         "after": {"attributes": {"width_m": 7.5}}},
        {"id": "a4", "action": "reject", "item_ids": ["s2"], "after": None},
    ]
    out = apply_corrections(features, actions)
    assert [f["id"] for f in out] == ["s1"]
    assert out[0]["properties"]["width_m"] == 12.0
    assert out[0]["properties"]["width_estimated"] is False
    assert out[0]["properties"]["corrected"] is True
    assert weakest(["verified", "provisional"]) == "provisional"
    assert weakest(["verified", "collecting", "provisional"]) == "collecting"
    assert weakest([]) == "none"

