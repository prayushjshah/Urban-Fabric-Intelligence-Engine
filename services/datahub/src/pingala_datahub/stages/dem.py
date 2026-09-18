"""Copernicus DEM GLO-30 terrain stage (T059).

Access: bulk download (public Cloud-Optimised GeoTIFFs in the AWS Open Data bucket
``copernicus-dem-30m``, maintained by Sinergise). Each 1° x 1° tile is a COG, so only the few
30 m pixels around a cell are fetched with HTTP range requests. Our 0.005° grid is aligned to whole
degrees, so a cell always lies inside exactly one tile. Ocean tiles and a few withheld countries'
tiles are not published: that is reported as missing, never filled with zeros.

Output: one cell summary item (elevation min/mean/max, slope mean/p90/max, share of area steeper
than 5 % and 15 %) plus the per-pixel samples in the payload. Slope is computed with central
differences on a one-pixel margin; horizontal spacing uses the local metres-per-degree.

Note: GLO-30 is a **surface** model (includes buildings and trees), so elevation in dense areas is
above bare ground; the summary states this.

Licence: "Copernicus DEM — GLO-30 Public" available free of charge under the Copernicus DEM licence
(ESA/Copernicus). Required notice: "© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH
2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved".
"""

from __future__ import annotations

import math
from typing import Any

from pingala_datahub.cells import Cell
from pingala_datahub.stages._heavy_common import (
    PoliteHttp,
    build_result,
    cell_dir,
    gdal_path,
    metres_per_degree,
    read_cell_window,
    read_json,
    rnd,
    target_exists,
    write_json,
)
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult

DEM_URL = "https://copernicus-dem-30m.s3.amazonaws.com/{name}/{name}.tif"
PAYLOAD_VERSION = "1"


def tile_name(cell: Cell) -> str:
    """Copernicus DEM tile id for the 1° tile holding the cell (grid is degree-aligned)."""
    x0, y0, x1, y1 = cell.bbox
    lat = math.floor((y0 + y1) / 2)
    lon = math.floor((x0 + x1) / 2)
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"Copernicus_DSM_COG_10_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00_DEM"


def terrain_summary(
    elev: Any, weights: Any, res_deg: tuple[float, float], lat: float
) -> dict[str, Any]:
    """Elevation and slope statistics over the cell (weights = pixel overlap with the cell)."""
    import numpy as np

    mx, my = metres_per_degree(lat)
    dx, dy = abs(res_deg[0]) * mx, abs(res_deg[1]) * my
    grad_y, grad_x = np.gradient(elev, dy, dx)
    slope_pct = np.hypot(grad_x, grad_y) * 100.0
    inside = (weights > 0) & ~np.isnan(elev)
    if not inside.any():
        return {}
    w = weights[inside]
    e = elev[inside]
    s = slope_pct[inside]
    s_valid = ~np.isnan(s)
    ws, sv = w[s_valid], s[s_valid]
    order = np.argsort(sv)
    cum = np.cumsum(ws[order]) / ws.sum() if ws.size else np.array([])
    p90 = float(sv[order][np.searchsorted(cum, 0.9)]) if ws.size else None
    return {
        "elevation_min_m": rnd(e.min(), 1),
        "elevation_mean_m": rnd((e * w).sum() / w.sum(), 1),
        "elevation_max_m": rnd(e.max(), 1),
        "relief_m": rnd(e.max() - e.min(), 1),
        "slope_mean_pct": rnd((sv * ws).sum() / ws.sum(), 2) if ws.size else None,
        "slope_mean_deg": rnd(math.degrees(math.atan((sv * ws).sum() / ws.sum() / 100)), 2)
        if ws.size
        else None,
        "slope_p90_pct": rnd(p90, 2),
        "slope_max_pct": rnd(sv.max(), 2) if ws.size else None,
        "share_steeper_than_5pct": rnd(ws[sv > 5].sum() / ws.sum(), 4) if ws.size else None,
        "share_steeper_than_15pct": rnd(ws[sv > 15].sum() / ws.sum(), 4) if ws.size else None,
        "pixel_spacing_m": [rnd(dx, 2), rnd(dy, 2)],
        "surface_model": True,
    }


def items_from_payload(payload: dict[str, Any]) -> list[StageItem]:
    if not payload.get("summary"):
        return []
    return [
        StageItem(
            external_ref=f"copernicus_dem:{payload['cell']}",
            geometry=None,
            attributes=dict(payload["summary"]),
            estimation={
                "method": "Copernicus DEM GLO-30 (DSM, 30 m); slope by central differences",
                "inputs": {"tile": payload["tile"]},
                "confidence": None,
            },
        )
    ]


class CopernicusDemStage(Stage):
    source_id = "copernicus_dem"
    layer = "terrain"
    speed = "heavy"
    licence = (
        "Copernicus DEM GLO-30 Public licence (free of charge; ESA/Copernicus terms) — "
        "VERIFY at legal review"
    )
    terms_url = (
        "https://dataspace.copernicus.eu/explore-data/data-collections/"
        "copernicus-contributing-missions/collections-description/COP-DEM"
    )
    attribution = (
        "© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided "
        "under COPERNICUS by the European Union and ESA; all rights reserved"
    )
    access_mode = "bulk_download"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=60)

    def __init__(self, *, url_template: str = DEM_URL, http: PoliteHttp | None = None) -> None:
        self.url_template = url_template
        self.http = http or PoliteHttp(self.source_id, self.rate_limit)

    def source_version(self) -> str:
        return "COP-DEM GLO-30 Public (2021 release, AWS copernicus-dem-30m)"

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        path = cell_dir(cache_dir, self.source_id, cell) / f"payload-v{PAYLOAD_VERSION}.json"
        if path.exists() and not refresh:
            payload = read_json(path)
        else:
            name = tile_name(cell)
            target = self.url_template.format(name=name)
            summary: dict[str, Any] = {}
            samples: list[list[float | None]] = []
            if target_exists(self.http, target):
                self.http.wait_turn()
                read = read_cell_window(gdal_path(target), cell, margin_px=1)
                if read is not None:
                    lat = (cell.bbox[1] + cell.bbox[3]) / 2
                    summary = terrain_summary(read.data, read.weights, read.res, lat)
                    samples = [[rnd(v, 2) for v in row] for row in read.data.tolist()]
            payload = {
                "payload_version": PAYLOAD_VERSION,
                "cell": cell.key,
                "tile": name,
                "published": bool(samples),
                "summary": summary,
                "elevation_grid": samples,
            }
            write_json(path, payload)
        items = items_from_payload(payload)
        missing = not items
        s = payload["summary"]
        msg = (
            "No Copernicus DEM tile is published for this cell (ocean or withheld tile)."
            if missing
            else f"Surface elevation {s['elevation_min_m']} to {s['elevation_max_m']} m, "
            f"mean slope {s['slope_mean_pct']} % "
            "(30 m surface model, includes buildings and trees)."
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
