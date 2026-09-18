"""Official open-data stages of the reference cities (NYC, 3DBAG, Berlin, IGN BD TOPO, URA).

No network: the official APIs are served by ``httpx.MockTransport`` from small responses recorded
on 2026-09-18 (``tests/fixtures/official``); Singapore's island-wide file is a synthetic stand-in.
Checked for every stage: licence record, coverage gate (no request outside coverage), one cell per
feature, stable checksums, measured heights not flagged estimated, no personal fields, the queue
plan wiring and the validation evidence.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from pingala_common.config import Settings
from pingala_datahub.cells import Cell, cells_for_bbox
from pingala_datahub.collect import Collector
from pingala_datahub.db import Database
from pingala_datahub.models import CollectionRequest, QualityFlag
from pingala_datahub.plan import (
    FAST_PLAN,
    OFFICIAL_PLAN,
    StageSet,
    plan_for_cells,
    top_up,
)
from pingala_datahub.quality.heights import CHECK, HeightSource, check_heights
from pingala_datahub.queue import CollectionQueue
from pingala_datahub.registry import SourceRegister, default_register
from pingala_datahub.stages._heavy_common import PoliteHttp
from pingala_datahub.stages._official_common import (
    OFFICIAL_SOURCES,
    OfficialStage,
    official_stage_classes,
)
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult
from pingala_datahub.testing import GRID_BBOX
from sqlalchemy import select

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "official"
AS_OF = date(2026, 9, 18)
NYC_CELL = Cell.containing(-74.001, 40.7335)
AMSTERDAM_CELL = Cell.containing(4.882, 52.376)
BERLIN_CELL = Cell.containing(13.425, 52.499)
PARIS_CELL = Cell.containing(2.359, 48.859)
SINGAPORE_CELL = Cell.containing(103.844, 1.278)
PUNE_CELL = Cell.containing(73.806, 18.52)


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def mock_http(
    source_id: str,
    routes: dict[str, Callable[[httpx.Request], httpx.Response]],
    seen: list[httpx.Request] | None = None,
) -> PoliteHttp:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        url = str(request.url).split("?")[0]
        if url in routes:
            return routes[url](request)
        return httpx.Response(404)

    return PoliteHttp(
        source_id,
        RateLimit(requests_per_minute=1000),
        transport=httpx.MockTransport(handler),
        sleep=lambda _s: None,
    )


def body(data: bytes) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _r: httpx.Response(200, content=data)


def no_network(source_id: str) -> PoliteHttp:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"{source_id} called {request.url} outside its coverage")

    return PoliteHttp(
        source_id,
        RateLimit(requests_per_minute=1000),
        transport=httpx.MockTransport(refuse),
        sleep=lambda _s: None,
    )


def nyc_buildings(seen: list[httpx.Request] | None = None) -> OfficialStage:
    from pingala_datahub.stages.official_nyc import BUILDINGS_URL, NycBuildingFootprintsStage

    http = mock_http(
        "nyc_building_footprints", {BUILDINGS_URL: body(fixture("nyc_buildings.json"))}, seen
    )
    return NycBuildingFootprintsStage(http=http, as_of=AS_OF)


def nyc_pluto() -> OfficialStage:
    from pingala_datahub.stages.official_nyc import PLUTO_URL, NycPlutoStage

    http = mock_http("nyc_pluto", {PLUTO_URL: body(fixture("nyc_pluto.json"))})
    return NycPlutoStage(http=http, as_of=AS_OF)


def threedbag() -> OfficialStage:
    from pingala_datahub.stages.official_nl_3dbag import WFS_URL, ThreeDBagStage

    http = mock_http("nl_3dbag", {WFS_URL: body(fixture("nl_3dbag.json"))})
    return ThreeDBagStage(http=http, as_of=AS_OF)


def berlin() -> OfficialStage:
    from pingala_datahub.stages.official_berlin import WFS_URL, BerlinBuildingHeightsStage

    http = mock_http("berlin_building_heights", {WFS_URL: body(fixture("berlin_heights.json"))})
    return BerlinBuildingHeightsStage(http=http, as_of=AS_OF)


def ign() -> OfficialStage:
    from pingala_datahub.stages.official_fr_ign import WFS_URL, IgnBdTopoBuildingsStage

    http = mock_http("fr_ign_bdtopo", {WFS_URL: body(fixture("fr_bdtopo.json"))})
    return IgnBdTopoBuildingsStage(http=http, as_of=AS_OF)


def ura(seen: list[httpx.Request] | None = None) -> OfficialStage:
    from pingala_datahub.stages.official_sg_ura import API_URL, DATASET_ID, UraMasterPlanStage

    poll = API_URL.format(id=DATASET_ID, action="poll-download")
    link = "https://blobs.test/mp19.geojson"
    http = mock_http(
        "sg_ura_mp19",
        {
            poll: body(json.dumps({"code": 0, "data": {"url": link}}).encode()),
            link: body(fixture("sg_mp19_land_use.geojson")),
        },
        seen,
    )
    return UraMasterPlanStage(http=http, as_of=AS_OF)


CASES: list[tuple[str, Callable[[], OfficialStage], Cell]] = [
    ("nyc_building_footprints", nyc_buildings, NYC_CELL),
    ("nyc_pluto", nyc_pluto, NYC_CELL),
    ("nl_3dbag", threedbag, AMSTERDAM_CELL),
    ("berlin_building_heights", berlin, BERLIN_CELL),
    ("fr_ign_bdtopo", ign, PARIS_CELL),
    ("sg_ura_mp19", ura, SINGAPORE_CELL),
]


def raw_path(result: StageResult, cache_dir: Path) -> Path:
    """UPS 1.3.0 (RFC-0005): raw payloads are store://<key> under the stage cache, never paths."""
    from pingala_common.storage import LocalStorage

    return LocalStorage(cache_dir).path_for_uri(result.raw_uri)


def centroid_in(cell: Cell, geometry: dict[str, Any]) -> bool:
    from shapely.geometry import shape

    c = shape(geometry).centroid
    x0, y0, x1, y1 = cell.bbox
    return x0 <= c.x < x1 and y0 <= c.y < y1


# ------------------------------------------------------------------------------------- stages


@pytest.mark.parametrize(("source_id", "make", "cell"), CASES, ids=[c[0] for c in CASES])
def test_stage_collects_the_cell_with_a_licence_record(
    tmp_path: Path, source_id: str, make: Callable[[], OfficialStage], cell: Cell
) -> None:
    stage = make()
    register = default_register()
    entry = register.require(source_id)
    assert stage.source_id == source_id
    assert stage.licence == entry.licence and stage.access_mode == entry.access_mode
    assert stage.layer in entry.layers and entry.status == "enabled"
    first = stage.run(cell, cache_dir=str(tmp_path))
    cached = stage.run(cell, cache_dir=str(tmp_path))
    again = stage.run(cell, cache_dir=str(tmp_path), refresh=True)
    assert first.checksum == cached.checksum == again.checksum
    assert first.checksum.startswith("sha256:") and first.raw_uri.startswith("store://")
    assert not first.missing and first.items, first.message
    assert first.licence and first.terms_url.startswith("https://") and first.attribution
    assert first.source_version.endswith(("@2026-09", "/MP2019"))
    refs = [i.external_ref for i in first.items]
    assert refs == sorted(refs) and len(set(refs)) == len(refs)
    for item in first.items:
        assert item.attributes["official"] is True
        if item.geometry and stage.layer == "heights":
            assert centroid_in(cell, item.geometry), item.external_ref


@pytest.mark.parametrize(("source_id", "make", "cell"), CASES, ids=[c[0] for c in CASES])
def test_no_request_outside_the_source_coverage(
    tmp_path: Path, source_id: str, make: Callable[[], OfficialStage], cell: Cell
) -> None:
    stage = make()
    stage.http = no_network(source_id)
    assert not stage.applies_to(PUNE_CELL)
    result = stage.run(PUNE_CELL, cache_dir=str(tmp_path))
    assert result.missing and not result.items
    assert "outside" in result.message


def test_nyc_heights_are_measured_metres() -> None:
    import tempfile

    seen: list[httpx.Request] = []
    stage = nyc_buildings(seen)
    with tempfile.TemporaryDirectory() as tmp:
        result = stage.run(NYC_CELL, cache_dir=tmp)
    raw = {r["doitt_id"]: r for r in json.loads(fixture("nyc_buildings.json"))}
    item = next(i for i in result.items if i.external_ref == "nyc_bldg:665926")
    assert item.attributes["height_m"] == round(float(raw["665926"]["height_roof"]) * 0.3048, 2)
    assert item.attributes["height_estimated"] is False
    assert item.attributes["height_source"].startswith("measured:")
    assert item.attributes["year_built"] == 1834 and item.attributes["bin"] == "1010854"
    # the request is bounded to the cell and whitelists fields
    params = seen[0].url.params
    assert params["$where"].startswith("within_box(the_geom,40.735,-74.005,40.73,-74.0")
    assert "the_geom" in params["$select"] and "name" not in params["$select"].split(",")


def test_pluto_maps_zoning_and_far_without_owner_fields(tmp_path: Path) -> None:
    result = nyc_pluto().run(NYC_CELL, cache_dir=str(tmp_path))
    first = result.items[0].attributes
    assert first["zone_code"] and first["plan_name"].startswith("NYC Zoning Resolution (PLUTO 26v2")
    assert {"far_max_residential", "far_built", "lot_area_m2"} <= set(first)
    assert result.items[0].geometry["type"] == "Point"
    stored = json.loads(raw_path(result, tmp_path).read_text("utf-8"))
    for feat in stored["features"]:
        assert not {"ownername", "address"} & set(feat["properties"])
    from pingala_datahub.stages.official_nyc import PLUTO_FIELDS

    assert "ownername" not in PLUTO_FIELDS and "address" not in PLUTO_FIELDS


def test_3dbag_height_is_roof_above_ground_and_floors_estimated(tmp_path: Path) -> None:
    result = threedbag().run(AMSTERDAM_CELL, cache_dir=str(tmp_path))
    raw = json.loads(fixture("nl_3dbag.json"))["features"]
    by_id = {f["properties"]["identificatie"]: f["properties"] for f in raw}
    for item in result.items:
        p = by_id[item.attributes["bag_id"]]
        expected = round(p["b3_h_70p"] - p["b3_h_maaiveld"], 2)
        assert item.attributes["height_m"] == expected
        assert item.attributes["height_estimated"] is False
        if "floors" in item.attributes:
            assert item.attributes["floors_estimated"] is True
        assert item.attributes.get("year_built", 2000) >= 1200


def test_berlin_heights_are_measured_and_addresses_not_stored(tmp_path: Path) -> None:
    result = berlin().run(BERLIN_CELL, cache_dir=str(tmp_path))
    item = result.items[0]
    assert item.attributes["height_estimated"] is False and item.attributes["floors"] >= 1
    for i in result.items:
        assert not {"strasse", "hnr", "street"} & set(i.attributes)
    from pingala_datahub.stages.official_berlin import PROPERTIES

    assert "strasse" not in PROPERTIES and "hnr" not in PROPERTIES


def test_ign_interpolated_heights_stay_estimated() -> None:
    from pingala_datahub.stages.official_fr_ign import is_measured

    assert is_measured("Photogrammétrie") and is_measured("Lidar") and is_measured("Levé GPS")
    assert not is_measured("Interpolation bâti BDTopo")
    assert not is_measured("Pas de Z") and not is_measured(None)
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        result = ign().run(PARIS_CELL, cache_dir=tmp)
    for item in result.items:
        attrs = item.attributes
        if "height_m" in attrs:
            assert attrs["height_estimated"] is not is_measured(
                attrs["height_source"].split("(", 1)[1]
            )


def test_ura_zones_are_clipped_to_the_cell_and_the_file_is_fetched_once(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []
    stage = ura(seen)
    result = stage.run(SINGAPORE_CELL, cache_dir=str(tmp_path))
    zones = {i.attributes["zone_code"]: i.attributes for i in result.items}
    assert set(zones) == {"COMMERCIAL", "RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY"}
    assert zones["COMMERCIAL"]["gpr_value"] == 4.2 and zones["COMMERCIAL"]["gpr"] == "4.2"
    assert 0 < zones["RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY"]["cell_share"] < 0.1
    downloads = len(seen)
    neighbour = Cell(SINGAPORE_CELL.lat_idx + 1, SINGAPORE_CELL.lon_idx + 1)
    other = stage.run(neighbour, cache_dir=str(tmp_path))
    assert len(seen) == downloads  # the island-wide file is reused from the compact index
    assert [i.attributes["zone_code"] for i in other.items] == [
        "RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY"
    ]
    shared = tmp_path / "sg_ura_mp19" / "_shared"
    assert not list(shared.glob("*.geojson"))  # raw file deleted; only the index is kept


# --------------------------------------------------------------------------------------- plan


def test_plan_adds_official_stages_only_where_they_have_coverage() -> None:
    nyc = [NYC_CELL.key]
    plan = plan_for_cells(nyc, default_register())
    assert plan[: len(FAST_PLAN)] == list(FAST_PLAN)
    extra = {(p.layer, p.source_id) for p in plan[len(FAST_PLAN) :]}
    assert extra == {("heights", "nyc_building_footprints"), ("plan_zones", "nyc_pluto")}
    assert plan_for_cells([PUNE_CELL.key], default_register()) == list(FAST_PLAN)
    assert {p.source_id for p in plan_for_cells([BERLIN_CELL.key])[len(FAST_PLAN) :]} == {
        "berlin_building_heights"
    }
    assert {p.source_id for p in OFFICIAL_PLAN} == {c.source_id for c in official_stage_classes()}


def test_paused_sources_are_left_out_of_the_plan(tmp_path: Path) -> None:
    import yaml
    from pingala_datahub.registry import REGISTER_PATH

    data = yaml.safe_load(REGISTER_PATH.read_text(encoding="utf-8"))
    data["sources"]["nyc_pluto"]["status"] = "paused"
    data["sources"]["nyc_pluto"]["pause_reason"] = "test"
    path = tmp_path / "sources.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    register = SourceRegister.load(path)
    sources = {p.source_id for p in plan_for_cells([NYC_CELL.key], register)}
    assert "nyc_building_footprints" in sources and "nyc_pluto" not in sources


def test_top_up_adds_missing_official_stages_once() -> None:
    entries = [p.to_entry() for p in FAST_PLAN[:2]]
    assert top_up(entries, [AMSTERDAM_CELL.key], default_register()) == 1
    assert entries[-1]["source_id"] == "nl_3dbag" and entries[-1]["status"] == "queued"
    assert len(entries) == 3  # fast stages left out on purpose are not added back
    assert top_up(entries, [AMSTERDAM_CELL.key], default_register()) == 0
    assert top_up(entries, [PUNE_CELL.key], default_register()) == 0


def test_every_official_stage_is_in_both_registers() -> None:
    docs = (Path(__file__).resolve().parents[4] / "docs" / "data-sources.md").read_text("utf-8")
    register = default_register()
    for cls in official_stage_classes():
        assert f"`{cls.source_id}`" in docs, cls.source_id
        entry = register.require(cls.source_id)
        assert entry.licence == cls.licence and cls.source_id in OFFICIAL_SOURCES
    for paused in ("helsinki_buildings", "dk_dataforsyningen"):
        entry = register.require(paused)
        assert entry.status == "paused" and entry.pause_reason


# ------------------------------------------------------------------------ quality and evidence

SQUARE = {
    "type": "Polygon",
    "coordinates": [[[0.0, 0.0], [0.0001, 0.0], [0.0001, 0.0001], [0.0, 0.0001], [0.0, 0.0]]],
}


def test_height_flag_names_the_official_measured_height() -> None:
    osm = {
        "external_ref": "osm:way/1",
        "geometry": SQUARE,
        "attributes": {"height_m": 9.6, "height_estimated": True},
    }
    official = HeightSource(
        "nyc_building_footprints", SQUARE, 30.5, False, "nyc_bldg:1", floors=None
    )
    flags = check_heights([osm], [official])
    assert len(flags) == 1
    assert "NYC building footprints (official) 30.5 m measured" in flags[0].message
    values = flags[0].evidence["values"]
    assert values[1]["estimated"] is False and values[0]["estimated"] is True
    assert flags[0].evidence["check"] == CHECK


def test_official_evidence_for_buildings_and_land_use() -> None:
    from pingala_datahub.official_evidence import building_evidence, zone_evidence
    from shapely.geometry import Point, shape

    heights = [
        (
            "berlin_building_heights",
            "dl-de/zero-2.0",
            shape(SQUARE),
            {"height_m": 19.8, "height_estimated": False, "floors": 5, "official": True},
            "berlin_alkis:1",
        )
    ]
    ev = building_evidence([("osm:way/1", SQUARE), ("osm:way/2", None)], heights)
    assert ev == {
        "osm:way/1": [
            {
                "source": "Berlin building heights (official)",
                "value": "19.8 m measured, 5 floors",
                "licence": "dl-de/zero-2.0",
            }
        ]
    }
    lots = [
        (
            "nyc_pluto",
            "NYC",
            Point(0.00005, 0.00005),
            {"zone_code": "R6", "far_max_residential": 2.43, "far_max_commercial": 0.0},
            f"nyc_pluto:{n}",
        )
        for n in (1, 2)
    ]
    zones = zone_evidence([("osm:way/9", SQUARE)], lots)
    assert zones["osm:way/9"][0]["value"] == ("R6, max FAR residential 2.43, commercial 0 (2 lots)")


class OfficialHeights(Stage):
    """An official heights stage (registered as NYC) reporting a measured 60 m tower over the
    whole fixture grid, to exercise flags and evidence through the real collector."""

    source_id = "nyc_building_footprints"
    layer = "heights"
    speed = "heavy"
    access_mode = "official_api"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=600)

    def __init__(self) -> None:
        entry = default_register().require(self.source_id)
        self.licence = entry.licence
        self.terms_url = entry.terms_url
        self.attribution = entry.attribution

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
            access_mode="official_api",
            derived_only=False,
            checksum="sha256:" + "1" * 64,
            raw_uri=Path(cache_dir).resolve().as_uri(),
            items=[
                StageItem(
                    external_ref=f"nyc_bldg:{cell.key}",
                    geometry={"type": "Polygon", "coordinates": [ring]},
                    attributes={
                        "height_m": 60.0,
                        "height_estimated": False,
                        "height_source": "measured: test",
                        "official": True,
                    },
                )
            ],
        )


def test_official_heights_raise_flags_through_the_collector(
    database: Database, stages: StageSet, settings: Settings
) -> None:
    from pingala_datahub.plan import PlannedStage

    stages.add(OfficialHeights())
    collector = Collector(database, default_register(), stages, Path(settings.data_root) / "raw")
    queue = CollectionQueue(database, collector)
    cells = [c.key for c in cells_for_bbox(*GRID_BBOX)]
    official = PlannedStage(
        "heights", "nyc_building_footprints", "Getting official heights", "ready", "NYC"
    )
    request, _ = queue.submit(
        cells=cells, lane="background", org_id="org", name="grid", plan=[*FAST_PLAN, official]
    )
    assert asyncio.run(asyncio.to_thread(collector.run, request.id)) in ("complete", "partial")
    with database.session() as s:
        flags = [
            f
            for f in s.execute(select(QualityFlag).where(QualityFlag.kind == "conflict")).scalars()
            if (f.evidence or {}).get("check") == CHECK
        ]
        req = s.get(CollectionRequest, request.id)
        assert req is not None
        # a grid outside every official coverage gets no extra stages on top-up
        assert [e["source_id"] for e in req.stages][-1] == "nyc_building_footprints"
    assert flags
    assert all("60 m measured" in f.message for f in flags)
    assert all(
        any(
            v["source"] == "nyc_building_footprints" and v["estimated"] is False
            for v in f.evidence["values"]
        )
        for f in flags
    )


def test_default_plan_for_a_new_request_uses_coverage(
    database: Database, stages: StageSet, settings: Settings
) -> None:
    collector = Collector(database, default_register(), stages, Path(settings.data_root) / "raw")
    queue = CollectionQueue(database, collector)
    nyc, _ = queue.submit(cells=[NYC_CELL.key], lane="background", org_id="org", name="nyc")
    pune, _ = queue.submit(cells=[PUNE_CELL.key], lane="background", org_id="org", name="pune")
    with database.session() as s:
        nyc_row = s.get(CollectionRequest, nyc.id)
        pune_row = s.get(CollectionRequest, pune.id)
        assert nyc_row is not None and pune_row is not None
        assert {e["source_id"] for e in nyc_row.stages} >= {"nyc_building_footprints", "nyc_pluto"}
        assert len(pune_row.stages) == len(FAST_PLAN)


def test_only_the_best_matching_footprint_per_source_is_compared() -> None:
    shed = {
        "type": "Polygon",
        "coordinates": [
            [[0.00004, 0.00004], [0.00005, 0.00004], [0.00005, 0.00005], [0.00004, 0.00004]]
        ],
    }
    osm = {
        "external_ref": "osm:way/1",
        "geometry": SQUARE,
        "attributes": {"height_m": 18.0, "height_estimated": False, "floors": 6},
    }
    building = HeightSource("nyc_building_footprints", SQUARE, 18.7, False, "nyc_bldg:1")
    rooftop = HeightSource("nyc_building_footprints", shed, 3.3, False, "nyc_bldg:2")
    assert check_heights([osm], [rooftop, building]) == []


def test_nyc_auxiliary_structures_do_not_carry_a_building_height() -> None:
    from pingala_datahub.stages.official_nyc import building_items

    feature = {
        "ref": "nyc_bldg:9",
        "geometry": SQUARE,
        "properties": {"height_roof": "11", "feature_code": "1004"},
    }
    item = building_items({"features": [feature]})[0]
    assert "height_m" not in item.attributes and item.attributes["roof_height_m"] == 3.35
    assert item.attributes["structure"] == "auxiliary structure"
