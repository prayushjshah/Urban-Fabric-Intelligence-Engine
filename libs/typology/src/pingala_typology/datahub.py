"""Data Hub areas -> :class:`AreaInput` (read-only).

Uses the precedent library's own build path (``precedents.resolve_area`` -> ``assemble_layers``:
library snapshot when validated, provisional data plus validator corrections otherwise; official
measured heights matched onto footprints) and adds the official lot evidence the layer bundle drops:

- NYC PLUTO tax lots (``plan_zones``, points): BBL, official lot area, built / maximum FAR, floors,
  year built, land use, zoning district; NYC building footprints (``heights``) carry the BBL of the
  lot they stand on (``bbl``), so each lot is seeded by its point and its official footprints;
- Singapore URA Master Plan 2019 land parcels (``plan_zones``, polygons): official parcel lines and
  gross plot ratio.

The database is opened read-only (SQLite ``mode=ro``) whatever URL is given: this package never
writes the Data Hub.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from shapely.geometry import Point, Polygon, box
from shapely.geometry.base import BaseGeometry

from pingala_typology import geometry
from pingala_typology.extract import AreaInput, BlockIn, BuildingIn, LotIn, StreetIn
from pingala_typology.places import city_info

log = logging.getLogger(__name__)

#: official lot sources the reader understands (``plan_zones`` layer)
LOT_POINT_SOURCES = ("nyc_pluto",)
LOT_POLYGON_SOURCES = ("sg_ura_mp19",)
#: official footprint sources that carry the lot id of their lot
LOT_FOOTPRINT_SOURCES = {"nyc_building_footprints": "bbl"}


def sqlite_path(url_or_path: str | Path) -> Path | None:
    text = str(url_or_path)
    if text.startswith("sqlite"):
        text = text.split(":///", 1)[1] if ":///" in text else ""
        text = text.split("?", 1)[0]
        if text.startswith("file:"):
            text = text[5:]
        return Path(text) if text else None
    if "://" in text:
        return None
    return Path(text)


class ReadOnlyHub:
    """Session factory over a Data Hub database opened read-only."""

    def __init__(self, database: str | Path) -> None:
        from pingala_datahub.models import DataHubSession
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        path = sqlite_path(database)
        if path is not None:
            if not path.is_file():
                raise FileNotFoundError(f"Data Hub database not found: {path}")
            uri = f"file:{path.as_posix()}?mode=ro"
            self.engine = create_engine(
                "sqlite://",
                creator=lambda: sqlite3.connect(uri, uri=True, check_same_thread=False),
            )
        else:  # Postgres etc.: read-only transactions
            self.engine = create_engine(
                str(database), execution_options={"postgresql_readonly": True}
            )
        self._factory = sessionmaker(self.engine, class_=DataHubSession, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Any]:
        s = self._factory()
        try:
            yield s
            s.rollback()  # never commit: read-only
        finally:
            s.close()

    def dispose(self) -> None:
        self.engine.dispose()


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def data_status(state: str) -> str:
    """Data Hub area state -> record status: ``verified`` -> ``validated``."""
    return "validated" if state == "verified" else "provisional"


def area_input(session: Any, area: Any, storage_root: Path, *, key: str) -> AreaInput:
    from pingala_datahub.precedents import (
        MetadataMissing,
        _grouped,
        area_bbox,
        area_metadata,
        area_state,
        assemble_layers,
        data_state,
        resolve_area,
        split_name,
    )
    from pingala_ingest.adapters.base import Tile
    from pingala_ingest.normalise import Projector, utm_epsg

    resolved = resolve_area(session, area, storage_root)
    bbox = area_bbox(area)
    layers, _extras = assemble_layers(key, bbox, resolved)
    tile = Tile(key, *[float(v) for v in bbox])
    proj = Projector(utm_epsg(*tile.centre))
    tile_local = layers.tile_local

    city, _ = split_name(area.name)
    era: tuple[str, ...] = ()
    style: tuple[str, ...] = ()
    try:
        meta = area_metadata(area)
        country, region, koppen = meta["country"], meta["region"], meta["climate_zone"]
        climate_source = "datahub:area_metadata"
        city = meta["city"]
        era, style = tuple(meta["era_tags"]), tuple(meta["style_tags"])
    except MetadataMissing:
        info = city_info(city)
        country, region, koppen, climate_source = info if info else (None, None, None, None)
        region = (area.meta or {}).get("region") or region

    state = area_state(session, area).status
    sources: set[str] = set()

    def local(g: BaseGeometry | None) -> BaseGeometry | None:
        return None if g is None else proj.geometry(g)

    near = tile_local.buffer(60.0)
    # official lot footprints (lot id -> footprints)
    lot_fps: dict[str, list[Polygon]] = {}
    for f in _grouped(resolved, "heights"):
        field = LOT_FOOTPRINT_SOURCES.get(f.source_id)
        lot_id = str(f.properties.get(field) or "").split(".")[0] if field else ""
        if not lot_id:
            continue
        for part in geometry.polygons(local(f.geometry()), 2.0):
            if part.intersects(near):
                lot_fps.setdefault(lot_id, []).append(part)
    lots: list[LotIn] = []
    for f in _grouped(resolved, "plan_zones"):
        p = f.properties
        g = local(f.geometry())
        if g is None or g.is_empty or not g.intersects(near):
            continue
        if f.source_id in LOT_POINT_SOURCES and isinstance(g, Point):
            lot_id = str(p.get("bbl") or f.ref.split(":")[-1])
            lots.append(
                LotIn(
                    lot_id=lot_id,
                    source_id=f.source_id,
                    geometry=g,
                    lot_area_m2=_num(p.get("lot_area_m2")),
                    far_built=_num(p.get("far_built")),
                    far_max=max(
                        [
                            v
                            for v in (
                                _num(p.get("far_max_residential")),
                                _num(p.get("far_max_commercial")),
                                _num(p.get("far_max_community_facility")),
                            )
                            if v is not None
                        ],
                        default=None,
                    ),
                    floors=_num(p.get("floors")),
                    year_built=int(p["year_built"]) if _num(p.get("year_built")) else None,
                    land_use=p.get("land_use"),
                    zone_code=p.get("zone_code"),
                    footprints=tuple(sorted(lot_fps.get(lot_id, []), key=lambda q: q.bounds)),
                )
            )
            sources.add(f.source_id)
        elif f.source_id in LOT_POLYGON_SOURCES:
            parts = geometry.polygons(g, 20.0)
            if not parts:
                continue
            lots.append(
                LotIn(
                    lot_id=f"{f.source_id}:{p.get('ura_objectid') or f.ref}",
                    source_id=f.source_id,
                    geometry=geometry.as_area(parts),
                    far_max=_num(p.get("gpr_value")),
                    land_use=p.get("zone_name"),
                    zone_code=str(p.get("zone_code") or ""),
                )
            )
            sources.add(f.source_id)
    if any(lot.footprints for lot in lots):
        sources.add("nyc_building_footprints")

    for layer_name in ("streets", "buildings", "open_space"):
        sources.update(f.source_id for f in _grouped(resolved, layer_name) if f.source_id)
    for b in layers.buildings:
        if b.height_source.startswith("official:"):
            sources.add(b.height_source.split(":", 1)[1])

    fingerprint = hashlib.sha256(
        json.dumps(
            {"state": data_state(resolved), "status": state, "bbox": bbox},
            sort_keys=True,
            default=str,
        ).encode()
    ).hexdigest()
    return AreaInput(
        key=key,
        area_id=area.id,
        name=area.name,
        city=city,
        tile=tile_local if isinstance(tile_local, Polygon) else box(*tile_local.bounds),
        streets=[
            StreetIn(
                s.geometry,
                float(s.width_m),
                s.street_class,
                bool(s.analysis),
                bool(s.width_estimated),
            )
            for s in layers.streets
        ],
        buildings=[
            BuildingIn(
                b.footprint,
                b.height_m,
                b.height_estimated,
                b.height_source,
                b.floors,
                b.use,
                str(b.osm_id),
            )
            for b in layers.buildings
        ],
        blocks=[BlockIn(b.geometry, bool(b.edge), bool(b.sliver)) for b in layers.blocks],
        open_space=[a.geometry for a in layers.open_space],
        lots=sorted(lots, key=lambda x: x.lot_id),
        country=country,
        region=region,
        climate_zone=koppen,
        climate_source=climate_source,
        era=era,
        style=style,
        data_status=data_status(state),
        treated_as_validated=state != "verified",
        source=f"datahub:{area.id}",
        licence_refs=tuple(sorted(s for s in sources if s)),
        crs=layers.crs,
        data_state=f"sha256:{fingerprint}",
    )


def usable(state: str, include_provisional: bool) -> bool:
    return state == "verified" or (state == "provisional" and include_provisional)


def list_areas(session: Any, area_ids: list[str] | None = None) -> list[Any]:
    from pingala_datahub.precedents import select_areas

    rows = select_areas(session)
    if area_ids:
        wanted = set(area_ids)
        rows = [a for a in rows if a.id in wanted or a.name in wanted or area_key(a) in wanted]
    return sorted(rows, key=lambda a: a.id)


def area_key(area: Any) -> str:
    import re
    import unicodedata

    text = unicodedata.normalize("NFKD", area.name).encode("ascii", "ignore").decode()
    return f"{re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')}-{area.id[-6:].lower()}"
