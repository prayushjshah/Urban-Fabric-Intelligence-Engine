"""Local city data for a site (feature 002, T024, RFC-0002).

When a site is confirmed at a known location, the site service asks the Data Hub whether local
data exists (``GET /coverage``). If the streets, buildings and land use aren't there yet, it starts
on-demand collection (``POST /collections``) and marks ``SiteContext.local_data`` as collecting.
Later reads of the site check the collection; once the fast layers are ready the site gets:

- ``local_data`` with the status (provisional / verified), per-layer status, the data version of
  every cell and a plain notice when the data is not yet checked by a professional;
- adjacent roads from the resolved street layer **only when the designer gave none** (their widths
  feed the code pack's road-width input) and neighbouring building footprints — but only while the
  site is still ``confirmed``: a site with constraints applied is never changed silently
  (Constitution VI); its ``local_data`` status still updates.

Calls are signed as the site service acting for the project's organisation (``org_id`` passed
through from the gateway), so collections and review areas belong to the designer's organisation
and its validators see them; without an organisation the service's own (``pingala-site``) is used.
The site's bbox, id and, once rules are applied, its code pack and inputs are recorded with the
Data Hub (``POST /usage``) so the designer is told when verified data changes their limits.

The Data Hub is optional: with ``DATAHUB_URL`` unset nothing changes (feature-001 behaviour); when
it is set but unreachable, ``local_data.status`` is ``unavailable`` with a plain notice and the
designer keeps designing with their own inputs.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

import httpx
from pingala_common.config import Settings, get_settings
from pingala_common.geometry import to_geojson
from shapely.geometry import LineString, MultiLineString, Polygon, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform

from pingala_site import georef, zoning
from pingala_site.context import RoadInput, default_class

log = logging.getLogger("pingala.site.localdata")

CORE_LAYERS = ("streets", "buildings", "land_use")
SITE_ORG = "pingala-site"
#: Only locations the designer actually gave are used to fetch data (not "assumed" CAD origins).
KNOWN_BASES = ("geographic", "declared_crs", "user_pin")
ROAD_SEARCH_M = 20.0
ROAD_CLIP_M = 60.0
MAX_ROADS = 8
NEIGHBOUR_RADIUS_M = 120.0
#: storey height for a neighbour whose height has to be estimated from its floors (the kernel's)
NEIGHBOUR_FLOOR_M = 3.2
MAX_NEIGHBOURS = 300
MIN_ROAD_LENGTH_M = 10.0
#: RFC-0012: surrounding streets within this band are handed to the kernel (context.streets)
CONTEXT_BAND_M = 300.0
MAX_CONTEXT_STREETS = 1500
MAX_CONTEXT_FEATURES = 200
MIN_CONTEXT_STREET_M = 5.0
SOURCE_RE = re.compile(r"^[a-z0-9_.:-]{1,64}$")
#: OSM highway class -> context street class (the street network the kernel continues).
CONTEXT_CLASSES = {
    "motorway": "arterial",
    "trunk": "arterial",
    "primary": "arterial",
    "secondary": "collector",
    "tertiary": "collector",
    "busway": "collector",
    "unclassified": "local",
    "residential": "local",
    "road": "local",
    "living_street": "lane",
    "pedestrian": "pedestrian",
}
#: land-use kinds -> context feature kinds (RFC-0012)
FEATURE_KINDS = {
    "natural=water": "water",
    "water": "water",
    "reservoir": "water",
    "landuse=reservoir": "water",
    "basin": "water",
    "landuse=basin": "water",
    "railway": "rail",
    "landuse=railway": "rail",
}

COLLECTING_NOTICE = "Getting local data for this place (streets, buildings, land use)…"
PROVISIONAL_NOTICE = (
    "Based on local data validated for use: streets, buildings and land use come from open "
    "sources, with their source and date recorded. It has not been through our own "
    "two-person review."
)
RETURNED_NOTICE = (
    "Local data for this place was returned to review; it is provisional until checked again."
)
UNAVAILABLE_NOTICE = (
    "We couldn't get local data for this place right now. You can still design: add the adjacent "
    "roads yourself, and we'll try again when you reopen the site."
)
MISSING_NOTICE = "Some local data is missing here ({layers}); add what you know yourself."

#: OSM highway class -> SiteContext road class.
ROAD_CLASSES = {
    "motorway": "arterial",
    "trunk": "arterial",
    "primary": "arterial",
    "secondary": "collector",
    "tertiary": "collector",
    "unclassified": "local",
    "residential": "local",
    "road": "local",
    "busway": "collector",
    "living_street": "lane",
    "service": "lane",
    "pedestrian": "pedestrian",
}


@dataclass
class LocalDataState:
    collection_id: str | None = None
    local_data: dict[str, Any] | None = None
    roads: list[RoadInput] = field(default_factory=list)
    neighbours: list[dict[str, Any]] = field(default_factory=list)
    #: RFC-0012: surrounding street centrelines and water/rail features (context band)
    streets: list[dict[str, Any]] = field(default_factory=list)
    features: list[dict[str, Any]] = field(default_factory=list)
    #: W2a: zoning land use mapped in the context band (evidence for the code's zone)
    land_use: zoning.LandUse | None = None
    #: False while the collection still runs after the core layers were shown (slower sources,
    #: e.g. extra building footprints, are picked up on a later read).
    final: bool = True
    #: Organisation the site belongs to (Data Hub calls act for it) and the ids used for notices.
    org_id: str | None = None
    project_id: str | None = None
    site_id: str | None = None


class DataHubClient:
    """Signed calls to the Data Hub (in process or over HTTP)."""

    def __init__(self, http: httpx.AsyncClient, secret: str) -> None:
        self.http = http
        self.secret = secret

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> DataHubClient | None:
        settings = settings or get_settings()
        url = (settings.datahub_url or "").strip()
        if not url:
            return None
        if url == "inprocess":
            from pingala_datahub.app import shared_app

            http = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=shared_app()),
                base_url="http://datahub.local",
                timeout=30,
            )
        else:
            http = httpx.AsyncClient(base_url=url, timeout=15)
        return cls(http, settings.service_secret())

    def _headers(self, org_id: str | None = None) -> dict[str, str]:
        from pingala_datahub.actor import service_actor, sign_actor

        return sign_actor(service_actor("site", org_id or SITE_ORG), self.secret)

    async def get(self, path: str, *, org_id: str | None = None, **params: Any) -> Any:
        response = await self.http.get(path, params=params or None, headers=self._headers(org_id))
        response.raise_for_status()
        return response.json()

    async def post(self, path: str, body: dict[str, Any], *, org_id: str | None = None) -> Any:
        response = await self.http.post(path, json=body, headers=self._headers(org_id))
        response.raise_for_status()
        return response.json()


# ---------------------------------------------------------------------------------------------
# geometry helpers


def site_bbox_wgs84(geometry: BaseGeometry, crs: str) -> tuple[float, float, float, float]:
    move = georef.point_transformer(crs, "EPSG:4326")
    lonlat = transform(lambda x, y, z=None: move(x, y), geometry)
    minx, miny, maxx, maxy = lonlat.bounds
    return (round(minx, 7), round(miny, 7), round(maxx, 7), round(maxy, 7))


def _to_site_crs(geojson: dict[str, Any], crs: str) -> BaseGeometry:
    move = georef.point_transformer("EPSG:4326", crs)
    return transform(lambda x, y, z=None: move(x, y), shape(geojson))


def _longest_line(geom: BaseGeometry) -> LineString | None:
    if isinstance(geom, LineString):
        return geom if not geom.is_empty else None
    if isinstance(geom, MultiLineString):
        parts = [g for g in geom.geoms if not g.is_empty]
        return max(parts, key=lambda g: g.length) if parts else None
    return None


def roads_from_streets(
    features: list[dict[str, Any]], boundary: BaseGeometry, crs: str
) -> list[RoadInput]:
    """Streets running along the site, clipped near it, closest first (deterministic)."""
    ring = boundary.boundary
    clip = boundary.buffer(ROAD_CLIP_M)
    found: dict[str, tuple[float, RoadInput]] = {}
    for feature in features:
        props = feature.get("properties") or {}
        cls = str(props.get("class", "")).removesuffix("_link")
        if cls not in ROAD_CLASSES or not props.get("analysis", True):
            continue
        if not feature.get("geometry") or feature["geometry"].get("type") != "LineString":
            continue
        width = float(props.get("width_m") or 0)
        if not 0 < width <= 200:
            continue
        line = _to_site_crs(feature["geometry"], crs)
        distance = line.distance(ring)
        if distance > max(ROAD_SEARCH_M, width / 2 + 10.0) or line.within(boundary):
            continue
        clipped = _longest_line(line.intersection(clip))
        if clipped is None or clipped.length < MIN_ROAD_LENGTH_M:
            continue
        ref = str(props.get("external_ref") or feature.get("id"))
        road = RoadInput.model_validate(
            {
                "width_m": round(width, 2),
                "geometry": to_geojson(clipped, ndigits=3),
                "class": ROAD_CLASSES.get(cls) or default_class(width),
                "name": props.get("name") or None,
                "width_estimated": bool(props.get("width_estimated", True)),
            }
        )
        if ref not in found or distance < found[ref][0]:
            found[ref] = (distance, road)
    ordered = sorted(found.items(), key=lambda kv: (kv[1][0], kv[0]))
    return [road for _, (_, road) in ordered[:MAX_ROADS]]


def _parts(geom: BaseGeometry) -> list[LineString]:
    if isinstance(geom, LineString):
        return [geom] if not geom.is_empty else []
    if hasattr(geom, "geoms"):
        return [p for g in geom.geoms for p in _parts(g)]
    return []


def context_streets_from(
    features: list[tuple[dict[str, Any], str | None]], boundary: BaseGeometry, crs: str
) -> list[dict[str, Any]]:
    """``SiteContext.context.streets`` (RFC-0012): street centrelines in the context band.

    ``features`` are resolved street features with the data version of the cell they came from.
    Each street is clipped to the band (``CONTEXT_BAND_M`` around the site, outside it), so a
    street crossing the site gives two ends at its boundary the kernel can join again. Footways,
    paths, cycleways and service roads are left out (they are not part of the street network the
    kernel continues). Streets are deduplicated across cells and ordered deterministically."""
    band = boundary.buffer(CONTEXT_BAND_M)
    found: dict[tuple[str, int], tuple[float, dict[str, Any]]] = {}
    for feature, version_id in features:
        props = feature.get("properties") or {}
        cls = str(props.get("class", "")).removesuffix("_link")
        if cls not in CONTEXT_CLASSES:
            continue
        geom = feature.get("geometry") or {}
        if geom.get("type") not in ("LineString", "MultiLineString"):
            continue
        width = float(props.get("width_m") or 0)
        if not 0 < width <= 200:
            continue
        line = _to_site_crs(geom, crs)
        if not line.intersects(band):
            continue
        outside = line.intersection(band).difference(boundary)
        ref = str(props.get("external_ref") or feature.get("id"))
        source = str(props.get("source_id") or "datahub").lower()
        if not SOURCE_RE.match(source):
            source = "datahub"
        for k, part in enumerate(_parts(outside)):
            part = part.simplify(0.5)
            if part.length < MIN_CONTEXT_STREET_M:
                continue
            record: dict[str, Any] = {
                "geometry": to_geojson(part, ndigits=3),
                "class": CONTEXT_CLASSES[cls],
                "width_m": round(width, 2),
                "width_estimated": bool(props.get("width_estimated", True)),
                "source": source,
            }
            if props.get("name"):
                record["name"] = str(props["name"])[:200]
            if version_id:
                record["version_id"] = version_id
            key = (ref, k)
            if key not in found:
                found[key] = (part.distance(boundary), record)
    ordered = sorted(found.items(), key=lambda kv: (kv[1][0], kv[0]))
    return [record for _, (_, record) in ordered[:MAX_CONTEXT_STREETS]]


def context_features_from(
    features: list[tuple[dict[str, Any], str | None]], boundary: BaseGeometry, crs: str
) -> list[dict[str, Any]]:
    """``SiteContext.context.features`` (RFC-0012): water and rail land in and around the site,
    from the land-use layer. Protected trees are not in open data; designers add them."""
    band = boundary.buffer(CONTEXT_BAND_M)
    out: list[tuple[float, str, dict[str, Any]]] = []
    seen: set[str] = set()
    for feature, version_id in features:
        props = feature.get("properties") or {}
        kind = FEATURE_KINDS.get(str(props.get("kind") or ""))
        geom = feature.get("geometry") or {}
        ref = str(props.get("external_ref") or feature.get("id"))
        if kind is None or ref in seen or geom.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        seen.add(ref)
        shape_ = _to_site_crs(geom, crs)
        if not shape_.is_valid:
            shape_ = shape_.buffer(0)
        clipped = shape_.intersection(band)
        polys = [clipped] if isinstance(clipped, Polygon) else list(getattr(clipped, "geoms", []))
        for k, poly in enumerate(p for p in polys if isinstance(p, Polygon) and p.area >= 20):
            source = str(props.get("source_id") or "datahub").lower()
            record: dict[str, Any] = {
                "kind": kind,
                "geometry": to_geojson(poly.simplify(0.5), ndigits=3),
                "source": source if SOURCE_RE.match(source) else "datahub",
            }
            if props.get("name"):
                record["name"] = str(props["name"])[:200]
            if version_id:
                record["version_id"] = version_id
            out.append((poly.distance(boundary), f"{ref}:{k}", record))
    out.sort(key=lambda t: (t[0], t[1]))
    return [record for _, _, record in out[:MAX_CONTEXT_FEATURES]]


def neighbours_from_buildings(
    features: list[dict[str, Any]], boundary: BaseGeometry, crs: str
) -> list[dict[str, Any]]:
    near = boundary.buffer(NEIGHBOUR_RADIUS_M)
    seen: set[str] = set()
    out: list[tuple[float, str, dict[str, Any]]] = []
    for feature in features:
        props = feature.get("properties") or {}
        ref = str(props.get("external_ref") or feature.get("id"))
        geom_json = feature.get("geometry") or {}
        if ref in seen or geom_json.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        seen.add(ref)
        footprint = _to_site_crs(geom_json, crs)
        if footprint.geom_type == "MultiPolygon":
            footprint = max(footprint.geoms, key=lambda g: g.area)
        if not isinstance(footprint, Polygon) or not footprint.is_valid:
            continue
        if not footprint.intersects(near) or footprint.intersection(boundary).area > 1.0:
            continue
        record: dict[str, Any] = {"footprint": to_geojson(footprint, ndigits=3)}
        if props.get("height_m") is not None:
            record["height_m"] = round(float(props["height_m"]), 2)
            record["height_estimated"] = bool(props.get("height_estimated", True))
        else:  # every neighbour has a height: from its floors, else a typical 3 floors, estimated
            floors = props.get("floors")
            storeys = int(floors) if isinstance(floors, int | float) and floors > 0 else 3
            record["height_m"] = round(storeys * NEIGHBOUR_FLOOR_M, 2)
            record["height_estimated"] = True
        out.append((footprint.distance(boundary), ref, record))
    out.sort(key=lambda t: (t[0], t[1]))
    return [record for _, _, record in out[:MAX_NEIGHBOURS]]


# ---------------------------------------------------------------------------------------------
# service


class LocalDataService:
    def __init__(self, client: DataHubClient | None) -> None:
        self.client = client

    @classmethod
    def from_settings(cls) -> LocalDataService:
        try:
            return cls(DataHubClient.from_settings())
        except Exception:  # a broken Data Hub must never break the site service
            log.exception("Data Hub client could not be created")
            return cls(None)

    @property
    def enabled(self) -> bool:
        return self.client is not None

    async def start(
        self,
        geometry: BaseGeometry,
        crs: str,
        basis: str,
        project_id: str | None,
        *,
        org_id: str | None = None,
        site_id: str | None = None,
    ) -> LocalDataState | None:
        """On confirm: check coverage, trigger collection if needed, resolve if ready."""
        if self.client is None or basis not in KNOWN_BASES:
            return None
        bbox = site_bbox_wgs84(geometry, crs)
        ids: dict[str, Any] = {"org_id": org_id, "project_id": project_id, "site_id": site_id}
        try:
            coverage = await self.client.get(
                "/coverage", org_id=org_id, bbox=",".join(map(str, bbox))
            )
            if coverage.get("core_ready"):
                state = LocalDataState(**ids)
                await self._resolve(state, geometry, crs)
                await self.register_usage(state, geometry, crs)
                return state
            body: dict[str, Any] = {"bbox": list(bbox)}
            if project_id:
                body["project_id"] = project_id
            accepted = await self.client.post("/collections", body, org_id=org_id)
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("Data Hub unavailable: %s", exc)
            return LocalDataState(local_data=unavailable(), **ids)
        state = LocalDataState(
            collection_id=accepted["collection_id"],
            local_data=collecting(accepted["collection_id"]),
            **ids,
        )
        await self.register_usage(state, geometry, crs)
        return state

    async def register_usage(
        self,
        state: LocalDataState,
        geometry: BaseGeometry,
        crs: str,
        *,
        code_pack: str | None = None,
        inputs: dict[str, Any] | None = None,
    ) -> bool:
        """Tell the Data Hub which project's site uses this place (and, once rules are applied,
        its code pack and inputs) so the designer is notified when verified data changes their
        limits. Best effort: never breaks the site service."""
        if self.client is None or not state.project_id:
            return False
        body: dict[str, Any] = {
            "project_id": state.project_id,
            "bbox": list(site_bbox_wgs84(geometry, crs)),
        }
        if state.site_id:
            body["site_id"] = state.site_id
        if code_pack:
            body["code_pack"] = code_pack
        if inputs is not None:
            body["inputs"] = {
                k: v for k, v in inputs.items() if isinstance(v, str | int | float | bool)
            }
        try:
            await self.client.post("/usage", body, org_id=state.org_id)
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("Data Hub usage not recorded: %s", exc)
            return False
        return True

    async def refresh(self, state: LocalDataState, geometry: BaseGeometry, crs: str) -> bool:
        """While collecting: check progress; returns True when (more) data became available.

        The site shows local data as soon as the core layers (streets, buildings, land use) are
        stored, and reads it once more when the whole collection has finished."""
        if self.client is None or state.local_data is None or not state.collection_id:
            return False
        if state.local_data["status"] != "collecting" and state.final:
            return False
        try:
            collection = await self.client.get(
                f"/collections/{state.collection_id}", org_id=state.org_id
            )
            running = collection["status"] in ("queued", "running")
            if running:
                bbox = site_bbox_wgs84(geometry, crs)
                coverage = await self.client.get(
                    "/coverage", org_id=state.org_id, bbox=",".join(map(str, bbox))
                )
                if not coverage.get("core_ready") or not state.final:
                    return False
            await self._resolve(state, geometry, crs)
            state.final = not running
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            log.warning("Data Hub unavailable while refreshing: %s", exc)
            state.local_data = unavailable()
            return False
        return True

    async def _resolve(self, state: LocalDataState, geometry: BaseGeometry, crs: str) -> None:
        assert self.client is not None
        streets: list[dict[str, Any]] = []
        buildings: list[dict[str, Any]] = []
        cells: list[dict[str, str]] = []
        layer_versions: dict[str, set[str]] = {layer: set() for layer in CORE_LAYERS}
        statuses: list[str] = []
        missing: set[str] = set()
        near = geometry.buffer(NEIGHBOUR_RADIUS_M)
        near_bbox = site_bbox_wgs84(near, crs)
        wanted = await self.client.get(
            "/coverage", org_id=state.org_id, bbox=",".join(map(str, near_bbox))
        )
        context_streets: list[tuple[dict[str, Any], str | None]] = []
        land_use: list[tuple[dict[str, Any], str | None]] = []
        near_keys = {cell["key"] for cell in wanted["cells"]}
        for cell in wanted["cells"]:
            if cell["status"] in ("none", "collecting"):
                missing.update(CORE_LAYERS)
                continue
            resolved = await self.client.get(
                f"/cells/{cell['key']}/resolved",
                org_id=state.org_id,
                layers=",".join(CORE_LAYERS),
            )
            statuses.append(resolved["status"])
            if resolved.get("version_id"):
                cells.append({"cell_key": cell["key"], "version_id": resolved["version_id"]})
                for layer in CORE_LAYERS:
                    layer_versions[layer].add(resolved["version_id"])
            missing.update(resolved.get("missing_layers", []))
            cell_streets = resolved["layers"].get("streets", {}).get("features", [])
            streets.extend(cell_streets)
            buildings.extend(resolved["layers"].get("buildings", {}).get("features", []))
            version = resolved.get("version_id")
            context_streets.extend((f, version) for f in cell_streets)
            land_use.extend(
                (f, version) for f in resolved["layers"].get("land_use", {}).get("features", [])
            )
        # RFC-0012: the wider context band. Cells only there feed context.streets/features (and
        # are pinned in local_data.cells); they don't change the status of the site's own data.
        band_bbox = site_bbox_wgs84(geometry.buffer(CONTEXT_BAND_M), crs)
        band = await self.client.get(
            "/coverage", org_id=state.org_id, bbox=",".join(map(str, band_bbox))
        )
        for cell in band["cells"]:
            if cell["key"] in near_keys or cell["status"] in ("none", "collecting"):
                continue
            resolved = await self.client.get(
                f"/cells/{cell['key']}/resolved",
                org_id=state.org_id,
                layers="streets,land_use",
            )
            version = resolved.get("version_id")
            if version:
                cells.append({"cell_key": cell["key"], "version_id": version})
            layers = resolved.get("layers", {})
            context_streets.extend(
                (f, version) for f in layers.get("streets", {}).get("features", [])
            )
            land_use.extend((f, version) for f in layers.get("land_use", {}).get("features", []))
        status = _weakest(statuses) if statuses else "unavailable"
        state.local_data = describe(status, cells, layer_versions, missing, state.collection_id)
        state.roads = roads_from_streets(streets, geometry, crs)
        state.neighbours = neighbours_from_buildings(buildings, geometry, crs)
        state.streets = context_streets_from(context_streets, geometry, crs)
        state.features = context_features_from(land_use, geometry, crs)
        state.land_use = zoning.land_use(land_use, geometry, crs, CONTEXT_BAND_M)


def _weakest(statuses: list[str]) -> str:
    order = ("returned_to_review", "provisional", "verified")
    known = [s for s in statuses if s in order]
    return min(known, key=order.index) if known else "provisional"


def collecting(collection_id: str) -> dict[str, Any]:
    return {
        "status": "collecting",
        "layers": [{"layer": layer, "status": "collecting"} for layer in CORE_LAYERS],
        "collection_id": collection_id,
        "notice": COLLECTING_NOTICE,
    }


def unavailable() -> dict[str, Any]:
    return {
        "status": "unavailable",
        "layers": [{"layer": layer, "status": "missing"} for layer in CORE_LAYERS],
        "notice": UNAVAILABLE_NOTICE,
    }


def describe(
    status: str,
    cells: list[dict[str, str]],
    layer_versions: dict[str, set[str]],
    missing: set[str],
    collection_id: str | None,
) -> dict[str, Any]:
    layers = []
    for layer in CORE_LAYERS:
        entry: dict[str, Any] = {
            "layer": layer,
            "status": "missing" if layer in missing else status,
        }
        versions = sorted(layer_versions.get(layer, ()))
        if len(versions) == 1 and layer not in missing:
            entry["version_id"] = versions[0]
        layers.append(entry)
    out: dict[str, Any] = {
        "status": status,
        "layers": layers,
        "cells": sorted(cells, key=lambda c: c["cell_key"]),
    }
    if collection_id:
        out["collection_id"] = collection_id
    notices = []
    if status == "provisional":
        notices.append(PROVISIONAL_NOTICE)
    elif status == "returned_to_review":
        notices.append(RETURNED_NOTICE)
    elif status == "unavailable":
        notices.append(UNAVAILABLE_NOTICE)
    missing_core = [layer.replace("_", " ") for layer in CORE_LAYERS if layer in missing]
    if missing_core:
        notices.append(MISSING_NOTICE.format(layers=", ".join(missing_core)))
    if notices:
        out["notice"] = " ".join(notices)
    return out
