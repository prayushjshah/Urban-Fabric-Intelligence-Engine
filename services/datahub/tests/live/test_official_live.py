"""Live smoke tests for the official open-data stages (one reference-city cell each).

Marked ``network`` and skipped unless ``PINGALA_NETWORK_TESTS=1``. Each call is bounded to one
cell (~0.2 km2). Singapore downloads the island-wide Master Plan file (~175 MB) once; set
``PINGALA_HEAVY_URA=1`` to include it.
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


def _check(result) -> None:
    assert result.licence and result.terms_url and result.attribution
    assert result.checksum.startswith("sha256:")
    assert not result.missing, result.message
    assert result.items


def test_live_nyc_building_footprints(tmp_path: Path) -> None:
    from pingala_datahub.stages.official_nyc import NycBuildingFootprintsStage

    result = NycBuildingFootprintsStage().run(
        Cell.containing(-74.001, 40.7335), cache_dir=str(tmp_path)
    )
    _check(result)
    assert any(i.attributes.get("height_estimated") is False for i in result.items)


def test_live_nyc_pluto(tmp_path: Path) -> None:
    from pingala_datahub.stages.official_nyc import NycPlutoStage

    result = NycPlutoStage().run(Cell.containing(-74.001, 40.7335), cache_dir=str(tmp_path))
    _check(result)
    assert all(i.attributes.get("zone_code") for i in result.items)


def test_live_3dbag(tmp_path: Path) -> None:
    from pingala_datahub.stages.official_nl_3dbag import ThreeDBagStage

    _check(ThreeDBagStage().run(Cell.containing(4.882, 52.376), cache_dir=str(tmp_path)))


def test_live_berlin(tmp_path: Path) -> None:
    from pingala_datahub.stages.official_berlin import BerlinBuildingHeightsStage

    result = BerlinBuildingHeightsStage().run(
        Cell.containing(13.425, 52.499), cache_dir=str(tmp_path)
    )
    _check(result)


def test_live_ign_bdtopo(tmp_path: Path) -> None:
    from pingala_datahub.stages.official_fr_ign import IgnBdTopoBuildingsStage

    _check(IgnBdTopoBuildingsStage().run(Cell.containing(2.359, 48.859), cache_dir=str(tmp_path)))


@pytest.mark.skipif(
    os.environ.get("PINGALA_HEAVY_URA") != "1",
    reason="downloads ~175 MB (set PINGALA_HEAVY_URA=1)",
)
def test_live_ura_master_plan(tmp_path: Path) -> None:
    from pingala_datahub.stages.official_sg_ura import UraMasterPlanStage

    _check(UraMasterPlanStage().run(Cell.containing(103.844, 1.278), cache_dir=str(tmp_path)))
