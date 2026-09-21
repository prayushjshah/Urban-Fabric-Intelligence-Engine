"""4-channel raster -> GeoJSON streets / blocks / buildings / greens in local metres.

Uses Urban OpenGen's fitter (``vendor/urban_opengen/vectorize.py``, Apache 2.0) with its default
conventions: every building is fitted to lines along its own axis, snapped to the tile's dominant
direction when within 5 degrees; street runs within 8 degrees of the grid axis are snapped to it;
street width = twice the mean distance field along the centreline (clamped 5..32 m); buildings are
split where height steps by more than 6 m. On top of that we add ``height_q6_m`` (height rounded to
6 m bands, their quantisation) next to the fitted ``height_m``.

Output frame: local metres, x east, y north, origin at the window centre; with a ``Georef`` the
result also carries ``georef`` (CRS + origin) so the kernel can place it, and optionally lon/lat.
"""

from __future__ import annotations

from typing import Any

from shapely.geometry import mapping

from pingala_opengen.layers import Georef
from pingala_opengen.vendor.urban_opengen import vectorize as _vz
from pingala_opengen.vendor.urban_opengen.tile_codec import FLOOR_HEIGHT_M, HeightLUT

HEIGHT_STEP_M = 6.0


def quantise_height(h: float, step: float = HEIGHT_STEP_M) -> float:
    return max(step / 2.0, round(h / step) * step) if h > 0 else 0.0


def vectorise(ch: Any, lut: HeightLUT, size_m: float, *, georef: Georef | None = None,
              region: Any = None, only: str | None = None, lonlat: bool = False,
              **options: Any) -> dict[str, Any]:
    """``ch``: uint8 [4, H, W] bytes layout covering ``size_m`` metres.

    ``region`` (local-metre polygon) with ``only="fit"`` keeps just the part inside it (the
    generated site); ``only="real"`` the part outside.
    """
    import numpy as np

    res = _vz.vectorize(np.asarray(ch), lut, tile_m=float(size_m), **options)
    parts = _vz.parts_m(res, None, None, None)
    if region is not None:
        cut = (lambda g: g.intersection(region)) if only != "real" else (lambda g: g.difference(region))
    else:
        def cut(g: Any) -> Any:
            return g

    tr = (lambda g: georef.to_lonlat(g)) if (lonlat and georef is not None) else (lambda g: g)
    feats: list[dict[str, Any]] = []
    for g, h in parts["buildings"]:
        for p in _parts(cut(g)):
            feats.append(_feat(tr(p), {
                "layer": "building", "height_m": round(float(h), 2),
                "height_q6_m": quantise_height(float(h)),
                "floors": max(1, int(round(float(h) / FLOOR_HEIGHT_M))),
                "area_m2": round(p.area, 1)}))
    for ln, w in parts["streets"]:
        g = cut(ln)
        for line in _lines(g):
            feats.append(_feat(tr(line), {"layer": "street_centreline", "width_m": round(float(w), 2),
                                          "length_m": round(line.length, 1)}))
    for g in parts["blocks"]:
        for p in _parts(cut(g)):
            feats.append(_feat(tr(p), {"layer": "block", "area_m2": round(p.area, 1)}))
    for g in parts["greens"]:
        for p in _parts(cut(g)):
            feats.append(_feat(tr(p), {"layer": "green", "area_m2": round(p.area, 1)}))
    out: dict[str, Any] = {
        "type": "FeatureCollection",
        "features": feats,
        "frame": "EPSG:4326" if (lonlat and georef is not None) else
        "local metres, x east, y north, origin at window centre",
        "window_m": float(size_m),
        "conventions": {"axis_snap_deg": _vz.DEFAULTS["axis_snap_deg"],
                        "street_snap_deg": _vz.DEFAULTS["street_snap_deg"],
                        "height_split_step_m": _vz.DEFAULTS["hstep_m"],
                        "height_quantisation_m": HEIGHT_STEP_M,
                        "min_building_m2": _vz.DEFAULTS["min_building_m2"]},
        "axis_deg": res["axis"]["deg"],
        "stats": res["stats"],
    }
    if georef is not None:
        out["georef"] = georef.to_json()
    return out


def _parts(g: Any) -> list[Any]:
    if g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g] if g.area > 1.0 else []
    return [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon" and p.area > 1.0]


def _lines(g: Any) -> list[Any]:
    if g.is_empty:
        return []
    if g.geom_type == "LineString":
        return [g] if g.length > 1.0 else []
    return [ln for ln in getattr(g, "geoms", []) if ln.geom_type == "LineString" and ln.length > 1.0]


def _feat(geom: Any, props: dict[str, Any]) -> dict[str, Any]:
    gj = mapping(geom)
    return {"type": "Feature", "properties": props, "geometry": _round(gj)}


def _round(gj: Any) -> Any:
    if isinstance(gj, dict):
        return {k: _round(v) for k, v in gj.items()}
    if isinstance(gj, list | tuple):
        return [_round(v) for v in gj]
    if isinstance(gj, float):
        return round(gj, 7 if abs(gj) <= 180 else 3)
    return gj
