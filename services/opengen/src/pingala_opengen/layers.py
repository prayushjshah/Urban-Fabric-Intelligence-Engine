"""Context layers in a local metric frame, and reading them from a Data Hub database copy.

The frame is the UTM zone of the window centre, shifted so the window centre is (0, 0): x east,
y north, metres. ``Georef`` carries everything needed to go back to EPSG:4326.

Buildings: official measured footprints/heights (``heights`` layer: NYC, 3DBAG, Berlin, IGN) win;
OSM, then Overture footprints fill in where no official footprint covers them. Streets carry their
Data Hub width (measured where tagged, class estimate otherwise). Greens use Urban OpenGen's green
tag set so the encoding matches what the baseline model saw.
"""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon, box, shape
from shapely.ops import transform as shp_transform
from shapely.ops import unary_union
from shapely.strtree import STRtree

#: Driveable classes the Urban OpenGen renderer draws (service roads, footways, paths excluded).
STREET_CLASSES = {
    "motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link", "secondary",
    "secondary_link", "tertiary", "tertiary_link", "residential", "unclassified", "living_street",
    "pedestrian",
}
GREEN_TAGS = {
    "landuse": {"grass", "forest", "meadow", "recreation_ground", "village_green", "cemetery",
                "orchard", "allotments", "greenfield", "flowerbed"},
    "leisure": {"park", "garden", "pitch", "playground", "nature_reserve", "golf_course",
                "dog_park", "common"},
    "natural": {"wood", "grassland", "scrub", "heath"},
}
OPENGEN_STREET_WIDTH_M = 8.0
OPENGEN_DEFAULT_HEIGHT_M = 7.0


def utm_epsg(lon: float, lat: float) -> int:
    zone = int(math.floor((lon + 180.0) / 6.0)) + 1
    return (32600 if lat >= 0 else 32700) + zone


@dataclass(frozen=True)
class Georef:
    """Local frame: EPSG ``crs`` shifted by ``origin`` (the window centre)."""

    crs: str
    origin: tuple[float, float]
    centre_lonlat: tuple[float, float]

    @classmethod
    def at(cls, lon: float, lat: float) -> Georef:
        from pyproj import Transformer

        epsg = utm_epsg(lon, lat)
        t = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
        x, y = t.transform(lon, lat)
        return cls(f"EPSG:{epsg}", (float(x), float(y)), (float(lon), float(lat)))

    def to_local(self, geom: Any) -> Any:
        from pyproj import Transformer

        t = Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)
        ox, oy = self.origin
        return shp_transform(lambda x, y, z=None: _shift(t.transform(x, y), ox, oy), geom)

    def projected_to_local(self, geom: Any, crs: str) -> Any:
        """Geometry in another projected CRS (e.g. a SiteContext's UTM) -> local frame."""
        from pyproj import Transformer

        ox, oy = self.origin
        if crs == self.crs:
            return shp_transform(lambda x, y, z=None: (_arr(x) - ox, _arr(y) - oy), geom)
        t = Transformer.from_crs(crs, self.crs, always_xy=True)
        return shp_transform(lambda x, y, z=None: _shift(t.transform(x, y), ox, oy), geom)

    def to_lonlat(self, geom: Any) -> Any:
        from pyproj import Transformer

        t = Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True)
        ox, oy = self.origin
        return shp_transform(lambda x, y, z=None: t.transform(_arr(x) + ox, _arr(y) + oy), geom)

    def to_json(self) -> dict[str, Any]:
        return {"crs": self.crs, "origin": list(self.origin),
                "centre_lonlat": list(self.centre_lonlat),
                "frame": "local metres: x east, y north, origin = window centre in crs"}


def _arr(v: Any) -> Any:
    import numpy as np

    return np.asarray(v, dtype=float)


def _shift(xy: tuple[Any, Any], ox: float, oy: float) -> tuple[Any, Any]:
    return _arr(xy[0]) - ox, _arr(xy[1]) - oy


@dataclass
class Building:
    geom: Polygon | MultiPolygon
    height_m: float
    measured: bool
    source: str


@dataclass
class Street:
    geom: LineString | MultiLineString
    width_m: float
    cls: str
    width_measured: bool = False


@dataclass
class ContextLayers:
    georef: Georef
    buildings: list[Building] = field(default_factory=list)
    streets: list[Street] = field(default_factory=list)
    greens: list[Polygon | MultiPolygon] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)

    def clip(self, region: Any) -> ContextLayers:
        """Keep only the parts inside ``region`` (local metres)."""
        out = ContextLayers(self.georef, provenance=dict(self.provenance))
        for b in self.buildings:
            g = b.geom.intersection(region)
            if not g.is_empty and g.area > 0.5:
                out.buildings.append(Building(g, b.height_m, b.measured, b.source))
        for s in self.streets:
            g = s.geom.intersection(region)
            if not g.is_empty and g.length > 0.5:
                out.streets.append(Street(g, s.width_m, s.cls, s.width_measured))
        for p in self.greens:
            g = p.intersection(region)
            if not g.is_empty and g.area > 0.5:
                out.greens.append(g)
        return out

    def minus(self, region: Any) -> ContextLayers:
        """Everything outside ``region`` (the site hole)."""
        out = ContextLayers(self.georef, provenance=dict(self.provenance))
        for b in self.buildings:
            g = b.geom.difference(region)
            if not g.is_empty and g.area > 0.5:
                out.buildings.append(Building(g, b.height_m, b.measured, b.source))
        for s in self.streets:
            g = s.geom.difference(region)
            if not g.is_empty and g.length > 0.5:
                out.streets.append(Street(g, s.width_m, s.cls, s.width_measured))
        for p in self.greens:
            g = p.difference(region)
            if not g.is_empty and g.area > 0.5:
                out.greens.append(g)
        return out

    def merged(self, other: ContextLayers) -> ContextLayers:
        return ContextLayers(self.georef, self.buildings + other.buildings,
                             self.streets + other.streets, self.greens + other.greens,
                             {**self.provenance, **other.provenance})


def is_green(kind: str) -> bool:
    """Data Hub ``kind`` ('leisure=park', 'landuse=grass' or bare 'grass') -> green?"""
    if "=" in kind:
        k, _, v = kind.partition("=")
        return v in GREEN_TAGS.get(k, set())
    return kind in GREEN_TAGS["landuse"]


# ---------------------------------------------------------------------------------------------
# Data Hub (read-only, from a COPY of datahub.db)

OFFICIAL_HEIGHT_SOURCES = ("nyc_building_footprints", "nl_3dbag", "berlin_building_heights",
                           "fr_ign_bdtopo")


def load_datahub(db_path: str | Path, georef: Georef, size_m: float) -> ContextLayers:
    """Context layers for a square window of ``size_m`` around the georef centre."""
    half = size_m / 2.0 + 20.0
    window = box(-half, -half, half, half)
    win_ll = georef.to_lonlat(window)
    minx, miny, maxx, maxy = win_ll.bounds
    con = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)
    try:
        cells = []
        for key, bbox in con.execute("select key, bbox from cells"):
            b = json.loads(bbox)
            if b[0] <= maxx and b[2] >= minx and b[1] <= maxy and b[3] >= miny:
                cells.append(key)
        if not cells:
            raise LookupError("no Data Hub cells cover this window")
        q = ",".join("?" * len(cells))
        rows = con.execute(
            "select i.layer, d.source_id, i.geometry, i.attributes from items i "
            "join source_datasets d on d.id = i.source_dataset_id "
            f"where i.cell_key in ({q}) and i.layer in "
            "('buildings','heights','streets','open_space','land_use') and i.geometry is not null "
            "order by i.id",
            cells,
        ).fetchall()
    finally:
        con.close()

    official: list[Building] = []
    osm: list[Building] = []
    overture: list[Building] = []
    streets: list[Street] = []
    greens: list[Any] = []
    seen_ext: set[str] = set()
    for layer, src, geom_json, attrs_json in rows:
        attrs = json.loads(attrs_json or "{}")
        try:
            g = shape(json.loads(geom_json))
        except Exception:  # noqa: BLE001
            continue
        if g.is_empty:
            continue
        key = f"{layer}:{src}:{hash(geom_json)}"  # items are repeated across neighbouring cells
        if key in seen_ext:
            continue
        seen_ext.add(key)
        if layer in ("buildings", "heights") and g.geom_type in ("Polygon", "MultiPolygon"):
            h = attrs.get("height_m")
            if h is None or not h > 0:
                continue
            lg = georef.to_local(g)
            if not lg.intersects(window):
                continue
            lg = lg if lg.is_valid else lg.buffer(0)
            measured = not bool(attrs.get("height_estimated", True))
            b = Building(lg, float(h), measured, src)
            if layer == "heights" and src in OFFICIAL_HEIGHT_SOURCES:
                official.append(b)
            elif src == "overture_buildings":
                overture.append(b)
            else:
                osm.append(b)
        elif layer == "streets" and g.geom_type in ("LineString", "MultiLineString"):
            cls = str(attrs.get("class") or "")
            if cls not in STREET_CLASSES:
                continue
            lg = georef.to_local(g)
            if not lg.intersects(window):
                continue
            w = float(attrs.get("width_m") or OPENGEN_STREET_WIDTH_M)
            streets.append(Street(lg, w, cls, not bool(attrs.get("width_estimated", True))))
        elif layer in ("open_space", "land_use") and g.geom_type in ("Polygon", "MultiPolygon"):
            if not is_green(str(attrs.get("kind") or "")):
                continue
            lg = georef.to_local(g)
            if lg.intersects(window):
                greens.append(lg if lg.is_valid else lg.buffer(0))

    buildings = _dedupe([official, osm, overture])
    layers = ContextLayers(georef, buildings, streets, greens)
    layers.provenance = {
        "datahub_cells": sorted(cells),
        "buildings": len(buildings),
        "buildings_official_measured": sum(b.source in OFFICIAL_HEIGHT_SOURCES for b in buildings),
        "buildings_height_measured_or_tagged": sum(b.measured for b in buildings),
        "streets": len(streets),
        "streets_width_measured": sum(s.width_measured for s in streets),
        "greens": len(greens),
    }
    return layers


def _dedupe(tiers: list[list[Building]]) -> list[Building]:
    """Higher tiers win: a lower-tier footprint whose interior point lies in a kept one is dropped."""
    kept: list[Building] = []
    for tier in tiers:
        if not kept:
            kept.extend(tier)
            continue
        tree = STRtree([b.geom for b in kept])
        for b in tier:
            p = b.geom.representative_point()
            hits = tree.query(p, predicate="intersects")
            if len(hits) == 0:
                kept.append(b)
    return kept


def buildings_union(layers: ContextLayers) -> Any:
    return unary_union([b.geom for b in layers.buildings]) if layers.buildings else Polygon()


def layers_from_geojson(fc: dict[str, Any], georef: Georef) -> ContextLayers:
    """A lon/lat FeatureCollection whose features carry ``properties.layer`` in
    ``building`` (``height_m``), ``street`` (``width_m``, ``class``) or ``green``."""
    out = ContextLayers(georef)
    for f in fc.get("features", []):
        props = f.get("properties") or {}
        kind = props.get("layer")
        g = georef.to_local(shape(f["geometry"]))
        if kind == "building" and g.geom_type in ("Polygon", "MultiPolygon"):
            h = float(props.get("height_m") or OPENGEN_DEFAULT_HEIGHT_M)
            out.buildings.append(Building(g, h, bool(props.get("height_measured", False)),
                                          str(props.get("source", "request"))))
        elif kind == "street" and g.geom_type in ("LineString", "MultiLineString"):
            out.streets.append(Street(g, float(props.get("width_m") or OPENGEN_STREET_WIDTH_M),
                                      str(props.get("class", "residential")),
                                      bool(props.get("width_measured", False))))
        elif kind == "green" and g.geom_type in ("Polygon", "MultiPolygon"):
            out.greens.append(g)
    out.provenance = {"source": "request", "buildings": len(out.buildings),
                      "streets": len(out.streets), "greens": len(out.greens)}
    return out
