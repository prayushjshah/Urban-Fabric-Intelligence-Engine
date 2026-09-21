"""Our vector data -> Urban OpenGen raster convention (task 2).

Rendering follows ``phase0/osm_tiles.render_window`` (re-implemented, same conventions):
supersample x2, majority downsample, green < building < street draw order, buildings drawn
shortest first so the taller value wins, street centrelines buffered with flat caps and round
joins. What differs is the input: real street widths (``street_mode="measured"``), official
measured heights and Data Hub estimates instead of the renderer's 8 m streets and 7 m defaults.
``street_mode="opengen"`` reproduces their conventions exactly (8 m streets) for A/B tests.

A window is a square of ``size_m`` metres (300..800 for the inpainter) at 3.125 m per raster
pixel; the model sees it resampled to 128 working pixels (scale = size_m / 400).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from PIL import Image, ImageDraw
from shapely.geometry import LineString, MultiPolygon, Polygon, box
from shapely.ops import unary_union

from pingala_opengen.codec import (
    NATIVE_M_PER_PX,
    SCALE_HI,
    SCALE_LO,
    WORK_PX,
    ClassRaster,
    cache_to_bytes,
    encode_cache,
)
from pingala_opengen.layers import OPENGEN_STREET_WIDTH_M, ContextLayers
from pingala_opengen.vendor.urban_opengen.tile_codec import HeightLUT

StreetMode = Literal["measured", "opengen"]
MIN_STREET_W = 3.0


@dataclass(frozen=True)
class Window:
    size_m: float
    res_m: float = NATIVE_M_PER_PX

    @property
    def n_px(self) -> int:
        return int(round(self.size_m / self.res_m))

    @property
    def scale(self) -> float:
        """Model scale token input: raster px per working px (1.0 = 400 m per 128 px)."""
        return self.n_px / WORK_PX

    @property
    def work_m_per_px(self) -> float:
        return self.size_m / WORK_PX

    def check_inpainter_range(self) -> None:
        if not (SCALE_LO * 0.99 <= self.scale <= SCALE_HI * 1.01):
            raise ValueError(
                f"window {self.size_m:.0f} m is outside the inpainter's trained range "
                f"({SCALE_LO * 400:.0f}..{SCALE_HI * 400:.0f} m)"
            )


def _polys(g: Any) -> list[Polygon]:
    if g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    if isinstance(g, MultiPolygon):
        return list(g.geoms)
    return [p for p in getattr(g, "geoms", []) if isinstance(p, Polygon)]


def _draw(draw: ImageDraw.ImageDraw, geom: Any, fill: float, to_px: Any) -> None:
    for p in _polys(geom):
        ext = [tuple(q) for q in to_px(np.asarray(p.exterior.coords))]
        if len(ext) >= 3:
            draw.polygon(ext, fill=fill)
        for ring in p.interiors:
            hole = [tuple(q) for q in to_px(np.asarray(ring.coords))]
            if len(hole) >= 3:
                draw.polygon(hole, fill=0)


def street_surface(layers: ContextLayers, mode: StreetMode = "measured") -> Any:
    parts = []
    for s in layers.streets:
        w = OPENGEN_STREET_WIDTH_M if mode == "opengen" else max(MIN_STREET_W, s.width_m)
        parts.append(s.geom.buffer(w / 2.0, cap_style="flat", join_style="round"))
    return unary_union(parts) if parts else Polygon()


def render(layers: ContextLayers, window: Window, *, street_mode: StreetMode = "measured",
           supersample: int = 2) -> ClassRaster:
    """Rasterise local-metre layers into a window centred on the local origin."""
    n = window.n_px
    m = n * supersample
    r = window.res_m / supersample
    half = window.size_m / 2.0
    x0, y1 = -half, half

    def to_px(xy: np.ndarray) -> np.ndarray:
        return np.stack([(xy[:, 0] - x0) / r, (y1 - xy[:, 1]) / r], -1)

    clip = box(-half - 50, -half - 50, half + 50, half + 50)
    gr = Image.new("L", (m, m), 0)
    fp = Image.new("L", (m, m), 0)
    hm = Image.new("F", (m, m), 0.0)
    st = Image.new("L", (m, m), 0)
    dg, df, dh, ds = ImageDraw.Draw(gr), ImageDraw.Draw(fp), ImageDraw.Draw(hm), ImageDraw.Draw(st)
    for g in layers.greens:
        _draw(dg, g.intersection(clip), 255, to_px)
    for b in sorted(layers.buildings, key=lambda b: b.height_m):
        g = b.geom.intersection(clip)
        _draw(df, g, 255, to_px)
        _draw(dh, g, float(b.height_m), to_px)
    _draw(ds, street_surface(layers, street_mode).intersection(clip), 255, to_px)

    def down(img: Image.Image) -> np.ndarray:
        a = np.asarray(img, dtype=np.float32).reshape(n, supersample, n, supersample)
        return a.mean(axis=(1, 3))

    street = down(st) >= 127.5
    green = down(gr) >= 127.5
    foot = down(fp) >= 127.5
    hs = np.asarray(hm, dtype=np.float32).reshape(n, supersample, n, supersample)
    fs = np.asarray(fp, dtype=np.float32).reshape(n, supersample, n, supersample) > 0
    hmean = (hs * fs).sum(axis=(1, 3)) / np.maximum(fs.sum(axis=(1, 3)), 1)
    return ClassRaster(foot, street, green, np.where(foot, hmean, 0.0).astype(np.float32),
                       window.res_m).exclusive()


def mask_px(region: Any, window: Window, size: int = WORK_PX) -> np.ndarray:
    """A local-metre polygon -> float32 [size, size] mask (1 = generate), majority of 4x4 samples."""
    up = 4
    m = size * up
    r = window.size_m / m
    half = window.size_m / 2.0
    img = Image.new("L", (m, m), 0)

    def to_px(xy: np.ndarray) -> np.ndarray:
        return np.stack([(xy[:, 0] + half) / r, (half - xy[:, 1]) / r], -1)

    _draw(ImageDraw.Draw(img), region, 255, to_px)
    a = np.asarray(img, dtype=np.float32).reshape(size, up, size, up).mean(axis=(1, 3))
    return (a >= 127.5).astype(np.float32)


@dataclass
class Encoded:
    raw: np.ndarray  # uint8 [4, N, N] cache layout at raster resolution (model input source)
    bytes128: np.ndarray  # uint8 [4, 128, 128] bytes layout (metrics / previews)
    classes: ClassRaster
    window: Window


def encode(layers: ContextLayers, window: Window, lut: HeightLUT, empty_height: int, *,
           street_mode: StreetMode = "measured") -> Encoded:
    cr = render(layers, window, street_mode=street_mode)
    raw = encode_cache(cr, lut, empty_height)
    return Encoded(raw, cache_to_bytes(raw, WORK_PX), cr, window)


def kernel_variant_layers(variant: dict[str, Any], site_crs: str, base: ContextLayers,
                          green_kinds: tuple[str, ...] = ("pocket", "park", "green", "garden",
                                                          "court", "courtyard", "linear")) -> ContextLayers:
    """A DesignVariant (in its SiteContext CRS) -> local-metre layers in ``base``'s frame."""
    from shapely.geometry import shape

    from pingala_opengen.layers import Building, Street

    geo = base.georef
    out = ContextLayers(geo, provenance={"variant_id": variant.get("id")})
    for b in variant.get("buildings", []):
        g = geo.projected_to_local(shape(b["footprint"]), site_crs)
        out.buildings.append(Building(g, float(b.get("height_m") or 3.0), True, "kernel"))
    for e in variant.get("network", {}).get("edges", []):
        g = geo.projected_to_local(shape(e["geometry"]), site_crs)
        if isinstance(g, LineString) or g.geom_type == "MultiLineString":
            out.streets.append(Street(g, float(e.get("row_width_m") or 9.0),
                                      str(e.get("class", "local")), True))
    for s in variant.get("open_spaces", []):
        if any(k in str(s.get("kind", "")) for k in green_kinds):
            out.greens.append(geo.projected_to_local(shape(s["geometry"]), site_crs))
    return out
