"""Metrics in Urban OpenGen's definitions (numpy; CPU), plus context-fit measures of our own.

- ``region_metrics``: the inpainter's six conditioning metrics (coverage, green, street, mean
  height, FAR with 3 m floors, equivalent building side 4A/P) over any region mask, exactly as
  ``phase6/data.hole_metrics`` computes them, from a ``bytes`` tile.
- ``tile_metrics``: their full per-tile morphology set (re-exported from the vendored codec).
- ``street_continuity``: share of the context street stubs touching the region edge that carry
  on into the region (connected through it for at least ``min_px`` pixels).
- ``w1_sd``: 1-Wasserstein distance between two samples divided by the reference SD (their
  ``phase3/evaluate.py`` distance).
"""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy import ndimage

from pingala_opengen.vendor.urban_opengen.tile_codec import (
    FLOOR_HEIGHT_M,
    HeightLUT,
    grey_to_metres,
)
from pingala_opengen.vendor.urban_opengen.tile_codec import (
    tile_metrics as _tile_metrics,
)

REGION_METRICS = ("coverage", "green", "street", "height_m", "far", "bsize_m")


def byte_to_metres(lut: HeightLUT) -> np.ndarray:
    return grey_to_metres(np.asarray(lut.inverse, dtype=np.float64)).astype(np.float64)


def region_metrics(ch: np.ndarray, region: np.ndarray, lut: HeightLUT, m_per_px: float) -> dict[str, float]:
    fp = ch[0] >= 128
    st = ch[2] >= 128
    gr = ch[3] >= 128
    m = region > 0.5
    area = max(int(m.sum()), 1)
    metres = byte_to_metres(lut)[ch[1]]
    fpm = fp & m
    nfp = int(fpm.sum())
    h_sum = float((metres * fpm).sum())
    eroded = ndimage.minimum_filter(fp.astype(np.uint8), size=3, mode="constant", cval=1) > 0
    per = int((fp & ~eroded & m).sum())
    return {
        "coverage": nfp / area,
        "green": float((gr & m).sum()) / area,
        "street": float((st & m).sum()) / area,
        "height_m": h_sum / nfp if nfp else 0.0,
        "far": h_sum / FLOOR_HEIGHT_M / area,
        "bsize_m": 4.0 * nfp * m_per_px / per if per else 0.0,
    }


def tile_metrics(ch: np.ndarray, lut: HeightLUT, tile_m: float) -> dict[str, Any]:
    return _tile_metrics(ch, lut, tile_m)


def ring(region: np.ndarray, width_px: int) -> np.ndarray:
    """Band of ``width_px`` pixels just outside ``region`` (the immediate surroundings)."""
    m = region > 0.5
    grown = ndimage.binary_dilation(m, iterations=width_px)
    return (grown & ~m).astype(np.float32)


def street_continuity(ch: np.ndarray, region: np.ndarray, min_px: int = 6) -> dict[str, float]:
    st = ch[2] >= 128
    m = region > 0.5
    band = ndimage.binary_dilation(m, iterations=2) & ~m
    lab, n = ndimage.label(st & (m | band), structure=np.ones((3, 3), bool))
    touching = set(np.unique(lab[band & st]).tolist()) - {0}
    if not touching:
        return {"stubs": 0, "continued": 0, "continuity": float("nan")}
    inside = ndimage.sum(m.astype(np.int32), lab, index=sorted(touching))
    cont = int(sum(1 for v in np.atleast_1d(inside) if v >= min_px))
    return {"stubs": len(touching), "continued": cont, "continuity": cont / len(touching)}


def building_count(ch: np.ndarray, region: np.ndarray) -> int:
    fp = (ch[0] >= 128) & (region > 0.5)
    _, n = ndimage.label(fp)
    return int(n)


def w1_sd(ref: np.ndarray, gen: np.ndarray, n: int = 200) -> float:
    ref = np.asarray(ref, float)
    gen = np.asarray(gen, float)
    if ref.size == 0 or gen.size == 0:
        return float("nan")
    qs = np.linspace(0.01, 0.99, n)
    d = float(np.abs(np.quantile(ref, qs) - np.quantile(gen, qs)).mean())
    sd = float(ref.std()) or 1.0
    return d / sd


def fit_error(candidate: dict[str, float], context: dict[str, float],
              scale: dict[str, float] | None = None) -> float:
    """Mean |candidate - context| / scale over the six metrics (scale = corpus SD by default)."""
    scale = scale or {"coverage": 0.2246, "green": 0.2550, "street": 0.0842, "height_m": 5.740,
                      "far": 0.9652, "bsize_m": 21.53}
    return float(np.mean([abs(candidate[k] - context[k]) / scale[k] for k in REGION_METRICS]))
