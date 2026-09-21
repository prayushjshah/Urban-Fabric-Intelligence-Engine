"""Urban OpenGen dataset v2 city rasters -> coarse block statistics (secondary calibration source).

Each v2 city raster (``<City>/<City>_raster.png``: 3200 px over 10 km, 3.125 m / px, rendered from
OpenStreetMap by Differential; ODbL) encodes footprints as grey (height: grey 100 -> 4 m, 255 ->
100 m, linear), streets as red (every street drawn 8 m wide) and green space as green.

Per city we measure, for every block (4-connected land between street pixels, not touching the
raster border, 400 m2 .. 40 ha):

- block area, coverage, green share;
- building count and footprint size distribution (4-connected footprint components: buildings
  sharing a party wall merge into one component at this resolution);
- nearest-neighbour gaps between footprint components inside the block (Voronoi-boundary pixels
  of the distance transform: gap = distance to one component + distance to the other);
- a coarse frontage continuity (share of the block's street-facing edge pixels within one pixel,
  ~3 m, of a footprint);
- a coarse height median (their OSM ``height`` / ``levels`` x 3 m / 7 m default heights).

Everything here is ``precision: coarse``: never used as a setback, never mixed with the vector
metrics; profiles carry it in a separate ``coarse_opengen`` section. Setbacks are not derived.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Final

import numpy as np

from pingala_typology import classify
from pingala_typology.extract import EXTRACTION_VERSION, r2, r3
from pingala_typology.places import city_info, climate_group

M_PER_PX: Final = 3.125
MIN_BLOCK_M2: Final = 400.0
MAX_BLOCK_M2: Final = 400_000.0
MIN_BUILDING_PX: Final = 2
GREY_MIN, GREY_MAX = 100.0, 255.0
HEIGHT_MIN_M, HEIGHT_MAX_M = 4.0, 100.0
FLOOR_M: Final = 3.0
SOURCE_ID: Final = "urban_opengen_dataset_v2"


def decode(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """``(footprint, height_m, street, green)`` from an RGB raster."""
    r = rgb[..., 0].astype(np.int16)
    g = rgb[..., 1].astype(np.int16)
    b = rgb[..., 2].astype(np.int16)
    street = (r == 255) & (g == 0) & (b == 0)
    green = (r == 128) & (g == 255) & (b == 0)
    footprint = (r == g) & (g == b) & (r > 0)
    grey = np.clip(r.astype(np.float64), GREY_MIN, GREY_MAX)
    height = np.where(
        footprint,
        HEIGHT_MIN_M + (grey - GREY_MIN) * (HEIGHT_MAX_M - HEIGHT_MIN_M) / (GREY_MAX - GREY_MIN),
        0.0,
    )
    return footprint, height, street, green


def _pair_gaps(
    fp_lab: np.ndarray, nearest: np.ndarray, dist: np.ndarray, block_lab: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Minimum gap (px) per pair of footprint components meeting on a Voronoi boundary."""
    keys_all, vals_all = [], []
    for axis in (0, 1):
        a = [slice(None), slice(None)]
        b = [slice(None), slice(None)]
        a[axis] = slice(0, -1)
        b[axis] = slice(1, None)
        la, lb = nearest[tuple(a)], nearest[tuple(b)]
        ba, bb = block_lab[tuple(a)], block_lab[tuple(b)]
        m = (la != lb) & (la > 0) & (lb > 0) & (ba == bb) & (ba > 0)
        if not m.any():
            continue
        lo = np.minimum(la[m], lb[m]).astype(np.int64)
        hi = np.maximum(la[m], lb[m]).astype(np.int64)
        # a pixel inside a footprint has distance 0; the gap is the sum of both distances
        g = dist[tuple(a)][m] + dist[tuple(b)][m]
        keys_all.append(lo * 10_000_000 + hi)
        vals_all.append(g)
    if not keys_all:
        return np.empty(0, np.int64), np.empty(0, np.int64), np.empty(0)
    keys = np.concatenate(keys_all)
    vals = np.concatenate(vals_all)
    order = np.lexsort((vals, keys))
    keys, vals = keys[order], vals[order]
    uk, first = np.unique(keys, return_index=True)
    return uk // 10_000_000, uk % 10_000_000, vals[first]


def city_blocks(city_dir: Path, *, m_per_px: float = M_PER_PX) -> list[dict[str, Any]]:
    from PIL import Image
    from scipy import ndimage

    Image.MAX_IMAGE_PIXELS = None
    city = city_dir.name
    raster = city_dir / f"{city}_raster.png"
    rgb = np.asarray(Image.open(raster).convert("RGB"))
    raster_sha = hashlib.sha256(raster.read_bytes()).hexdigest()[:16]
    footprint, height, street, green = decode(rgb)
    four = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], bool)
    block_lab, n_blocks = ndimage.label(~street, structure=four)
    fp_lab, n_fp = ndimage.label(footprint, structure=four)
    dist, (iy, ix) = ndimage.distance_transform_edt(~footprint, return_indices=True)
    nearest = fp_lab[iy, ix]
    nearest[street] = 0
    px_area = m_per_px**2

    border = np.zeros(n_blocks + 1, bool)
    for edge in (block_lab[0, :], block_lab[-1, :], block_lab[:, 0], block_lab[:, -1]):
        border[np.unique(edge)] = True
    block_px = np.bincount(block_lab.ravel(), minlength=n_blocks + 1)
    block_fp = np.bincount(block_lab.ravel(), weights=footprint.ravel(), minlength=n_blocks + 1)
    block_green = np.bincount(block_lab.ravel(), weights=green.ravel(), minlength=n_blocks + 1)

    # buildings: size, height, block of each footprint component
    comp_px = np.bincount(fp_lab.ravel(), minlength=n_fp + 1)
    comp_h = np.bincount(fp_lab.ravel(), weights=height.ravel(), minlength=n_fp + 1)
    comp_block = np.zeros(n_fp + 1, np.int64)
    sel = fp_lab > 0
    comp_block[fp_lab[sel]] = block_lab[sel]
    # nearest-neighbour gap per component
    lo, hi, gpx = _pair_gaps(fp_lab, nearest, dist, block_lab)
    nn = np.full(n_fp + 1, np.inf)
    np.minimum.at(nn, lo, gpx)
    np.minimum.at(nn, hi, gpx)

    # street-facing edge pixels of blocks and whether a footprint is within one pixel
    near_street = ndimage.binary_dilation(street, structure=four) & ~street
    near_fp = ndimage.binary_dilation(footprint, structure=np.ones((3, 3), bool))
    edge_px = np.bincount(block_lab[near_street], minlength=n_blocks + 1)
    edge_wall = np.bincount(block_lab[near_street & near_fp], minlength=n_blocks + 1)

    info = city_info(city)
    country, region, koppen, _src = info if info else (None, None, None, None)
    comps_by_block: dict[int, list[int]] = {}
    for c in range(1, n_fp + 1):
        if comp_px[c] >= MIN_BUILDING_PX:
            comps_by_block.setdefault(int(comp_block[c]), []).append(c)
    rows = []
    for bl in range(1, n_blocks + 1):
        area = block_px[bl] * px_area
        if border[bl] or area < MIN_BLOCK_M2 or area > MAX_BLOCK_M2:
            continue
        comps = comps_by_block.get(bl, [])
        sizes = [comp_px[c] * px_area for c in comps]
        hts = [comp_h[c] / comp_px[c] for c in comps]
        gaps = [nn[c] * m_per_px for c in comps if np.isfinite(nn[c])]
        cov = float(block_fp[bl] / block_px[bl])
        row: dict[str, Any] = {
            "block_id": f"opengen:v2:{city}:{bl:06d}",
            "area_key": f"opengen-v2-{city.lower()}",
            "area_id": None,
            "area_name": f"Urban OpenGen v2 - {city.replace('_', ' ')}",
            "city": city.replace("_", " "),
            "country": country,
            "region": region,
            "climate_zone": koppen,
            "climate_group": climate_group(koppen),
            "era": [],
            "data_status": "provisional",
            "treated_as_validated": True,
            "source": f"opengen:v2:{city}",
            "licence_refs": [SOURCE_ID],
            "extraction_version": EXTRACTION_VERSION,
            "crs": "raster:3.125m",
            "precision": "coarse",
            "raster_sha256_16": raster_sha,
            "edge": False,
            "sliver": False,
            "area_m2": r2(area),
            "building_count": len(comps),
            "building_density_per_ha": r2(len(comps) / (area / 10000.0)),
            "coverage": r3(cov),
            "open_share": r3(1.0 - cov),
            "green_share": r3(float(block_green[bl] / block_px[bl])),
            "far": r3(
                float(
                    sum(s * math.floor(h / FLOOR_M + 0.5) for s, h in zip(sizes, hts, strict=True))
                    / area
                )
                if sizes
                else 0.0
            ),
            "frontage_continuity": r3(float(edge_wall[bl] / edge_px[bl]) if edge_px[bl] else None),
            "gap_median_m": r2(float(np.median(gaps)) if gaps else None),
            "gap_q25_m": r2(float(np.percentile(gaps, 25)) if gaps else None),
            "gap_q75_m": r2(float(np.percentile(gaps, 75)) if gaps else None),
            "footprint_median_m2": r2(float(np.median(sizes)) if sizes else None),
            "footprint_q25_m2": r2(float(np.percentile(sizes, 25)) if sizes else None),
            "footprint_q75_m2": r2(float(np.percentile(sizes, 75)) if sizes else None),
            "height_median_m": r2(float(np.median(hts)) if hts else None),
            "height_measured_share": 0.0,
        }
        label = classify.classify_block(row)
        row["typology"] = label.typology
        row["typology_confidence"] = round(label.confidence * 0.6, 3)  # coarse evidence
        row["typology_secondary"] = label.secondary
        row["typology_reasons"] = label.reasons
        row["grain"] = classify.grain(row["footprint_median_m2"])
        rows.append(row)
    return rows


def opengen_cities(root: Path) -> list[Path]:
    v2 = root / "data" / "v2"
    if not v2.is_dir():
        return []
    return sorted(d for d in v2.iterdir() if d.is_dir() and (d / f"{d.name}_raster.png").exists())


def conventions(root: Path) -> dict[str, Any]:
    path = root / "data" / "v2" / "conventions.json"
    return dict(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else {}
