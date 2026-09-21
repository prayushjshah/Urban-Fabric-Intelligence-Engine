"""Internal HTTP API (127.0.0.1 only): inpaint, generate (GAN baseline), vectorise.

Not part of the product and not called by the gateway. Run::

    python -m pingala_opengen.app            # binds 127.0.0.1:8765, refuses any other host

Configuration (environment, all optional; paths on D:, never in the repo):
    OPENGEN_WEIGHTS_DIR   converted safetensors + configs (inpainter_*, gan_*)
    OPENGEN_ASSETS_DIR    Urban OpenGen ``assets/`` (cities.json, directions.npz, height_lut.json)
    OPENGEN_STYLEGAN3_DIR local NVlabs/stylegan3 clone (only for /generate)
    OPENGEN_DATAHUB_DB    a COPY of datahub.db (read-only) for ``context.source = "datahub"``
    OPENGEN_DEVICE        cuda | cpu

Rasters travel as base64 of the raw uint8 array (C order) with its ``shape`` and ``layout``:
``cache`` (inpainter input: int8 quarter-pixel SDFs at 3.125 m/px) or ``bytes`` (128 px model
output, the layout ``tile_metrics`` and the vectoriser read).
"""

from __future__ import annotations

import base64
import io
import os
import threading
from pathlib import Path
from typing import Any, Literal

import numpy as np
from fastapi import FastAPI
from pydantic import BaseModel, Field
from shapely.geometry import shape

from pingala_opengen.codec import WORK_PX, to_rgb
from pingala_opengen.isolation import check_bind_host, scrub_environment
from pingala_opengen.layers import Georef, layers_from_geojson, load_datahub
from pingala_opengen.metrics import region_metrics, ring, street_continuity, tile_metrics
from pingala_opengen.problems import Problem, install
from pingala_opengen.rasterise import Window, encode, mask_px
from pingala_opengen.vectorise import vectorise

SERVICE_VERSION = "0.1.0"


# ---------------------------------------------------------------------------------------------
# request models


class RasterIn(BaseModel):
    b64: str = Field(..., description="base64 of the raw uint8 array, C order")
    shape: list[int] = Field(..., min_length=3, max_length=3)
    layout: Literal["cache", "bytes"] = "bytes"


class WindowIn(BaseModel):
    centre: tuple[float, float] = Field(..., description="lon, lat of the window centre")
    size_m: float = Field(600.0, ge=300.0, le=800.0)


class ContextIn(BaseModel):
    source: Literal["datahub", "layers", "raster"] = "datahub"
    layers: dict[str, Any] | None = None  # lon/lat FeatureCollection (properties.layer ...)
    raster: RasterIn | None = None  # layout "cache", covering the window
    street_mode: Literal["measured", "opengen"] = "measured"


class InpaintIn(BaseModel):
    window: WindowIn
    context: ContextIn = ContextIn()
    mask: dict[str, Any] = Field(..., description="GeoJSON Polygon/MultiPolygon in lon/lat")
    targets: dict[str, float] = Field(default_factory=dict)
    n: int = Field(4, ge=1, le=16)
    seed: int = Field(0, ge=0, le=2**31 - 1)
    steps: int = Field(50, ge=4, le=250)
    cfg: float = Field(2.0, ge=1.0, le=6.0)
    precision: Literal["bf16", "fp32"] = "bf16"
    png: bool = True


class GenerateIn(BaseModel):
    city_label: str
    n: int = Field(4, ge=1, le=32)
    seed: int = Field(0, ge=0, le=2**31 - 1)
    direction_offsets: dict[str, float] = Field(default_factory=dict)
    psi: float = Field(1.0, ge=0.0, le=1.5)
    png: bool = True


class VectoriseIn(BaseModel):
    raster: RasterIn
    size_m: float = Field(..., gt=0, le=5000)
    centre: tuple[float, float] | None = Field(None, description="lon, lat -> adds georef")
    region: dict[str, Any] | None = Field(None, description="lon/lat polygon; needs centre")
    only: Literal["fit", "real"] | None = None
    lonlat: bool = False


# ---------------------------------------------------------------------------------------------
# helpers


def _arr_out(a: np.ndarray, layout: str) -> dict[str, Any]:
    return {"b64": base64.b64encode(np.ascontiguousarray(a, np.uint8).tobytes()).decode(),
            "shape": list(a.shape), "layout": layout}


def _arr_in(r: RasterIn) -> np.ndarray:
    try:
        buf = base64.b64decode(r.b64, validate=True)
        a = np.frombuffer(buf, np.uint8).reshape(r.shape)
    except Exception as e:
        raise Problem("VALIDATION_FAILED", "The raster couldn't be read. Send base64 uint8 data "
                      "whose length matches its shape.", detail=str(e)) from e
    if a.shape[0] != 4:
        raise Problem("VALIDATION_FAILED", "Rasters need four channels (footprint, height, "
                      "street, green).")
    return a


def _png(ch: np.ndarray, lut: Any) -> str:
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(to_rgb(ch, lut)).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


class Runtimes:
    """Lazily loaded models (one GPU process; guarded by a lock)."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self._inpainter: Any = None
        self._gan: Any = None

    def inpainter(self) -> Any:
        if self._inpainter is None:
            wd = os.environ.get("OPENGEN_WEIGHTS_DIR")
            if not wd or not (Path(wd) / "inpainter_ema.safetensors").exists():
                raise Problem("UPSTREAM_UNAVAILABLE", "The inpainting model isn't installed on "
                              "this machine. Convert the weights first (see the README).")
            from pingala_opengen.inpaint import InpainterRuntime

            self._inpainter = InpainterRuntime.load(wd, os.environ.get("OPENGEN_DEVICE"))
        return self._inpainter

    def gan(self) -> Any:
        if self._gan is None:
            wd = os.environ.get("OPENGEN_WEIGHTS_DIR")
            ad = os.environ.get("OPENGEN_ASSETS_DIR")
            sg = os.environ.get("OPENGEN_STYLEGAN3_DIR")
            if not (wd and ad and sg and (Path(wd) / "gan_g_ema.safetensors").exists()):
                raise Problem("UPSTREAM_UNAVAILABLE", "The GAN baseline isn't installed on this "
                              "machine (weights, assets and the stylegan3 clone are needed).")
            from pingala_opengen.gan import GanRuntime

            self._gan = GanRuntime.load(wd, ad, sg, os.environ.get("OPENGEN_DEVICE"))
        return self._gan


def create_app(runtimes: Runtimes | None = None) -> FastAPI:
    app = FastAPI(title="Pingala generative fabric (internal)", version=SERVICE_VERSION)
    install(app)
    rt = runtimes or Runtimes()
    app.state.runtimes = rt

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {"status": "ok", "service": "opengen", "version": SERVICE_VERSION}

    @app.post("/inpaint")
    def inpaint(body: InpaintIn) -> dict[str, Any]:
        model = rt.inpainter()
        lon, lat = body.window.centre
        geo = Georef.at(lon, lat)
        win = Window(body.window.size_m)
        try:
            region = geo.to_local(shape(body.mask))
        except Exception as e:
            raise Problem("VALIDATION_FAILED", "The mask isn't a valid polygon.", detail=str(e)) from e
        if region.is_empty or region.geom_type not in ("Polygon", "MultiPolygon"):
            raise Problem("VALIDATION_FAILED", "The mask must be a polygon inside the window.")
        ctx = body.context
        if ctx.source == "raster":
            if ctx.raster is None or ctx.raster.layout != "cache":
                raise Problem("VALIDATION_FAILED", "Send context.raster in the 'cache' layout.")
            raw = _arr_in(ctx.raster)
            prov: dict[str, Any] = {"source": "raster"}
        else:
            if ctx.source == "layers":
                if not ctx.layers:
                    raise Problem("VALIDATION_FAILED", "context.layers is empty.")
                layers = layers_from_geojson(ctx.layers, geo)
            else:
                db = os.environ.get("OPENGEN_DATAHUB_DB")
                if not db or not Path(db).exists():
                    raise Problem("UPSTREAM_UNAVAILABLE", "No Data Hub copy is configured for "
                                  "this service (OPENGEN_DATAHUB_DB).")
                try:
                    layers = load_datahub(db, geo, win.size_m)
                except LookupError as e:
                    raise Problem("NOT_FOUND", "The Data Hub has no data around this window yet. "
                                  "Collect the area first.") from e
            raw = encode(layers, win, model.lut, model.empty_height,
                         street_mode=ctx.street_mode).raw
            prov = layers.provenance
        m = mask_px(region, win)
        if m.sum() < 16:
            raise Problem("VALIDATION_FAILED", "The mask covers almost nothing at this scale. "
                          "Use a larger site or a smaller window.")
        if m[:6].any() or m[-6:].any() or m[:, :6].any() or m[:, -6:].any():
            raise Problem("VALIDATION_FAILED", "Keep the site at least 6 pixels (about "
                          f"{6 * win.work_m_per_px:.0f} m) inside the window so the model sees "
                          "context on every side. Use a larger window.")
        try:
            with rt.lock:
                cands = model.inpaint(raw, m, body.targets, body.n, body.seed, steps=body.steps,
                                      cfg=body.cfg, precision=body.precision)
        except ValueError as e:
            raise Problem("VALIDATION_FAILED", str(e)) from e
        from pingala_opengen.codec import cache_to_bytes

        ctx_bytes = cache_to_bytes(raw, WORK_PX)
        mpp = win.work_m_per_px
        band = ring(m, max(2, int(round(60.0 / mpp))))
        out = []
        for c in cands:
            item = {k: c[k] for k in ("k", "seed", "achieved", "raster_sha256", "seconds")}
            item["raster"] = _arr_out(c["bytes"], "bytes")
            item["tile_metrics"] = tile_metrics(c["bytes"], model.lut, win.size_m)
            item["region_metrics"] = region_metrics(c["bytes"], m, model.lut, mpp)
            item["street_continuity"] = street_continuity(c["bytes"], m)
            if body.png:
                item["png_b64"] = _png(c["bytes"], model.lut)
            out.append(item)
        return {
            "candidates": out,
            "context": {"region_metrics_truth": region_metrics(ctx_bytes, m, model.lut, mpp),
                        "ring_metrics": region_metrics(ctx_bytes, band, model.lut, mpp),
                        "mask_fraction": float(m.mean()), "data": prov,
                        "png_b64": _png(ctx_bytes, model.lut) if body.png else None},
            "window": {"size_m": win.size_m, "m_per_px": mpp, "georef": geo.to_json()},
            "provenance": model.provenance(body.seed, body.steps, body.cfg, 0, body.precision),
        }

    @app.post("/generate")
    def generate(body: GenerateIn) -> dict[str, Any]:
        """INTERNAL baseline only: whole 400 m tiles 'in the style of' one of 60 cities."""
        gan = rt.gan()
        try:
            with rt.lock:
                tiles = gan.generate(body.city_label, body.n, body.seed, body.direction_offsets,
                                     body.psi)
        except KeyError as e:
            raise Problem("VALIDATION_FAILED", f"Unknown city label or direction: {e}. Cities: "
                          f"{', '.join(gan.cities[:8])}, ...") from e
        out = []
        for t in tiles:
            item = {k: t[k] for k in ("k", "seed", "raster_sha256", "seconds")}
            item["raster"] = _arr_out(t["bytes"], "bytes")
            item["tile_metrics"] = tile_metrics(t["bytes"], gan.lut, 400.0)
            if body.png:
                item["png_b64"] = _png(t["bytes"], gan.lut)
            out.append(item)
        return {"tiles": out, "tile_m": 400.0,
                "provenance": gan.provenance(body.seed, body.psi),
                "directions": {"names": gan.directions["names"], "r2": gan.directions["r2"]}}

    @app.post("/vectorise")
    def vectorise_route(body: VectoriseIn) -> dict[str, Any]:
        a = _arr_in(body.raster)
        if body.raster.layout == "cache":
            from pingala_opengen.codec import cache_to_bytes

            a = cache_to_bytes(a, WORK_PX)
        lut = _default_lut(rt)
        geo = Georef.at(*body.centre) if body.centre else None
        region = None
        if body.region is not None:
            if geo is None:
                raise Problem("VALIDATION_FAILED", "Give the window centre with a region.")
            region = geo.to_local(shape(body.region))
        return vectorise(a, lut, body.size_m, georef=geo, region=region, only=body.only,
                         lonlat=body.lonlat)

    return app


def _default_lut(rt: Runtimes) -> Any:
    """The inpainter's LUT when installed, else the GAN assets LUT, else a linear identity."""
    from pingala_opengen.codec import load_lut

    wd = os.environ.get("OPENGEN_WEIGHTS_DIR")
    if wd and (Path(wd) / "inpainter_config.json").exists():
        return load_lut(Path(wd) / "inpainter_config.json")
    ad = os.environ.get("OPENGEN_ASSETS_DIR")
    if ad and (Path(ad) / "height_lut.json").exists():
        return load_lut(Path(ad) / "height_lut.json")
    return identity_lut()


def identity_lut() -> Any:
    """Height byte == renderer grey (used in tests and when no model is installed)."""
    from pingala_opengen.vendor.urban_opengen.tile_codec import HeightLUT

    fwd = [0] * 100 + list(range(100, 256))
    inv = [100] * 100 + list(range(100, 256))
    return HeightLUT(forward=fwd, inverse=inv, counts=[0] * 100 + [1] * 156)


def main() -> None:
    import argparse

    import uvicorn

    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    host = check_bind_host(a.host)
    scrub_environment()
    uvicorn.run(create_app(), host=host, port=a.port, log_level="info")


if __name__ == "__main__":
    main()
