"""CPU tests: rasteriser (our layers -> their convention) and vectoriser (raster -> GeoJSON)."""

from __future__ import annotations

import numpy as np
import pytest
from shapely.geometry import LineString, box

from pingala_opengen.app import identity_lut
from pingala_opengen.codec import WORK_PX, cache_to_bytes, classes_from_bytes, encode_cache
from pingala_opengen.layers import Building, ContextLayers, Georef, Street, is_green
from pingala_opengen.metrics import region_metrics, street_continuity, w1_sd
from pingala_opengen.rasterise import Window, encode, mask_px, render
from pingala_opengen.vectorise import quantise_height, vectorise

GEO = Georef.at(72.84, 19.12)


def grid_layers(spacing: float = 100.0, width: float = 12.0, h: float = 21.0) -> ContextLayers:
    """A regular street grid with one block-filling building per block."""
    lay = ContextLayers(GEO)
    for x in np.arange(-300, 301, spacing):
        lay.streets.append(Street(LineString([(x, -320), (x, 320)]), width, "residential"))
        lay.streets.append(Street(LineString([(-320, x), (320, x)]), width, "residential"))
    for x0 in np.arange(-300, 300, spacing):
        for y0 in np.arange(-300, 300, spacing):
            inset = width / 2 + 8
            lay.buildings.append(Building(box(x0 + inset, y0 + inset, x0 + spacing - inset,
                                              y0 + spacing - inset), h, True, "test"))
    lay.greens.append(box(-40, -40, 40, 40))  # overlapped by a building: loses to it
    return lay


def test_render_exclusive_classes_and_street_widths() -> None:
    win = Window(400)
    cr = render(grid_layers(width=12.0), win)
    assert cr.footprint.shape == (128, 128)
    assert not (cr.footprint & cr.street).any() and not (cr.green & (cr.street | cr.footprint)).any()
    wide = render(grid_layers(width=20.0), win)
    # real widths: a 20 m grid has more street than a 12 m grid
    assert wide.street.mean() > cr.street.mean() * 1.4
    # opengen mode ignores widths (8 m everywhere)
    a = render(grid_layers(width=12.0), win, street_mode="opengen").street.mean()
    b = render(grid_layers(width=20.0), win, street_mode="opengen").street.mean()
    assert a == pytest.approx(b)


def test_render_is_deterministic() -> None:
    lut = identity_lut()
    e1 = encode(grid_layers(), Window(600), lut, 128)
    e2 = encode(grid_layers(), Window(600), lut, 128)
    assert e1.raw.tobytes() == e2.raw.tobytes()
    assert e1.raw.shape == (4, 192, 192) and e1.bytes128.shape == (4, WORK_PX, WORK_PX)


def test_cache_encoding_roundtrips_masks_and_heights() -> None:
    lut = identity_lut()
    cr = render(grid_layers(h=33.0), Window(400))
    raw = encode_cache(cr, lut, 128)
    fp = raw[0].view(np.int8) > 0
    assert (fp == cr.footprint).all()  # sdf > 0 recovers the mask exactly
    b = cache_to_bytes(raw, WORK_PX)
    f2, s2, _ = classes_from_bytes(b)
    assert (f2 == cr.footprint).all() and (s2 == cr.street).all()
    m = region_metrics(b, np.ones((128, 128), np.float32), lut, 400 / 128)
    assert m["height_m"] == pytest.approx(33.0, abs=0.7)
    assert m["far"] == pytest.approx(m["coverage"] * 33.0 / 3.0, rel=0.03)


def test_mask_and_street_continuity() -> None:
    lut = identity_lut()
    win = Window(400)
    b = encode(grid_layers(), win, lut, 128).bytes128
    m = mask_px(box(-60, -60, 60, 60), win)
    assert 0.08 < m.mean() < 0.11
    sc = street_continuity(b, m)
    assert sc["stubs"] >= 1 and sc["continuity"] == 1.0  # the real grid continues through
    hole = b.copy()
    hole[2][m > 0.5] = 0  # erase streets in the hole
    assert street_continuity(hole, m)["continuity"] == 0.0


def test_vectorise_grid_recovers_streets_blocks_and_heights() -> None:
    lut = identity_lut()
    b = encode(grid_layers(width=12.0, h=21.0), Window(400), lut, 128).bytes128
    fc = vectorise(b, lut, 400.0, georef=GEO)
    layers = [f["properties"]["layer"] for f in fc["features"]]
    assert layers.count("block") >= 9
    assert layers.count("street_centreline") >= 6
    blds = [f for f in fc["features"] if f["properties"]["layer"] == "building"]
    assert len(blds) >= 9
    assert all(abs(f["properties"]["height_m"] - 21.0) < 2.5 for f in blds)
    assert all(f["properties"]["height_q6_m"] in (18.0, 24.0) for f in blds)
    widths = [f["properties"]["width_m"] for f in fc["features"]
              if f["properties"]["layer"] == "street_centreline"]
    assert 8.0 <= float(np.median(widths)) <= 16.0  # 12 m streets, 3.1 m pixels
    assert abs(fc["axis_deg"]) < 2.0 and fc["georef"]["crs"] == "EPSG:32643"
    xs = [c[0] for f in blds for c in f["geometry"]["coordinates"][0]]
    assert -200.5 <= min(xs) and max(xs) <= 200.5  # local metres, origin at centre


def test_vectorise_lonlat_and_region_cut() -> None:
    lut = identity_lut()
    b = encode(grid_layers(), Window(400), lut, 128).bytes128
    fc = vectorise(b, lut, 400.0, georef=GEO, region=box(-100, -100, 100, 100), only="fit",
                   lonlat=True)
    for f in fc["features"]:
        x, y = (f["geometry"]["coordinates"][0][0] if f["geometry"]["type"] == "Polygon"
                else f["geometry"]["coordinates"][0])
        assert 72.83 < x < 72.85 and 19.11 < y < 19.13


def test_quantise_and_helpers() -> None:
    assert quantise_height(7.0) == 6.0 and quantise_height(10.0) == 12.0
    assert quantise_height(1.0) == 3.0
    assert is_green("leisure=park") and is_green("grass") and not is_green("plaza")
    assert w1_sd(np.arange(100.0), np.arange(100.0)) == 0.0


def test_georef_roundtrip() -> None:
    p = GEO.to_local(box(72.839, 19.119, 72.841, 19.121))
    back = GEO.to_lonlat(p)
    assert back.bounds == pytest.approx((72.839, 19.119, 72.841, 19.121), abs=1e-7)
    assert abs(p.centroid.x) < 2 and abs(p.centroid.y) < 2
