"""Sentinel-2 L2A greenery and permeability stage (T060). Derived measurements only.

Access: official API — the open STAC catalogue Earth Search v1 (Element 84), collection
``sentinel-2-l2a``; bands are public Cloud-Optimised GeoTIFFs on AWS, read with HTTP range requests
for the ~55 x 55 pixels (10 m) of one cell. No image, band or pixel values are stored: only the
cell statistics below, plus the scene id for provenance (``derived_only=True``).

Scene choice (deterministic): scenes intersecting the cell within the 12 months before ``as_of``
with scene cloud cover below ``max_cloud_pct``, ordered by (cloud cover, newest first, id). The
first scene whose Scene Classification (SCL) shows at least ``min_clear_share`` clear pixels over
the cell is used. Results are cached per ``as_of`` month.

Measurements (reflectance = DN x scale + offset from STAC ``raster:bands``):
- ``ndvi_mean``; ``green_share`` = share of clear area with NDVI ≥ 0.3; ``dense_green_share`` ≥ 0.6
- ``water_share`` (SCL class 6)
- ``impervious_proxy_share`` = NDBI > 0 and NDVI < 0.2 and not water — a *proxy* for sealed or bare
  surfaces at 10-20 m, flagged as estimated (bare soil in dry seasons also counts)
- ``clear_share`` (SCL 4, 5, 6, 7, 11), scene date (season matters in monsoon climates)

Licence: Copernicus Sentinel data terms (free, full and open). Attribution: "Contains modified
Copernicus Sentinel data <year>".
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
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
    write_json,
)
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult

STAC_URL = "https://earth-search.aws.element84.com/v1"
COLLECTION = "sentinel-2-l2a"
PAYLOAD_VERSION = "1"
CLEAR_SCL = (4, 5, 6, 7, 11)
GREEN_NDVI = 0.3
DENSE_NDVI = 0.6


def search_body(cell: Cell, as_of: date, max_cloud_pct: float, limit: int = 10) -> dict[str, Any]:
    start = as_of - timedelta(days=365)
    return {
        "collections": [COLLECTION],
        "bbox": list(cell.bbox),
        "datetime": f"{start.isoformat()}T00:00:00Z/{as_of.isoformat()}T23:59:59Z",
        "query": {"eo:cloud_cover": {"lt": max_cloud_pct}},
        "sortby": [{"field": "properties.eo:cloud_cover", "direction": "asc"}],
        "limit": limit,
    }


def order_scenes(features: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def key(f: dict[str, Any]) -> tuple[float, float, str]:
        p = f.get("properties", {})
        ts = datetime.fromisoformat(p["datetime"].replace("Z", "+00:00")).timestamp()
        return (float(p.get("eo:cloud_cover", 100.0)), -ts, f["id"])

    return sorted(features, key=key)


def band_scale(asset: dict[str, Any]) -> tuple[float, float]:
    bands = asset.get("raster:bands") or [{}]
    return float(bands[0].get("scale", 1e-4)), float(bands[0].get("offset", 0.0))


def green_metrics(red: Any, nir: Any, swir: Any, scl: Any, weights: Any) -> dict[str, Any]:
    """Area-weighted greenery / water / impervious-proxy shares (inputs are reflectance arrays)."""
    import numpy as np

    with np.errstate(invalid="ignore", divide="ignore"):
        ndvi = (nir - red) / (nir + red)
        ndbi = (swir - nir) / (swir + nir)
    inside = weights > 0
    clear = inside & np.isin(scl, CLEAR_SCL) & ~np.isnan(ndvi)
    total = float(weights[inside].sum())
    w_clear = float(weights[clear].sum())
    if total <= 0 or w_clear <= 0:
        return {"clear_share": 0.0}

    def share(mask: Any) -> float | None:
        return rnd(float(weights[clear & mask].sum()) / w_clear, 4)

    water = scl == 6
    return {
        "clear_share": rnd(w_clear / total, 4),
        "ndvi_mean": rnd(float((ndvi[clear] * weights[clear]).sum()) / w_clear, 4),
        "green_share": share(ndvi >= GREEN_NDVI),
        "dense_green_share": share(ndvi >= DENSE_NDVI),
        "water_share": share(water),
        "impervious_proxy_share": share((ndbi > 0) & (ndvi < 0.2) & ~water),
        "pixel_size_m": 10,
    }


def items_from_payload(payload: dict[str, Any]) -> list[StageItem]:
    m = payload.get("metrics") or {}
    if not payload.get("scene") or m.get("green_share") is None:
        return []
    attrs = dict(m)
    attrs.update(
        {
            "scene_id": payload["scene"]["id"],
            "scene_date": payload["scene"]["date"],
            "scene_cloud_cover_pct": payload["scene"]["cloud_cover"],
            "impervious_estimated": True,
            "derived_only": True,
        }
    )
    return [
        StageItem(
            external_ref=f"sentinel2:{payload['cell']}",
            geometry=None,
            attributes=attrs,
            estimation={
                "method": "Sentinel-2 L2A NDVI/NDBI thresholds (NDVI≥0.3 green; NDBI>0 & "
                "NDVI<0.2 impervious proxy), SCL clear-pixel mask, 10 m",
                "inputs": {"scene": payload["scene"]["id"]},
                "confidence": m.get("clear_share"),
            },
        )
    ]


class Sentinel2GreenStage(Stage):
    source_id = "sentinel2"
    layer = "greenery"
    speed = "heavy"
    licence = "Copernicus Sentinel data terms (free, full and open access)"
    terms_url = "https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice"
    attribution = "Contains modified Copernicus Sentinel data {year}"
    access_mode = "official_api"
    derived_only = True
    rate_limit = RateLimit(requests_per_minute=30)

    def __init__(
        self,
        *,
        stac_url: str = STAC_URL,
        as_of: date | None = None,
        max_cloud_pct: float = 20.0,
        min_clear_share: float = 0.9,
        max_scenes: int = 4,
        http: PoliteHttp | None = None,
    ) -> None:
        self.stac_url = stac_url.rstrip("/")
        self.as_of = as_of or datetime.now(UTC).date()
        self.max_cloud_pct = max_cloud_pct
        self.min_clear_share = min_clear_share
        self.max_scenes = max_scenes
        self.http = http or PoliteHttp(self.source_id, self.rate_limit)

    def source_version(self) -> str:
        return f"earth-search-v1/{COLLECTION}/as-of-{self.as_of:%Y-%m}"

    def _measure(self, cell: Cell, feature: dict[str, Any]) -> dict[str, Any]:
        assets = feature["assets"]
        reads: dict[str, WindowRead] = {}
        self.http.wait_turn()
        red = read_cell_window(gdal_path(assets["red"]["href"]), cell)
        if red is None:
            return {"clear_share": 0.0}
        for name in ("nir", "swir16", "scl"):
            self.http.wait_turn()
            read = read_cell_window(gdal_path(assets[name]["href"]), cell, like=red)
            if read is None:
                return {"clear_share": 0.0}
            reads[name] = read

        def refl(name: str, read: WindowRead) -> Any:
            scale, offset = band_scale(assets[name])
            return read.data * scale + offset

        import numpy as np

        scl = np.nan_to_num(reads["scl"].data, nan=0).astype(int)
        return green_metrics(
            refl("red", red),
            refl("nir", reads["nir"]),
            refl("swir16", reads["swir16"]),
            scl,
            red.weights,
        )

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        path = cell_dir(cache_dir, self.source_id, cell) / (
            f"payload-v{PAYLOAD_VERSION}-{self.as_of:%Y-%m}.json"
        )
        if path.exists() and not refresh:
            payload = read_json(path)
        else:
            found = self.http.post_json(
                f"{self.stac_url}/search", search_body(cell, self.as_of, self.max_cloud_pct)
            )
            scenes = order_scenes(found.get("features", []))[: self.max_scenes]
            chosen: dict[str, Any] | None = None
            metrics: dict[str, Any] = {}
            tried = []
            for feature in scenes:
                m = self._measure(cell, feature)
                tried.append({"id": feature["id"], "clear_share": m.get("clear_share")})
                if (m.get("clear_share") or 0) >= self.min_clear_share:
                    p = feature["properties"]
                    chosen = {
                        "id": feature["id"],
                        "date": p["datetime"][:10],
                        "cloud_cover": rnd(p.get("eo:cloud_cover"), 3),
                    }
                    metrics = m
                    break
            payload = {
                "payload_version": PAYLOAD_VERSION,
                "cell": cell.key,
                "as_of_month": f"{self.as_of:%Y-%m}",
                "scene": chosen,
                "metrics": metrics,
                "scenes_tried": tried,
                "max_cloud_pct": self.max_cloud_pct,
            }
            write_json(path, payload)
        items = items_from_payload(payload)
        missing = not items
        scene = payload.get("scene")
        m = payload.get("metrics") or {}
        msg = (
            "No sufficiently clear Sentinel-2 scene over this cell in the last 12 months."
            if missing
            else f"Green cover {round(100 * m['green_share'])} %, impervious proxy "
            f"{round(100 * m['impervious_proxy_share'])} % (scene {scene['date']})."
        )
        result = build_result(
            self,
            cell,
            payload=payload,
            payload_path=path,
            cache_dir=cache_dir,
            items=items,
            source_version=(
                f"earth-search-v1/{COLLECTION}/{scene['id']}" if scene else self.source_version()
            ),
            missing=missing,
            message=msg,
        )
        year = scene["date"][:4] if scene else str(self.as_of.year)
        result.attribution = self.attribution.format(year=year)
        return result
