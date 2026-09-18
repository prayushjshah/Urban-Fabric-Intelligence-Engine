"""Singapore: URA Master Plan 2019 land use and gross plot ratio (``sg_ura_mp19``, layer
``plan_zones``).

The Urban Redevelopment Authority publishes the Master Plan 2019 Land Use layer (approved
18 Nov 2019) on data.gov.sg (dataset ``d_90d86daa5bfaa371668b84fa5f01424f``): indicative land-use
polygons with the land-use description (``LU_DESC``) and gross plot ratio (``GPR``, the maximum
floor-area ratio; text such as ``2.8``, ``EVA`` or ``LND``).

Access: the official data.gov.sg API (``poll-download``) hands out a time-limited link to the
single island-wide GeoJSON (~175 MB); the file cannot be queried by bounding box. It is downloaded
once, reduced to a compact line index (bounding box, whitelisted fields, geometry) in the shared
cache, and deleted; each cell then keeps only the zones intersecting it, clipped to the cell with
their overlap share. The call is made only for cells inside Singapore.

Licence: Singapore Open Data Licence version 1.0 (https://data.gov.sg/open-data-licence, retrieved
2026-09-18): commercial and non-commercial use; attribution notice required ("Contains information
from Master Plan 2019 Land Use layer accessed on <date> from data.gov.sg which is made available
under the terms of the Singapore Open Data Licence version 1.0"); no suggestion of official status
or endorsement.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from shapely.geometry import shape

from pingala_datahub.cells import Cell
from pingala_datahub.stages._heavy_common import SourceUnavailable, clip_to_cell, shared_dir
from pingala_datahub.stages._official_common import (
    Coverage,
    OfficialStage,
    clean_geometry,
    compact,
    geojson_of,
    num,
    rnd,
)
from pingala_datahub.stages.base import RateLimit, StageItem

SINGAPORE = Coverage("Singapore", ((103.59, 1.15, 104.1, 1.48),))
DATASET_ID = "d_90d86daa5bfaa371668b84fa5f01424f"
API_URL = "https://api-open.data.gov.sg/v1/public/api/datasets/{id}/{action}"
KEEP = ("OBJECTID", "LU_DESC", "GPR", "INC_CRC")
INDEX_VERSION = "1"
MIN_SHARE = 1e-4  # ignore slivers along cell edges

_INDEX_LOCK = threading.Lock()


def build_index(doc: dict[str, Any], dest: Path) -> int:
    """Compact line index of the island-wide GeoJSON: one JSON line per land-use polygon."""
    lines = []
    for feat in doc.get("features") or []:
        props = feat.get("properties") or {}
        geom = clean_geometry(feat.get("geometry"))
        if geom is None:
            continue
        row = {
            "b": [round(v, 6) for v in geom.bounds],
            "p": {k: props.get(k) for k in KEEP if props.get(k) is not None},
            "g": geojson_of(geom),
        }
        lines.append(json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
    lines.sort()
    tmp = dest.with_suffix(".part")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(dest)
    return len(lines)


def zones_in_cell(index_lines: Any, cell: Cell) -> list[dict[str, Any]]:
    x0, y0, x1, y1 = cell.bbox
    out: dict[str, dict[str, Any]] = {}
    for line in index_lines:
        if not line.strip():
            continue
        row = json.loads(line)
        bx0, by0, bx1, by1 = row["b"]
        if bx0 >= x1 or bx1 <= x0 or by0 >= y1 or by1 <= y0:
            continue
        clipped, share = clip_to_cell(shape(row["g"]), cell)
        if clipped is None or share < MIN_SHARE:
            continue
        props = row["p"]
        key = str(props.get("INC_CRC") or props.get("OBJECTID"))
        ref = f"ura_mp19:{key}"
        out[ref] = {
            "ref": ref,
            "geometry": clipped,
            "cell_share": rnd(share, 4),
            "properties": props,
        }
    return [out[k] for k in sorted(out)]


def items_from(payload: dict[str, Any]) -> list[StageItem]:
    items = []
    for feat in payload.get("features", []):
        p = feat["properties"]
        use = str(p.get("LU_DESC") or "").strip()
        if not use:
            continue
        gpr_text = str(p.get("GPR") or "").strip() or None
        attrs = compact(
            {
                "plan_name": "URA Master Plan 2019",
                "zone_code": use,
                "zone_name": use.title(),
                "gpr": gpr_text,
                "gpr_value": rnd(num(gpr_text), 2),
                "cell_share": feat.get("cell_share"),
                "status": "sanctioned",
                "ura_objectid": p.get("OBJECTID"),
            }
        )
        attrs["official"] = True
        items.append(
            StageItem(external_ref=feat["ref"], geometry=feat["geometry"], attributes=attrs)
        )
    return items


class UraMasterPlanStage(OfficialStage):
    source_id = "sg_ura_mp19"
    layer = "plan_zones"
    licence = "Singapore Open Data Licence version 1.0"
    terms_url = "https://data.gov.sg/open-data-licence"
    attribution = (
        "Contains information from Master Plan 2019 Land Use layer (URA) accessed from data.gov.sg "
        "which is made available under the terms of the Singapore Open Data Licence version 1.0 "
        "(https://data.gov.sg/open-data-licence)"
    )
    access_mode = "official_api"
    coverage = SINGAPORE
    dataset = f"data.gov.sg/{DATASET_ID}"
    rate_limit = RateLimit(requests_per_minute=5)
    noun = "land-use zone"

    def __init__(self, *, api_url: str = API_URL, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.api_url = api_url

    def source_version(self) -> str:
        # Master Plan 2019 is a fixed, approved plan: no monthly refresh needed.
        return f"{self.dataset}/MP2019"

    # -- the island-wide file, fetched once --------------------------------------------------
    def _index_path(self, cache_dir: str) -> Path:
        return shared_dir(cache_dir, self.source_id) / f"index-v{INDEX_VERSION}.jsonl"

    def _download_url(self) -> str:
        url = self.api_url.format(id=DATASET_ID, action="poll-download")
        doc = self.http.get_json(url)
        link = ((doc or {}).get("data") or {}).get("url")
        if not link:
            self.http.get_json(self.api_url.format(id=DATASET_ID, action="initiate-download"))
            doc = self.http.get_json(url)
            link = ((doc or {}).get("data") or {}).get("url")
        if not link:
            raise SourceUnavailable(f"{self.source_id}: data.gov.sg gave no download link")
        return str(link)

    def ensure_index(self, cache_dir: str, refresh: bool = False) -> Path:
        index = self._index_path(cache_dir)
        with _INDEX_LOCK:
            if index.exists() and not refresh:
                return index
            raw = index.with_name("master-plan-2019-land-use.geojson")
            if not self.http.download(self._download_url(), raw):
                raise SourceUnavailable(f"{self.source_id}: the land-use file was not found")
            try:
                doc = json.loads(raw.read_bytes())
                build_index(doc, index)
            finally:
                raw.unlink(missing_ok=True)  # only the compact index is kept
        return index

    def prefetch(self, cells: list[Cell], *, cache_dir: str, refresh: bool = False) -> None:
        if any(self.applies_to(c) for c in cells):
            self.ensure_index(cache_dir, refresh)

    def fetch(self, cell: Cell, cache_dir: str, refresh: bool) -> dict[str, Any]:
        index = self.ensure_index(cache_dir, refresh=False)
        with index.open(encoding="utf-8") as fh:
            features = zones_in_cell(fh, cell)
        return {"truncated": False, "features": features}

    def items(self, payload: dict[str, Any]) -> list[StageItem]:
        return items_from(payload)

    def summary(self, items: list[StageItem]) -> str:
        uses = sorted({str(i.attributes.get("zone_name")) for i in items})
        shown = ", ".join(uses[:5]) + (" ..." if len(uses) > 5 else "")
        return f"{len(items)} Master Plan 2019 land-use zones ({shown})."
