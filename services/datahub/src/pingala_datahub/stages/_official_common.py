"""Shared plumbing for the official open-data stages of the reference cities (NYC, Netherlands,
Berlin, France, Singapore, ...).

Official city/national registers publish real building heights, floors and zoning. These stages:

- only run where the source publishes data: a cheap bounding-box check (:class:`Coverage`) is done
  before any request, so a source is never called for an area outside its coverage;
- only ask for the cell's bounding box (WFS ``BBOX`` / Socrata ``within_box``), page politely and
  cap the number of features per cell;
- keep each feature in exactly one cell (the cell holding its centroid), like the footprint stages;
- mark measured values as measured (``height_estimated: False``) and anything modelled as estimated,
  with the source's own method recorded (``height_source``), so quality checks and the validation
  window can weigh them.

Nothing here interprets or estimates values; it only moves official data into the item model.
"""

from __future__ import annotations

import json
import math
from abc import abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import shapely
from shapely.geometry import mapping, shape

from pingala_datahub.cells import Cell
from pingala_datahub.stages._heavy_common import (
    PoliteHttp,
    SourceUnavailable,
    build_result,
    cell_dir,
    metres_per_degree,
    read_json,
    rnd,
    round_coords,
    safe_name,
    write_json,
)
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult

FEET_TO_M = 0.3048
SQFT_TO_M2 = 0.09290304
#: Hard cap per cell so one dense cell can never turn into an unbounded crawl.
MAX_FEATURES_PER_CELL = 20_000

#: Plain names of the official sources (quality flags and the validation window use these).
OFFICIAL_SOURCES: dict[str, str] = {
    "nyc_building_footprints": "NYC building footprints (official)",
    "nyc_pluto": "NYC zoning and lots (PLUTO, official)",
    "nl_3dbag": "3DBAG (official Dutch registers)",
    "berlin_building_heights": "Berlin building heights (official)",
    "fr_ign_bdtopo": "IGN BD TOPO (official)",
    "sg_ura_mp19": "URA Master Plan 2019 (official)",
}


# ------------------------------------------------------------------------------------ coverage


@dataclass(frozen=True)
class Coverage:
    """Where a source publishes data, as WGS84 boxes ``(min_lon, min_lat, max_lon, max_lat)``.

    Deliberately coarse (a cheap pre-check, never a network call): a box may include a little of a
    neighbouring territory, where the source then simply answers "no data".
    """

    name: str
    boxes: tuple[tuple[float, float, float, float], ...]

    def covers_bbox(self, bbox: tuple[float, float, float, float]) -> bool:
        x0, y0, x1, y1 = bbox
        return any(
            x0 < bx1 and bx0 < x1 and y0 < by1 and by0 < y1 for bx0, by0, bx1, by1 in self.boxes
        )

    def covers(self, cell: Cell) -> bool:
        return self.covers_bbox(cell.bbox)

    def covers_any(self, cell_keys: Iterable[str]) -> bool:
        return any(self.covers(Cell.from_key(k)) for k in cell_keys)


# ------------------------------------------------------------------------------------ geometry


def in_cell(lon: float, lat: float, cell: Cell) -> bool:
    x0, y0, x1, y1 = cell.bbox
    return x0 <= lon < x1 and y0 <= lat < y1


def clean_geometry(geom: dict[str, Any] | None) -> Any | None:
    """Shapely geometry in 2D, repaired when invalid; None when empty or unreadable."""
    if not geom or not geom.get("coordinates"):
        return None
    try:
        g = shapely.force_2d(shape(geom))
    except (ValueError, TypeError, AttributeError):
        return None
    if g.is_empty:
        return None
    if not g.is_valid:
        g = g.buffer(0)
    return None if g.is_empty else g


def geojson_of(geom: Any, digits: int = 7) -> dict[str, Any]:
    gj = mapping(geom)
    return {
        "type": gj["type"],
        "coordinates": round_coords(json.loads(json.dumps(gj["coordinates"])), digits),
    }


def owned_by_cell(geom: Any, cell: Cell) -> bool:
    """Each feature belongs to exactly one cell: the one holding its centroid (half-open)."""
    c = geom.centroid
    return in_cell(c.x, c.y, cell)


def area_m2(geom: Any) -> float | None:
    mx, my = metres_per_degree(geom.centroid.y)
    return rnd(geom.area * mx * my, 1)


def num(value: Any) -> float | None:
    """Float from a JSON/Socrata value ('34.82', 5, None, '') — None when not a finite number."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else v


def year(value: Any, earliest: int = 1100) -> int | None:
    """Plausible year (registers use placeholders such as 0 or 1005 for 'unknown')."""
    v = num(value)
    if v is None:
        return None
    y = int(v)
    return y if earliest <= y <= date.today().year + 5 else None


def compact(attrs: dict[str, Any]) -> dict[str, Any]:
    """Drop empty attributes so stored items stay small and deterministic."""
    return {k: v for k, v in attrs.items() if v is not None and v != "" and v != []}


# ----------------------------------------------------------------------------------------- APIs


def wfs_bbox_param(cell: Cell) -> str:
    """WFS 2.0 BBOX in EPSG:4326 with the URN axis order (latitude first)."""
    x0, y0, x1, y1 = cell.bbox
    return f"{y0},{x0},{y1},{x1},urn:ogc:def:crs:EPSG::4326"


def wfs_features(
    http: PoliteHttp,
    url: str,
    typename: str,
    cell: Cell,
    *,
    properties: Iterable[str] | None = None,
    sort_by: str | None = None,
    page_size: int = 1000,
    max_features: int = MAX_FEATURES_PER_CELL,
) -> tuple[list[dict[str, Any]], bool]:
    """GeoJSON features of one WFS 2.0 feature type inside the cell's bounding box (paged).

    Returns ``(features, truncated)``. Coordinates come back as longitude/latitude (GeoJSON).
    """
    params: dict[str, Any] = {
        "SERVICE": "WFS",
        "VERSION": "2.0.0",
        "REQUEST": "GetFeature",
        "TYPENAMES": typename,
        "OUTPUTFORMAT": "application/json",
        "SRSNAME": "EPSG:4326",
        "BBOX": wfs_bbox_param(cell),
        "COUNT": page_size,
    }
    if properties:
        params["PROPERTYNAME"] = ",".join(properties)
    if sort_by:
        params["SORTBY"] = sort_by
    out: list[dict[str, Any]] = []
    start = 0
    while True:
        params["STARTINDEX"] = start
        doc = http.get_json(url, params=dict(params))
        if not isinstance(doc, dict) or "features" not in doc:
            raise SourceUnavailable(f"{http.source_id}: unexpected WFS answer from {url}")
        page = list(doc.get("features") or [])
        out.extend(page)
        if len(page) < page_size:
            return out, False
        if len(out) >= max_features:
            return out[:max_features], True
        start += page_size


def socrata_rows(
    http: PoliteHttp,
    url: str,
    *,
    where: str,
    select: Iterable[str],
    order: str,
    page_size: int = 1000,
    max_rows: int = MAX_FEATURES_PER_CELL,
) -> tuple[list[dict[str, Any]], bool]:
    """Rows of a Socrata (SODA 2.0) dataset matching ``where`` (paged with $limit/$offset)."""
    out: list[dict[str, Any]] = []
    offset = 0
    while True:
        rows = http.get_json(
            url,
            params={
                "$select": ",".join(select),
                "$where": where,
                "$order": order,
                "$limit": page_size,
                "$offset": offset,
            },
        )
        if not isinstance(rows, list):
            raise SourceUnavailable(f"{http.source_id}: unexpected Socrata answer from {url}")
        out.extend(rows)
        if len(rows) < page_size:
            return out, False
        if len(out) >= max_rows:
            return out[:max_rows], True
        offset += page_size


# ---------------------------------------------------------------------------------------- stage


class OfficialStage(Stage):
    """Template for an official open-data stage (one source, one layer, one cell at a time).

    Subclasses set the licence record, ``coverage`` and ``dataset``, and implement :meth:`fetch`
    (network -> canonical payload features) and :meth:`items` (payload -> items).
    """

    speed = "heavy"
    derived_only = False
    coverage: Coverage
    dataset: str  # stable dataset identifier, e.g. "nyc-opendata/5zhs-2jue"
    payload_version = "1"
    rate_limit = RateLimit(requests_per_minute=20)
    #: What one item is called in messages ("building", "tax lot", "zone").
    noun = "building"

    def __init__(self, *, http: PoliteHttp | None = None, as_of: date | None = None) -> None:
        self.http = http or PoliteHttp(self.source_id, self.rate_limit)
        self.as_of = as_of

    # -- versioning: official registers change continuously; the retrieval month is the version
    def retrieved(self) -> date:
        return self.as_of or datetime.now(UTC).date()

    def source_version(self) -> str:
        return f"{self.dataset}@{self.retrieved():%Y-%m}"

    def applies_to(self, cell: Cell) -> bool:
        return self.coverage.covers(cell)

    @abstractmethod
    def fetch(self, cell: Cell, cache_dir: str, refresh: bool) -> dict[str, Any]:
        """Network: ``{"features": [...], "truncated": bool, ...}`` for the cell (canonical)."""

    @abstractmethod
    def items(self, payload: dict[str, Any]) -> list[StageItem]:
        """Items from a stored payload (pure)."""

    def summary(self, items: list[StageItem]) -> str:
        name = OFFICIAL_SOURCES.get(self.source_id, self.source_id)
        return f"{len(items)} {self.noun}s from {name}."

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        version = self.source_version()
        path = cell_dir(cache_dir, self.source_id, cell) / (
            f"payload-v{self.payload_version}-{safe_name(version)}.json"
        )
        if not self.applies_to(cell):  # never call a source outside its coverage
            payload: dict[str, Any] = {
                "payload_version": self.payload_version,
                "cell": cell.key,
                "dataset": self.dataset,
                "outside_coverage": True,
                "features": [],
            }
            write_json(path, payload)
            return build_result(
                self,
                cell,
                payload=payload,
                payload_path=path,
                cache_dir=cache_dir,
                items=[],
                source_version=version,
                missing=True,
                message=(
                    f"This area is outside {self.coverage.name}, so this source has no data here."
                ),
            )
        if path.exists() and not refresh:
            payload = read_json(path)
        else:
            fetched = self.fetch(cell, cache_dir, refresh)
            payload = {
                "payload_version": self.payload_version,
                "cell": cell.key,
                "dataset": self.dataset,
                "retrieved": self.retrieved().isoformat(),
                **fetched,
            }
            write_json(path, payload)
        items = self.items(payload)
        missing = not items
        if missing:
            name = OFFICIAL_SOURCES.get(self.source_id, self.source_id)
            message = f"{name} has no {self.noun}s in this cell."
        else:
            message = self.summary(items)
            if payload.get("truncated"):
                message += (
                    " The source had more in this cell than we collect at once; some are missing."
                )
        return build_result(
            self,
            cell,
            payload=payload,
            payload_path=path,
            cache_dir=cache_dir,
            items=items,
            source_version=version,
            missing=missing,
            message=message,
        )


def official_stage_classes() -> list[type[OfficialStage]]:
    """Every official open-data stage class (imported lazily: avoids import cycles)."""
    from pingala_datahub.stages.official_berlin import BerlinBuildingHeightsStage
    from pingala_datahub.stages.official_fr_ign import IgnBdTopoBuildingsStage
    from pingala_datahub.stages.official_nl_3dbag import ThreeDBagStage
    from pingala_datahub.stages.official_nyc import NycBuildingFootprintsStage, NycPlutoStage
    from pingala_datahub.stages.official_sg_ura import UraMasterPlanStage

    return [
        NycBuildingFootprintsStage,
        NycPlutoStage,
        ThreeDBagStage,
        BerlinBuildingHeightsStage,
        IgnBdTopoBuildingsStage,
        UraMasterPlanStage,
    ]
