"""Mapillary street-imagery coverage measurements (T063). Derived measurements only.

Access: official API — Mapillary Graph API v4 ``GET https://graph.mapillary.com/images`` with a
bounding box, using the developer token from settings (``MAPILLARY_TOKEN``). Without a token the
stage is skipped with a plain message (``missing=True``).

What is requested: only ``captured_at``, ``compass_angle``, ``computed_compass_angle``,
``geometry``, ``is_pano`` and ``sequence`` for each image. What is kept: **aggregates only**.
No image pixels are ever downloaded, and no image ids, sequence ids, creator/user names, or
per-image positions are stored (constitution VIII; FR-004). The raw API response lives only in
memory for the duration of the call.

Measurements for the cell:
- image count, distinct-sequence count and sequences per km² (density), panorama share
- capture date range (year-month) and share captured in the last 3 years
- 8-sector compass-angle distribution
- coverage share of a 10 x 10 sub-grid (~55 m squares) containing at least one image
- per street segment (when a ``segments`` provider is given, e.g. resolved OSM streets): share of
  the segment's length within ``near_m`` (20 m) of an image and the latest capture month

Perception scoring from images is a later feature; this stage only measures coverage.

Licence: imagery CC BY-SA 4.0; API use under the Mapillary Terms of Use — commercial derived use
**VERIFY at legal review**.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from pingala_datahub.cells import Cell
from pingala_datahub.stages._heavy_common import (
    PoliteHttp,
    build_result,
    cell_dir,
    metres_per_degree,
    read_json,
    rnd,
    settings_value,
    write_json,
)
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult

API_URL = "https://graph.mapillary.com/images"
FIELDS = "captured_at,compass_angle,computed_compass_angle,geometry,is_pano,sequence"
PAGE_LIMIT = 2000
PAYLOAD_VERSION = "1"
SUBGRID = 10
#: Only these keys may ever appear in stored attributes (no ids, users or positions).
ALLOWED_CELL_KEYS = frozenset(
    {
        "image_count",
        "sequence_count",
        "sequences_per_km2",
        "pano_share",
        "captured_from",
        "captured_to",
        "share_last_3_years",
        "compass_sectors",
        "subgrid_coverage_share",
        "derived_only",
        "as_of_year",
    }
)
ALLOWED_SEGMENT_KEYS = frozenset(
    {"segment_ref", "coverage_share", "latest_capture", "length_m", "derived_only"}
)

Segment = tuple[str, dict[str, Any]]  # (external ref e.g. "osm:way/1", GeoJSON LineString)


# ----------------------------------------------------------------------------------------- pure


def _to_xy(lon: float, lat: float, lat0: float, lon0: float) -> tuple[float, float]:
    mx, my = metres_per_degree(lat0)
    return ((lon - lon0) * mx, (lat - lat0) * my)


def _month(ms: Any) -> str | None:
    if not isinstance(ms, int | float):
        return None
    return datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m")


def measure_cell(images: Sequence[dict[str, Any]], cell: Cell, as_of_year: int) -> dict[str, Any]:
    x0, y0, x1, y1 = cell.bbox
    pts = [
        img
        for img in images
        if (img.get("geometry") or {}).get("type") == "Point"
        and x0 <= img["geometry"]["coordinates"][0] < x1
        and y0 <= img["geometry"]["coordinates"][1] < y1
    ]
    mx, my = metres_per_degree((y0 + y1) / 2)
    area_km2 = (x1 - x0) * mx * (y1 - y0) * my / 1e6
    out: dict[str, Any] = {"image_count": len(pts), "derived_only": True, "as_of_year": as_of_year}
    if not pts:
        out.update({"sequence_count": 0, "sequences_per_km2": 0.0, "subgrid_coverage_share": 0.0})
        return out
    seqs = {str(p.get("sequence")) for p in pts if p.get("sequence")}
    months = sorted(m for m in (_month(p.get("captured_at")) for p in pts) if m)
    recent = sum(1 for m in months if int(m[:4]) >= as_of_year - 3)
    sectors = [0] * 8
    for p in pts:
        angle = p.get("computed_compass_angle", p.get("compass_angle"))
        if isinstance(angle, int | float):
            sectors[int(((angle % 360) + 22.5) // 45) % 8] += 1
    total_angles = sum(sectors)
    occupied = set()
    for p in pts:
        lon, lat = p["geometry"]["coordinates"][:2]
        occupied.add(
            (
                min(SUBGRID - 1, int((lon - x0) / (x1 - x0) * SUBGRID)),
                min(SUBGRID - 1, int((lat - y0) / (y1 - y0) * SUBGRID)),
            )
        )
    out.update(
        {
            "sequence_count": len(seqs),
            "sequences_per_km2": rnd(len(seqs) / area_km2, 2),
            "pano_share": rnd(sum(1 for p in pts if p.get("is_pano")) / len(pts), 4),
            "captured_from": months[0] if months else None,
            "captured_to": months[-1] if months else None,
            "share_last_3_years": rnd(recent / len(months), 4) if months else None,
            "compass_sectors": {
                lab: rnd(n / total_angles, 4) if total_angles else 0.0
                for lab, n in zip(
                    ["N", "NE", "E", "SE", "S", "SW", "W", "NW"], sectors, strict=True
                )
            },
            "subgrid_coverage_share": rnd(len(occupied) / (SUBGRID * SUBGRID), 4),
        }
    )
    return out


def measure_segments(
    images: Sequence[dict[str, Any]],
    segments: Sequence[Segment],
    cell: Cell,
    near_m: float = 20.0,
    step_m: float = 10.0,
) -> list[dict[str, Any]]:
    """Share of each segment's samples (every ``step_m``) within ``near_m`` of an image."""
    lat0 = (cell.bbox[1] + cell.bbox[3]) / 2
    lon0 = (cell.bbox[0] + cell.bbox[2]) / 2
    pts = []
    for img in images:
        g = img.get("geometry") or {}
        if g.get("type") == "Point":
            pts.append(
                (
                    *_to_xy(g["coordinates"][0], g["coordinates"][1], lat0, lon0),
                    _month(img.get("captured_at")),
                )
            )
    bucket: dict[tuple[int, int], list[tuple[float, float, str | None]]] = {}
    for x, y, m in pts:
        bucket.setdefault((int(x // near_m), int(y // near_m)), []).append((x, y, m))
    out = []
    for ref, geom in sorted(segments, key=lambda s: s[0]):
        coords = geom.get("coordinates") or []
        if geom.get("type") != "LineString" or len(coords) < 2:
            continue
        xy = [_to_xy(c[0], c[1], lat0, lon0) for c in coords]
        samples, length = [], 0.0
        for (ax, ay), (bx, by) in itertools.pairwise(xy):
            seg_len = math.hypot(bx - ax, by - ay)
            n = max(1, int(seg_len // step_m))
            samples.extend((ax + (bx - ax) * k / n, ay + (by - ay) * k / n) for k in range(n))
            length += seg_len
        samples.append(xy[-1])
        covered, latest = 0, None
        for sx, sy in samples:
            gx, gy = int(sx // near_m), int(sy // near_m)
            hit = False
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for px, py, m in bucket.get((gx + dx, gy + dy), []):
                        if math.hypot(px - sx, py - sy) <= near_m:
                            hit = True
                            if m and (latest is None or m > latest):
                                latest = m
            covered += hit
        out.append(
            {
                "segment_ref": ref,
                "coverage_share": rnd(covered / len(samples), 4),
                "latest_capture": latest,
                "length_m": rnd(length, 1),
                "derived_only": True,
            }
        )
    return out


def split_bbox(bbox: tuple[float, float, float, float]) -> list[tuple[float, float, float, float]]:
    x0, y0, x1, y1 = bbox
    xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
    return [(x0, y0, xm, ym), (xm, y0, x1, ym), (x0, ym, xm, y1), (xm, ym, x1, y1)]


def items_from_payload(payload: dict[str, Any]) -> list[StageItem]:
    if not payload.get("token_present"):
        return []
    cell_attrs = {k: v for k, v in payload["cell_measures"].items() if k in ALLOWED_CELL_KEYS}
    method = {
        "method": "Mapillary API v4 image metadata aggregates (no images or ids stored)",
        "inputs": {"near_m": payload.get("near_m")},
        "confidence": None,
    }
    items = [
        StageItem(
            external_ref=f"mapillary_coverage:{payload['cell']}",
            geometry=None,
            attributes=cell_attrs,
            estimation=method,
        )
    ]
    for seg in payload.get("segments", []):
        attrs = {k: v for k, v in seg.items() if k in ALLOWED_SEGMENT_KEYS}
        items.append(
            StageItem(
                external_ref=f"mapillary_coverage:{seg['segment_ref']}",
                geometry=None,
                attributes=attrs,
                estimation=method,
            )
        )
    return items


# -------------------------------------------------------------------------------------------- stage


class MapillaryMeasuresStage(Stage):
    source_id = "mapillary"
    layer = "imagery_measurements"
    speed = "heavy"
    licence = (
        "CC BY-SA 4.0 (Mapillary imagery); API under Mapillary Terms of Use — commercial "
        "derived use VERIFY at legal review"
    )
    terms_url = "https://www.mapillary.com/terms"
    attribution = "© Mapillary contributors, CC BY-SA 4.0"
    access_mode = "official_api"
    derived_only = True
    rate_limit = RateLimit(requests_per_minute=50)

    def __init__(
        self,
        *,
        token: str | None = None,
        api_url: str = API_URL,
        segments: Callable[[Cell], Sequence[Segment]] | None = None,
        near_m: float = 20.0,
        as_of_year: int | None = None,
        http: PoliteHttp | None = None,
    ) -> None:
        self.token = token if token is not None else settings_value("mapillary_token", None)
        self.api_url = api_url
        self.segments = segments
        self.near_m = near_m
        self.as_of_year = as_of_year or datetime.now(UTC).year
        rate = settings_value("rate_mapillary_per_min", self.rate_limit.requests_per_minute)
        self.http = http or PoliteHttp(self.source_id, RateLimit(requests_per_minute=float(rate)))

    def source_version(self) -> str:
        return f"mapillary-graph-v4/as-of-{self.as_of_year}"

    def _fetch(
        self, bbox: tuple[float, float, float, float], depth: int = 0
    ) -> list[dict[str, Any]]:
        params = {"bbox": ",".join(f"{v:.6f}" for v in bbox), "fields": FIELDS, "limit": PAGE_LIMIT}
        response = self.http.get(
            self.api_url, params=params, headers={"Authorization": f"OAuth {self.token}"}
        )
        if response.status_code == 404:
            return []
        data = response.json().get("data", [])
        if len(data) >= PAGE_LIMIT and depth < 4:  # the API caps results: split and re-query
            merged: list[dict[str, Any]] = []
            for sub in split_bbox(bbox):
                merged.extend(self._fetch(sub, depth + 1))
            data = merged
        # Keep only the fields we measure; everything else is dropped immediately. The image id is
        # held in memory only to de-duplicate results of split queries.
        keep = (
            "id",
            "captured_at",
            "compass_angle",
            "computed_compass_angle",
            "geometry",
            "is_pano",
            "sequence",
        )
        return [{k: d[k] for k in keep if k in d} for d in data]

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        path = cell_dir(cache_dir, self.source_id, cell) / (
            f"payload-v{PAYLOAD_VERSION}-{self.as_of_year}.json"
        )
        if not self.token:
            payload = {"payload_version": PAYLOAD_VERSION, "cell": cell.key, "token_present": False}
            path = path.with_name("payload-no-token.json")
            write_json(path, payload)
            return build_result(
                self,
                cell,
                payload=payload,
                payload_path=path,
                cache_dir=cache_dir,
                items=[],
                source_version=self.source_version(),
                missing=True,
                message="Street imagery measurements skipped: no Mapillary token "
                "is configured (set MAPILLARY_TOKEN).",
            )
        if path.exists() and not refresh:
            payload = read_json(path)
        else:
            unique = {str(d.get("id", i)): d for i, d in enumerate(self._fetch(cell.bbox))}
            images = [{k: v for k, v in d.items() if k != "id"} for _, d in sorted(unique.items())]
            segs = list(self.segments(cell)) if self.segments else []
            payload = {
                "payload_version": PAYLOAD_VERSION,
                "cell": cell.key,
                "token_present": True,
                "near_m": self.near_m,
                "cell_measures": measure_cell(images, cell, self.as_of_year),
                "segments": measure_segments(images, segs, cell, self.near_m) if segs else [],
            }
            del images, unique  # raw metadata is never persisted
            write_json(path, payload)
        items = items_from_payload(payload)
        count = payload["cell_measures"]["image_count"]
        missing = count == 0
        msg = (
            "No Mapillary street images in this cell."
            if missing
            else f"{count} street images, {payload['cell_measures']['sequence_count']} sequences; "
            f"{round(100 * payload['cell_measures']['subgrid_coverage_share'])} % of the cell "
            "covered (measurements only)."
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
