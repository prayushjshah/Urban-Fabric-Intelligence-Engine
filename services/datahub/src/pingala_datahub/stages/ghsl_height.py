"""GHSL built-up height stage (T058): GHS-BUILT-H R2023A, epoch 2018, 100 m, Mollweide.

Access: bulk download from the JRC open-data FTP mirror over HTTPS. The 100 m product is published
as 1000 km x 1000 km zipped GeoTIFF tiles (``..._R<row>_C<col>.zip``). The server supports HTTP
range requests, so GDAL reads the few pixels covering a cell directly inside the remote zip
(``/vsizip/vsicurl/...``) — typically well under 1 MB transferred, no tile download.

Two layers are read: **ANBH** (average net building height, m) and **AGBH** (average gross building
height, m). Both are modelled estimates (Sentinel-2 + DEM composites), so every value is flagged
as estimated with its method. Items: one cell summary (``ghsl_built_h:<cell>``) plus one item per
100 m pixel overlapping the cell with its overlap weight, so validators can see the spread.

Licence: CC BY 4.0 — stated in the dataset's ``copyright.txt`` ("(c) European Union, 1995-2026 ...
licensed under the Creative Commons Attribution 4.0 International (CC BY 4.0) licence").
"""

from __future__ import annotations

import math
from typing import Any

from pingala_datahub.cells import Cell
from pingala_datahub.stages._heavy_common import (
    PoliteHttp,
    WindowRead,
    build_result,
    cell_dir,
    gdal_path,
    read_cell_window,
    read_json,
    rnd,
    target_exists,
    write_json,
)
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult

GHSL_BASE = "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL"
HEIGHT_PRODUCTS = {
    "anbh": "GHS_BUILT_H_ANBH_E2018_GLOBE_R2023A_54009_100",
    "agbh": "GHS_BUILT_H_AGBH_E2018_GLOBE_R2023A_54009_100",
}
HEIGHT_URL = (
    GHSL_BASE + "/GHS_BUILT_H_GLOBE_R2023A/{product}/V1-0/tiles/{product}_V1_0_R{row}_C{col}.zip"
)
PAYLOAD_VERSION = "1"

# GHSL 54009 tiling schema: 1000 km tiles from the Mollweide world extent's upper-left corner.
MOLLWEIDE_X0 = -18_041_000.0
MOLLWEIDE_Y0 = 9_000_000.0
TILE_M = 1_000_000.0


# ----------------------------------------------------------------------------------------- pure


def ghsl_tile(x: float, y: float) -> tuple[int, int]:
    """(row, col), 1-based, of the GHSL Mollweide tile containing projected point (x, y)."""
    col = math.floor((x - MOLLWEIDE_X0) / TILE_M) + 1
    row = math.floor((MOLLWEIDE_Y0 - y) / TILE_M) + 1
    return row, col


def cell_ghsl_tiles(cell: Cell) -> list[tuple[int, int]]:
    from pyproj import Transformer

    tr = Transformer.from_crs("EPSG:4326", "ESRI:54009", always_xy=True)
    x0, y0, x1, y1 = cell.bbox
    xs, ys = tr.transform([x0, x1, x0, x1], [y0, y0, y1, y1])
    return sorted({ghsl_tile(x, y) for x, y in zip(xs, ys, strict=True)})


def merge_reads(reads: list[WindowRead]) -> WindowRead | None:
    """Combine reads of the same grid from adjacent tiles (first valid pixel wins)."""
    import numpy as np

    reads = [r for r in reads if r is not None]
    if not reads:
        return None
    base = reads[0]
    data = base.data.copy()
    for other in reads[1:]:
        if other.data.shape == data.shape:
            data = np.where(np.isnan(data), other.data, data)
    return WindowRead(
        data=data, weights=base.weights, crs=base.crs, res=base.res, transform=base.transform
    )


def pixel_records(reads: dict[str, WindowRead]) -> list[dict[str, Any]]:
    """Per-pixel values (pixel centre in WGS84) for pixels overlapping the cell."""
    from pyproj import Transformer

    first = next(iter(reads.values()))
    tr = Transformer.from_crs(first.crs, "EPSG:4326", always_xy=True)
    rows, cols = first.data.shape
    out = []
    for r in range(rows):
        for c in range(cols):
            w = float(first.weights[r, c])
            if w <= 0:
                continue
            corners = [
                first.transform @ xy
                for xy in ((c, r), (c + 1, r), (c + 1, r + 1), (c, r + 1), (c, r))
            ]
            lons, lats = tr.transform([p[0] for p in corners], [p[1] for p in corners])
            ring = [[rnd(a, 7), rnd(b, 7)] for a, b in zip(lons, lats, strict=True)]
            rec: dict[str, Any] = {"row": r, "col": c, "ring": ring, "weight": rnd(w, 4)}
            for name, read in reads.items():
                rec[name] = rnd(read.data[r, c], 3)
            out.append(rec)
    return out


def summarise_heights(pixels: list[dict[str, Any]], names: list[str]) -> dict[str, Any]:
    summary: dict[str, Any] = {"pixel_count": len(pixels)}
    total_w = sum(p["weight"] for p in pixels)
    for name in names:
        vals = [(p[name], p["weight"]) for p in pixels if p.get(name) is not None]
        built = [(v, w) for v, w in vals if v > 0]
        valid_w = sum(w for _, w in vals)
        built_w = sum(w for _, w in built)
        summary[f"{name}_valid_share"] = rnd(valid_w / total_w, 4) if total_w else 0.0
        summary[f"{name}_built_share"] = rnd(built_w / valid_w, 4) if valid_w else None
        summary[f"{name}_mean_m"] = (
            rnd(sum(v * w for v, w in vals) / valid_w, 2) if valid_w else None
        )
        summary[f"{name}_mean_built_m"] = (
            rnd(sum(v * w for v, w in built) / built_w, 2) if built_w else None
        )
        summary[f"{name}_max_m"] = rnd(max(v for v, _ in vals), 2) if vals else None
    return summary


def items_from_payload(payload: dict[str, Any]) -> list[StageItem]:
    if not payload.get("pixels"):
        return []
    estimation = {
        "method": "GHS-BUILT-H R2023A (JRC; Sentinel-2/DEM composite, 100 m, epoch 2018)",
        "inputs": {"tiles": payload["tiles"]},
        "confidence": None,
    }
    cell_key = payload["cell"]
    summary = dict(payload["summary"])
    summary["height_estimated"] = True
    items = [
        StageItem(
            external_ref=f"ghsl_built_h:{cell_key}",
            geometry=None,
            attributes=summary,
            estimation=estimation,
        )
    ]
    for p in payload["pixels"]:
        attrs = {
            "anbh_m": p.get("anbh"),
            "agbh_m": p.get("agbh"),
            "cell_overlap": p["weight"],
            "height_estimated": True,
        }
        geom = {"type": "Polygon", "coordinates": [p["ring"]]}
        items.append(
            StageItem(
                external_ref=f"ghsl_built_h:{cell_key}:px{p['row']}_{p['col']}",
                geometry=geom,
                attributes=attrs,
                estimation=estimation,
            )
        )
    return items


# -------------------------------------------------------------------------------------------- stage


class GhslHeightStage(Stage):
    source_id = "ghsl"
    layer = "heights"
    speed = "heavy"
    licence = "CC BY 4.0 (European Commission JRC, GHSL open data)"
    terms_url = "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_BUILT_H_GLOBE_R2023A/copyright.txt"
    attribution = (
        "European Commission, Joint Research Centre (JRC): GHS-BUILT-H R2023A "
        "(Pesaresi & Politis 2023), CC BY 4.0"
    )
    access_mode = "bulk_download"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=30)

    def __init__(self, *, url_template: str = HEIGHT_URL, http: PoliteHttp | None = None) -> None:
        self.url_template = url_template
        self.http = http or PoliteHttp(self.source_id, self.rate_limit)

    def source_version(self) -> str:
        return "GHS-BUILT-H R2023A E2018 V1-0"

    def _read_product(
        self, cell: Cell, name: str, product: str
    ) -> tuple[WindowRead | None, list[str]]:
        reads, used = [], []
        for row, col in cell_ghsl_tiles(cell):
            target = self.url_template.format(product=product, row=row, col=col)
            if not target_exists(self.http, target):
                continue
            inner = f"{product}_V1_0_R{row}_C{col}.tif" if target.endswith(".zip") else None
            self.http.wait_turn()
            read = read_cell_window(gdal_path(target, inner), cell)
            if read is not None:
                reads.append(read)
                used.append(f"R{row}_C{col}")
        return merge_reads(reads), used

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        path = cell_dir(cache_dir, self.source_id, cell) / f"payload-v{PAYLOAD_VERSION}.json"
        if path.exists() and not refresh:
            payload = read_json(path)
        else:
            reads: dict[str, WindowRead] = {}
            tiles: set[str] = set()
            for name, product in HEIGHT_PRODUCTS.items():
                read, used = self._read_product(cell, name, product)
                tiles.update(used)
                if read is not None:
                    reads[name] = read
            pixels = pixel_records(reads) if reads else []
            if pixels and all(all(p.get(n) is None for n in reads) for p in pixels):
                pixels = []
            payload = {
                "payload_version": PAYLOAD_VERSION,
                "cell": cell.key,
                "release": self.source_version(),
                "tiles": sorted(tiles),
                "pixels": pixels,
                "summary": summarise_heights(pixels, sorted(reads)) if pixels else {},
            }
            write_json(path, payload)
        items = items_from_payload(payload)
        missing = not items
        s = payload.get("summary", {})
        msg = (
            "GHSL has no built-height data for this cell."
            if missing
            else "Estimated average net building height "
            f"{s.get('anbh_mean_built_m')} m where built "
            f"(100 m grid, 2018)."
        )
        return build_result(
            self,
            cell,
            payload=payload,
            payload_path=path,
            cache_dir=cache_dir,
            items=items,
            source_version=self.source_version(),
            missing=missing,
            message=msg,
        )
