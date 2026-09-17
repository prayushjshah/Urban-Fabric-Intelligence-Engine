"""Live smoke tests for the heavy stages against the real sources (one Nashik cell).

Marked ``network`` and skipped unless ``PINGALA_NETWORK_TESTS=1``. Downloads are small (range reads
or cached indexes) except Google Open Buildings, which streams one ~364 MB level-6 file; set
``PINGALA_HEAVY_GOOGLE=1`` to include it. Mapillary runs only when ``MAPILLARY_TOKEN`` is set.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from pingala_datahub.cells import Cell

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        os.environ.get("PINGALA_NETWORK_TESTS") != "1",
        reason="network test (set PINGALA_NETWORK_TESTS=1 to run)",
    ),
]

NASHIK = Cell.containing(73.79, 19.997)


def _check(result, *, expect_data: bool = True) -> None:
    assert result.licence and result.terms_url and result.attribution
    assert result.checksum.startswith("sha256:")
    if expect_data:
        assert not result.missing, result.message
        assert result.items


def test_live_microsoft_footprints(tmp_path: Path) -> None:
    from pingala_datahub.stages.footprints_ms import MicrosoftFootprintsStage

    result = MicrosoftFootprintsStage().run(NASHIK, cache_dir=str(tmp_path))
    _check(result)


@pytest.mark.skipif(
    os.environ.get("PINGALA_HEAVY_GOOGLE") != "1",
    reason="streams ~364 MB; set PINGALA_HEAVY_GOOGLE=1",
)
def test_live_google_open_buildings(tmp_path: Path) -> None:
    from pingala_datahub.stages.footprints_google import GoogleOpenBuildingsStage

    result = GoogleOpenBuildingsStage().run(NASHIK, cache_dir=str(tmp_path))
    _check(result)


def test_live_ghsl_height(tmp_path: Path) -> None:
    from pingala_datahub.stages.ghsl_height import GhslHeightStage

    result = GhslHeightStage().run(NASHIK, cache_dir=str(tmp_path))
    _check(result)
    assert 2 < result.items[0].attributes["anbh_mean_m"] < 60


def test_live_dem(tmp_path: Path) -> None:
    from pingala_datahub.stages.dem import CopernicusDemStage

    result = CopernicusDemStage().run(NASHIK, cache_dir=str(tmp_path))
    _check(result)
    assert 450 < result.items[0].attributes["elevation_mean_m"] < 750


def test_live_sentinel2(tmp_path: Path) -> None:
    from pingala_datahub.stages.sentinel2_green import Sentinel2GreenStage

    result = Sentinel2GreenStage().run(NASHIK, cache_dir=str(tmp_path))
    _check(result)
    assert result.derived_only


def test_live_climate(tmp_path: Path) -> None:
    from pingala_datahub.stages.climate import ClimateOneBuildingStage, OpenMeteoWindStage

    _check(ClimateOneBuildingStage().run(NASHIK, cache_dir=str(tmp_path)))
    _check(OpenMeteoWindStage().run(NASHIK, cache_dir=str(tmp_path)))


def test_live_population(tmp_path: Path) -> None:
    from pingala_datahub.stages.population import GhslPopulationStage

    result = GhslPopulationStage().run(NASHIK, cache_dir=str(tmp_path))
    _check(result)
    assert result.items[0].attributes["population_estimate"] > 0


@pytest.mark.skipif(not os.environ.get("MAPILLARY_TOKEN"), reason="MAPILLARY_TOKEN not set")
def test_live_mapillary(tmp_path: Path) -> None:
    from pingala_datahub.stages.mapillary_measures import MapillaryMeasuresStage

    result = MapillaryMeasuresStage(token=os.environ["MAPILLARY_TOKEN"]).run(
        NASHIK, cache_dir=str(tmp_path)
    )
    _check(result, expect_data=False)
    assert result.derived_only
