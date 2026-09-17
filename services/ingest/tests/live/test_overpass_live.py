"""Live Overpass smoke test. Skipped by default; run with PINGALA_NETWORK_TESTS=1.

Downloads one tiny (~100 m x 100 m) tile from the public Overpass API, respecting the usage policy
(single request, disk cache in a temporary directory).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pingala_common.config import Settings
from pingala_ingest.adapters import Tile
from pingala_ingest.normalise import normalise
from pingala_ingest.pipeline import default_adapter
from pingala_schema import is_valid


@pytest.mark.network
def test_live_overpass_tiny_tile(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, raw_data_root=tmp_path / "raw")  # type: ignore[call-arg]
    tile = Tile.parse("live-kasba", "73.8565,18.5185,73.8575,18.5195")
    result = default_adapter(settings).acquire(tile)
    assert result.requests_made == 1
    assert all(is_valid("DatasetRecord", r) for r in result.records)
    layers = normalise(result.payload, tile)
    assert layers.crs == "EPSG:32643" and layers.buildings
