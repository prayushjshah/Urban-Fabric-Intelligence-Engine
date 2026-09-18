"""Heavy and registry stages (T055) with recorded/synthetic fixtures — no network.

HTTP sources are served by ``httpx.MockTransport`` from ``tests/fixtures/heavy``; rasters, EPW and
zip files are generated in ``tmp_path`` so nothing large is committed. Every stage is checked for:
licence record present, checksum stable across a forced re-collection (idempotency), honest
``missing`` handling, ``derived_only`` for imagery stages, and no personal fields from Mapillary.
"""

from __future__ import annotations

import gzip
import io
import json
import math
import shutil
import zipfile
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from pingala_common.storage import LocalStorage, is_storage_uri
from pingala_datahub.cells import Cell
from pingala_datahub.stages._heavy_common import PoliteHttp, checksum_of
from pingala_datahub.stages.base import RateLimit, Stage, StageResult

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "heavy"
CELL = Cell.containing(73.79, 19.997)  # g5:3999:14758, Nashik
EMPTY_CELL = Cell.containing(10.0, -40.0)  # South Atlantic


def mock_http(
    source_id: str, routes: dict[str, Callable[[httpx.Request], httpx.Response]]
) -> PoliteHttp:
    """PoliteHttp answering from ``routes`` (url without query -> handler); 404 otherwise."""

    def handler(request: httpx.Request) -> httpx.Response:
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


def body(data: bytes, status: int = 200) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _r: httpx.Response(status, stream=httpx.ByteStream(data))


def raw_path(result: StageResult, cache_dir: Path) -> Path:
    """UPS 1.3.0 (RFC-0005): raw payloads are store://<key> under the stage cache, never paths."""
    return LocalStorage(cache_dir).path_for_uri(result.raw_uri)


def assert_licensed(stage: Stage, result: StageResult) -> None:
    for field in ("licence", "terms_url", "attribution", "access_mode", "source_version"):
        assert str(getattr(result, field)).strip(), field
    assert result.source_id == stage.source_id
    assert result.layer == stage.layer
    assert result.cell_key in (CELL.key, EMPTY_CELL.key)
    assert result.checksum.startswith("sha256:") and len(result.checksum) == 71
    assert result.raw_uri.startswith("store://") and is_storage_uri(result.raw_uri)
    assert result.derived_only == stage.derived_only
    assert result.message


def assert_idempotent(run: Callable[[bool], StageResult]) -> StageResult:
    first = run(False)
    cached = run(False)
    refetched = run(True)
    assert first.checksum == cached.checksum == refetched.checksum
    assert [i.external_ref for i in first.items] == [i.external_ref for i in refetched.items]
    return first


# ------------------------------------------------------------------------------ raster helpers


def write_raster(
    path: Path,
    crs: str,
    bounds: tuple[float, float, float, float],
    res: float,
    fill: Callable[[Any, Any], Any],
    dtype: str = "float32",
    nodata: float | None = None,
) -> Path:
    rasterio = pytest.importorskip("rasterio")
    import numpy as np
    from rasterio.transform import from_origin

    x0, y0, x1, y1 = bounds
    cols, rows = round((x1 - x0) / res), round((y1 - y0) / res)
    transform = from_origin(x0, y1, res, res)
    rr, cc = np.meshgrid(np.arange(rows), np.arange(cols), indexing="ij")
    data = np.asarray(fill(rr, cc), dtype=dtype)
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=cols,
        height=rows,
        count=1,
        dtype=dtype,
        crs=crs,
        transform=transform,
        nodata=nodata,
    ) as ds:
        ds.write(data, 1)
    return path


def projected_bounds(crs: str, cell: Cell, pad: float, snap: float) -> tuple[float, ...]:
    from pyproj import Transformer

    tr = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    x0, y0, x1, y1 = cell.bbox
    xs, ys = tr.transform([x0, x1, x0, x1], [y0, y0, y1, y1])
    return (
        math.floor((min(xs) - pad) / snap) * snap,
        math.floor((min(ys) - pad) / snap) * snap,
        math.ceil((max(xs) + pad) / snap) * snap,
        math.ceil((max(ys) + pad) / snap) * snap,
    )


# -------------------------------------------------------------------------- T056 Microsoft


def ms_stage(links: bytes | None = None):
    from pingala_datahub.stages.footprints_ms import MicrosoftFootprintsStage

    links = links if links is not None else (FIXTURES / "ms_dataset_links.csv").read_bytes()
    tile = gzip.compress((FIXTURES / "ms_quadkey_123301020.geojsonl").read_bytes())
    routes = {
        "https://ms.test/dataset-links.csv": body(links),
        "https://ms.test/global-buildings/2026-02-03/global-buildings.geojsonl/RegionName=India/"
        "quadkey=123301020/part-00025.csv.gz": body(tile),
    }
    return MicrosoftFootprintsStage(
        links_url="https://ms.test/dataset-links.csv", http=mock_http("ms_footprints", routes)
    )


def test_ms_quadkey_matches_bing_tiles() -> None:
    from pingala_datahub.stages.footprints_ms import cell_quadkeys, quadkey

    assert quadkey(73.79, 19.997) == "123301020"  # verified against the live index
    assert cell_quadkeys(CELL) == ["123301020"]


def test_ms_footprints_filter_by_centroid_and_flag_estimates(tmp_path: Path) -> None:
    stage = ms_stage()
    result = assert_idempotent(
        lambda refresh: stage.run(CELL, cache_dir=str(tmp_path), refresh=refresh)
    )
    assert_licensed(stage, result)
    assert "CDLA-Permissive-2.0" in result.licence
    assert not result.missing
    assert result.source_version == "global-buildings/2026-02-03"
    assert len(result.items) == 2  # one outside, one whose centroid falls in the next cell
    tall = [i for i in result.items if "height_m" in i.attributes]
    assert len(tall) == 1 and tall[0].attributes["height_estimated"] is True
    assert tall[0].estimation and tall[0].estimation["confidence"] == 0.91
    assert all(i.attributes["footprint_estimated"] for i in result.items)
    assert all(i.external_ref.startswith("msbuildings:123301020:") for i in result.items)


def test_ms_missing_when_no_tile_published(tmp_path: Path) -> None:
    stage = ms_stage()
    result = stage.run(EMPTY_CELL, cache_dir=str(tmp_path))
    assert result.missing and not result.items
    assert "not published" in result.message
    assert_licensed(stage, result)


# ----------------------------------------------------------------------------- T057 Google


def test_s2_tokens_match_published_file_names() -> None:
    from pingala_datahub.stages.footprints_google import cell_tokens, s2_cell_id, s2_token

    assert s2_token(s2_cell_id(73.79, 19.997, 4)) == "3bd"  # Nashik level-4 file
    assert s2_token(s2_cell_id(-43.0, -23.0, 4)) == "009"  # Rio level-4 file
    assert s2_token(s2_cell_id(77.156, 19.3317, 6)) == "3bd1"  # row seen in 3bd1_buildings.csv.gz
    assert cell_tokens(CELL) == ["3bdd"]


def google_stage(threshold: float = 0.75):
    from pingala_datahub.stages.footprints_google import GoogleOpenBuildingsStage

    data = gzip.compress((FIXTURES / "google_level6_3bdd.csv").read_bytes())
    routes = {"https://gob.test/v3/3bdd_buildings.csv.gz": body(data)}
    return GoogleOpenBuildingsStage(
        base_url="https://gob.test/v3",
        confidence_threshold=threshold,
        http=mock_http("google_open_buildings", routes),
    )


def test_google_stream_filter_threshold_and_cell(tmp_path: Path) -> None:
    stage = google_stage()
    result = assert_idempotent(
        lambda refresh: stage.run(CELL, cache_dir=str(tmp_path), refresh=refresh)
    )
    assert_licensed(stage, result)
    assert "CC BY 4.0" in result.licence
    refs = [i.external_ref for i in result.items]
    assert refs == ["google_open_buildings:7JFJXQWR+CC22", "google_open_buildings:7JFJXQXV+MMM2"]
    assert all(i.attributes["confidence"] >= 0.75 for i in result.items)
    assert all(i.geometry and i.geometry["type"] == "Polygon" for i in result.items)
    lower = google_stage(0.7).run(CELL, cache_dir=str(tmp_path))
    assert len(lower.items) == 3 and lower.checksum != result.checksum


def test_google_run_area_scans_file_once(tmp_path: Path) -> None:
    stage = google_stage()
    north = Cell(CELL.lat_idx + 1, CELL.lon_idx)
    results = stage.run_area([CELL, north], cache_dir=str(tmp_path))
    assert stage.http.requests_made == 1
    assert [len(r.items) for r in results] == [2, 1]


def test_google_missing_when_file_not_published(tmp_path: Path) -> None:
    stage = google_stage()
    result = stage.run(EMPTY_CELL, cache_dir=str(tmp_path))
    assert result.missing and not result.items
    assert_licensed(stage, result)


# ------------------------------------------------------------------------------ T058 GHSL


def test_ghsl_tile_index() -> None:
    from pingala_datahub.stages.ghsl_height import cell_ghsl_tiles

    assert cell_ghsl_tiles(CELL) == [(7, 26)]  # R7_C26, verified on the JRC server


def test_ghsl_height_window_read(tmp_path: Path) -> None:
    from pingala_datahub.stages.ghsl_height import GhslHeightStage

    crs = "ESRI:54009"
    bounds = projected_bounds(crs, CELL, 300, 100)
    for product, base in (("ANBH", 12.0), ("AGBH", 6.0)):
        write_raster(
            tmp_path / "ghsl" / f"GHS_BUILT_H_{product}_E2018_GLOBE_R2023A_54009_100_R7_C26.tif",
            crs,
            bounds,
            100.0,
            lambda r, c, b=base: b + 0 * r + (c % 2),
            nodata=255,
        )
    template = str(tmp_path / "ghsl" / "{product}_R{row}_C{col}.tif")
    stage = GhslHeightStage(url_template=template, http=mock_http("ghsl", {}))
    cache = tmp_path / "cache"
    result = assert_idempotent(
        lambda refresh: stage.run(CELL, cache_dir=str(cache), refresh=refresh)
    )
    assert_licensed(stage, result)
    assert "CC BY 4.0" in result.licence
    summary = result.items[0]
    assert summary.external_ref == f"ghsl_built_h:{CELL.key}" and summary.geometry is None
    assert 12.0 <= summary.attributes["anbh_mean_m"] <= 13.0
    assert 6.0 <= summary.attributes["agbh_mean_m"] <= 7.0
    assert summary.attributes["height_estimated"] is True
    assert summary.estimation and "GHS-BUILT-H" in summary.estimation["method"]
    pixels = result.items[1:]
    assert len(pixels) == summary.attributes["pixel_count"] > 0
    assert all(p.geometry["type"] == "Polygon" for p in pixels)
    weights = sum(p.attributes["cell_overlap"] for p in pixels)
    assert 25 <= weights <= 35  # ~0.29 km² cell / 1 ha pixels (Mollweide is equal-area)


def test_ghsl_missing_when_no_tile(tmp_path: Path) -> None:
    from pingala_datahub.stages.ghsl_height import GhslHeightStage

    stage = GhslHeightStage(
        url_template=str(tmp_path / "none_{product}_{row}_{col}.tif"),
        http=mock_http("ghsl", {}),
    )
    result = stage.run(CELL, cache_dir=str(tmp_path))
    assert result.missing and not result.items
    assert_licensed(stage, result)


# ------------------------------------------------------------------------------- T059 DEM


def test_dem_tile_names() -> None:
    from pingala_datahub.stages.dem import tile_name

    assert tile_name(CELL) == "Copernicus_DSM_COG_10_N19_00_E073_00_DEM"
    assert tile_name(Cell.containing(-0.1, -0.1)) == "Copernicus_DSM_COG_10_S01_00_W001_00_DEM"


def test_dem_elevation_and_slope(tmp_path: Path) -> None:
    from pingala_datahub.stages.dem import CopernicusDemStage

    res = 1 / 3600
    # A plane rising 1 m per pixel eastwards: slope ≈ 1 / 29.1 m ≈ 3.4 %.
    write_raster(
        tmp_path / "Copernicus_DSM_COG_10_N19_00_E073_00_DEM.tif",
        "EPSG:4326",
        (73.78, 19.99, 73.80, 20.01),
        res,
        lambda r, c: 500.0 + c + 0 * r,
    )
    stage = CopernicusDemStage(
        url_template=str(tmp_path / "{name}.tif"), http=mock_http("copernicus_dem", {})
    )
    result = assert_idempotent(
        lambda refresh: stage.run(CELL, cache_dir=str(tmp_path / "c"), refresh=refresh)
    )
    assert_licensed(stage, result)
    attrs = result.items[0].attributes
    assert 500 + 36 <= attrs["elevation_mean_m"] <= 500 + 54
    assert attrs["elevation_max_m"] - attrs["elevation_min_m"] == pytest.approx(19, abs=2)
    assert attrs["slope_mean_pct"] == pytest.approx(3.44, abs=0.1)
    assert attrs["share_steeper_than_5pct"] == 0.0
    assert attrs["surface_model"] is True


def test_dem_missing_for_unpublished_tile(tmp_path: Path) -> None:
    from pingala_datahub.stages.dem import CopernicusDemStage

    stage = CopernicusDemStage(
        url_template=str(tmp_path / "{name}.tif"), http=mock_http("copernicus_dem", {})
    )
    result = stage.run(EMPTY_CELL, cache_dir=str(tmp_path))
    assert result.missing and not result.items and "ocean" in result.message
    assert_licensed(stage, result)


# ------------------------------------------------------------------------- T060 Sentinel-2


def s2_stage(tmp_path: Path, clear: bool = True):
    from pingala_datahub.stages.sentinel2_green import Sentinel2GreenStage

    crs = "EPSG:32643"
    b10 = projected_bounds(crs, CELL, 100, 20)
    folder = tmp_path / "s2"

    # West of column 30 (10 m) vegetated: red 0.04, nir 0.16 (NDVI 0.6), swir 0.08 (NDBI < 0).
    # East: red 0.18, nir 0.20 (NDVI 0.05), swir 0.30 (NDBI 0.2) ⇒ impervious proxy.
    # Stored DN = reflectance x 10 000 + 1 000 (scale 1e-4, offset -0.1).
    def split(west: int, east: int, col: int) -> Callable[[Any, Any], Any]:
        return lambda r, c: (c < col) * west + (c >= col) * east + 0 * r

    write_raster(folder / "B04.tif", crs, b10, 10.0, split(1400, 2800, 30), "uint16", 0)
    write_raster(folder / "B08.tif", crs, b10, 10.0, split(2600, 3000, 30), "uint16", 0)
    write_raster(folder / "B11.tif", crs, b10, 20.0, split(1800, 4000, 15), "uint16", 0)
    scl_value = 4 if clear else 9  # 4 = vegetation (clear), 9 = cloud high probability
    write_raster(folder / "SCL.tif", crs, b10, 20.0, split(scl_value, scl_value, 15), "uint8", 0)
    bands = {"scale": 0.0001, "offset": -0.1, "nodata": 0}

    def item(scene: str, cloud: float, when: str) -> dict[str, Any]:
        return {
            "type": "Feature",
            "id": scene,
            "properties": {"datetime": when, "eo:cloud_cover": cloud},
            "assets": {
                name: {"href": str(folder / f"{file}.tif"), "raster:bands": [bands]}
                for name, file in (
                    ("red", "B04"),
                    ("nir", "B08"),
                    ("swir16", "B11"),
                    ("scl", "SCL"),
                )
            },
        }

    found = {
        "type": "FeatureCollection",
        "features": [
            item("S2B_43QCC_20251109_0_L2A", 0.5, "2025-11-09T05:43:23Z"),
            item("S2C_43QCC_20251204_0_L2A", 0.0, "2025-12-04T05:43:34Z"),
        ],
    }
    routes = {"https://stac.test/v1/search": body(json.dumps(found).encode())}
    return Sentinel2GreenStage(
        stac_url="https://stac.test/v1",
        as_of=date(2026, 9, 17),
        http=mock_http("sentinel2", routes),
    )


def test_sentinel2_green_share_derived_only(tmp_path: Path) -> None:
    pytest.importorskip("rasterio")
    stage = s2_stage(tmp_path)
    result = assert_idempotent(
        lambda refresh: stage.run(CELL, cache_dir=str(tmp_path / "c"), refresh=refresh)
    )
    assert_licensed(stage, result)
    assert result.derived_only is True and stage.derived_only is True
    assert result.attribution == "Contains modified Copernicus Sentinel data 2025"
    assert result.source_version.endswith("S2C_43QCC_20251204_0_L2A")  # least cloudy first
    attrs = result.items[0].attributes
    assert attrs["clear_share"] == 1.0
    assert 0.0 < attrs["green_share"] < 1.0
    assert 0.0 < attrs["impervious_proxy_share"] < 1.0
    assert attrs["green_share"] + attrs["impervious_proxy_share"] == pytest.approx(1.0, abs=0.05)
    assert attrs["impervious_estimated"] is True
    raw = json.loads(raw_path(result, tmp_path / "c").read_text())
    assert set(raw) == {
        "payload_version",
        "cell",
        "as_of_month",
        "scene",
        "metrics",
        "scenes_tried",
        "max_cloud_pct",
    }  # no pixels or band values stored


def test_sentinel2_missing_when_cloudy(tmp_path: Path) -> None:
    pytest.importorskip("rasterio")
    stage = s2_stage(tmp_path, clear=False)
    result = stage.run(CELL, cache_dir=str(tmp_path / "c"))
    assert result.missing and not result.items
    assert_licensed(stage, result)


def test_sentinel2_scene_order_is_deterministic() -> None:
    from pingala_datahub.stages.sentinel2_green import order_scenes

    feats = [
        {"id": "b", "properties": {"datetime": "2026-01-01T00:00:00Z", "eo:cloud_cover": 1}},
        {"id": "a", "properties": {"datetime": "2026-02-01T00:00:00Z", "eo:cloud_cover": 1}},
        {"id": "c", "properties": {"datetime": "2026-03-01T00:00:00Z", "eo:cloud_cover": 0}},
    ]
    assert [f["id"] for f in order_scenes(feats)] == ["c", "a", "b"]


# ---------------------------------------------------------------------------- T061 climate


def synthetic_epw() -> str:
    header = [
        "LOCATION,Gandhi.Nagar.AP,MH,IND,SRC-TMYx,429210,19.967,73.817,5.5,598.0",
        "DESIGN CONDITIONS,0",
        "TYPICAL/EXTREME PERIODS,0",
        "GROUND TEMPERATURES,0",
        "HOLIDAYS/DAYLIGHT SAVINGS,No,0,0,0",
        "COMMENTS 1,Synthetic test file",
        "COMMENTS 2,Not real weather",
        "DATA PERIODS,1,1,Data,Sunday, 1/ 1,12/31",
    ]
    rows = []
    days = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    for month, n in enumerate(days, start=1):
        for day in range(1, n + 1):
            for hour in range(1, 25):
                temp = 20 + month + (5 if 12 <= hour <= 16 else 0)
                ghi = 500 if 8 <= hour <= 17 else 0
                wind_dir = 247.5 if hour % 4 else 90.0  # mostly WSW
                speed = 0.2 if hour == 3 else 3.0
                f = [
                    "2020",
                    str(month),
                    str(day),
                    str(hour),
                    "0",
                    "?",
                    f"{temp}",
                    "10",
                    "50",
                    "95000",
                    "0",
                    "0",
                    "300",
                    str(ghi),
                    "0",
                    "0",
                    "0",
                    "0",
                    "0",
                    "0",
                    str(wind_dir),
                    str(speed),
                ] + ["0"] * 13
                rows.append(",".join(f))
    return "\n".join(header + rows) + "\n"


def epw_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("IND_MH_Gandhi.Nagar.AP.429210_TMYx.2011-2025.epw", synthetic_epw())
        zf.writestr("IND_MH_Gandhi.Nagar.AP.429210_TMYx.2011-2025.stat", "stat")
    return buf.getvalue()


def test_climate_onebuilding_nearest_recent_tmyx(tmp_path: Path) -> None:
    from pingala_datahub.stages.climate import ClimateOneBuildingStage

    zip_url = (
        "https://climate.onebuilding.org/WMO_Region_2_Asia/IND_India/MH_Maharashtra/"
        "IND_MH_Gandhi.Nagar.AP.429210_TMYx.2011-2025.zip"
    )
    routes = {
        "https://ob.test/sources/Region2_Asia_TMYx_EPW_Processing_locations.kml": body(
            (FIXTURES / "onebuilding_asia.kml").read_bytes()
        ),
        zip_url: body(epw_zip()),
    }
    stage = ClimateOneBuildingStage(
        sources_url="https://ob.test/sources", http=mock_http("climate_onebuilding", routes)
    )
    result = assert_idempotent(
        lambda refresh: stage.run(CELL, cache_dir=str(tmp_path), refresh=refresh)
    )
    assert_licensed(stage, result)
    assert "VERIFY at legal review" in result.licence
    item = result.items[0]
    assert item.external_ref == "tmyx:IND_MH_Gandhi.Nagar.AP.429210"
    attrs = item.attributes
    assert attrs["station_file"].endswith("TMYx.2011-2025.zip")  # most recent 15-year file
    assert attrs["station_distance_km"] == pytest.approx(4.2, abs=0.2)
    assert len(attrs["monthly"]) == 12 and attrs["monthly"][0]["dry_bulb_mean_c"] > 20
    assert attrs["annual_ghi_kwh_m2"] == pytest.approx(365 * 10 * 0.5, abs=1)
    rose = attrs["wind_rose"]
    assert rose["prevailing_from"] == "WSW" and rose["calm_share"] == pytest.approx(
        1 / 24, abs=1e-3
    )
    assert attrs["design_temperatures_estimated"] is True


def test_climate_onebuilding_missing_when_no_station_nearby(tmp_path: Path) -> None:
    from pingala_datahub.stages.climate import ClimateOneBuildingStage

    routes = {
        "https://ob.test/sources/Region2_Asia_TMYx_EPW_Processing_locations.kml": body(
            (FIXTURES / "onebuilding_asia.kml").read_bytes()
        )
    }
    stage = ClimateOneBuildingStage(
        sources_url="https://ob.test/sources", http=mock_http("climate_onebuilding", routes)
    )
    far = Cell.containing(100.0, 30.0)
    result = stage.run(far, cache_dir=str(tmp_path))
    assert result.missing and not result.items and "No TMYx weather station" in result.message


def test_open_meteo_wind_rose(tmp_path: Path) -> None:
    from pingala_datahub.stages.climate import OPEN_METEO_FREE, OpenMeteoWindStage

    hours = 24 * 30
    payload = {
        "latitude": 20.0,
        "longitude": 73.8,
        "elevation": 572.0,
        "hourly": {
            "wind_direction_10m": [270.0 if h % 3 else 0.0 for h in range(hours)],
            "wind_speed_10m": [4.0 if h % 5 else 0.1 for h in range(hours)],
        },
    }
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=payload)

    stage = OpenMeteoWindStage(
        years=[2023, 2024, 2025], http=mock_http("open_meteo_archive", {OPEN_METEO_FREE: answer})
    )
    result = assert_idempotent(
        lambda refresh: stage.run(CELL, cache_dir=str(tmp_path), refresh=refresh)
    )
    assert_licensed(stage, result)
    assert "non-commercial" in result.licence
    params = seen[0].url.params
    assert params["wind_speed_unit"] == "ms" and params["start_date"] == "2023-01-01"
    rose = result.items[0].attributes["wind_rose"]
    assert rose["prevailing_from"] == "W" and rose["calm_share"] == pytest.approx(0.2, abs=0.01)


# -------------------------------------------------------------------------- T062 population


def test_ghs_pop_sum_is_overlap_weighted(tmp_path: Path) -> None:
    from pingala_datahub.stages.population import GhslPopulationStage

    crs = "ESRI:54009"
    write_raster(
        tmp_path / "pop" / "GHS_POP_E2025_GLOBE_R2023A_54009_100_R7_C26.tif",
        crs,
        projected_bounds(crs, CELL, 300, 100),
        100.0,
        lambda r, c: 100.0 + 0 * r + 0 * c,
        nodata=-200,
    )
    stage = GhslPopulationStage(
        url_template=str(tmp_path / "pop" / "{product}_R{row}_C{col}.tif"),
        http=mock_http("ghsl", {}),
    )
    result = assert_idempotent(
        lambda refresh: stage.run(CELL, cache_dir=str(tmp_path / "c"), refresh=refresh)
    )
    assert_licensed(stage, result)
    attrs = result.items[0].attributes
    # 100 people per hectare everywhere ⇒ population ≈ cell area in ha x 100.
    assert attrs["population_estimate"] == pytest.approx(attrs["cell_area_ha"] * 100, rel=0.02)
    assert attrs["density_per_ha"] == pytest.approx(100, rel=0.02)
    assert attrs["population_estimated"] is True


def test_worldpop_from_operator_mirror_and_missing(tmp_path: Path) -> None:
    from pingala_datahub.stages.population import WorldPopStage

    missing = WorldPopStage(mirror_dir=str(tmp_path / "empty"), http=mock_http("worldpop", {}))
    result = missing.run(CELL, cache_dir=str(tmp_path / "c"))
    assert result.missing and not result.items and "partial downloads" in result.message
    assert_licensed(missing, result)

    mirror = tmp_path / "mirror"
    write_raster(
        mirror / "ind_pop_2025_CN_100m_R2025A_v1.tif",
        "EPSG:4326",
        (73.78, 19.99, 73.80, 20.01),
        0.00083333333,
        lambda r, c: 2.0 + 0 * r + 0 * c,
        nodata=-99999,
    )
    stage = WorldPopStage(mirror_dir=str(mirror), http=mock_http("worldpop", {}))
    ok = assert_idempotent(
        lambda refresh: stage.run(CELL, cache_dir=str(tmp_path / "c"), refresh=refresh)
    )
    assert not ok.missing
    assert ok.items[0].attributes["population_estimate"] == pytest.approx(72, abs=3)  # 36 px x 2


# ---------------------------------------------------------------------------- T063 Mapillary

PERSONAL_KEYS = {
    "id",
    "creator",
    "username",
    "make",
    "model",
    "sequence",
    "geometry",
    "thumb_1024_url",
    "captured_at",
}


def mapillary_stage(token: str | None = "test-token", segments: Any = None):
    from pingala_datahub.stages.mapillary_measures import API_URL, MapillaryMeasuresStage

    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=(FIXTURES / "mapillary_images.json").read_bytes())

    stage = MapillaryMeasuresStage(
        token=token,
        segments=segments,
        as_of_year=2026,
        http=mock_http("mapillary", {API_URL: answer}),
    )
    return stage, seen


def walk_keys(obj: Any) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in walk_keys(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in walk_keys(v)}
    return set()


def test_mapillary_measures_are_aggregates_without_personal_data(tmp_path: Path) -> None:
    line = {"type": "LineString", "coordinates": [[73.7905, 19.9961], [73.7925, 19.9961]]}
    far = {"type": "LineString", "coordinates": [[73.7905, 19.9985], [73.7925, 19.9985]]}
    stage, seen = mapillary_stage(segments=lambda _c: [("osm:way/2", far), ("osm:way/1", line)])
    result = assert_idempotent(
        lambda refresh: stage.run(CELL, cache_dir=str(tmp_path), refresh=refresh)
    )
    assert_licensed(stage, result)
    assert result.derived_only is True and "CC BY-SA 4.0" in result.licence
    assert seen[0].headers["Authorization"] == "OAuth test-token"
    assert "access_token" not in str(seen[0].url)
    cell_item = result.items[0]
    attrs = cell_item.attributes
    assert attrs["image_count"] == 3 and attrs["sequence_count"] == 2
    assert attrs["pano_share"] == pytest.approx(1 / 3, abs=1e-3)
    assert attrs["captured_from"] == "2021-01" and attrs["captured_to"] == "2024-02"
    assert cell_item.geometry is None
    segs = {i.attributes["segment_ref"]: i.attributes for i in result.items[1:]}
    assert segs["osm:way/1"]["coverage_share"] > 0 and segs["osm:way/2"]["coverage_share"] == 0
    # Nothing personal or image-identifying is stored: not in items, not in the cached payload.
    for item in result.items:
        assert not (walk_keys(item.attributes) & PERSONAL_KEYS)
        assert item.geometry is None
    raw_text = raw_path(result, tmp_path).read_text()
    for needle in ("1001", "seqA", "someone", "PhoneCo", "73.7911"):
        assert needle not in raw_text


def test_mapillary_skipped_without_token(tmp_path: Path) -> None:
    stage, seen = mapillary_stage(token="")
    result = stage.run(CELL, cache_dir=str(tmp_path))
    assert result.missing and not result.items and "MAPILLARY_TOKEN" in result.message
    assert not seen
    assert_licensed(stage, result)


# ---------------------------------------------------------------------------- T065 registries


def test_igr_rates_import_whitelists_and_clips(tmp_path: Path) -> None:
    from pingala_datahub.stages.igr_rates import IgrRatesStage

    root = tmp_path / "registry"
    shutil.copytree(FIXTURES / "igr_rates", root / "igr_rates")
    stage = IgrRatesStage(registry_root=str(root))
    result = assert_idempotent(
        lambda refresh: stage.run(CELL, cache_dir=str(tmp_path / "c"), refresh=refresh)
    )
    assert_licensed(stage, result)
    assert "VERIFY" in result.licence
    assert [i.external_ref for i in result.items] == ["igr:2025-26:12/3:2", "igr:2025-26:12/4:3"]
    first = result.items[0].attributes
    assert first["open_land_inr_sqm"] == 18500 and first["residential_inr_sqm"] == 52300
    assert "owner_name" not in first
    shares = sum(i.attributes["cell_overlap_share"] for i in result.items)
    assert shares == pytest.approx(1.0, abs=1e-6)
    assert "1 row(s) were skipped" in result.message
    raw = raw_path(result, tmp_path / "c").read_text(encoding="utf-8")
    assert "Should Not Be Stored" not in raw

    # Replacing the document changes the fingerprint and therefore the version and checksum.
    zones = root / "igr_rates" / "zones.csv"
    zones.write_text(zones.read_text().replace("18,500", "19,000"))
    updated = IgrRatesStage(registry_root=str(root)).run(CELL, cache_dir=str(tmp_path / "c"))
    assert updated.checksum != result.checksum
    assert updated.source_version != result.source_version


def test_registry_stages_missing_without_files(tmp_path: Path) -> None:
    from pingala_datahub.stages.dp_zones import DpZonesStage
    from pingala_datahub.stages.igr_rates import IgrRatesStage

    for stage in (
        IgrRatesStage(registry_root=str(tmp_path / "none")),
        DpZonesStage(registry_root=str(tmp_path / "none")),
    ):
        result = stage.run(CELL, cache_dir=str(tmp_path / "c"))
        assert result.missing and not result.items
        assert "imported" in result.message
        assert_licensed(stage, result)

    no_source = tmp_path / "nosrc" / "igr_rates"
    no_source.mkdir(parents=True)
    shutil.copy(FIXTURES / "igr_rates" / "zones.csv", no_source / "zones.csv")
    result = IgrRatesStage(registry_root=str(tmp_path / "nosrc")).run(
        CELL, cache_dir=str(tmp_path / "c")
    )
    assert result.missing and "source.json is missing" in result.message


def test_dp_zones_import_and_digitisation_hook(tmp_path: Path) -> None:
    from pingala_datahub.stages.dp_zones import DpZonesStage, save_digitised_feature

    root = tmp_path / "registry"
    shutil.copytree(FIXTURES / "dp_zones", root / "dp_zones")
    stage = DpZonesStage(registry_root=str(root))
    result = assert_idempotent(
        lambda refresh: stage.run(CELL, cache_dir=str(tmp_path / "c"), refresh=refresh)
    )
    assert_licensed(stage, result)
    assert result.terms_url == "https://example.gov.in/dp"
    codes = sorted(
        i.attributes.get("zone_code") or i.attributes["reservation_code"] for i in result.items
    )
    assert codes == ["R1", "RS-45"]
    assert all("remarks_private" not in i.attributes for i in result.items)
    assert all(i.estimation is None for i in result.items)
    assert "1 feature(s) were skipped" in result.message

    with pytest.raises(ValueError, match="published sheet"):
        save_digitised_feature(
            str(root),
            {
                "type": "Polygon",
                "coordinates": [
                    [[73.791, 19.996], [73.792, 19.996], [73.792, 19.997], [73.791, 19.996]]
                ],
            },
            {"plan_name": "TEST DP 2017", "zone_code": "G"},
        )
    save_digitised_feature(
        str(root),
        {
            "type": "Polygon",
            "coordinates": [
                [[73.791, 19.996], [73.792, 19.996], [73.792, 19.997], [73.791, 19.996]]
            ],
        },
        {"plan_name": "TEST DP 2017", "zone_code": "G", "digitised_from": "sheet 12 PDF p.3"},
    )
    after = DpZonesStage(registry_root=str(root)).run(CELL, cache_dir=str(tmp_path / "c"))
    digitised = [i for i in after.items if i.attributes.get("digitised")]
    assert len(digitised) == 1 and digitised[0].estimation
    assert digitised[0].estimation["method"] == "validator digitised from published DP sheet"
    assert after.checksum != result.checksum


# ------------------------------------------------------------------------------------ shared


def test_checksum_is_canonical() -> None:
    assert checksum_of({"b": 1, "a": [1.0, "x"]}) == checksum_of({"a": [1.0, "x"], "b": 1})


def test_every_heavy_stage_declares_a_licence_record() -> None:
    from pingala_datahub.stages import (
        climate,
        dem,
        dp_zones,
        footprints_google,
        footprints_ms,
        ghsl_height,
        igr_rates,
        mapillary_measures,
        population,
        sentinel2_green,
    )

    classes = [
        footprints_ms.MicrosoftFootprintsStage,
        footprints_google.GoogleOpenBuildingsStage,
        ghsl_height.GhslHeightStage,
        dem.CopernicusDemStage,
        sentinel2_green.Sentinel2GreenStage,
        climate.ClimateOneBuildingStage,
        climate.OpenMeteoWindStage,
        population.GhslPopulationStage,
        population.WorldPopStage,
        mapillary_measures.MapillaryMeasuresStage,
        igr_rates.IgrRatesStage,
        dp_zones.DpZonesStage,
    ]
    ids = set()
    for cls in classes:
        for attr in (
            "source_id",
            "layer",
            "speed",
            "licence",
            "terms_url",
            "attribution",
            "access_mode",
        ):
            assert str(getattr(cls, attr)).strip(), (cls.__name__, attr)
        assert cls.speed in ("heavy", "registry")
        ids.add((cls.source_id, cls.layer))
    assert len(ids) == len(classes)  # one (source, layer) per stage
    imagery = {sentinel2_green.Sentinel2GreenStage, mapillary_measures.MapillaryMeasuresStage}
    assert all(cls.derived_only for cls in imagery)
    register = (Path(__file__).resolve().parents[4] / "docs" / "data-sources.md").read_text(
        encoding="utf-8"
    )
    for cls in classes:
        assert f"`{cls.source_id}`" in register, (
            f"{cls.source_id} missing from docs/data-sources.md"
        )
