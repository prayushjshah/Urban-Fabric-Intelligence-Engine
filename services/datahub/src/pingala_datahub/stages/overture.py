"""Fast stage: Overture Maps buildings (T020).

Reads the public Overture GeoParquet release with DuckDB, filtered by the per-row ``bbox`` struct
so only the row groups around the site are downloaded. The release is pinned
(``OVERTURE_RELEASE``) and recorded as the source version. Licence: the buildings theme contains
OpenStreetMap data and is published under ODbL 1.0 (https://docs.overturemaps.org/attribution/;
register row "Overture Maps" in docs/data-sources.md, entry ``overture_buildings`` in
services/datahub/sources.yaml).

DuckDB is optional (``pingala-datahub[heavy]``); without it the stage reports a plain message and
the queue marks it skipped. Tests inject a ``reader`` (recorded features) instead of DuckDB.

Overture buildings overlap OSM footprints (Overture includes OSM). Deduplication against OSM items
(IoU > 0.5) happens in the collection pipeline (:mod:`pingala_datahub.dedupe`), which can see both
layers; the stage itself stays a pure one-layer, one-source fetch.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from pingala_common.errors import PingalaError
from pingala_common.storage import LocalStorage
from shapely import wkb
from shapely.geometry import box, mapping, shape

from pingala_datahub.cells import Cell
from pingala_datahub.stages.base import Layer, RateLimit, Stage, StageItem, StageResult

log = logging.getLogger("pingala.datahub.overture")

SOURCE_ID = "overture_buildings"
LICENCE = "ODbL-1.0"
TERMS_URL = "https://docs.overturemaps.org/attribution/"
ATTRIBUTION = "© OpenStreetMap contributors, Overture Maps Foundation"
STOREY_HEIGHT_M = 3.2
DEFAULT_FLOORS = 3
COORD_DECIMALS = 7
S3_TEMPLATE = "s3://overturemaps-us-west-2/release/{release}/theme=buildings/type=building/*"

BBox = tuple[float, float, float, float]
#: ``reader(bbox, release)`` -> features ``{id, geometry (GeoJSON), height, num_floors, class,
#: subtype, sources}``.
Reader = Callable[[BBox, str], list[dict[str, Any]]]


class OvertureUnavailable(PingalaError):
    def __init__(self, detail: str) -> None:
        super().__init__(
            "UPSTREAM_UNAVAILABLE",
            "Overture building data couldn't be read on this server, so only OpenStreetMap "
            "buildings are used.",
            retryable=False,
            detail=detail,
        )


def make_duckdb_reader(parquet_glob: str = S3_TEMPLATE, *, remote: bool = True) -> Reader:
    """A reader over Overture GeoParquet. ``parquet_glob`` may contain ``{release}``; tests pass a
    local file with ``remote=False`` (no httpfs, no network)."""

    def read(bbox: BBox, release: str) -> list[dict[str, Any]]:
        try:
            import duckdb
        except ImportError as exc:  # optional dependency
            raise OvertureUnavailable("duckdb is not installed (pingala-datahub[heavy])") from exc
        min_lon, min_lat, max_lon, max_lat = bbox
        source = parquet_glob.format(release=release).replace("'", "''")
        con = duckdb.connect()
        try:
            if remote:
                con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
            rows = con.execute(
                f"""
                SELECT id, geometry, height, num_floors, class, subtype, sources
                FROM read_parquet('{source}', hive_partitioning=1)
                WHERE bbox.xmin <= ? AND bbox.xmax >= ? AND bbox.ymin <= ? AND bbox.ymax >= ?
                ORDER BY id
                """,
                [max_lon, min_lon, max_lat, min_lat],
            ).fetchall()
        except duckdb.Error as exc:
            raise OvertureUnavailable(f"duckdb read failed: {str(exc)[:300]}") from exc
        finally:
            con.close()
        return [_row_feature(row) for row in rows]

    return read


def _row_feature(row: tuple[Any, ...]) -> dict[str, Any]:
    fid, geom, height, floors, cls, subtype, sources = row
    g = mapping(wkb.loads(bytes(geom)))
    return {
        "id": str(fid),
        "geometry": {"type": g["type"], "coordinates": _round(g["coordinates"])},
        "height": float(height) if height is not None else None,
        "num_floors": int(floors) if floors is not None else None,
        "class": cls,
        "subtype": subtype,
        "sources": [
            {k: (s or {}).get(k) for k in ("dataset", "record_id")} for s in (sources or [])
        ],
    }


duckdb_reader = make_duckdb_reader()


def _round(coords: Any) -> Any:
    if isinstance(coords, list | tuple) and coords and isinstance(coords[0], int | float):
        return [round(float(v), COORD_DECIMALS) for v in coords]
    return [_round(c) for c in coords]


def _canonical(features: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for f in features:
        g = f["geometry"]
        out.append({**f, "geometry": {"type": g["type"], "coordinates": _round(g["coordinates"])}})
    return sorted(out, key=lambda f: f["id"])


def osm_record_ref(feature: dict[str, Any]) -> str | None:
    """``osm:way/123`` when Overture took this footprint from OpenStreetMap."""
    for source in feature.get("sources") or []:
        if str(source.get("dataset", "")).lower() == "openstreetmap" and source.get("record_id"):
            record = str(source["record_id"]).split("@")[0]  # e.g. "w123@4"
            kinds = {"w": "way", "r": "relation", "n": "node"}
            if record[:1] in kinds and record[1:].isdigit():
                return f"osm:{kinds[record[0]]}/{record[1:]}"
    return None


def feature_item(feature: dict[str, Any]) -> StageItem:
    height, floors = feature.get("height"), feature.get("num_floors")
    measured = height is not None and height >= 2.0
    if measured:
        height_m, source, estimated = round(float(height), 2), "overture:height", False
    elif floors:
        height_m = round(floors * STOREY_HEIGHT_M, 2)
        source, estimated = "overture:num_floors", False
    else:
        height_m = DEFAULT_FLOORS * STOREY_HEIGHT_M
        source, estimated = "estimate:default_floors", True
    attrs: dict[str, Any] = {
        "use": feature.get("class") or feature.get("subtype") or "yes",
        "height_m": height_m,
        "floors": int(floors) if floors else None,
        "height_estimated": estimated,
        "height_source": source,
        "sources": [s.get("dataset") for s in feature.get("sources") or []],
    }
    osm_ref = osm_record_ref(feature)
    if osm_ref:
        attrs["osm_ref"] = osm_ref
    estimation = (
        {"method": source, "inputs": {"default_floors": DEFAULT_FLOORS}, "confidence": 0.3}
        if estimated
        else None
    )
    return StageItem(
        external_ref=f"overture:{feature['id']}",
        geometry=feature["geometry"],
        attributes=attrs,
        estimation=estimation,
    )


class OvertureBuildingsStage(Stage):
    source_id = SOURCE_ID
    layer: Layer = "buildings"
    speed = "fast"
    licence = LICENCE
    terms_url = TERMS_URL
    attribution = ATTRIBUTION
    access_mode = "bulk_download"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=30, max_concurrent=1)

    def __init__(self, release: str, reader: Reader | None = None) -> None:
        self.release = release
        self.reader = reader or duckdb_reader

    def source_version(self) -> str:
        return f"overture/{self.release}"

    def _cell_path(self, cache_dir: str, cell: Cell) -> Path:
        safe = cell.key.replace(":", "_")
        return Path(cache_dir) / "overture" / self.release / "buildings" / f"{safe}.json"

    def _store_cells(
        self, cells: list[Cell], features: list[dict[str, Any]], cache_dir: str
    ) -> None:
        shapes = [(f, shape(f["geometry"])) for f in features]
        for cell in cells:
            poly = box(*cell.bbox)
            mine = [f for f, g in shapes if g.intersects(poly)]
            path = self._cell_path(cache_dir, cell)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".partial")
            tmp.write_text(json.dumps(_canonical(mine), sort_keys=True), encoding="utf-8")
            tmp.replace(path)

    def prefetch(self, cells: list[Cell], *, cache_dir: str, refresh: bool = False) -> None:
        todo = [c for c in cells if refresh or not self._cell_path(cache_dir, c).is_file()]
        if not todo:
            return
        boxes = [c.bbox for c in todo]
        bbox = (
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        )
        self._store_cells(todo, self.reader(bbox, self.release), cache_dir)

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        path = self._cell_path(cache_dir, cell)
        if refresh or not path.is_file():
            self._store_cells([cell], self.reader(cell.bbox, self.release), cache_dir)
        features = json.loads(path.read_text(encoding="utf-8"))
        raw = json.dumps(
            {"release": self.release, "cell": cell.key, "features": features},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        storage = LocalStorage(cache_dir)
        stored = storage.put_bytes(
            f"overture/{self.release}/raw/{cell.key.replace(':', '_')}.json",
            raw,
            "application/json",
        )
        items = [feature_item(f) for f in features]
        return StageResult(
            source_id=self.source_id,
            layer=self.layer,
            cell_key=cell.key,
            source_version=self.source_version(),
            licence=self.licence,
            terms_url=self.terms_url,
            attribution=self.attribution,
            access_mode=self.access_mode,
            derived_only=self.derived_only,
            checksum=stored.checksum,
            raw_uri=stored.uri,
            items=sorted(items, key=lambda i: i.external_ref),
            missing=not items,
            message="" if items else "Overture has no buildings published for this area.",
        )

    def detail(self, cell: Cell, cache_dir: str) -> dict[str, Any]:
        return {"release": self.release, "theme": "buildings"}
