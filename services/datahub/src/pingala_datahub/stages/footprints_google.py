"""Google Open Buildings v3 polygons stage (T057).

Access: bulk download from the public bucket ``gs://open-buildings-data`` over HTTPS. v3 polygons
are published as gzip CSV files per S2 cell. The level-4 files are several GB for Indian cities
(e.g. Nashik's ``3bd`` file is 4.8 GB), so this stage reads the **level-6** split
(``v3/polygons_s2_level_6_gzip_no_header/<token>_buildings.csv.gz``, typically 150-350 MB each).
Gzip cannot be range-read, so each file is **streamed** and filtered on the fly; only the rows for
the requested cells are kept on disk. ``run_area`` scans each file once for many cells, which is
how a site plus its surrounding band should be collected.

Row format (no header): ``latitude, longitude, area_in_meters, confidence, geometry (WKT, WGS84),
full_plus_code``. A building belongs to the cell containing its ``latitude/longitude`` point.
Rows below ``confidence_threshold`` (default 0.75, Google's suggested precision trade-off) are
dropped. Footprints are ML detections and are flagged as estimated.

Licence: Google states the data is released under both CC BY 4.0 and ODbL 1.0 at the user's
choice; we record **CC BY 4.0** for every acquisition.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Iterable, Sequence
from typing import Any

from shapely import wkt as shapely_wkt
from shapely.geometry import mapping

from pingala_datahub.cells import CELL_DEG, Cell
from pingala_datahub.stages._heavy_common import (
    PoliteHttp,
    build_result,
    cell_dir,
    local_or_http_lines,
    read_json,
    rnd,
    round_coords,
    write_json,
)
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult

BASE_URL = (
    "https://storage.googleapis.com/open-buildings-data/v3/polygons_s2_level_6_gzip_no_header"
)
S2_LEVEL = 6
PAYLOAD_VERSION = "1"
DEFAULT_CONFIDENCE = 0.75

# ------------------------------------------------------------------------------ S2 cell ids (pure)

_SWAP, _INVERT = 1, 2
_IJ_TO_POS = [[0, 1, 3, 2], [0, 3, 1, 2], [2, 3, 1, 0], [2, 1, 3, 0]]
_POS_TO_ORIENT = [_SWAP, 0, 0, _INVERT | _SWAP]
_MAX_LEVEL = 30


def _st(u: float) -> float:
    return 0.5 * math.sqrt(1 + 3 * u) if u >= 0 else 1 - 0.5 * math.sqrt(1 - 3 * u)


def s2_cell_id(lon: float, lat: float, level: int = S2_LEVEL) -> int:
    """S2 cell id (quadratic projection, Hilbert order) of a point at ``level``."""
    phi, theta = math.radians(lat), math.radians(lon)
    x, y, z = math.cos(phi) * math.cos(theta), math.cos(phi) * math.sin(theta), math.sin(phi)
    ax, ay, az = abs(x), abs(y), abs(z)
    face = (0 if ax > az else 2) if ax > ay else (1 if ay > az else 2)
    if (face == 0 and x < 0) or (face == 1 and y < 0) or (face == 2 and z < 0):
        face += 3
    u, v = {
        0: (y / x, z / x),
        1: (-x / y, z / y),
        2: (-x / z, -y / z),
        3: (z / x, y / x),
        4: (z / y, -x / y),
        5: (-y / z, -x / z),
    }[face]
    size = 1 << _MAX_LEVEL
    i = max(0, min(size - 1, math.floor(size * _st(u))))
    j = max(0, min(size - 1, math.floor(size * _st(v))))
    orientation = face & _SWAP
    pos_bits = 0
    for k in range(_MAX_LEVEL - 1, -1, -1):
        ij = (((i >> k) & 1) << 1) | ((j >> k) & 1)
        pos = _IJ_TO_POS[orientation][ij]
        pos_bits = (pos_bits << 2) | pos
        orientation ^= _POS_TO_ORIENT[pos]
    leaf = (face << 61) | (pos_bits << 1) | 1
    lsb = 1 << (2 * (_MAX_LEVEL - level))
    return (leaf & -lsb) | lsb


def s2_token(cell_id: int) -> str:
    return f"{cell_id:016x}".rstrip("0") or "X"


def cell_tokens(cell: Cell, level: int = S2_LEVEL) -> list[str]:
    """S2 tokens of the files that can hold buildings of this cell (corners + centre)."""
    x0, y0, x1, y1 = cell.bbox
    pts = [(x0, y0), (x1, y0), (x0, y1), (x1, y1), ((x0 + x1) / 2, (y0 + y1) / 2)]
    return sorted({s2_token(s2_cell_id(x, y, level)) for x, y in pts})


# ------------------------------------------------------------------------------- parsing (pure)


def filter_rows(
    lines: Iterable[bytes], cells: Sequence[Cell], threshold: float
) -> dict[str, list[dict[str, Any]]]:
    """Stream-filter CSV rows into per-cell lists (point in cell, confidence ≥ threshold)."""
    wanted = {c.key: c for c in cells}
    lat_min = min(c.bbox[1] for c in cells)
    lat_max = max(c.bbox[3] for c in cells)
    lon_min = min(c.bbox[0] for c in cells)
    lon_max = max(c.bbox[2] for c in cells)
    out: dict[str, list[dict[str, Any]]] = {k: [] for k in wanted}
    for raw in lines:
        head = raw[:40].split(b",", 4)
        if len(head) < 4:
            continue
        try:
            lat, lon, conf = float(head[0]), float(head[1]), float(head[3])
        except ValueError:  # header line of the level-4 files
            continue
        if not (lat_min <= lat < lat_max and lon_min <= lon < lon_max) or conf < threshold:
            continue
        key = Cell(math.floor(lat / CELL_DEG), math.floor(lon / CELL_DEG)).key
        if key not in wanted:
            continue
        row = next(csv.reader([raw.decode("utf-8")]))
        geom = shapely_wkt.loads(row[4])
        out[key].append(
            {
                "plus_code": row[5],
                "lat": round(lat, 8),
                "lon": round(lon, 8),
                "area_m2": float(row[2]),
                "confidence": conf,
                "geometry": {
                    "type": geom.geom_type,
                    "coordinates": round_coords(mapping(geom)["coordinates"]),
                },
            }
        )
    return out


def items_from_payload(payload: dict[str, Any]) -> list[StageItem]:
    items = []
    for b in payload.get("buildings", []):
        conf = rnd(b["confidence"], 4)
        items.append(
            StageItem(
                external_ref=f"google_open_buildings:{b['plus_code']}",
                geometry=b["geometry"],
                attributes={
                    "area_m2": rnd(b["area_m2"], 2),
                    "confidence": conf,
                    "footprint_estimated": True,
                },
                estimation={
                    "method": "google-open-buildings-v3",
                    "confidence": conf,
                    "inputs": {"threshold": payload.get("confidence_threshold")},
                },
            )
        )
    return items


# -------------------------------------------------------------------------------------------- stage


class GoogleOpenBuildingsStage(Stage):
    source_id = "google_open_buildings"
    layer = "buildings"
    speed = "heavy"
    licence = (
        "CC BY 4.0 (Google Open Buildings v3; dual-licensed CC BY 4.0 or ODbL 1.0; "
        "CC BY 4.0 chosen)"
    )
    terms_url = "https://sites.research.google/gr/open-buildings/"
    attribution = "Google Open Buildings v3 (Sirko et al. 2021), CC BY 4.0"
    access_mode = "bulk_download"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=10)

    def __init__(
        self,
        *,
        base_url: str = BASE_URL,
        confidence_threshold: float = DEFAULT_CONFIDENCE,
        http: PoliteHttp | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.threshold = confidence_threshold
        self.http = http or PoliteHttp(self.source_id, self.rate_limit, timeout_s=600.0)

    def source_version(self) -> str:
        return "v3/polygons_s2_level_6"

    def _payload_path(self, cache_dir: str, cell: Cell) -> Any:
        return cell_dir(cache_dir, self.source_id, cell) / (
            f"payload-v{PAYLOAD_VERSION}-c{round(self.threshold * 100)}.json"
        )

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        return self.run_area([cell], cache_dir=cache_dir, refresh=refresh)[0]

    def run_area(
        self, cells: Sequence[Cell], *, cache_dir: str, refresh: bool = False
    ) -> list[StageResult]:
        """Collect many cells, streaming each S2 file only once."""
        todo = [c for c in cells if refresh or not self._payload_path(cache_dir, c).exists()]
        if todo:
            by_token: dict[str, list[Cell]] = {}
            for c in todo:
                for tok in cell_tokens(c):
                    by_token.setdefault(tok, []).append(c)
            found: dict[str, list[dict[str, Any]]] = {c.key: [] for c in todo}
            files: dict[str, list[str]] = {c.key: [] for c in todo}
            published: dict[str, bool] = {c.key: False for c in todo}
            for tok in sorted(by_token):
                url = f"{self.base_url}/{tok}_buildings.csv.gz"
                with local_or_http_lines(self.http, url) as lines:
                    group = by_token[tok]
                    for c in group:
                        files[c.key].append(url)
                    if lines is None:
                        continue
                    for c in group:
                        published[c.key] = True
                    for key, rows in filter_rows(lines, group, self.threshold).items():
                        found[key].extend(rows)
            for c in todo:
                unique = {b["plus_code"]: b for b in found[c.key]}
                payload = {
                    "payload_version": PAYLOAD_VERSION,
                    "cell": c.key,
                    "release": "v3",
                    "confidence_threshold": self.threshold,
                    "files": sorted(files[c.key]),
                    "published": published[c.key],
                    "buildings": [unique[k] for k in sorted(unique)],
                }
                write_json(self._payload_path(cache_dir, c), payload)
        results = []
        for c in cells:
            path = self._payload_path(cache_dir, c)
            payload = read_json(path)
            items = items_from_payload(payload)
            if not payload["published"]:
                msg = "Google Open Buildings has no published file for this area."
            elif not items:
                msg = f"No buildings at or above confidence {self.threshold:g} in this cell."
            else:
                msg = f"{len(items)} machine-detected footprints (confidence ≥ {self.threshold:g})."
            results.append(
                build_result(
                    self,
                    c,
                    payload=payload,
                    payload_path=path,
                    cache_dir=cache_dir,
                    items=items,
                    source_version=self.source_version(),
                    missing=not payload["published"],
                    message=msg,
                )
            )
        return results
