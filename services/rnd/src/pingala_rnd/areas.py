"""Collected Data Hub areas as R&D site sources (read-only on the Data Hub).

The R&D loop never touches the live Data Hub database: :func:`snapshot_database` copies it with
SQLite's online backup from a read-only connection, and every reader here opens that copy. Area
layers are resolved with the Data Hub's own functions (``precedents.resolve_area`` ->
``assemble_layers`` -> ``layers_to_json``: validator corrections applied, estimates flagged), the
same path the precedent library is built with.

Working mode (owner direction 2026-09-21): with ``PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED=true``
provisional areas are used as if validated. Their review status is never changed: each bundle
keeps its true ``data_status`` and records ``treated_as_validated`` next to it.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shapely.geometry import LineString, Polygon, shape
from shapely.geometry.base import BaseGeometry

log = logging.getLogger(__name__)

BUNDLE_FORMAT = "pingala-rnd-area/0.1"


def snapshot_database(live: Path, copy: Path) -> Path:
    """Copy the Data Hub database (WAL included) without writing to it (read-only source)."""
    copy.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{live.as_posix()}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(copy)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return copy


def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def split_city(name: str) -> tuple[str, str]:
    for sep in (" - ", " \N{EM DASH} ", " \N{EN DASH} "):
        if sep in name:
            city, _, rest = name.partition(sep)
            return city.strip(), rest.strip()
    return name.strip(), ""


def wanted_status(status: str, treat_provisional_as_validated: bool) -> bool:
    """Areas the R&D loop may use: validated always, provisional only in the R&D working mode."""
    return status == "verified" or (status == "provisional" and treat_provisional_as_validated)


def build_bundles(
    database_url: str,
    out_dir: Path,
    storage_root: Path,
    *,
    treat_provisional_as_validated: bool,
    progress: Callable[[str, str], None] | None = None,
) -> list[Path]:
    """One layer bundle per usable background area (idempotent: existing bundles are kept)."""
    from pingala_datahub.db import Database
    from pingala_datahub.precedents import (
        area_bbox,
        area_state,
        assemble_layers,
        resolve_area,
        select_areas,
    )
    from pingala_ingest.normalise import layers_to_json

    out_dir.mkdir(parents=True, exist_ok=True)
    db = Database(database_url)
    written: list[Path] = []
    try:
        with db.session() as session:
            for area in select_areas(session):
                state = area_state(session, area)
                if not wanted_status(state.status, treat_provisional_as_validated):
                    continue
                key = f"{slug(area.name)}-{area.id[-6:].lower()}"
                path = out_dir / f"{key}.json"
                if path.is_file():
                    written.append(path)
                    continue
                try:
                    resolved = resolve_area(session, area, storage_root)
                    layers, extras = assemble_layers(key, area_bbox(area), resolved)
                    bundle = layers_to_json(layers)
                except Exception as exc:  # one bad area never stops the rest
                    log.warning("area %s (%s) skipped: %s", area.id, area.name, exc)
                    if progress:
                        progress(area.name, f"failed: {type(exc).__name__}")
                    continue
                city, place = split_city(area.name)
                bundle.update(extras)
                bundle["format_rnd"] = BUNDLE_FORMAT
                bundle["area"] = {
                    "id": area.id,
                    "name": area.name,
                    "city": city,
                    "place": place,
                    "tags": list((area.meta or {}).get("tags") or []),
                    "data_status": state.status,
                    "treated_as_validated": state.status != "verified",
                }
                path.write_text(json.dumps(bundle, separators=(",", ":")), encoding="utf-8")
                written.append(path)
                if progress:
                    progress(area.name, "built")
    finally:
        db.engine.dispose()
    return written


# ---------------------------------------------------------------------------------------------
# Loading bundles


@dataclass(frozen=True)
class Street:
    geometry: LineString
    width_m: float
    street_class: str


@dataclass(frozen=True)
class Building:
    footprint: Polygon
    height_m: float
    height_estimated: bool


@dataclass
class Area:
    """One area's layers in local UTM metres."""

    key: str
    name: str
    city: str
    crs: str
    tile: Polygon
    data_status: str
    treated_as_validated: bool
    streets: list[Street] = field(default_factory=list)
    buildings: list[Building] = field(default_factory=list)
    blocks: list[Polygon] = field(default_factory=list)
    open_space: list[Polygon] = field(default_factory=list)
    trees: list[BaseGeometry] = field(default_factory=list)
    tags: tuple[str, ...] = ()


def _polys(geom: BaseGeometry) -> list[Polygon]:
    if isinstance(geom, Polygon):
        return [geom] if not geom.is_empty else []
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon) and not g.is_empty]


def _lines(geom: BaseGeometry) -> list[LineString]:
    if isinstance(geom, LineString):
        return [geom] if not geom.is_empty else []
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, LineString) and not g.is_empty]


def area_from_bundle(key: str, bundle: Mapping[str, Any]) -> Area:
    meta = bundle.get("area") or {}
    origin = bundle.get("origin") or {}
    name = str(meta.get("name") or bundle.get("tile_key") or key)
    city = str(meta.get("city") or split_city(name)[0])
    status = str(meta.get("data_status") or origin.get("data_status") or "provisional")
    tile = _polys(shape(bundle["tile"]))[0]
    area = Area(
        key=key,
        name=name,
        city=city,
        crs=str(bundle["crs"]),
        tile=tile,
        data_status=status,
        treated_as_validated=status != "verified",
        tags=tuple(meta.get("tags") or ()),
    )
    for s in bundle.get("streets", []):
        for line in _lines(shape(s["geometry"])):
            area.streets.append(
                Street(line, float(s.get("width_m") or 6.0), str(s.get("class") or "unclassified"))
            )
    for b in bundle.get("buildings", []):
        for poly in _polys(shape(b["geometry"])):
            if not poly.is_valid:
                poly = poly.buffer(0)
            for p in _polys(poly):
                area.buildings.append(
                    Building(p, float(b.get("height_m") or 6.0), bool(b.get("height_estimated")))
                )
    for name_, target in (("blocks", area.blocks), ("open_space", area.open_space)):
        for item in bundle.get(name_, []):
            target.extend(p if p.is_valid else p.buffer(0) for p in _polys(shape(item["geometry"])))
    area.trees = [shape(t["geometry"]) for t in bundle.get("trees", [])]
    return area


def load_area(path: Path) -> Area:
    bundle = json.loads(path.read_text(encoding="utf-8"))
    return area_from_bundle(path.stem, bundle)


def library_bundles(library_dir: Path) -> dict[str, Path]:
    """``layers.json`` of every analysed library sample, by sample key."""
    return {
        p.parent.name: p for p in sorted((library_dir / "samples").glob("*/layers.json"))
    }


def area_paths(areas_dir: Path) -> list[Path]:
    return sorted(areas_dir.glob("*.json"))


__all__ = [
    "Area",
    "Building",
    "Street",
    "area_from_bundle",
    "area_paths",
    "build_bundles",
    "library_bundles",
    "load_area",
    "snapshot_database",
    "split_city",
    "wanted_status",
]
