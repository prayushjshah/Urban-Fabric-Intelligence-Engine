"""Fast stages: OpenStreetMap via Overpass (T019).

One Overpass request per cell (through the feature-001 adapter: one request at a time, >= 2 s
apart, backoff, disk cache keyed by the exact query) serves every OSM layer. Each layer is its own
:class:`Stage` (streets, buildings, land_use, open_space, trees, pois, transit) so the queue can
report and resume them independently; the raw response is fetched once and reused from cache.

Raw payloads are stored under ``<DATA_ROOT>/raw/osm/...`` with their checksum. Items are WGS84
GeoJSON with the normaliser's estimation info (street widths and building heights keep their
``*_estimated`` flag and method), so quality checks and validators see what was measured and what
was assumed.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar

import httpx
from pingala_common.config import Settings
from pingala_common.storage import LocalStorage, sha256_bytes
from pingala_ingest.adapters.base import Tile
from pingala_ingest.adapters.osm import QUERY_VERSION, OsmOverpassAdapter, OverpassClient
from pingala_ingest.normalise import NormalisedLayers, Projector, normalise
from shapely.geometry import mapping
from shapely.geometry.base import BaseGeometry

from pingala_datahub.cells import Cell
from pingala_datahub.stages.base import Layer, RateLimit, Stage, StageItem, StageResult

SOURCE_ID = "osm_overpass"
LICENCE = "ODbL-1.0"
TERMS_URL = "https://www.openstreetmap.org/copyright"
ATTRIBUTION = "© OpenStreetMap contributors"
#: Bumped when the datahub query or item mapping changes (part of the idempotency key).
MAPPING_VERSION = "dh1"
COORD_DECIMALS = 7

TRANSIT_NODE_TAGS: dict[str, frozenset[str]] = {
    "highway": frozenset({"bus_stop"}),
    "public_transport": frozenset({"platform", "stop_position", "station"}),
    "railway": frozenset({"station", "halt", "tram_stop", "subway_entrance"}),
    "amenity": frozenset({"bus_station", "ferry_terminal"}),
}


class DataHubOsmAdapter(OsmOverpassAdapter):
    """The feature-001 adapter with transit stops added to the query."""

    def build_query(self, tile: Tile) -> str:
        base = super().build_query(tile)
        s, w, n, e = tile.min_lat, tile.min_lon, tile.max_lat, tile.max_lon
        bb = f"{s:.7f},{w:.7f},{n:.7f},{e:.7f}"
        extra = (
            f'  node["highway"="bus_stop"]({bb});\n'
            f'  node["public_transport"]({bb});\n'
            f'  node["railway"~"^(station|halt|tram_stop|subway_entrance)$"]({bb});\n'
        )
        return base.replace(");\nout geom;", extra + ");\nout geom;")


def cell_tile(cell: Cell) -> Tile:
    """Kebab-case tile key for a cell (``g5:3999:-14758`` -> ``g5-3999-m14758``)."""
    lat = f"m{-cell.lat_idx}" if cell.lat_idx < 0 else str(cell.lat_idx)
    lon = f"m{-cell.lon_idx}" if cell.lon_idx < 0 else str(cell.lon_idx)
    return Tile(f"g5-{lat}-{lon}", *cell.bbox)


@dataclass(frozen=True)
class OsmFetch:
    payload: dict[str, Any]
    checksum: str
    storage_uri: str
    osm_base: str
    layers: NormalisedLayers
    requests_made: int


ClientFactory = Callable[[], OverpassClient]


class OsmCellCache:
    """Fetches and normalises one cell once, shared by all OSM layer stages (thread-safe)."""

    def __init__(
        self,
        client_factory: ClientFactory,
        *,
        max_request_km2: float = 1.0,
        max_entries: int = 64,
    ) -> None:
        self.client_factory = client_factory
        self.max_request_km2 = max_request_km2
        self.max_entries = max_entries
        self._entries: OrderedDict[tuple[str, str, bool], OsmFetch] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, cell: Cell, cache_dir: str, refresh: bool = False) -> OsmFetch:
        key = (cell.key, cache_dir, refresh)
        with self._lock:
            if key in self._entries and not refresh:
                self._entries.move_to_end(key)
                return self._entries[key]
            adapter = DataHubOsmAdapter(
                LocalStorage(cache_dir),
                self.client_factory(),
                max_request_km2=self.max_request_km2,
                refresh=refresh,
            )
            tile = cell_tile(cell)
            result = adapter.acquire(tile)
            payload = result.payload
            record = result.records[0]
            fetched = OsmFetch(
                payload=payload,
                checksum=record["checksum"],
                storage_uri=record["storage_uri"],
                osm_base=str(payload.get("osm_base", "")),
                layers=normalise(payload, tile),
                requests_made=result.requests_made,
            )
            self._remember(cell, cache_dir, fetched)
            return fetched

    def _remember(self, cell: Cell, cache_dir: str, fetched: OsmFetch) -> None:
        self._entries[(cell.key, cache_dir, False)] = fetched
        self._entries.move_to_end((cell.key, cache_dir, False))
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)

    def prefetch(self, cells: list[Cell], cache_dir: str, refresh: bool = False) -> None:
        """One polite request set for the whole area (split at ``max_request_km2``) instead of
        one per cell; each cell then keeps the elements that touch it."""
        if not cells:
            return
        with self._lock:
            todo = [
                c for c in cells if refresh or (c.key, cache_dir, False) not in self._entries
            ]
            if not todo:
                return
            boxes = [c.bbox for c in todo]
            digest = hashlib.sha256(",".join(sorted(c.key for c in todo)).encode()).hexdigest()
            union = Tile(
                f"g5u-{digest[:12]}",
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            )
            storage = LocalStorage(cache_dir)
            adapter = DataHubOsmAdapter(
                storage,
                self.client_factory(),
                max_request_km2=self.max_request_km2,
                refresh=refresh,
            )
            result = adapter.acquire(union)
            payload = result.payload
            shared = {k: v for k, v in payload.items() if k not in ("elements", "parts", "bbox")}
            for cell in todo:
                tile = cell_tile(cell)
                cell_payload = {
                    **shared,
                    "bbox": tile.bbox_label,
                    "area_request": union.bbox_label,
                    "elements": _elements_near(payload.get("elements", []), cell),
                }
                raw = json.dumps(cell_payload, sort_keys=True, separators=(",", ":")).encode()
                stored = storage.put_bytes(
                    f"osm/cells/{tile.key}-{sha256_bytes(raw)[7:23]}.json", raw, "application/json"
                )
                fetched = OsmFetch(
                    payload=cell_payload,
                    checksum=stored.checksum,
                    storage_uri=stored.uri,
                    osm_base=str(payload.get("osm_base", "")),
                    layers=normalise(cell_payload, tile),
                    requests_made=result.requests_made,
                )
                self._remember(cell, cache_dir, fetched)


#: Elements within this margin (degrees, about 60 m) of a cell are kept for it.
CELL_MARGIN_DEG = 0.0006


def _element_bounds(el: dict[str, Any]) -> tuple[float, float, float, float] | None:
    points: list[dict[str, float]] = []
    if el.get("type") == "node" and "lon" in el:
        points = [el]
    elif el.get("geometry"):
        points = [p for p in el["geometry"] if p]
    elif el.get("members"):
        points = [p for m in el["members"] for p in (m.get("geometry") or []) if p]
    if not points:
        b = el.get("bounds")
        return (b["minlon"], b["minlat"], b["maxlon"], b["maxlat"]) if b else None
    lons = [p["lon"] for p in points]
    lats = [p["lat"] for p in points]
    return (min(lons), min(lats), max(lons), max(lats))


def _elements_near(elements: list[dict[str, Any]], cell: Cell) -> list[dict[str, Any]]:
    min_lon, min_lat, max_lon, max_lat = cell.bbox
    m = CELL_MARGIN_DEG
    out = []
    for el in elements:
        b = _element_bounds(el)
        if b is None:
            continue
        x_overlap = b[0] <= max_lon + m and b[2] >= min_lon - m
        if x_overlap and b[1] <= max_lat + m and b[3] >= min_lat - m:
            out.append(el)
    return out


def default_client_factory(settings: Settings, *, on_demand: bool = True) -> ClientFactory:
    def make() -> OverpassClient:
        return OverpassClient(
            settings.overpass_url,
            settings.ingest_user_agent,
            timeout_s=(
                min(settings.overpass_timeout_s, 60.0) if on_demand else settings.overpass_timeout_s
            ),
            min_interval_s=max(settings.overpass_min_interval_s, 60.0 / settings.rate_osm_per_min),
            max_retries=2 if on_demand else settings.overpass_max_retries,
            backoff_base_s=5.0 if on_demand else 15.0,
        )

    return make


def recorded_client_factory(payload: dict[str, Any]) -> ClientFactory:
    """Tests: an Overpass client that serves a recorded response (no network)."""
    body = json.dumps(payload).encode()

    def make() -> OverpassClient:
        return OverpassClient(
            "https://overpass.test/api/interpreter",
            "Pingala-test/0.1 (+tests)",
            transport=httpx.MockTransport(lambda _request: httpx.Response(200, content=body)),
            sleep=lambda _s: None,
            min_interval_s=0.0,
        )

    return make


# ---------------------------------------------------------------------------------------------
# Item mapping


def _round(coords: Any) -> Any:
    if isinstance(coords, list | tuple) and coords and isinstance(coords[0], int | float):
        return [round(float(v), COORD_DECIMALS) for v in coords]
    return [_round(c) for c in coords]


def _wgs84(geom: BaseGeometry, projector: Projector) -> dict[str, Any]:
    g = mapping(projector.geometry(geom, inverse=True))
    return {"type": g["type"], "coordinates": _round(g["coordinates"])}


def _osm_ref(short: str | int, default_type: str = "way") -> str:
    """``w123`` / ``r45#1`` / ``n9`` / 123 -> ``osm:way/123`` etc."""
    text = str(short)
    names = {"w": "way", "r": "relation", "n": "node"}
    if text and text[0] in names:
        return f"osm:{names[text[0]]}/{text[1:]}"
    return f"osm:{default_type}/{text}"


def _estimation(method: str, estimated: bool, inputs: dict[str, Any]) -> dict[str, Any] | None:
    if not estimated:
        return None
    confidence = 0.6 if method.startswith("tag:") else 0.4
    if "tile_median" in method or "separate_sidewalks" in method:
        confidence = 0.5
    return {"method": method, "inputs": inputs, "confidence": confidence}


def street_items(layers: NormalisedLayers, projector: Projector) -> list[StageItem]:
    items = []
    for s in layers.streets:
        attrs = {
            "class": s.street_class,
            "width_m": s.width_m,
            "width_estimated": s.width_estimated,
            "width_source": s.width_source,
            "analysis": s.analysis,
            "name": s.name,
            "lanes": s.lanes,
            "oneway": s.oneway,
        }
        items.append(
            StageItem(
                external_ref=_osm_ref(s.osm_id),
                geometry=_wgs84(s.geometry, projector),
                attributes=attrs,
                estimation=_estimation(
                    s.width_source, s.width_estimated, {"class": s.street_class, "lanes": s.lanes}
                ),
            )
        )
    return items


def building_items(layers: NormalisedLayers, projector: Projector) -> list[StageItem]:
    items = []
    for b in layers.buildings:
        attrs = {
            "use": b.use,
            "height_m": b.height_m,
            "floors": b.floors,
            "height_estimated": b.height_estimated,
            "height_source": b.height_source,
            "footprint_area_m2": round(float(b.footprint.area), 1),
        }
        items.append(
            StageItem(
                external_ref=_osm_ref(b.osm_id),
                geometry=_wgs84(b.footprint, projector),
                attributes=attrs,
                estimation=_estimation(b.height_source, b.height_estimated, {"use": b.use}),
            )
        )
    return items


def area_items(features: list[Any], projector: Projector) -> list[StageItem]:
    return [
        StageItem(
            external_ref=_osm_ref(a.osm_id),
            geometry=_wgs84(a.geometry, projector),
            attributes={"kind": a.kind, "area_m2": round(float(a.geometry.area), 1)},
        )
        for a in features
    ]


def point_items(features: list[Any], projector: Projector) -> list[StageItem]:
    return [
        StageItem(
            external_ref=_osm_ref(p.osm_id, "node"),
            geometry=_wgs84(p.geometry, projector),
            attributes={"kind": p.kind, **({"name": p.name} if getattr(p, "name", None) else {})},
        )
        for p in features
    ]


def transit_items(payload: dict[str, Any], cell: Cell) -> list[StageItem]:
    min_lon, min_lat, max_lon, max_lat = cell.bbox
    items = []
    for el in payload.get("elements", []):
        if el.get("type") != "node":
            continue
        tags = el.get("tags") or {}
        kind = next(
            (f"{k}={tags[k]}" for k, values in TRANSIT_NODE_TAGS.items() if tags.get(k) in values),
            None,
        )
        lon, lat = el.get("lon"), el.get("lat")
        if kind is None or lon is None or lat is None:
            continue
        if not (min_lon <= lon < max_lon and min_lat <= lat < max_lat):
            continue
        attrs: dict[str, Any] = {"kind": kind}
        if tags.get("name"):
            attrs["name"] = tags["name"]
        items.append(
            StageItem(
                external_ref=f"osm:node/{el['id']}",
                geometry={
                    "type": "Point",
                    "coordinates": [round(lon, COORD_DECIMALS), round(lat, COORD_DECIMALS)],
                },
                attributes=attrs,
            )
        )
    return items


# ---------------------------------------------------------------------------------------------
# Stages


class OsmLayerStage(Stage):
    source_id = SOURCE_ID
    speed = "fast"
    licence = LICENCE
    terms_url = TERMS_URL
    attribution = ATTRIBUTION
    access_mode = "official_api"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=20, max_concurrent=1)
    empty_message: ClassVar[str] = "OpenStreetMap has nothing mapped for this layer here."

    def __init__(self, cache: OsmCellCache) -> None:
        self.cache = cache

    def source_version(self) -> str:
        return f"overpass/{QUERY_VERSION}/{MAPPING_VERSION}"

    def items(self, fetched: OsmFetch, cell: Cell) -> list[StageItem]:
        raise NotImplementedError

    def prefetch(self, cells: list[Cell], *, cache_dir: str, refresh: bool = False) -> None:
        self.cache.prefetch(cells, cache_dir, refresh)

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        fetched = self.cache.get(cell, cache_dir, refresh)
        items = sorted(self.items(fetched, cell), key=lambda i: i.external_ref)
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
            checksum=fetched.checksum,
            raw_uri=fetched.storage_uri,
            items=items,
            missing=not items,
            message="" if items else self.empty_message,
        )

    def detail(self, cell: Cell, cache_dir: str) -> dict[str, Any]:
        fetched = self.cache.get(cell, cache_dir)
        return {"osm_base": fetched.osm_base, "query_version": QUERY_VERSION}


def _projector(fetched: OsmFetch) -> Projector:
    return Projector(int(fetched.layers.crs.split(":")[1]))


class OsmStreetsStage(OsmLayerStage):
    layer: Layer = "streets"
    empty_message = "No streets are mapped in OpenStreetMap here."

    def items(self, fetched: OsmFetch, cell: Cell) -> list[StageItem]:
        return street_items(fetched.layers, _projector(fetched))


class OsmBuildingsStage(OsmLayerStage):
    layer: Layer = "buildings"
    empty_message = "No buildings are mapped in OpenStreetMap here."

    def items(self, fetched: OsmFetch, cell: Cell) -> list[StageItem]:
        return building_items(fetched.layers, _projector(fetched))


class OsmLandUseStage(OsmLayerStage):
    layer: Layer = "land_use"
    empty_message = "No land use is mapped in OpenStreetMap here."

    def items(self, fetched: OsmFetch, cell: Cell) -> list[StageItem]:
        return area_items(fetched.layers.land_use, _projector(fetched))


class OsmOpenSpaceStage(OsmLayerStage):
    layer: Layer = "open_space"
    empty_message = "No parks or open spaces are mapped in OpenStreetMap here."

    def items(self, fetched: OsmFetch, cell: Cell) -> list[StageItem]:
        return area_items(fetched.layers.open_space, _projector(fetched))


class OsmTreesStage(OsmLayerStage):
    layer: Layer = "trees"
    empty_message = "No trees are mapped in OpenStreetMap here."

    def items(self, fetched: OsmFetch, cell: Cell) -> list[StageItem]:
        return point_items(fetched.layers.trees, _projector(fetched))


class OsmPoisStage(OsmLayerStage):
    layer: Layer = "pois"
    empty_message = "No places (shops, amenities) are mapped in OpenStreetMap here."

    def items(self, fetched: OsmFetch, cell: Cell) -> list[StageItem]:
        return point_items(fetched.layers.pois, _projector(fetched))


class OsmTransitStage(OsmLayerStage):
    layer: Layer = "transit"
    empty_message = "No transit stops are mapped in OpenStreetMap here."

    def items(self, fetched: OsmFetch, cell: Cell) -> list[StageItem]:
        return transit_items(fetched.payload, cell)


OSM_STAGE_CLASSES: tuple[type[OsmLayerStage], ...] = (
    OsmStreetsStage,
    OsmBuildingsStage,
    OsmLandUseStage,
    OsmOpenSpaceStage,
    OsmTreesStage,
    OsmPoisStage,
    OsmTransitStage,
)
