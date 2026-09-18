"""Microsoft Global ML Building Footprints stage (T056).

Access: bulk download. Microsoft publishes a ``dataset-links.csv`` index (Location, QuadKey, Url,
Size, UploadDate); each row points to a gzip file of GeoJSON lines for one Bing-maps quadkey at
zoom 9 (despite the ``.csv.gz`` name). We:

1. cache the index once per release (``_shared/dataset-links.csv``);
2. find the zoom-9 quadkeys covering the cell and download those tile files once (shared across
   neighbouring cells, since a site plus its band touches many cells);
3. keep the footprints whose centroid falls inside the cell (each footprint belongs to exactly one
   cell) and store that filtered subset as the canonical payload.

Licence: the repository states CDLA-Permissive-2.0 (earlier releases were ODbL 1.0). The release
date is recorded as ``source_version``. Heights (``height`` > 0) and ``confidence`` are ML
estimates and are flagged as such.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from pathlib import Path
from typing import Any

from shapely.geometry import shape

from pingala_datahub.cells import Cell
from pingala_datahub.stages._heavy_common import (
    PoliteHttp,
    build_result,
    cell_dir,
    local_or_http_lines,
    read_json,
    rnd,
    round_coords,
    safe_name,
    shared_dir,
    write_json,
)
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult

DATASET_LINKS_URL = (
    "https://minedbuildings.z5.web.core.windows.net/global-buildings/dataset-links.csv"
)
QUADKEY_ZOOM = 9
PAYLOAD_VERSION = "1"


# ----------------------------------------------------------------------------------- pure parsing


def quadkey(lon: float, lat: float, zoom: int = QUADKEY_ZOOM) -> str:
    """Bing Maps quadkey of the tile containing a WGS84 point."""
    lat = max(min(lat, 85.05112878), -85.05112878)
    n = 1 << zoom
    x = min(n - 1, max(0, int((lon + 180.0) / 360.0 * n)))
    s = math.sin(math.radians(lat))
    y = min(n - 1, max(0, int((0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n)))
    digits = []
    for i in range(zoom, 0, -1):
        mask = 1 << (i - 1)
        digits.append(str((1 if x & mask else 0) + (2 if y & mask else 0)))
    return "".join(digits)


def cell_quadkeys(cell: Cell, zoom: int = QUADKEY_ZOOM) -> list[str]:
    x0, y0, x1, y1 = cell.bbox
    return sorted({quadkey(x, y, zoom) for x in (x0, x1 - 1e-9) for y in (y0, y1 - 1e-9)})


def parse_dataset_links(text: str, quadkeys: list[str]) -> list[dict[str, str]]:
    """Rows of the index for the given quadkeys, deterministic order."""
    wanted = set(quadkeys)
    rows = [
        {k: (v or "").strip() for k, v in row.items() if k}
        for row in csv.DictReader(io.StringIO(text))
        if (row.get("QuadKey") or "").strip() in wanted
    ]
    return sorted(rows, key=lambda r: (r["QuadKey"], r.get("Location", ""), r["Url"]))


def release_of(url: str) -> str:
    m = re.search(r"/global-buildings/(\d{4}-\d{2}-\d{2})/", url)
    return m.group(1) if m else "unknown"


def in_cell(lon: float, lat: float, cell: Cell) -> bool:
    x0, y0, x1, y1 = cell.bbox
    return x0 <= lon < x1 and y0 <= lat < y1


def filter_features(lines: Any, cell: Cell) -> list[dict[str, Any]]:
    """Keep GeoJSON-line features whose centroid lies in the cell (half-open bounds)."""
    x0, y0, x1, y1 = cell.bbox
    pad = 0.002  # cheap pre-filter on the first coordinate before building geometry
    out: list[dict[str, Any]] = []
    for raw in lines:
        line = raw.strip() if isinstance(raw, bytes | str) else raw
        if not line:
            continue
        feat = json.loads(line)
        geom = feat.get("geometry") or {}
        coords = geom.get("coordinates")
        try:
            first = coords[0][0] if geom.get("type") == "Polygon" else coords[0][0][0]
        except (TypeError, IndexError, KeyError):
            continue
        if not (x0 - pad <= first[0] <= x1 + pad and y0 - pad <= first[1] <= y1 + pad):
            continue
        c = shape(geom).centroid
        if in_cell(c.x, c.y, cell):
            out.append(
                {
                    "geometry": {"type": geom["type"], "coordinates": round_coords(coords)},
                    "properties": feat.get("properties") or {},
                }
            )
    return out


def feature_ref(qk: str, geometry: dict[str, Any]) -> str:
    digest = hashlib.sha256(json.dumps(geometry, sort_keys=True).encode()).hexdigest()[:16]
    return f"msbuildings:{qk}:{digest}"


def items_from_payload(payload: dict[str, Any]) -> list[StageItem]:
    from pingala_datahub.stages._heavy_common import metres_per_degree

    items: list[StageItem] = []
    for feat in payload.get("features", []):
        geom = feat["geometry"]
        props = feat.get("properties") or {}
        poly = shape(geom)
        mx, my = metres_per_degree(poly.centroid.y)
        attrs: dict[str, Any] = {"area_m2": rnd(poly.area * mx * my, 1)}
        height = props.get("height")
        conf = props.get("confidence")
        estimation: dict[str, Any] = {
            "method": "microsoft-global-ml-building-footprints",
            "inputs": {"release": payload.get("release")},
        }
        if isinstance(height, int | float) and height > 0:
            attrs["height_m"] = rnd(height, 2)
            attrs["height_estimated"] = True
        if isinstance(conf, int | float) and conf >= 0:
            attrs["confidence"] = rnd(conf, 3)
            estimation["confidence"] = rnd(conf, 3)
        attrs["footprint_estimated"] = True
        items.append(
            StageItem(
                external_ref=feat["ref"], geometry=geom, attributes=attrs, estimation=estimation
            )
        )
    return items


# -------------------------------------------------------------------------------------------- stage


class MicrosoftFootprintsStage(Stage):
    source_id = "ms_footprints"
    layer = "buildings"
    speed = "heavy"
    licence = (
        "CDLA-Permissive-2.0 (Microsoft Global ML Building Footprints; earlier releases ODbL 1.0)"
    )
    terms_url = "https://github.com/microsoft/GlobalMLBuildingFootprints"
    attribution = "Microsoft Global ML Building Footprints (CDLA-Permissive-2.0)"
    access_mode = "bulk_download"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=20)

    def __init__(
        self,
        *,
        links_url: str = DATASET_LINKS_URL,
        http: PoliteHttp | None = None,
        keep_tile_files: bool = True,
    ) -> None:
        self.links_url = links_url
        self.http = http or PoliteHttp(self.source_id, self.rate_limit)
        self.keep_tile_files = keep_tile_files
        self._release = "unknown"

    def source_version(self) -> str:
        return f"global-buildings/{self._release}"

    def _links_text(self, cache_dir: str, refresh: bool) -> str:
        path = shared_dir(cache_dir, self.source_id) / "dataset-links.csv"
        if refresh or not path.exists():
            if self.links_url.startswith(("http://", "https://")):
                self.http.download(self.links_url, path)
            else:
                path.write_bytes(Path(self.links_url).read_bytes())
        return path.read_text(encoding="utf-8")

    def _tile_lines(self, url: str, cache_dir: str, refresh: bool) -> Any:
        if not self.keep_tile_files or not url.startswith(("http://", "https://")):
            return local_or_http_lines(self.http, url)
        path = shared_dir(cache_dir, self.source_id) / "tiles" / f"{safe_name(url)}.geojsonl.gz"
        if (refresh or not path.exists()) and not self.http.download(url, path):
            return local_or_http_lines(self.http, str(path))  # yields None (missing)
        return local_or_http_lines(self.http, str(path))

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        out_dir = cell_dir(cache_dir, self.source_id, cell)
        payload_path = out_dir / f"payload-v{PAYLOAD_VERSION}.json"
        if payload_path.exists() and not refresh:
            payload = read_json(payload_path)
        else:
            qks = cell_quadkeys(cell)
            rows = parse_dataset_links(self._links_text(cache_dir, refresh), qks)
            features: list[dict[str, Any]] = []
            for row in rows:
                with self._tile_lines(row["Url"], cache_dir, refresh) as lines:
                    if lines is None:
                        continue
                    for feat in filter_features(lines, cell):
                        feat["ref"] = feature_ref(row["QuadKey"], feat["geometry"])
                        features.append(feat)
            unique = {f["ref"]: f for f in features}
            releases = sorted({release_of(r["Url"]) for r in rows})
            payload = {
                "payload_version": PAYLOAD_VERSION,
                "cell": cell.key,
                "release": releases[-1] if releases else "unknown",
                "quadkeys": qks,
                "files": [r["Url"] for r in rows],
                "features": [unique[k] for k in sorted(unique)],
            }
            write_json(payload_path, payload)
        self._release = payload["release"]
        items = items_from_payload(payload)
        missing = not payload["files"]
        if missing:
            message = "Microsoft has not published building footprints for this area."
        elif not items:
            message = "Microsoft's footprints for this area contain no buildings in this cell."
        else:
            message = f"{len(items)} machine-learned building footprints (estimated)."
        return build_result(
            self,
            cell,
            payload=payload,
            payload_path=payload_path,
            cache_dir=cache_dir,
            items=items,
            source_version=self.source_version(),
            missing=missing,
            message=message,
        )
