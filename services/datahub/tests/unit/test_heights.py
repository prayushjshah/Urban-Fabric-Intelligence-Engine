"""T064: height disagreement flags (>= 3 floors between OpenStreetMap and Overture / Microsoft /
GHSL heights), raised when a heavy height layer lands."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from pingala_common.config import Settings
from pingala_datahub.cells import Cell, cells_for_bbox
from pingala_datahub.collect import Collector
from pingala_datahub.db import Database
from pingala_datahub.models import QualityFlag
from pingala_datahub.plan import StageSet
from pingala_datahub.quality.heights import (
    CHECK,
    HeightSource,
    check_heights,
    footprint_sources,
    ghsl_sources,
)
from pingala_datahub.queue import CollectionQueue
from pingala_datahub.registry import default_register
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult
from pingala_datahub.testing import GRID_BBOX
from sqlalchemy import select

SQUARE = {
    "type": "Polygon",
    "coordinates": [[[0.0, 0.0], [0.0001, 0.0], [0.0001, 0.0001], [0.0, 0.0001], [0.0, 0.0]]],
}
PIXEL = {
    "type": "Polygon",
    "coordinates": [[[-0.001, -0.001], [0.001, -0.001], [0.001, 0.001], [-0.001, 0.001],
                     [-0.001, -0.001]]],
}


def building(height: float, floors: int | None = None, ref: str = "osm:way/1") -> dict[str, Any]:
    return {
        "external_ref": ref,
        "geometry": SQUARE,
        "attributes": {"height_m": height, "floors": floors, "height_estimated": floors is None},
    }


def test_three_floor_disagreement_is_flagged_with_every_value() -> None:
    others = [
        HeightSource("ms_footprints", SQUARE, 22.4, True, "ms:1"),
        HeightSource("ghsl_built_h", PIXEL, 21.0, True, "ghsl_built_h:c:px1_1"),
    ]
    flags = check_heights([building(9.6, floors=3)], others)
    assert len(flags) == 1
    flag = flags[0]
    assert flag.kind == "conflict" and flag.severity == "warn" and flag.item_ref == "osm:way/1"
    assert "OpenStreetMap 3 floors" in flag.message
    assert "Microsoft footprints 22.4 m (about 7 floors)" in flag.message
    assert "GHSL built height 21 m" in flag.message
    assert flag.evidence["check"] == CHECK and flag.evidence["spread_floors"] >= 3
    assert {v["source"] for v in flag.evidence["values"]} == {
        "osm_overpass", "ms_footprints", "ghsl_built_h",
    }


def test_agreeing_or_unmatched_heights_are_not_flagged() -> None:
    near = [HeightSource("overture_buildings", SQUARE, 12.8, False, "overture:1")]
    assert check_heights([building(9.6, floors=3)], near) == []  # 1 floor apart
    far = {
        "type": "Polygon",
        "coordinates": [[[1.0, 1.0], [1.0001, 1.0], [1.0001, 1.0001], [1.0, 1.0001], [1.0, 1.0]]],
    }
    assert check_heights([building(9.6, 3)], [HeightSource("ms_footprints", far, 60.0)]) == []
    assert check_heights([building(9.6, 3)], []) == []


def test_source_adapters_skip_missing_or_zero_heights() -> None:
    items = [
        {"external_ref": "a", "geometry": SQUARE, "attributes": {"height_m": 0}},
        {"external_ref": "b", "geometry": SQUARE, "attributes": {"height_m": 6.5}},
        {"external_ref": "c", "geometry": None, "attributes": {"height_m": 6.5}},
    ]
    assert [s.ref for s in footprint_sources(items, "ms_footprints")] == ["b"]
    pixels = [
        {"external_ref": "ghsl_built_h:x", "geometry": None, "attributes": {"anbh_mean_m": 5}},
        {"external_ref": "ghsl_built_h:x:px0_0", "geometry": PIXEL, "attributes": {"anbh_m": 0}},
        {"external_ref": "ghsl_built_h:x:px0_1", "geometry": PIXEL, "attributes": {"anbh_m": 14}},
    ]
    assert [s.ref for s in ghsl_sources(pixels)] == ["ghsl_built_h:x:px0_1"]


class TallGhsl(Stage):
    """A GHSL heights stage that reports 40 m everywhere in the fixture grid."""

    source_id = "ghsl"
    layer = "heights"
    speed = "heavy"
    access_mode = "bulk_download"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=600)

    def __init__(self) -> None:
        entry = default_register().require("ghsl")
        self.licence = entry.licence
        self.terms_url = entry.terms_url
        self.attribution = entry.attribution
        self.access_mode = entry.access_mode  # type: ignore[assignment]

    def source_version(self) -> str:
        return "test"

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        x0, y0, x1, y1 = cell.bbox
        ring = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
        return StageResult(
            source_id=self.source_id,
            layer="heights",
            cell_key=cell.key,
            source_version="test",
            licence=self.licence,
            terms_url=self.terms_url,
            attribution=self.attribution,
            access_mode=self.access_mode,
            derived_only=False,
            checksum="sha256:" + "0" * 64,
            raw_uri=Path(cache_dir).resolve().as_uri(),
            items=[
                StageItem(
                    external_ref=f"ghsl_built_h:{cell.key}:px0_0",
                    geometry={"type": "Polygon", "coordinates": [ring]},
                    attributes={"anbh_m": 40.0, "height_estimated": True},
                )
            ],
        )


def test_flags_are_raised_when_the_height_layer_lands(
    database: Database, stages: StageSet, settings: Settings
) -> None:
    stages.add(TallGhsl())
    collector = Collector(database, default_register(), stages, Path(settings.data_root) / "raw")
    queue = CollectionQueue(database, collector)
    cells = [c.key for c in cells_for_bbox(*GRID_BBOX)]
    from pingala_datahub.plan import FAST_PLAN, PlannedStage

    heavy = PlannedStage("heights", "ghsl", "Getting building heights", "Heights ready", "GHSL")
    request, _ = queue.submit(
        cells=cells, lane="background", org_id="org", name="grid", plan=[*FAST_PLAN, heavy]
    )
    assert asyncio.run(asyncio.to_thread(collector.run, request.id)) in ("complete", "partial")
    with database.session() as s:
        flags = [
            f for f in s.execute(select(QualityFlag).where(QualityFlag.kind == "conflict"))
            .scalars()
            if (f.evidence or {}).get("check") == CHECK
        ]
    assert flags, "a 40 m GHSL height next to low OSM buildings must be flagged"
    assert all("GHSL built height 40 m" in f.message for f in flags)
    # running the stage again does not raise the same flags twice
    count = len(flags)
    with database.session() as s:
        from pingala_datahub.models import SourceDataset

        ds = s.execute(
            select(SourceDataset).where(SourceDataset.layer == "heights")
        ).scalars().first()
        assert ds is not None
        assert collector._height_flags(s, ds.cell_key, ds.id) == 0
        total = len([
            f for f in s.execute(select(QualityFlag)).scalars()
            if (f.evidence or {}).get("check") == CHECK
        ])
    assert total == count
