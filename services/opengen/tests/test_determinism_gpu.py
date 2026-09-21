"""Determinism: same inputs + seed -> identical rasters. GPU/weights tests are marked and skipped
when the converted weights or CUDA are absent; the Fabric model test runs on CPU."""

from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np
import pytest
from shapely.geometry import LineString, box

from pingala_opengen.layers import Building, ContextLayers, Georef, Street
from pingala_opengen.rasterise import Window, encode, mask_px

torch = pytest.importorskip("torch")
WEIGHTS = Path(os.environ.get("OPENGEN_WEIGHTS_DIR",
                              "D:/pingala-data/external/urban-opengen/weights/converted"))


def _layers() -> ContextLayers:
    geo = Georef.at(4.88, 52.375)
    lay = ContextLayers(geo)
    for x in range(-300, 301, 80):
        lay.streets.append(Street(LineString([(x, -320), (x, 320)]), 10.0, "residential"))
        lay.streets.append(Street(LineString([(-320, x), (320, x)]), 10.0, "residential"))
    for x in range(-300, 300, 80):
        for y in range(-300, 300, 80):
            lay.buildings.append(Building(box(x + 12, y + 12, x + 68, y + 68), 15.0, True, "t"))
    return lay


def test_fabric_model_forward_is_deterministic_on_cpu() -> None:
    from pingala_opengen.fabric.model import build
    from pingala_opengen.vendor.urban_opengen.diffusion import Schedule, sample

    torch.manual_seed(0)
    net = build("tiny", n_styles=3).eval()
    for p in net.parameters():  # zero-initialised output layers: give them values
        p.data.normal_(0, 0.02, generator=torch.Generator().manual_seed(1))
    x0 = torch.zeros(1, 4, 128, 128)
    m = torch.zeros(1, 1, 128, 128)
    m[..., 40:90, 40:90] = 1
    outs = []
    for _ in range(2):
        net.set_style(torch.tensor([1]))
        y = sample(net, Schedule(), x0, m, None, torch.zeros(1), steps=3, cfg=1.0,
                   generator=torch.Generator().manual_seed(7))
        outs.append(y.numpy().tobytes())
    assert outs[0] == outs[1]


@pytest.mark.gpu
@pytest.mark.weights
def test_inpainter_replay_is_bitwise_identical() -> None:
    from pingala_opengen.inpaint import InpainterRuntime

    rt = InpainterRuntime.load(WEIGHTS)
    win = Window(600)
    enc = encode(_layers(), win, rt.lut, rt.empty_height)
    m = mask_px(box(-90, -90, 90, 90), win)
    a = rt.inpaint(enc.raw, m, {"far": 2.0}, 2, 11, steps=12)
    b = rt.inpaint(enc.raw, m, {"far": 2.0}, 2, 11, steps=12)
    c = rt.inpaint(enc.raw, m, {"far": 2.0}, 1, 11, steps=12)  # candidate k independent of n
    assert [x["raster_sha256"] for x in a] == [x["raster_sha256"] for x in b]
    assert a[0]["raster_sha256"] == c[0]["raster_sha256"]
    assert a[0]["raster_sha256"] != a[1]["raster_sha256"]
    # the known region is copied back exactly
    ctx = enc.bytes128
    keep = m < 0.5
    assert np.mean(a[0]["bytes"][0][keep] >= 128) == pytest.approx(np.mean(ctx[0][keep] >= 128),
                                                                    abs=0.01)
    assert math.isfinite(a[0]["achieved"]["far"])
