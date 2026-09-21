"""The Urban OpenGen 4-channel tile convention, as used by the inpainter and our rasteriser.

Two layouts (both uint8 ``[4, H, W]``, channel order footprint, height, street, green):

``cache`` (the inpainter's training cache, ``phase6/prepare.py``)
    0, 2, 3  signed distance to the class edge in *raster* pixels, int8 bits, quarter-pixel units,
             clipped at +-31 px, positive inside (``> 0`` recovers the mask exactly)
    1        height byte: metres -> renderer grey (4..100 m linear on 100..255) -> corpus
             rank-normalised byte through the HeightLUT; outside footprints the nearest building's
             byte, blurred (sigma 1.5 px), so the field has no cliffs

``bytes`` (``tile_codec`` "sdf" / ``fields_to_bytes``; what ``tile_metrics`` and the vectoriser read)
    0, 2, 3  128 + 127 * sdf/8 (working pixels), ``>= 128`` inside
    1        as above

Classes are exclusive, drawn green < building < street (later wins), exactly as the renderer.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy import ndimage

from pingala_opengen.vendor.urban_opengen.tile_codec import (
    HEIGHT_SIGMA_PX,
    HeightLUT,
    channels_to_rgb,
    fill_height,
    metres_to_grey,
)

NATIVE_M_PER_PX = 3.125
SDF_CLIP_PX = 31.0
SDF_QUANT = 4.0
WORK_PX = 128
SCALE_LO, SCALE_HI = 0.75, 2.0  # inpainter's trained window range: 300..800 m per 128 px


def load_lut(source: str | Path | dict[str, Any]) -> HeightLUT:
    """From a converted inpainter config (``{"lut": {...}}``), a ``height_lut.json`` or a dict."""
    if isinstance(source, dict):
        d = source.get("lut", source)
    else:
        d = json.loads(Path(source).read_text(encoding="utf-8"))
        d = d.get("lut", d)
    lut = HeightLUT(forward=list(d["forward"]), inverse=list(d["inverse"]), counts=list(d["counts"]))
    return lut


def grey_to_byte_nearest(lut: HeightLUT) -> np.ndarray:
    """uint8[256]: renderer grey -> height byte, using the nearest grey level the corpus had.

    The LUT only maps greys that occurred in training; our measured heights produce other greys,
    which must land on the nearest trained level rather than on byte 0.
    """
    fwd = np.asarray(lut.forward, dtype=np.int64)
    present = np.nonzero(fwd > 0)[0]
    table = np.zeros(256, np.uint8)
    for g in range(256):
        table[g] = fwd[present[np.argmin(np.abs(present - g))]]
    return table


def signed_distance(mask: np.ndarray, clip: float = SDF_CLIP_PX) -> np.ndarray:
    if mask.all():
        return np.full(mask.shape, clip, np.float32)
    if not mask.any():
        return np.full(mask.shape, -clip, np.float32)
    d_in = ndimage.distance_transform_edt(mask)
    d_out = ndimage.distance_transform_edt(~mask)
    s = np.where(mask, d_in - 0.5, -(d_out - 0.5)).astype(np.float32)
    return np.clip(s, -clip, clip)


def sdf_to_int8(s: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(s * SDF_QUANT), -127, 127).astype(np.int8)


@dataclass
class ClassRaster:
    """Exclusive class masks at raster resolution plus per-pixel building height in metres."""

    footprint: np.ndarray  # bool [N, N]
    street: np.ndarray
    green: np.ndarray
    height_m: np.ndarray  # float32, 0 outside footprints
    res_m: float = NATIVE_M_PER_PX

    def exclusive(self) -> ClassRaster:
        street = self.street
        footprint = self.footprint & ~street
        green = self.green & ~street & ~footprint
        return ClassRaster(footprint, street, green, np.where(footprint, self.height_m, 0.0),
                           self.res_m)


def encode_cache(cr: ClassRaster, lut: HeightLUT, empty_height: int) -> np.ndarray:
    """Exclusive class raster -> uint8 [4, N, N] in the inpainter cache layout."""
    cr = cr.exclusive()
    grey = metres_to_grey(np.where(cr.footprint, np.maximum(cr.height_m, 0.0), 4.0)).astype(np.int64)
    byte = grey_to_byte_nearest(lut)[grey]
    byte = np.where(cr.footprint, byte, 0).astype(np.uint8)
    height = fill_height(byte, cr.footprint, HEIGHT_SIGMA_PX, empty_height)
    out = np.empty((4, *cr.footprint.shape), np.uint8)
    out[0] = sdf_to_int8(signed_distance(cr.footprint)).view(np.uint8)
    out[1] = height
    out[2] = sdf_to_int8(signed_distance(cr.street)).view(np.uint8)
    out[3] = sdf_to_int8(signed_distance(cr.green)).view(np.uint8)
    return out


def cache_to_bytes(raw: np.ndarray, size: int = WORK_PX) -> np.ndarray:
    """Cache layout at raster resolution -> ``bytes`` layout at ``size`` px (numpy, no torch).

    Mirrors ``data.raw_to_fields`` + ``fields_to_bytes`` for CPU-only callers (metrics, tests).
    """
    from PIL import Image

    side = raw.shape[-1]
    k = size / side
    chans = []
    for c in (0, 1, 2, 3):
        if c == 1:
            f = raw[1].astype(np.float32)
        else:
            f = raw[c].view(np.int8).astype(np.float32) / SDF_QUANT * k
        if side != size:
            f = np.asarray(Image.fromarray(f, mode="F").resize((size, size), Image.BILINEAR),
                           dtype=np.float32)
        chans.append(f)
    out = np.empty((4, size, size), np.uint8)
    for c in (0, 2, 3):
        x = np.clip(chans[c], -8.0, 8.0) / 8.0
        s = np.rint(128.0 + 127.0 * x)
        out[c] = np.where(x >= 0, np.maximum(s, 128), np.minimum(s, 127)).clip(0, 255)
    out[1] = np.clip(np.rint(chans[1]), 0, 255)
    return out


def to_rgb(ch_bytes: np.ndarray, lut: HeightLUT) -> np.ndarray:
    """``bytes`` layout -> RGB palette image (black ground, grey buildings, red streets, green)."""
    return channels_to_rgb(ch_bytes, lut)


def classes_from_bytes(ch_bytes: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    return ch_bytes[0] >= 128, ch_bytes[2] >= 128, ch_bytes[3] >= 128
