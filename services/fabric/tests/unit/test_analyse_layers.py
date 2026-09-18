"""M2 on ingested layer bundles: context assembly, block basis, estimated flags, UPS validity."""

from __future__ import annotations

from typing import Any

import pytest
from pingala_fabric.analyse import analyse_layers, context_from_layers
from pingala_schema import UPS_VERSION, is_valid
from pingala_schema.factories import fid
from shapely.geometry import box, mapping


def _street(
    coords: list[list[float]], width: float, estimated: bool, analysis: bool = True
) -> dict[str, Any]:
    return {
        "geometry": {"type": "LineString", "coordinates": coords},
        "class": "residential",
        "width_m": width,
        "width_estimated": estimated,
        "width_source": "test",
        "analysis": analysis,
        "osm_id": 1,
        "name": None,
        "lanes": None,
        "oneway": False,
    }


def bundle(interior_blocks: int = 4) -> dict[str, Any]:
    blocks = [
        {"geometry": mapping(box(10, 10, 90, 90)), "edge": True, "sliver": False},
        {"geometry": mapping(box(0, 0, 5, 40)), "edge": True, "sliver": True},
    ]
    for i in range(interior_blocks):
        x = 100 + i * 100
        blocks.append(
            {"geometry": mapping(box(x, 100, x + 90, 190)), "edge": False, "sliver": False}
        )
    return {
        "format": "pingala-layers/0.1",
        "tile_key": "t",
        "crs": "EPSG:32643",
        "tile": mapping(box(0, 0, 600, 300)),
        "streets": [
            _street([[0, 95], [600, 95]], 10.0, estimated=False),
            _street([[95, 0], [95, 300]], 10.0, estimated=True),
            _street([[195, 0], [195, 300]], 2.0, estimated=True, analysis=False),  # footway
        ],
        "blocks": blocks,
        "buildings": [
            {
                "geometry": mapping(box(110, 110, 130, 130)),
                "height_m": 12.8,
                "height_estimated": False,
                "floors": 4,
                "use": "yes",
                "osm_id": "w1",
            },
            {
                "geometry": mapping(box(140, 110, 160, 130)),
                "height_m": 9.6,
                "height_estimated": True,
                "floors": None,
                "use": "yes",
                "osm_id": "w2",
            },
        ],
        "open_space": [{"geometry": mapping(box(300, 0, 330, 30)), "kind": "leisure=park"}],
    }


def test_interior_blocks_are_used_when_enough_exist() -> None:
    ctx, basis = context_from_layers(bundle(4), fid("s"))
    assert basis.blocks_used == 4 and basis.blocks_basis.startswith("interior")
    assert basis.streets_used == 2 and basis.streets_display_only == 1
    assert basis.blocks_estimated_share == pytest.approx(1 / 3, abs=1e-5)  # 300 of 900 m
    assert ctx.blocks_estimated_share == pytest.approx(1 / 3, abs=1e-5)


def test_falls_back_to_all_solid_blocks() -> None:
    _, basis = context_from_layers(bundle(1), fid("s"))
    assert basis.blocks_used == 2 and "tile-edge" in basis.blocks_basis  # sliver still excluded


def test_analyse_layers_returns_valid_metrics_and_vector() -> None:
    out = analyse_layers(bundle(), fid("s"))
    assert all(is_valid("MetricValue", m) for m in out["metrics"])
    assert is_valid("FormVector", out["form_vector"])
    by_id = {m["analysis_id"]: m for m in out["metrics"]}
    assert by_id["form.block.mean_area"]["scalar"] == pytest.approx(8100.0)
    assert by_id["form.block.mean_area"]["estimated"]
    assert by_id["form.height.mean"]["estimated"] and by_id["form.fsi"]["estimated"]
    assert not by_id["form.building.coverage"]["estimated"]
    # RFC-0005: the vector stamps the UPS version and the version of every feature analysis,
    # and those match the metric values it was built from.
    stamp = out["form_vector"]["version_stamp"]
    assert stamp["schema"] == UPS_VERSION
    for analysis_id, version in stamp["analysis_versions"].items():
        assert by_id[analysis_id]["analysis_version"] == version


def test_rejects_unknown_bundle_format() -> None:
    with pytest.raises(ValueError):
        context_from_layers({"format": "other"}, fid("s"))
