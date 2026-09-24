"""Validated Data Hub areas become analysed precedent samples (FR-045 precedent refresh).

Flow for one background area (a priority-queue neighbourhood, about 500 m square)::

    library versions of its cells (resolved snapshots: validator corrections applied)
      -> one area layer bundle (``pingala-layers/0.1``, local UTM metres; official measured heights
         matched onto the footprints)
      -> M2 analyses (``pingala_fabric.analyse.analyse_layers``: metrics + FormVector)
      -> UPS CitySample (layers manifest with a ``store://`` URI, every source dataset with its
         source version and licence) + knowledge entry with the compact search headline
      -> the analysed library index (``LIBRARY_DIR/index.json``) that precedent search loads.

Policy (owner rule): only VALIDATED data enters the precedent library by default, i.e. areas whose
cells all point at a merged ``LibraryVersion``. ``include_provisional=True`` (CLI
``pingala library build --include-provisional``) also indexes areas that are still provisional, for
internal preview; those samples carry ``data_status: "provisional"`` and the knowledge index names
them "... (provisional data)", so a designer is always told. Only background areas are used:
on-demand areas are client sites and never become shared precedents.

Vectors: form is measured (``origin: analysed``); feel stays the synthetic-seed placeholder with
confidence capped at 0.3 until M3 perception exists (never presented as measured).

Idempotent and versioned: a sample's id is derived from the area and the exact data state of its
cells (library version ids, or ``provisional:<collection>`` plus the corrections applied), so the
same data always yields the same sample id; the index entry records a fingerprint (data state,
metadata, analysis versions, pipeline version) and a build is skipped when it is unchanged. A merge
builds (or replaces) the sample; a rollback rebuilds it from the version now current (so the
sample, and its id, revert), or removes it when the area is no longer validated. Each build is
appended to the entry's ``history``.

Entry points: :func:`sync_library` (CLI ``pingala library build``), :func:`merge_hook` /
:func:`rollback_hook` (Data Hub review hooks), :func:`library_summary` (CLI ``pingala library
list``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import statistics
import time
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

import shapely
from pingala_common.config import Settings
from pingala_common.storage import legacy_storage_uri
from pingala_schema import validate
from pingala_schema.factories import fid
from pingala_schema.invariants import check_layer_datasets
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.strtree import STRtree
from sqlalchemy import select
from sqlalchemy.orm import Session

from pingala_datahub import library
from pingala_datahub.models import Area, AreaVersion, Cell, LibraryVersion, SourceDataset, iso

log = logging.getLogger(__name__)

#: Version of this area -> sample pipeline (stamped on the layers manifest and the index).
PIPELINE_VERSION: Final = "0.1.0"
ORIGIN: Final = "datahub"
KEY_PREFIX: Final = "dh-"
LAYERS_FORMAT: Final = "pingala-layers/0.1"
#: Data Hub layers a precedent sample is built from.
BUILD_LAYERS: Final = (
    "streets", "buildings", "heights", "land_use", "open_space", "trees", "pois", "transit",
    "plan_zones",
)
#: Data Hub layer -> UPS ``DatasetRecord.kind``.
DATASET_KIND: Final[dict[str, str]] = {
    "streets": "streets",
    "buildings": "footprints",
    "heights": "heights",
    "land_use": "land_use",
    "open_space": "open_space",
    "trees": "trees",
    "pois": "pois",
    "transit": "pois",
    "plan_zones": "land_use",
}
#: 100 m raster estimates: never used as a building height (shown through quality flags only).
SKIP_HEIGHT_SOURCES: Final = ("ghsl",)
#: An official footprint gives its height to the building it overlaps by at least this IoU
#: (same threshold as the validation window's official evidence).
OFFICIAL_MATCH_IOU: Final = 0.3
#: An official footprint that matches nothing is added as a building when at most this share of
#: it is already covered by other buildings (fills gaps; never double-counts).
GAP_FILL_MAX_COVERED: Final = 0.2
STREET_NEAR_M: Final = 50.0  # same band as the M1 normaliser
MIN_BUILDING_AREA_M2: Final = 2.0
HISTORY_LIMIT: Final = 20
LANES_DEFAULT: Final = ("background",)

#: Measured tags (derived from the metrics, recorded as such in ``measured_tags``).
GRID_MAX_ENTROPY: Final = 0.6
LOW_RISE_MAX_M: Final = 12.0
MID_RISE_MAX_M: Final = 30.0
MIN_BUILDINGS_FOR_HEIGHT_TAG: Final = 10
MIN_MEASURED_HEIGHT_SHARE: Final = 0.5
HEIGHT_BANDS: Final = frozenset({"low-rise", "mid-rise", "high-rise"})

DataStatus = Literal["verified", "provisional"]
Action = Literal["built", "unchanged", "removed", "skipped", "failed"]
Progress = Callable[["BuildOutcome"], None]

# ---------------------------------------------------------------------------------------------
# Place metadata. Country and Koppen climate are not collected by the Data Hub, so they come from
# the curated seed library (areas tagged with a seed key) or this table. Unknown city -> the area
# is skipped with a clear message rather than guessing.

#: city (lower case, as written before " - " in the area name) -> (ISO country, region, Koppen)
CITY_INFO: Final[dict[str, tuple[str, str, str]]] = {
    "new york": ("US", "north_america", "Cfa"),
    "copenhagen": ("DK", "europe", "Cfb"),
    "amsterdam": ("NL", "europe", "Cfb"),
    "rotterdam": ("NL", "europe", "Cfb"),
    "paris": ("FR", "europe", "Cfb"),
    "london": ("GB", "europe", "Cfb"),
    "singapore": ("SG", "southeast_asia", "Af"),
    "helsinki": ("FI", "europe", "Dfb"),
    "stockholm": ("SE", "europe", "Dfb"),
    "barcelona": ("ES", "europe", "Csa"),
    "berlin": ("DE", "europe", "Cfb"),
    "zurich": ("CH", "europe", "Cfb"),
    "mumbai": ("IN", "south_asia", "Am"),
    "pune": ("IN", "south_asia", "Aw"),
    "ahmedabad": ("IN", "south_asia", "BSh"),
    "nashik": ("IN", "south_asia", "Aw"),
    "chandigarh": ("IN", "south_asia", "Cwa"),
    "delhi": ("IN", "south_asia", "Cwa"),
    "jaipur": ("IN", "south_asia", "BSh"),
    "kochi": ("IN", "south_asia", "Am"),
    "varanasi": ("IN", "south_asia", "Cwa"),
    "lalitpur": ("NP", "south_asia", "Cwb"),
    "beijing": ("CN", "east_asia", "Dwa"),
    "kyoto": ("JP", "east_asia", "Cfa"),
    "tokyo": ("JP", "east_asia", "Cfa"),
    "hanoi": ("VN", "southeast_asia", "Cwa"),
    "istanbul": ("TR", "west_asia", "Csa"),
    "yazd": ("IR", "west_asia", "BWh"),
    "cairo": ("EG", "africa", "BWh"),
    "lamu": ("KE", "africa", "As"),
    "marrakech": ("MA", "africa", "BSh"),
    "zanzibar": ("TZ", "africa", "Aw"),
    "buenos aires": ("AR", "latin_america", "Cfa"),
    "cartagena": ("CO", "latin_america", "Aw"),
    "havana": ("CU", "latin_america", "Aw"),
    "oaxaca": ("MX", "latin_america", "Cwb"),
    "siena": ("IT", "europe", "Csa"),
    "savannah": ("US", "north_america", "Cfa"),
    "melbourne": ("AU", "oceania", "Cfb"),
}
#: Queue tags that name a place, a code pack or the queue itself (not a morphology).
ADMIN_TAGS: Final = frozenset(
    {
        "reference", "precedent", "dcpr", "udcpr", "gdcr", "usa", "uk", "nyc", "india",
        "denmark", "netherlands", "france", "singapore", "finland", "sweden", "spain", "germany",
        "switzerland",
    }
)
ERA_TAGS: Final = frozenset(
    {"medieval", "contemporary", "colonial", "victorian", "modernist", "19th-century"}
)


class MetadataMissing(ValueError):
    """The area's city is unknown, so country / climate cannot be stated honestly."""


# ---------------------------------------------------------------------------------------------
# Results


@dataclass
class BuildOutcome:
    area_id: str
    name: str
    action: Action
    key: str | None = None
    data_status: str | None = None
    sample_id: str | None = None
    seconds: float = 0.0
    message: str = ""
    headline: list[dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "area_id": self.area_id,
            "name": self.name,
            "action": self.action,
            "key": self.key,
            "data_status": self.data_status,
            "sample_id": self.sample_id,
            "seconds": round(self.seconds, 3),
            "message": self.message,
            "headline": self.headline,
        }


@dataclass(frozen=True)
class AreaState:
    status: Literal["verified", "provisional", "not_ready"]
    reason: str = ""


# ---------------------------------------------------------------------------------------------
# Helpers


def utcnow_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def slug(text: str) -> str:
    """Kebab-case ASCII (``"Copenhagen - Nørrebro"`` -> ``"copenhagen-norrebro"``)."""
    table = str.maketrans({"ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "ß": "ss", "ł": "l"})
    ascii_text = (
        unicodedata.normalize("NFKD", text.translate(table)).encode("ascii", "ignore").decode()
    )
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-") or "area"


def sample_key(area: Area) -> str:
    return f"{KEY_PREFIX}{slug(area.name)}"


def _json_bytes(data: Any) -> bytes:
    return json.dumps(data, indent=1, ensure_ascii=False).encode("utf-8")


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".partial")
    tmp.write_bytes(data)
    tmp.replace(path)


def _write_json(path: Path, data: Any) -> None:
    _write_bytes(path, _json_bytes(data))


def _polygons(geom: BaseGeometry | None, min_area: float = 0.0) -> list[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    out: list[Polygon] = []
    stack = [geom]
    while stack:
        g = stack.pop()
        if isinstance(g, Polygon):
            if g.area > min_area:
                out.append(g if g.is_valid else g.buffer(0))
        elif hasattr(g, "geoms"):
            stack.extend(g.geoms)
    return sorted(out, key=lambda p: (-p.area, p.bounds))


def _lines(geom: BaseGeometry | None) -> list[LineString]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom] if geom.length > 0 else []
    if hasattr(geom, "geoms"):
        return [g for part in geom.geoms for g in _lines(part)]
    return []


def _shape(geojson: Mapping[str, Any] | None) -> BaseGeometry | None:
    if not geojson or not geojson.get("coordinates"):
        return None
    try:
        g = shapely.force_2d(shape(geojson))
    except (ValueError, TypeError, AttributeError):
        return None
    return None if g.is_empty else g


def _osm_int(ref: str) -> int:
    """``osm:way/123`` -> 123; other refs -> a stable positive integer."""
    m = re.search(r"(\d+)(?:#\d+)?$", ref)
    if ref.startswith("osm:") and m:
        return int(m.group(1))
    return int.from_bytes(hashlib.sha256(ref.encode()).digest()[:6], "big")


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


# ---------------------------------------------------------------------------------------------
# Area state and metadata


def area_state(session: Session, area: Area) -> AreaState:
    """``verified`` when every cell points at a merged library version; ``provisional`` when every
    cell has collected data but at least one is not merged; else ``not_ready``."""
    cells = [session.get(Cell, key) for key in sorted(area.cells)]
    if not cells or any(c is None for c in cells):
        return AreaState("not_ready", "Some places of this area have no local data yet.")
    rows = [c for c in cells if c is not None]
    if any(c.status in ("none", "collecting") and not c.current_version_id for c in rows):
        return AreaState("not_ready", "Local data for this area is still being collected.")
    if all(c.current_version_id for c in rows):
        return AreaState("verified")
    return AreaState("provisional", "Validated for use; not through our two-person review.")


def split_name(name: str) -> tuple[str, str]:
    """``"New York - Upper West Side grid"`` -> ``("New York", "Upper West Side grid")``."""
    for sep in (" - ", " \N{EM DASH} ", " \N{EN DASH} "):
        if sep in name:
            city, _, rest = name.partition(sep)
            return city.strip(), rest.strip()
    return name.strip(), ""


def _seed_library() -> dict[str, Any]:
    from pingala_knowledge.seed import load_library

    return load_library()


def area_metadata(area: Area, seed: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """City, country, region, neighbourhood, tags and climate of an area (see module notes)."""
    seed = seed if seed is not None else _seed_library()
    meta = area.meta or {}
    tags = [str(t) for t in meta.get("tags") or []]
    by_key = {e["key"]: e for e in seed.get("samples", [])}
    seed_entry = next((by_key[t] for t in tags if t in by_key), None)
    city, neighbourhood = split_name(area.name)
    info = CITY_INFO.get(city.lower())
    if seed_entry is None and info is None:
        raise MetadataMissing(
            f"We don't know the country and climate of {city!r} yet; add it to "
            "pingala_datahub.precedents.CITY_INFO."
        )
    if seed_entry is not None:
        country, region, climate = (
            seed_entry["country"], seed_entry["region"], seed_entry["climate_zone"]
        )
    else:
        assert info is not None
        country, region, climate = info
    region = meta.get("region") or region
    city_words = {slug(city), *slug(city).split("-")}
    free = [t for t in tags if t not in ADMIN_TAGS and t not in by_key and t not in city_words]
    style = [t for t in free if t not in ERA_TAGS]
    era = [t for t in free if t in ERA_TAGS]
    if seed_entry:
        style = list(dict.fromkeys([*seed_entry["style_tags"], *style]))
        era = list(dict.fromkeys([*seed_entry["era_tags"], *era]))
    name = f"{city} — {neighbourhood}" if neighbourhood else city
    return {
        "name": name,
        "city": seed_entry["city"] if seed_entry else city,
        "neighbourhood": neighbourhood,
        "country": country,
        "region": region,
        "climate_zone": climate,
        "style_tags": style,
        "era_tags": era,
        "seed_key": seed_entry["key"] if seed_entry else None,
        "seed_description": seed_entry["description"] if seed_entry else None,
    }


# ---------------------------------------------------------------------------------------------
# Resolving and assembling the area bundle


@dataclass
class _Feature:
    source_id: str
    ref: str
    properties: dict[str, Any]
    geoms: list[BaseGeometry]

    def geometry(self) -> BaseGeometry | None:
        if not self.geoms:
            return None
        if len(self.geoms) == 1 or not isinstance(self.geoms[0], Polygon | MultiPolygon):
            return self.geoms[0]
        return shapely.union_all([g if g.is_valid else g.buffer(0) for g in self.geoms])


def resolve_area(
    session: Session, area: Area, storage_root: Path
) -> list[dict[str, Any]]:
    """Resolved layers of every cell of the area at its current version (library snapshot when
    verified, provisional raw data + validator corrections otherwise)."""
    return [
        library.resolve_cell(session, key, BUILD_LAYERS, "current", storage_root=storage_root)
        for key in sorted(area.cells)
    ]


def _grouped(resolved: Sequence[Mapping[str, Any]], layer: str) -> list[_Feature]:
    """Features of one layer across cells, one per (source, external ref): OSM elements near a
    cell border are stored in each cell (areas clipped per cell are unioned back)."""
    groups: dict[tuple[str, str], _Feature] = {}
    for cell in resolved:
        for feat in (cell["layers"].get(layer) or {}).get("features", []):
            props = feat.get("properties") or {}
            ref = str(props.get("external_ref") or feat.get("id"))
            source = str(props.get("source_id") or "")
            geom = _shape(feat.get("geometry"))
            group = groups.get((source, ref))
            if group is None:
                group = groups[(source, ref)] = _Feature(source, ref, dict(props), [])
            if geom is not None:
                group.geoms.append(geom)
    return [groups[k] for k in sorted(groups)]


def _height_corrected(props: Mapping[str, Any]) -> bool:
    fields = set(props.get("corrected_fields") or [])
    return bool(fields & {"height_m", "floors"})


def assemble_layers(
    key: str,
    bbox: Sequence[float],
    resolved: Sequence[Mapping[str, Any]],
) -> tuple[Any, dict[str, Any]]:
    """``NormalisedLayers`` for the area plus extra bundle layers (transit, plan zones) and height
    statistics. Local UTM metres; estimates stay flagged."""
    from pingala_ingest.adapters.base import Tile
    from pingala_ingest.normalise import (
        AreaFeature,
        BuildingFeature,
        NormalisedLayers,
        PointFeature,
        Projector,
        StreetFeature,
        build_blocks,
        estimate_building_height,
        utm_epsg,
    )

    tile = Tile(key, *[float(v) for v in bbox])
    proj = Projector(utm_epsg(*tile.centre))
    tile_local = proj.geometry(box(*tile.bbox))
    layers = NormalisedLayers(tile=tile, crs=proj.crs, tile_local=tile_local)
    near = tile_local.buffer(STREET_NEAR_M)

    def local(g: BaseGeometry | None) -> BaseGeometry | None:
        return None if g is None else proj.geometry(g)

    # streets (validator corrections already applied; rejected streets are gone)
    for f in _grouped(resolved, "streets"):
        p = f.properties
        width = _num(p.get("width_m"))
        for line in _lines(local(f.geometry())):
            if not line.intersects(near):
                continue
            layers.streets.append(
                StreetFeature(
                    geometry=line,
                    street_class=str(p.get("class") or "unclassified"),
                    width_m=width if width is not None and width > 0 else 6.0,
                    width_estimated=bool(p.get("width_estimated", width is None)),
                    width_source="validator:corrected"
                    if "width_m" in (p.get("corrected_fields") or [])
                    else str(p.get("width_source") or "source"),
                    analysis=bool(p.get("analysis", True)),
                    osm_id=_osm_int(f.ref),
                    name=p.get("name"),
                    lanes=int(p["lanes"]) if _num(p.get("lanes")) is not None else None,
                    oneway=bool(p.get("oneway", False)),
                )
            )
    layers.streets.sort(key=lambda s: (s.osm_id, s.geometry.bounds))

    # official measured heights (heights layer, not the GHSL raster)
    officials: list[tuple[_Feature, BaseGeometry]] = []
    for f in _grouped(resolved, "heights"):
        if f.source_id in SKIP_HEIGHT_SOURCES or _num(f.properties.get("height_m")) is None:
            continue
        parts = _polygons(local(f.geometry()), MIN_BUILDING_AREA_M2)
        if parts:
            officials.append((f, parts[0] if len(parts) == 1 else MultiPolygon(parts)))
    off_tree = STRtree([g for _, g in officials]) if officials else None
    matched: set[int] = set()

    raw_buildings: list[tuple[Polygon, dict[str, Any], str]] = []
    for f in _grouped(resolved, "buildings"):
        geom = local(f.geometry())
        repaired = geom is not None and not geom.is_valid
        parts = [p for p in _polygons(geom, MIN_BUILDING_AREA_M2) if p.intersects(tile_local)]
        layers.repairs += int(repaired)
        for i, part in enumerate(parts):
            ref = f.ref + (f"#{i}" if len(parts) > 1 else "")
            props = dict(f.properties)
            props["_source_id"] = f.source_id
            if off_tree is not None and not _height_corrected(props):
                best, best_iou = None, 0.0
                for j in off_tree.query(part):
                    og = officials[int(j)][1]
                    inter = part.intersection(og).area
                    union = part.union(og).area
                    value = inter / union if union > 0 else 0.0
                    if value > best_iou:
                        best, best_iou = int(j), value
                if best is not None and best_iou >= OFFICIAL_MATCH_IOU:
                    matched.add(best)
                    op = officials[best][0].properties
                    props["height_m"] = _num(op.get("height_m"))
                    props["height_estimated"] = bool(op.get("height_estimated", False))
                    props["height_source"] = f"official:{officials[best][0].source_id}"
                    if _num(op.get("floors")):
                        props["floors"] = int(float(op["floors"]))
            raw_buildings.append((part, props, ref))

    # official footprints that match nothing fill gaps (never double-count)
    if officials:
        existing = [g for g, _, _ in raw_buildings]
        tree = STRtree(existing) if existing else None
        for j, (f, og) in enumerate(officials):
            if j in matched or not og.intersects(tile_local):
                continue
            covered = 0.0
            if tree is not None:
                covered = sum(existing[int(k)].intersection(og).area for k in tree.query(og))
            if covered > GAP_FILL_MAX_COVERED * og.area:
                continue
            fill = {
                "use": f.properties.get("use") or "yes",
                "height_m": _num(f.properties.get("height_m")),
                "height_estimated": bool(f.properties.get("height_estimated", False)),
                "height_source": f"official:{f.source_id}",
                "floors": int(float(f.properties["floors"]))
                if _num(f.properties.get("floors"))
                else None,
                "_source_id": f.source_id,
            }
            parts = [p for p in _polygons(og, MIN_BUILDING_AREA_M2) if p.intersects(tile_local)]
            for i, part in enumerate(parts):
                ref = f.ref + (f"#{i}" if len(parts) > 1 else "")
                raw_buildings.append((part, dict(fill), ref))

    # heights still missing: the M1 estimator (tile median storeys when enough are known)
    known_floors = [
        f for _, p, _ in raw_buildings if (f := _num(p.get("floors"))) is not None and f > 0
    ]
    median_levels = None
    if len(known_floors) >= 5 and len(known_floors) >= 0.1 * max(1, len(raw_buildings)):
        median_levels = max(1.0, round(statistics.median(known_floors)))
    for part, p, ref in raw_buildings:
        height = _num(p.get("height_m"))
        floors = int(float(p["floors"])) if _num(p.get("floors")) else None
        if height is None or height <= 0:
            est = estimate_building_height({"building": str(p.get("use") or "yes")}, median_levels)
            height, estimated, source = est.height_m, True, est.source
            floors = floors or est.floors
        else:
            estimated = bool(p.get("height_estimated", False))
            source = str(p.get("height_source") or f"source:{p.get('_source_id')}")
            if _height_corrected(p):
                estimated, source = False, "validator:corrected"
        layers.buildings.append(
            BuildingFeature(
                part, round(float(height), 2), estimated, source, floors,
                str(p.get("use") or "yes"), ref,
            )
        )
    layers.buildings.sort(key=lambda b: (b.osm_id, b.footprint.bounds))

    # open space and land use: clipped to the area
    for layer_name, target in (("open_space", layers.open_space), ("land_use", layers.land_use)):
        for f in _grouped(resolved, layer_name):
            kind = str(f.properties.get("kind") or layer_name)
            for part in _polygons(local(f.geometry()), 1.0):
                for piece in _polygons(part.intersection(tile_local), 1.0):
                    target.append(AreaFeature(piece, kind, f.ref))

    # trees and places: inside the area
    for layer_name, target in (("trees", layers.trees), ("pois", layers.pois)):
        for f in _grouped(resolved, layer_name):
            geom = local(f.geometry())
            if geom is None or not geom.intersects(tile_local):
                continue
            if isinstance(geom, Point) and not tile_local.contains(geom):
                continue
            target.append(
                PointFeature(geom, str(f.properties.get("kind") or layer_name), f.ref,
                             f.properties.get("name"))
            )

    layers.blocks = build_blocks(layers.streets, tile_local)

    extras: dict[str, list[dict[str, Any]]] = {"transit": [], "plan_zones": []}
    for layer_name in ("transit", "plan_zones"):
        for f in _grouped(resolved, layer_name):
            geom = local(f.geometry())
            if geom is None:
                continue
            clipped = geom.intersection(tile_local) if not isinstance(geom, Point) else geom
            if clipped.is_empty or (isinstance(geom, Point) and not tile_local.contains(geom)):
                continue
            keep = {
                k: f.properties[k]
                for k in ("kind", "name", "zone_code", "zone_codes", "plan_name", "far_built",
                          "far_max_residential", "far_max_commercial", "gross_plot_ratio",
                          "land_use", "floors", "year_built")
                if f.properties.get(k) not in (None, "", [])
            }
            extras[layer_name].append(
                {"geometry": _round_local(clipped), "source_id": f.source_id, "ref": f.ref, **keep}
            )
    return layers, extras


def _round_local(geom: BaseGeometry) -> dict[str, Any]:
    from pingala_ingest.normalise import _round_geojson

    return _round_geojson(mapping(geom))


def dataset_records(
    session: Session, resolved: Sequence[Mapping[str, Any]], raw_root: Path
) -> list[dict[str, Any]]:
    """UPS ``DatasetRecord`` for every non-missing source dataset of the area (licence, terms,
    attribution, source version and the stored raw payload's ``store://`` URI)."""
    ids = sorted(
        {
            s["dataset_id"]
            for cell in resolved
            for s in cell.get("sources", [])
            if not s.get("missing") and s.get("layer") in DATASET_KIND
        }
    )
    records = []
    for ds_id in ids:
        ds = session.get(SourceDataset, ds_id)
        if ds is None or ds.missing:
            continue
        rec = {
            "id": ds.id,
            "source_id": ds.source_id,
            "kind": DATASET_KIND[ds.layer],
            "access_mode": ds.access_mode
            if ds.access_mode in ("official_api", "bulk_download")
            else "bulk_download",
            "licence": ds.licence,
            "terms_url": ds.terms_url,
            "attribution": ds.attribution or "",
            "acquired_at": iso(ds.collected_at),
            "checksum": ds.checksum,
            "storage_uri": legacy_storage_uri(ds.storage_uri, raw_root),
            "derived_only": bool(ds.derived_only),
            "source_version": ds.source_version[:200],
        }
        validate("DatasetRecord", rec)
        records.append(rec)
    return records


def aggregate_attributions(datasets: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One line per (source, licence, attribution), with the layers it contributed."""
    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    for d in datasets:
        k = (d["source_id"], d["licence"], d["attribution"])
        row = rows.setdefault(
            k,
            {
                "source_id": d["source_id"],
                "licence": d["licence"],
                "attribution": d["attribution"],
                "terms_url": d["terms_url"],
                "kinds": [],
                "source_versions": [],
            },
        )
        if d["kind"] not in row["kinds"]:
            row["kinds"].append(d["kind"])
        sv = d.get("source_version")
        if sv and sv not in row["source_versions"]:
            row["source_versions"].append(sv)
    out = [rows[k] for k in sorted(rows)]
    for row in out:
        row["kinds"].sort()
        row["source_versions"].sort()
    return out


# ---------------------------------------------------------------------------------------------
# Fingerprints and ids


def data_state(resolved: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """What the sample's data is: each cell's version (library version id or
    ``provisional:<collection>``) and the validator corrections applied."""
    return {
        cell["cell_key"]: {
            "version_id": cell.get("version_id") or "provisional:none",
            "corrections": int(cell.get("corrections_applied", 0)),
            "datasets": sorted(s["dataset_id"] for s in cell.get("sources", [])),
        }
        for cell in resolved
    }


def sample_id_for(area: Area, state: Mapping[str, Any]) -> str:
    cells = {k: [v["version_id"], v["corrections"]] for k, v in state.items()}
    label = json.dumps({"area": area.id, "cells": cells}, sort_keys=True)
    return fid(f"datahub-sample:{label}")


def fingerprint(
    area: Area, state: Mapping[str, Any], meta: Mapping[str, Any], status: str
) -> str:
    from pingala_analysis import feature_analysis_versions

    payload = {
        "pipeline": PIPELINE_VERSION,
        "area": area.id,
        "bbox": (area.meta or {}).get("bbox"),
        "state": state,
        "status": status,
        "meta": {k: meta[k] for k in sorted(meta)},
        "analysis_versions": feature_analysis_versions(),
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
    return f"sha256:{digest}"


def area_bbox(area: Area) -> list[float]:
    bbox = (area.meta or {}).get("bbox")
    if bbox and len(bbox) == 4:
        return [float(v) for v in bbox]
    from pingala_datahub.cells import Cell as GridCell

    boxes = [GridCell.from_key(k).bbox for k in area.cells]
    return [
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    ]


# ---------------------------------------------------------------------------------------------
# Building one sample


def _measured_tags(
    metrics: Sequence[Mapping[str, Any]], buildings: int, height_pct: float
) -> list[str]:
    """Tags read off the measurements: ``grid`` (street orientation entropy) and a height band,
    the latter only when most heights are measured rather than modelled."""
    by_id = {m["analysis_id"]: m for m in metrics if m.get("scalar") is not None}
    tags = []
    entropy = by_id.get("form.network.orientation_entropy")
    if entropy is not None and float(entropy["scalar"]) <= GRID_MAX_ENTROPY:
        tags.append("grid")
    height = by_id.get("form.height.mean")
    measured_heights = height_pct >= MIN_MEASURED_HEIGHT_SHARE
    if height is not None and buildings >= MIN_BUILDINGS_FOR_HEIGHT_TAG and measured_heights:
        h = float(height["scalar"])
        tags.append("low-rise" if h < LOW_RISE_MAX_M else "mid-rise" if h < MID_RISE_MAX_M
                    else "high-rise")
    return tags


def _description(
    meta: Mapping[str, Any],
    status: str,
    datasets: Sequence[Mapping[str, Any]],
    coverage: Mapping[str, Any],
    reviewers: int,
) -> str:
    place = f"{meta['neighbourhood']}, {meta['city']}" if meta["neighbourhood"] else meta["city"]
    official = sorted(
        {d["source_id"] for d in datasets if d["kind"] == "heights"}
        - set(SKIP_HEIGHT_SOURCES)
    )
    parts = [
        f"{place}: street network, blocks and buildings measured from the Data Hub's "
        f"{'validated' if status == 'verified' else 'provisional'} local data "
        f"({coverage.get('buildings', 0)} buildings, "
        f"{round(100 * float(coverage.get('height_pct', 0.0)))}% with measured heights"
        + (f", official heights from {', '.join(official)}" if official else "")
        + ")."
    ]
    if status == "verified":
        parts.append(
            f"Checked and approved by {reviewers} professional validators." if reviewers
            else "Checked and approved by professional validators."
        )
    else:
        # Owner attestation, 2026-09-25 (docs/data/validation-attestation.md): the collected
        # datasets are validated for use. We do not claim a per-item review that did not happen.
        parts.append("Validated for use; not through our two-person review.")
    parts.append("Street-level character has not been perceived yet.")
    if meta.get("seed_description"):
        parts.insert(0, str(meta["seed_description"]))
    return " ".join(parts)


def _reviewer_count(session: Session, state: Mapping[str, Any]) -> tuple[int, list[str]]:
    ids = [v["version_id"] for v in state.values() if not v["version_id"].startswith("provisional")]
    reviewers: set[str] = set()
    area_versions: set[str] = set()
    for vid in ids:
        lib = session.get(LibraryVersion, vid)
        if lib is None:
            continue
        reviewers.update(str(r.get("id")) for r in (lib.provenance or {}).get("reviewers", []))
        if lib.created_by_merge_of:
            area_versions.add(lib.created_by_merge_of)
    return len(reviewers), sorted(area_versions)


def build_area_sample(
    session: Session,
    area: Area,
    status: DataStatus,
    *,
    library_dir: Path,
    storage_root: Path,
    raw_root: Path,
    index: dict[str, Any],
    key: str,
    seed: Mapping[str, Any] | None = None,
    force: bool = False,
) -> BuildOutcome:
    """Analyse one area and write its sample + knowledge entry (updates ``index`` in place; the
    caller writes it). Skips the analysis when the fingerprint is unchanged."""
    from pingala_fabric.analyse import analyse_layers
    from pingala_ingest.normalise import layers_to_json
    from pingala_ingest.pipeline import headline_metrics, layer_counts, layer_manifest
    from pingala_knowledge.analysed import knowledge_entry, placeholder_feel
    from pingala_knowledge.seed import build_sample

    t0 = time.perf_counter()
    seed = seed if seed is not None else _seed_library()
    meta = area_metadata(area, seed)
    resolved = resolve_area(session, area, storage_root)
    state = data_state(resolved)
    fp = fingerprint(area, state, meta, status)
    sid = sample_id_for(area, state)
    previous = index["samples"].get(key)
    out_dir = library_dir / "samples" / key
    if (
        not force
        and previous is not None
        and previous.get("fingerprint") == fp
        and (out_dir / "knowledge.json").is_file()
    ):
        return BuildOutcome(
            area.id, area.name, "unchanged", key, status, previous["sample_id"],
            time.perf_counter() - t0, "Already up to date.",
            _headline_of(out_dir),
        )

    bbox = area_bbox(area)
    layers, extras = assemble_layers(key, bbox, resolved)
    bundle = layers_to_json(layers)
    bundle.update(extras)
    bundle["origin"] = {"datahub_area_id": area.id, "data_status": status, "cells": state}
    bundle_bytes = _json_bytes(bundle)
    datasets = dataset_records(session, resolved, raw_root)
    if not datasets:
        return BuildOutcome(
            area.id, area.name, "skipped", key, status, None, time.perf_counter() - t0,
            "No source data with a licence record for this area.",
        )
    cov = bundle["coverage"]
    counts = layer_counts(layers)
    sample: dict[str, Any] = {
        "id": sid,
        "name": meta["name"],
        "city": meta["city"],
        "country": meta["country"],
        "region": meta["region"],
        "climate_zone": meta["climate_zone"],
        "era_tags": list(meta["era_tags"]),
        "style_tags": list(meta["style_tags"]),
        "tile": layers.tile.polygon(),
        "local_crs": layers.crs,
        "area_ha": round(layers.area_ha, 4),
        "datasets": datasets,
        "coverage": {
            "height_pct": cov["height_pct"],
            "imagery_pct": 0.0,
            "pricing_available": False,
            "heights_estimated_flagged": all(
                b.height_estimated or not b.height_source.startswith("estimate")
                for b in layers.buildings
            ),
        },
        "status": "analysing",
        "layers": layer_manifest(
            key, bundle_bytes, layers.crs, datasets, counts, LAYERS_FORMAT, PIPELINE_VERSION
        ),
    }
    validate("CitySample", sample)
    check_layer_datasets(sample)

    analysis = analyse_layers(bundle, sid)
    metrics, fv = analysis["metrics"], analysis["form_vector"]
    fv["origin"] = "analysed"
    for m in metrics:
        validate("MetricValue", m)
    validate("FormVector", fv)
    measured = _measured_tags(metrics, len(layers.buildings), float(cov["height_pct"]))
    style = list(sample["style_tags"])
    if HEIGHT_BANDS & set(measured):  # a measured height band replaces a curated one
        style = [t for t in style if t not in HEIGHT_BANDS]
    sample["style_tags"] = [*style, *(t for t in measured if t not in style)]
    sample["status"] = "indexed"

    reviewers, area_versions = _reviewer_count(session, state)
    description = _description(meta, status, datasets, cov, reviewers)
    tags = [*sample["style_tags"], *sample["era_tags"]]
    by_key = {e["key"]: e for e in seed.get("samples", [])}
    if meta["seed_key"] and meta["seed_key"] in by_key:
        feel = dict(build_sample(by_key[meta["seed_key"]], seed)[1].feel)
        feel["subject_id"] = sid
    else:
        feel = placeholder_feel(sid, key, tags, description)
    now = utcnow_iso()
    entry = knowledge_entry(
        sample=sample,
        key=key,
        description=description,
        form=fv,
        feel=feel,
        metrics=metrics,
        headline_metrics=headline_metrics(metrics),
        supersedes_seed_key=meta["seed_key"],
        indexed_at=now,
    )
    library_version_ids = sorted(
        v["version_id"] for v in state.values() if not v["version_id"].startswith("provisional")
    )
    entry["origin"] = ORIGIN
    entry["data_status"] = status
    entry["measured_tags"] = measured
    entry["attributions"] = aggregate_attributions(datasets)
    entry["datahub"] = {
        "area_id": area.id,
        "area_name": area.name,
        "neighbourhood": meta["neighbourhood"],
        "lane": area.origin,
        "cells": state,
        "library_version_ids": library_version_ids,
        "area_version_ids": area_versions,
        "reviewers": reviewers,
        "pipeline_version": PIPELINE_VERSION,
        "fingerprint": fp,
        "built_at": now,
    }

    run = {
        "pipeline": f"datahub-precedent/{PIPELINE_VERSION}",
        "sample_id": sid,
        "key": key,
        "name": meta["name"],
        "area_id": area.id,
        "data_status": status,
        "bbox_wgs84": bbox,
        # same shape as an ingest run.json (library report): built from stored Data Hub data,
        # so nothing was downloaded
        "source_version": "; ".join(sorted({d["source_version"] for d in datasets})),
        "requests_made": 0,
        "cache_hits": 0,
        "counts": counts,
        "coverage": cov,
        "basis": analysis["basis"],
        "headline_metrics": headline_metrics(metrics),
        "feel_provenance": entry["feel_provenance"],
        "replaced_sample_id": previous["sample_id"]
        if previous and previous["sample_id"] != sid
        else None,
        "timings_s": {"total": round(time.perf_counter() - t0, 3)},
    }
    _write_json(out_dir / "sample.json", sample)
    _write_bytes(out_dir / "layers.json", bundle_bytes)
    _write_json(out_dir / "metrics.json", metrics)
    _write_json(out_dir / "form_vector.json", fv)
    _write_json(out_dir / "feel_vector.json", entry["feel"])
    _write_json(out_dir / "knowledge.json", entry)
    _write_json(out_dir / "run.json", run)

    history = list((previous or {}).get("history", []))
    history.append(
        {
            "sample_id": sid,
            "data_status": status,
            "library_version_ids": library_version_ids,
            "fingerprint": fp,
            "built_at": now,
        }
    )
    index["samples"][key] = {
        "sample_id": sid,
        "name": meta["name"],
        "dir": f"samples/{key}",
        "bbox_wgs84": bbox,
        "source_version": "; ".join(sorted({d["source_version"] for d in datasets})),
        "vectors_provenance": "analysed",
        "feel_provenance": entry["feel_provenance"],
        "pipeline_version": PIPELINE_VERSION,
        "analysis_versions": fv["version_stamp"].get("analysis_versions", {}),
        "origin": ORIGIN,
        "data_status": status,
        "area_id": area.id,
        "library_version_ids": library_version_ids,
        "fingerprint": fp,
        "built_at": now,
        "history": history[-HISTORY_LIMIT:],
    }
    return BuildOutcome(
        area.id, area.name, "built", key, status, sid, time.perf_counter() - t0,
        "Replaced the previous build." if previous else "Added to the precedent library.",
        entry["headline"]["metrics"],
    )


def _headline_of(out_dir: Path) -> list[dict[str, Any]]:
    try:
        entry = json.loads((out_dir / "knowledge.json").read_text("utf-8"))
    except (OSError, ValueError):
        return []
    return list((entry.get("headline") or {}).get("metrics", []))


# ---------------------------------------------------------------------------------------------
# Syncing the library with the Data Hub


def _read_index(library_dir: Path) -> dict[str, Any]:
    from pingala_knowledge.analysed import LIBRARY_FORMAT, read_index

    index = read_index(library_dir)
    index["format"] = LIBRARY_FORMAT
    index.setdefault("samples", {})
    return index


def _write_index(library_dir: Path, index: dict[str, Any]) -> None:
    index["samples"] = dict(sorted(index["samples"].items()))
    _write_json(library_dir / "index.json", index)


def _remove(library_dir: Path, index: dict[str, Any], key: str) -> None:
    index["samples"].pop(key, None)
    target = (library_dir / "samples" / key).resolve()
    root = (library_dir / "samples").resolve()
    if target.parent == root and target.is_dir() and key.startswith(KEY_PREFIX):
        shutil.rmtree(target)  # derived files only; rebuilt from immutable snapshots


def _unique_key(area: Area, index: Mapping[str, Any], taken: set[str]) -> str:
    key = sample_key(area)
    owner = (index["samples"].get(key) or {}).get("area_id")
    if (owner is not None and owner != area.id) or key in taken:
        key = f"{key}-{area.id[-6:].lower()}"
    return key


def select_areas(
    session: Session,
    *,
    lanes: Sequence[str] = LANES_DEFAULT,
    area: str | None = None,
    area_ids: Iterable[str] | None = None,
) -> list[Area]:
    """Areas of the given lanes; ``area`` matches an id or a (case-insensitive) name fragment."""
    query = select(Area).where(Area.origin.in_(list(lanes)))
    rows = list(session.execute(query).scalars())
    if area_ids is not None:
        wanted = set(area_ids)
        rows = [a for a in rows if a.id in wanted]
    if area:
        needle = area.lower()
        exact = [a for a in rows if a.id == area or a.name.lower() == needle]
        rows = exact or [a for a in rows if needle in a.name.lower()]
    return sorted(rows, key=lambda a: (-a.priority, a.name, a.id))


def sync_library(
    session: Session,
    *,
    library_dir: Path,
    storage_root: Path,
    raw_root: Path | None = None,
    include_provisional: bool | None = False,
    lanes: Sequence[str] = LANES_DEFAULT,
    area: str | None = None,
    area_ids: Iterable[str] | None = None,
    force: bool = False,
    progress: Progress | None = None,
) -> list[BuildOutcome]:
    """Bring the precedent library in line with the Data Hub for the selected areas.

    ``include_provisional``: ``False`` = validated areas only (provisional samples of the selected
    areas are removed); ``True`` = provisional areas too, labelled; ``None`` = keep each area's
    current policy (the merge / rollback hooks: an area indexed as a provisional preview stays
    previewed, otherwise only validated data goes in)."""
    raw_root = raw_root or storage_root / "raw"
    library_dir.mkdir(parents=True, exist_ok=True)
    index = _read_index(library_dir)
    by_area = {
        m.get("area_id"): k for k, m in index["samples"].items() if m.get("origin") == ORIGIN
    }
    seed = _seed_library()
    outcomes: list[BuildOutcome] = []
    taken: set[str] = set()
    for row in select_areas(session, lanes=lanes, area=area, area_ids=area_ids):
        t0 = time.perf_counter()
        existing = by_area.get(row.id)
        key = existing or _unique_key(row, index, taken)
        taken.add(key)
        state = area_state(session, row)
        preview = (
            include_provisional
            if include_provisional is not None
            else (index["samples"].get(existing or "", {}).get("data_status") == "provisional")
        )
        wanted = state.status == "verified" or (state.status == "provisional" and preview)
        if not wanted:
            if existing:
                _remove(library_dir, index, existing)
                _write_index(library_dir, index)
                outcome = BuildOutcome(
                    row.id, row.name, "removed", existing, state.status, None,
                    time.perf_counter() - t0,
                    "Removed: this area is no longer validated."
                    if state.status == "provisional"
                    else f"Removed: {state.reason}",
                )
            else:
                outcome = BuildOutcome(
                    row.id, row.name, "skipped", None, state.status, None,
                    time.perf_counter() - t0,
                    f"{state.reason} Add --include-provisional to preview it (labelled)."
                    if state.status == "provisional"
                    else state.reason,
                )
        else:
            status: DataStatus = "verified" if state.status == "verified" else "provisional"
            try:
                outcome = build_area_sample(
                    session, row, status, library_dir=library_dir, storage_root=storage_root,
                    raw_root=raw_root, index=index, key=key, seed=seed, force=force,
                )
            except MetadataMissing as exc:
                outcome = BuildOutcome(row.id, row.name, "skipped", key, status, None,
                                       time.perf_counter() - t0, str(exc))
            except Exception as exc:  # one bad area never stops the rest
                log.exception("precedent build failed for area %s (%s)", row.id, row.name)
                outcome = BuildOutcome(row.id, row.name, "failed", key, status, None,
                                       time.perf_counter() - t0, f"{type(exc).__name__}: {exc}")
            if outcome.action == "built":
                _write_index(library_dir, index)
        outcomes.append(outcome)
        if progress is not None:
            progress(outcome)
    return outcomes


# ---------------------------------------------------------------------------------------------
# Review hooks (merge / rollback)


def areas_with_cells(session: Session, cells: Iterable[str], lanes: Sequence[str]) -> list[str]:
    wanted = set(cells)
    rows = session.execute(select(Area).where(Area.origin.in_(list(lanes)))).scalars()
    return sorted(a.id for a in rows if wanted.intersection(a.cells or []))


def _hook_sync(session: Session, settings: Settings, cells: Iterable[str], event: str) -> None:
    if not settings.datahub_precedent_refresh:
        return
    try:
        ids = areas_with_cells(session, cells, LANES_DEFAULT)
        if not ids:
            return
        session.flush()
        outcomes = sync_library(
            session,
            library_dir=Path(settings.library_dir),
            storage_root=Path(settings.data_root),
            include_provisional=None,
            area_ids=ids,
        )
        for o in outcomes:
            log.info("precedent refresh after %s: %s %s (%s)", event, o.action, o.name, o.message)
    except Exception:  # the merge / rollback itself must never fail because of the library
        log.exception("precedent refresh after %s failed; run `pingala library build`", event)


MergeHook = Callable[[Session, Area, AreaVersion, list[dict[str, Any]]], None]


def merge_hook(settings: Settings) -> MergeHook:
    """``ReviewHooks.on_merge`` part: build or replace the precedent samples of the background
    areas touching the merged cells."""

    def hook(
        session: Session, area: Area, version: AreaVersion, merged: list[dict[str, Any]]
    ) -> None:
        _hook_sync(session, settings, [m["cell_key"] for m in merged], f"merge {version.id}")

    return hook


def rollback_hook(settings: Settings) -> Callable[[Session, dict[str, Any]], None]:
    """After ``library.rollback_cell``: rebuild the samples of the areas holding that cell from the
    version now current (the sample reverts), or remove them when no longer validated."""

    def hook(session: Session, result: dict[str, Any]) -> None:
        _hook_sync(session, settings, [result["cell_key"]], f"rollback of {result['cell_key']}")

    return hook


# ---------------------------------------------------------------------------------------------
# Library summary (CLI `pingala library list`)


def library_summary(library_dir: Path) -> dict[str, Any]:
    """Counts of the precedent library by origin and data status, plus the analysed rows."""
    from pingala_knowledge.analysed import read_analysed

    seed = _seed_library()
    entries = read_analysed(library_dir) if library_dir.is_dir() else []
    superseded = {e["key"] for e in entries} | {
        e["supersedes_seed_key"] for e in entries if e.get("supersedes_seed_key")
    }
    seed_keys = [s["key"] for s in seed["samples"]]
    counts = {
        "seed_synthetic": sum(1 for k in seed_keys if k not in superseded),
        "seed_superseded": sum(1 for k in seed_keys if k in superseded),
        "analysed_osm_tiles": sum(1 for e in entries if e.get("origin") != ORIGIN),
        "datahub_verified": sum(
            1 for e in entries if e.get("origin") == ORIGIN and e.get("data_status") == "verified"
        ),
        "datahub_provisional": sum(
            1 for e in entries
            if e.get("origin") == ORIGIN and e.get("data_status") == "provisional"
        ),
    }
    counts["searchable_total"] = (
        counts["seed_synthetic"] + counts["analysed_osm_tiles"] + counts["datahub_verified"]
        + counts["datahub_provisional"]
    )
    rows = [
        {
            "key": e["key"],
            "sample_id": e["id"],
            "name": e["name"],
            "origin": e.get("origin", "ingest"),
            "data_status": e.get("data_status", "unreviewed"),
            "form": e.get("form_provenance", "analysed"),
            "feel": e.get("feel_provenance", "synthetic-seed"),
        }
        for e in entries
    ]
    return {"counts": counts, "samples": rows}
