"""Height context from real places with official building heights.

Measures, from Data Hub places whose cells carry official footprint heights (NYC, 3DBAG,
IGN BD TOPO, Berlin LoD2):

1. **feature gradients** - how building height varies with distance to water, parks, squares
   and transit stations (median height per distance band, relative to a 150-250 m reference
   band, and a robust floors-per-50 m step);
2. **street walls** - building height over the face-to-face street width (H/W) by street
   class, region, city and block typology.

The result is a small JSON snapshot the geometry kernel reads (``pingala typology
export-height-context``). The Data Hub database is opened read-only and the live database is
refused: pass a copy. Every number carries its places, counts and sources.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from shapely import STRtree
from shapely.geometry import box
from shapely.geometry.base import BaseGeometry

EXTRACTION_VERSION = "0.1.0"
LIVE_DB = Path("D:/pingala-data/datahub.db")
DEFAULT_OUT = Path("libs/kernel/src/pingala_kernel/data/height_context.json")

#: official footprint-height sources in the ``heights`` layer
HEIGHT_SOURCES = (
    "berlin_building_heights",
    "fr_ign_bdtopo",
    "nl_3dbag",
    "nyc_building_footprints",
)
OSM = "osm_overpass"
MIN_HEIGHT_M = 3.0
FLOOR_M = 3.2
#: features are loaded this far around a place so distances near its edge are right
MARGIN_M = 260.0

BANDS_M: tuple[tuple[float, float], ...] = ((0, 25), (25, 50), (50, 100), (100, 150), (150, 250))
REFERENCE_BAND = 4
MIN_PER_BAND = 10
MAX_DISTANCE_M = BANDS_M[-1][1]

#: kernel street class -> OSM ``highway`` values
STREET_CLASSES: dict[str, tuple[str, ...]] = {
    "arterial": (
        "motorway",
        "motorway_link",
        "trunk",
        "trunk_link",
        "primary",
        "primary_link",
        "secondary",
        "secondary_link",
    ),
    "collector": ("tertiary", "tertiary_link"),
    "local": ("residential", "unclassified", "living_street"),
    "lane": ("service",),
    "pedestrian": ("pedestrian",),
}
OSM_TO_CLASS = {osm: k for k, values in STREET_CLASSES.items() for osm in values}
STREET_MAX_SETBACK_M = 25.0
STREET_MIN_SETBACK_M = 1.0
FRONTAGE_TOL_M = 0.5
RAY_M = 80.0
W_RANGE_M = (5.0, 80.0)
#: the building->street ray must be within this angle of the street's normal
RAY_MAX_OBLIQUE_DEG = 30.0
MIN_STREET_N = 30
IGNORED_TYPOLOGIES = frozenset({"mixed", "open_or_undeveloped"})

CITY_ALIASES = {"New York City": "New York"}

WATER_KINDS = frozenset({"natural=water"})
WATER_LAND_USE = frozenset({"basin", "reservoir"})
PARK_KINDS = frozenset(
    {"leisure=park", "landuse=recreation_ground", "leisure=common", "landuse=village_green"}
)
SQUARE_KINDS = frozenset({"place=square", "plaza"})
TRANSIT_KINDS = frozenset(
    {
        "public_transport=station",
        "railway=station",
        "railway=subway_entrance",
        "amenity=bus_station",
        "amenity=ferry_terminal",
    }
)
FEATURE_KINDS = ("water", "park", "square", "transit")

FEATURE_DEFINITIONS = {
    "water": (
        "OSM open_space natural=water polygons plus land_use basin/reservoir polygons, "
        "each >= 1,000 m2."
    ),
    "park": (
        "OSM open_space leisure=park, landuse=recreation_ground, leisure=common and "
        "landuse=village_green polygons >= 2,000 m2, plus leisure=garden polygons >= 5,000 m2."
    ),
    "square": "OSM open_space place=square or plaza polygons >= 400 m2.",
    "transit": (
        "OSM transit points public_transport=station, railway=station, railway=subway_entrance, "
        "amenity=bus_station and amenity=ferry_terminal (no bus stops, stop positions or "
        "platforms)."
    ),
}
FEATURE_METHOD = (
    "d = distance from each official footprint (height >= 3 m, centroid inside the place) to the "
    "nearest qualifying feature (0 when touching or inside), in local UTM metres. Buildings whose "
    "nearest feature lies farther than their distance to the edge of the loaded data are dropped "
    "(censored). Per band: median height and count. A place counts for a kind when the reference "
    "band [150,250) m and band [0,25) or [25,50) m each hold >= 10 buildings. ratio = band median "
    "/ reference median (null when the band has < 10 buildings). step_floors_per_50m = Theil-Sen "
    "slope of band median floors (height / 3.2 m) against band midpoints (12.5, 37.5, 75, 125, "
    "200 m) over bands with >= 10 buildings, times 50; positive = heights step up away from the "
    "feature. Groups aggregate places: median and quartiles over places of the per-place values."
)


# --------------------------------------------------------------------------- projection

_A = 6378137.0
_F = 1 / 298.257223563
_K0 = 0.9996
_N = _F / (2 - _F)
_AA = _A / (1 + _N) * (1 + _N**2 / 4 + _N**4 / 64)
_ALPHA = (
    _N / 2 - 2 / 3 * _N**2 + 5 / 16 * _N**3,
    13 / 48 * _N**2 - 3 / 5 * _N**3,
    61 / 240 * _N**3,
)
_BETA = (
    _N / 2 - 2 / 3 * _N**2 + 37 / 96 * _N**3,
    1 / 48 * _N**2 + 1 / 15 * _N**3,
    17 / 480 * _N**3,
)
_DELTA = (2 * _N - 2 / 3 * _N**2 - 2 * _N**3, 7 / 3 * _N**2 - 8 / 5 * _N**3, 56 / 15 * _N**3)
_E = 2 * math.sqrt(_N) / (1 + _N)


def utm_zone(lon: float, lat: float) -> tuple[int, bool]:
    """UTM zone number and southern-hemisphere flag for a point (plain 6-degree zones)."""
    return math.floor((lon + 180.0) / 6.0) % 60 + 1, lat < 0


def utm_epsg(zone: int, south: bool) -> int:
    return (32700 if south else 32600) + zone


def parse_epsg(crs: str) -> tuple[int, bool] | None:
    """``EPSG:326zz`` / ``EPSG:327zz`` -> (zone, south); None for other CRSs."""
    try:
        code = int(str(crs).upper().removeprefix("EPSG:"))
    except ValueError:
        return None
    if 32601 <= code <= 32660:
        return code - 32600, False
    if 32701 <= code <= 32760:
        return code - 32700, True
    return None


def lonlat_to_utm(
    lon: np.ndarray, lat: np.ndarray, zone: int, south: bool
) -> tuple[np.ndarray, np.ndarray]:
    """WGS 84 (degrees) -> UTM (metres), Krueger series (sub-millimetre within a zone)."""
    phi = np.radians(np.asarray(lat, dtype=float))
    lam = np.radians(np.asarray(lon, dtype=float)) - math.radians((zone - 1) * 6 - 180 + 3)
    s = np.sin(phi)
    t = np.sinh(np.arctanh(s) - _E * np.arctanh(_E * s))
    xi = np.arctan2(t, np.cos(lam))
    eta = np.arctanh(np.sin(lam) / np.sqrt(1 + t * t))
    x, y = eta.copy(), xi.copy()
    for j, a in enumerate(_ALPHA, start=1):
        x += a * np.cos(2 * j * xi) * np.sinh(2 * j * eta)
        y += a * np.sin(2 * j * xi) * np.cosh(2 * j * eta)
    return 500000.0 + _K0 * _AA * x, (10000000.0 if south else 0.0) + _K0 * _AA * y


def utm_to_lonlat(
    x: np.ndarray, y: np.ndarray, zone: int, south: bool
) -> tuple[np.ndarray, np.ndarray]:
    """UTM (metres) -> WGS 84 (degrees), Krueger series."""
    xi = (np.asarray(y, dtype=float) - (10000000.0 if south else 0.0)) / (_K0 * _AA)
    eta = (np.asarray(x, dtype=float) - 500000.0) / (_K0 * _AA)
    xp, ep = xi.copy(), eta.copy()
    for j, b in enumerate(_BETA, start=1):
        xp -= b * np.sin(2 * j * xi) * np.cosh(2 * j * eta)
        ep -= b * np.cos(2 * j * xi) * np.sinh(2 * j * eta)
    chi = np.arcsin(np.sin(xp) / np.cosh(ep))
    phi = chi.copy()
    for j, d in enumerate(_DELTA, start=1):
        phi += d * np.sin(2 * j * chi)
    lam = math.radians((zone - 1) * 6 - 180 + 3) + np.arctan2(np.sinh(ep), np.cos(xp))
    return np.degrees(lam), np.degrees(phi)


def project(geoms: Any, zone: int, south: bool) -> Any:
    """Project WGS 84 geometries (one or an array) to UTM metres."""

    def fwd(c: np.ndarray) -> np.ndarray:
        x, y = lonlat_to_utm(c[:, 0], c[:, 1], zone, south)
        return np.column_stack([x, y])

    return shapely.transform(geoms, fwd)


def reproject_utm(geoms: Any, src: tuple[int, bool], dst: tuple[int, bool]) -> Any:
    """UTM zone ``src`` -> UTM zone ``dst``."""
    if src == dst:
        return geoms

    def conv(c: np.ndarray) -> np.ndarray:
        lon, lat = utm_to_lonlat(c[:, 0], c[:, 1], *src)
        x, y = lonlat_to_utm(lon, lat, *dst)
        return np.column_stack([x, y])

    return shapely.transform(geoms, conv)


# --------------------------------------------------------------------------- data access


def _connect(db: str | Path) -> sqlite3.Connection:
    path = Path(db)
    if path.resolve() == LIVE_DB.resolve():
        raise ValueError(f"refusing the live Data Hub database {LIVE_DB}: pass a copy")
    if not path.exists():
        raise FileNotFoundError(path)
    return sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)


def city_of(name: str) -> str:
    city = name.split(" - ", 1)[0].strip()
    return CITY_ALIASES.get(city, city)


@dataclass(frozen=True)
class Area:
    name: str
    cells: tuple[str, ...]
    region: str
    city: str


@dataclass(frozen=True)
class Item:
    ref: str
    source_id: str
    geometry: str
    attributes: dict[str, Any]


def load_areas(conn: sqlite3.Connection) -> list[Area]:
    out = []
    for name, cells, meta in conn.execute("SELECT name, cells, meta FROM areas"):
        try:
            m = json.loads(meta) if meta else {}
        except json.JSONDecodeError:
            m = {}
        region = (m.get("region") if isinstance(m, dict) else None) or "unknown"
        out.append(Area(str(name), tuple(json.loads(cells or "[]")), str(region), city_of(name)))
    return sorted(out, key=lambda a: (a.name, a.cells))


def load_cells(conn: sqlite3.Connection) -> dict[str, tuple[float, float, float, float]]:
    return {
        str(k): tuple(float(v) for v in json.loads(b))  # type: ignore[misc]
        for k, b in conn.execute("SELECT key, bbox FROM cells")
        if b
    }


def load_items(
    conn: sqlite3.Connection, cell_keys: Sequence[str], layers: Sequence[str]
) -> dict[str, list[Item]]:
    """Items of ``layers`` in ``cell_keys``, deduplicated by (layer, external_ref), sorted."""
    if not cell_keys:
        return {layer: [] for layer in layers}
    q = (
        "SELECT i.layer, i.external_ref, i.cell_key, s.source_id, i.geometry, i.attributes "
        "FROM items i JOIN source_datasets s ON s.id = i.source_dataset_id "
        f"WHERE i.cell_key IN ({','.join('?' * len(cell_keys))}) "
        f"AND i.layer IN ({','.join('?' * len(layers))})"
    )
    rows = sorted(
        conn.execute(q, [*cell_keys, *layers]).fetchall(),
        key=lambda r: (r[0], str(r[1]), r[2], r[3]),
    )
    out: dict[str, list[Item]] = {layer: [] for layer in layers}
    seen: set[tuple[str, str]] = set()
    for layer, ref, _cell, source_id, geom, attrs in rows:
        key = (layer, str(ref))
        if key in seen or not geom:
            continue
        seen.add(key)
        try:
            a = json.loads(attrs) if attrs else {}
        except json.JSONDecodeError:
            a = {}
        out[layer].append(Item(str(ref), str(source_id), geom, a if isinstance(a, dict) else {}))
    return out


def _geoms(items: Sequence[Item], zone: int, south: bool) -> np.ndarray:
    if not items:
        return np.empty(0, dtype=object)
    g = shapely.from_geojson([it.geometry for it in items], on_invalid="ignore")
    g = project(g, zone, south)
    bad = ~shapely.is_valid(g) & ~shapely.is_missing(g)
    if bad.any():
        g[bad] = shapely.make_valid(g[bad])
    return np.asarray(g, dtype=object)


def _polygonal(g: BaseGeometry | None) -> bool:
    return g is not None and not g.is_empty and g.geom_type in ("Polygon", "MultiPolygon")


def _polygonal_part(g: BaseGeometry | None) -> BaseGeometry | None:
    if g is None or g.is_empty:
        return None
    if _polygonal(g):
        return g
    if g.geom_type == "GeometryCollection":
        parts = [p for p in g.geoms if _polygonal(p)]
        return shapely.union_all(parts) if parts else None
    return None


# --------------------------------------------------------------------------- block typology


@dataclass
class Blocks:
    """Typology blocks per area name, in their own UTM CRS."""

    by_area: dict[str, list[tuple[str, bytes, tuple[int, bool]]]] = field(default_factory=dict)

    @classmethod
    def load(cls, typology_dir: Path | None) -> Blocks:
        path = typology_dir / "blocks.parquet" if typology_dir else None
        if path is None or not path.exists():
            return cls()
        import pyarrow.parquet as pq

        t = pq.read_table(
            path, columns=["block_id", "area_name", "typology", "crs", "geometry_wkb"]
        )
        by_area: dict[str, list[tuple[str, bytes, tuple[int, bool]]]] = defaultdict(list)
        rows = sorted(t.to_pylist(), key=lambda r: (str(r["area_name"]), str(r["block_id"])))
        for r in rows:
            typ, crs, wkb = r["typology"], parse_epsg(r["crs"] or ""), r["geometry_wkb"]
            if not typ or typ in IGNORED_TYPOLOGIES or crs is None or not wkb or not r["area_name"]:
                continue
            by_area[str(r["area_name"])].append((str(typ), wkb, crs))
        return cls(dict(by_area))

    def locate(self, area: str, points: np.ndarray, zone: tuple[int, bool]) -> list[str | None]:
        """Typology of the block containing each point (UTM ``zone``), or None."""
        blocks = self.by_area.get(area)
        out: list[str | None] = [None] * len(points)
        if not blocks or not len(points):
            return out
        geoms = []
        for _typ, wkb, crs in blocks:
            geoms.append(reproject_utm(shapely.from_wkb(wkb), crs, zone))
        tree = STRtree(geoms)
        pi, bi = tree.query(points, predicate="within")
        for p, b in sorted(zip(pi.tolist(), bi.tolist(), strict=True)):
            if out[p] is None:
                out[p] = blocks[b][0]
        return out


# --------------------------------------------------------------------------- per place


@dataclass
class PlaceResult:
    area: Area
    lonlat: tuple[float, float]
    measured: int
    estimated: int
    #: kind -> heights per band
    bands: dict[str, list[list[float]]] = field(default_factory=dict)
    #: (kernel class, H/W, setback s, typology)
    street: list[tuple[str, float, float, str | None]] = field(default_factory=list)


def _bbox_union(boxes: Iterable[tuple[float, float, float, float]]) -> tuple[float, ...]:
    b = list(boxes)
    return (
        min(x[0] for x in b),
        min(x[1] for x in b),
        max(x[2] for x in b),
        max(x[3] for x in b),
    )


def _grow(bb: Sequence[float], metres: float) -> tuple[float, float, float, float]:
    lat = (bb[1] + bb[3]) / 2
    dlat = metres / 111320.0
    dlon = metres / (111320.0 * max(math.cos(math.radians(lat)), 0.05))
    return bb[0] - dlon, bb[1] - dlat, bb[2] + dlon, bb[3] + dlat


def _intersects(a: Sequence[float], b: Sequence[float]) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _kind(it: Item) -> str:
    return str(it.attributes.get("kind") or "")


def _features(
    kind: str,
    layers: Mapping[str, list[Item]],
    geoms: Mapping[str, np.ndarray],
) -> list[BaseGeometry]:
    out: list[BaseGeometry] = []
    if kind == "transit":
        for it, g in zip(layers["transit"], geoms["transit"], strict=True):
            if _kind(it) in TRANSIT_KINDS and g is not None and not g.is_empty:
                out.append(g)
        return out
    for layer in ("open_space", "land_use"):
        for it, g in zip(layers[layer], geoms[layer], strict=True):
            poly = _polygonal_part(g)
            if poly is None:
                continue
            k, area = _kind(it), poly.area
            ok = False
            if kind == "water":
                ok = area >= 1000 and (
                    (layer == "open_space" and k in WATER_KINDS)
                    or (layer == "land_use" and k in WATER_LAND_USE)
                )
            elif kind == "park" and layer == "open_space":
                ok = (k in PARK_KINDS and area >= 2000) or (k == "leisure=garden" and area >= 5000)
            elif kind == "square" and layer == "open_space":
                ok = k in SQUARE_KINDS and area >= 400
            if ok:
                out.append(poly)
    return out


def _band(d: float) -> int | None:
    for i, (lo, hi) in enumerate(BANDS_M):
        if lo <= d < hi:
            return i
    return None


def _street_ratios(
    fps: np.ndarray,
    heights: np.ndarray,
    blocker_tree: STRtree,
    own_blocker: np.ndarray,
    streets: list[tuple[str, BaseGeometry]],
) -> list[tuple[int, str, float, float]]:
    """(building index, class, H/W, setback) for buildings facing a mapped street."""
    if not streets or not len(fps):
        return []
    lines = np.asarray([g for _c, g in streets], dtype=object)
    tree = STRtree(lines)
    idx, dist = tree.query_nearest(
        fps, max_distance=STREET_MAX_SETBACK_M, return_distance=True, all_matches=False
    )
    keep = dist >= STREET_MIN_SETBACK_M
    bi, si, s = idx[0][keep], idx[1][keep], dist[keep]
    if not len(bi):
        return []
    # p_b = the middle of the facing frontage (the footprint boundary within s + 0.5 m of the
    # street), not a corner that shortest_line tends to return; p_s = its nearest street point
    ring = shapely.boundary(fps[bi])
    front = shapely.intersection(ring, shapely.buffer(lines[si], s + FRONTAGE_TOL_M))
    mid = shapely.centroid(front)
    mid = np.where(shapely.is_empty(mid), shapely.centroid(fps[bi]), mid)
    pb_pts = shapely.line_interpolate_point(ring, shapely.line_locate_point(ring, mid))
    ps_pts = shapely.line_interpolate_point(lines[si], shapely.line_locate_point(lines[si], pb_pts))
    pb, ps = shapely.get_coordinates(pb_pts), shapely.get_coordinates(ps_pts)
    s = np.linalg.norm(ps - pb, axis=1)
    keep = s >= STREET_MIN_SETBACK_M
    bi, si, s, pb, ps = bi[keep], si[keep], s[keep], pb[keep], ps[keep]
    if not len(bi):
        return []
    u = (ps - pb) / s[:, None]
    # street tangent at p_s
    pos = shapely.line_locate_point(lines[si], shapely.points(ps))
    length = shapely.length(lines[si])
    a = shapely.get_coordinates(
        shapely.line_interpolate_point(lines[si], np.clip(pos - 1.0, 0, length))
    )
    b = shapely.get_coordinates(
        shapely.line_interpolate_point(lines[si], np.clip(pos + 1.0, 0, length))
    )
    tv = b - a
    tn = np.linalg.norm(tv, axis=1)
    cos = np.abs((tv * u).sum(axis=1)) / np.where(tn > 0, tn, 1.0)
    ok = (tn > 0) & (cos <= math.sin(math.radians(RAY_MAX_OBLIQUE_DEG)))
    bi, si, s, pb, ps, u = bi[ok], si[ok], s[ok], pb[ok], ps[ok], u[ok]
    if not len(bi):
        return []
    end = pb + u * RAY_M
    rays = shapely.linestrings(np.stack([ps, end], axis=1))
    ri, gi = blocker_tree.query(rays, predicate="intersects")
    other = gi != own_blocker[bi[ri]]
    ri, gi = ri[other], gi[other]
    hit = np.full(len(bi), np.inf)
    if len(ri):
        inter = shapely.intersection(rays[ri], blocker_tree.geometries[gi])
        dd = shapely.distance(shapely.points(ps[ri]), inter)
        dd = np.where(np.isnan(dd), np.inf, dd)
        np.minimum.at(hit, ri, dd)
    w = s + hit
    out = []
    for k in range(len(bi)):
        if not (W_RANGE_M[0] <= w[k] <= W_RANGE_M[1]):
            continue
        cls = streets[int(si[k])][0]
        out.append((int(bi[k]), cls, float(heights[bi[k]] / w[k]), float(s[k])))
    return out


def measure_place(
    conn: sqlite3.Connection,
    area: Area,
    cells: Mapping[str, tuple[float, float, float, float]],
    blocks: Blocks,
    *,
    measured_only: bool = False,
    used: set[tuple[str, str, str]] | None = None,
) -> PlaceResult | None:
    own = [cells[k] for k in area.cells if k in cells]
    if not own:
        return None
    bb = _bbox_union(own)
    lon0, lat0 = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
    zone, south = utm_zone(lon0, lat0)
    grown = _grow(bb, MARGIN_M)
    loaded = sorted(k for k, cb in cells.items() if _intersects(cb, grown))
    layers = load_items(
        conn, loaded, ("heights", "buildings", "open_space", "land_use", "transit", "streets")
    )
    layers["heights"] = [it for it in layers["heights"] if it.source_id in HEIGHT_SOURCES]
    layers["buildings"] = [it for it in layers["buildings"] if it.source_id == OSM]
    for name in ("open_space", "land_use", "transit", "streets"):
        layers[name] = [it for it in layers[name] if it.source_id == OSM]
    geoms = {name: _geoms(items, zone, south) for name, items in layers.items()}

    place_poly = project(shapely.union_all([box(*c) for c in own]), zone, south)
    coverage = project(shapely.union_all([box(*cells[k]) for k in loaded]), zone, south).buffer(
        0.01
    )
    edge = coverage.boundary

    # official footprints: measured buildings in the place, and blockers everywhere loaded
    fps, hs, est, blockers = [], [], [], []
    own_blocker: list[int] = []
    for it, g in zip(layers["heights"], geoms["heights"], strict=True):
        poly = _polygonal_part(g)
        if poly is None or poly.area < 1.0 or it.attributes.get("official") is False:
            continue
        h = it.attributes.get("height_m")
        h = float(h) if isinstance(h, int | float) and math.isfinite(h) else None
        if h is not None and h < MIN_HEIGHT_M:
            continue
        estimated = bool(it.attributes.get("height_estimated"))
        blockers.append(poly)
        if h is None or (measured_only and estimated):
            continue
        if not place_poly.contains(poly.centroid):
            continue
        fps.append(poly)
        hs.append(h)
        est.append(estimated)
        own_blocker.append(len(blockers) - 1)
        if used is not None:
            used.add(("heights", it.source_id, ""))
    if not fps:
        return None
    official = STRtree(blockers)
    for g in geoms["buildings"]:
        poly = _polygonal_part(g)
        if poly is None or poly.area < 20.0:
            continue
        if len(official.query(poly.representative_point(), predicate="within")):
            continue  # an official footprint already covers it
        blockers.append(poly)
    fp_arr = np.asarray(fps, dtype=object)
    h_arr = np.asarray(hs, dtype=float)
    lon_c, lat_c = utm_to_lonlat(
        np.array([place_poly.centroid.x]), np.array([place_poly.centroid.y]), zone, south
    )
    res = PlaceResult(
        area,
        (round(float(lon_c[0]), 3), round(float(lat_c[0]), 3)),
        len(fps),
        int(sum(est)),
    )
    edge_d = shapely.distance(fp_arr, edge)

    for kind in FEATURE_KINDS:
        feats = _features(kind, layers, geoms)
        if not feats:
            continue
        tree = STRtree(feats)
        idx, dist = tree.query_nearest(
            fp_arr, max_distance=MAX_DISTANCE_M, return_distance=True, all_matches=False
        )
        bands: list[list[float]] = [[] for _ in BANDS_M]
        for b, d in zip(idx[0].tolist(), dist.tolist(), strict=True):
            if d > edge_d[b]:
                continue  # a nearer feature may lie outside the loaded data
            band = _band(d)
            if band is not None:
                bands[band].append(float(h_arr[b]))
        res.bands[kind] = bands

    streets: list[tuple[str, BaseGeometry]] = []
    for it, g in zip(layers["streets"], geoms["streets"], strict=True):
        cls = OSM_TO_CLASS.get(str(it.attributes.get("class") or ""))
        if cls is None or g is None or g.is_empty:
            continue
        for part in getattr(g, "geoms", [g]):
            if part.geom_type == "LineString" and part.length > 0:
                streets.append((cls, part))
    ratios = _street_ratios(
        fp_arr, h_arr, STRtree(blockers), np.asarray(own_blocker, dtype=int), streets
    )
    typ: list[str | None] = [None] * len(fps)
    if ratios:
        typ = blocks.locate(area.name, shapely.centroid(fp_arr), (zone, south))
    res.street = [(cls, r, s, typ[b]) for b, cls, r, s in ratios]
    if used is not None:
        for name in ("open_space", "land_use", "transit", "streets", "buildings"):
            if layers[name]:
                used.add((name, OSM, ""))
    return res


# --------------------------------------------------------------------------- statistics


def _r(x: float | None) -> float | None:
    return None if x is None or not math.isfinite(x) else round(float(x), 3)


def _q(values: Sequence[float], q: float) -> float | None:
    return _r(float(np.percentile(values, q))) if len(values) else None


def theil_sen(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    slopes = [
        (ys[j] - ys[i]) / (xs[j] - xs[i])
        for i in range(len(xs))
        for j in range(i + 1, len(xs))
        if xs[j] != xs[i]
    ]
    return float(np.median(slopes)) if slopes else None


def place_gradient(bands: Sequence[Sequence[float]]) -> dict[str, Any] | None:
    """Per-place band medians, ratios and step, or None when the place does not qualify."""
    n = [len(b) for b in bands]
    if n[REFERENCE_BAND] < MIN_PER_BAND or max(n[0], n[1]) < MIN_PER_BAND:
        return None
    med = [float(np.median(b)) if len(b) >= MIN_PER_BAND else None for b in bands]
    ref = med[REFERENCE_BAND]
    assert ref is not None
    ratio = [None if m is None else m / ref for m in med]
    mids = [(lo + hi) / 2 for lo, hi in BANDS_M]
    pts = [(mids[i], m / FLOOR_M) for i, m in enumerate(med) if m is not None]
    slope = theil_sen([p[0] for p in pts], [p[1] for p in pts])
    return {
        "median": med,
        "ratio": ratio,
        "n": sum(n[i] for i, m in enumerate(med) if m is not None),
        "step": None if slope is None else slope * 50.0,
    }


def _groups(res: PlaceResult) -> list[str]:
    return ["all", f"region:{res.area.region}", f"city:{res.area.city}"]


def feature_groups(results: Sequence[PlaceResult], kind: str) -> dict[str, Any]:
    per: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for res in results:
        bands = res.bands.get(kind)
        g = place_gradient(bands) if bands else None
        if g is None:
            continue
        for key in _groups(res):
            per[key].append((res.area.name, g))
    out: dict[str, Any] = {}
    for key in sorted(per, key=lambda k: (k != "all", k)):
        rows = per[key]
        nb = len(BANDS_M)
        col = [[g["ratio"][i] for _n, g in rows if g["ratio"][i] is not None] for i in range(nb)]
        hcol = [[g["median"][i] for _n, g in rows if g["median"][i] is not None] for i in range(nb)]
        steps = [g["step"] for _n, g in rows if g["step"] is not None]
        out[key] = {
            "n_places": len(rows),
            "places": sorted(n for n, _g in rows),
            "n_buildings": sum(g["n"] for _n, g in rows),
            "ratio": [_q(c, 50) for c in col],
            "ratio_q25": [_q(c, 25) for c in col],
            "ratio_q75": [_q(c, 75) for c in col],
            "height_m": [_q(c, 50) for c in hcol],
            "step_floors_per_50m": _q(steps, 50),
            "step_q25": _q(steps, 25),
            "step_q75": _q(steps, 75),
        }
    return out


def street_groups(results: Sequence[PlaceResult]) -> dict[str, Any]:
    per: dict[str, dict[str, list[tuple[str, float, float]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for res in results:
        a = res.area
        for cls, ratio, s, typ in res.street:
            keys = _groups(res)
            if typ:
                keys += [f"typology:{typ}", f"typology:{typ}|region:{a.region}"]
            for key in keys:
                per[key]["all"].append((a.name, ratio, s))
                per[key][cls].append((a.name, ratio, s))
    out: dict[str, Any] = {}
    order = ["all", *STREET_CLASSES]
    for key in sorted(per, key=lambda k: (k != "all", k)):
        entry = {}
        for cls in order:
            rows = per[key].get(cls, [])
            if len(rows) < MIN_STREET_N:
                continue
            r = [x[1] for x in rows]
            s = [x[2] for x in rows]
            entry[cls] = {
                "q": [_q(r, 25), _q(r, 50), _q(r, 75)],
                "n": len(rows),
                "n_places": len({x[0] for x in rows}),
                "setback_q": [_q(s, 25), _q(s, 50), _q(s, 75)],
            }
        if entry:
            out[key] = entry
    return out


# --------------------------------------------------------------------------- snapshot


def _sources(
    conn: sqlite3.Connection, cell_keys: Sequence[str], used: set[tuple[str, str, str]]
) -> list[dict[str, Any]]:
    pairs = sorted({(layer, src) for layer, src, _ in used})
    out = []
    keys = sorted(set(cell_keys))
    for layer, src in pairs:
        rows: list[tuple[Any, ...]] = []
        for i in range(0, len(keys), 500):
            chunk = keys[i : i + 500]
            rows += conn.execute(
                "SELECT cell_key, licence, terms_url, attribution, collected_at "
                "FROM source_datasets WHERE layer = ? AND source_id = ? "
                f"AND cell_key IN ({','.join('?' * len(chunk))})",
                [layer, src, *chunk],
            ).fetchall()
        if not rows:
            continue
        rows.sort(key=lambda r: (str(r[4] or ""), str(r[0])))
        first = rows[0]
        out.append(
            {
                "layer": layer,
                "source_id": src,
                "licence": first[1],
                "terms_url": first[2],
                "attribution": first[3],
                "collected_at": str(first[4] or "")[:10],
                "cells": len({r[0] for r in rows}),
            }
        )
    return out


def extract(
    db: str | Path,
    typology_dir: Path | None = None,
    *,
    measured_only: bool = False,
    built_at: str | None = None,
    progress: Any = None,
) -> dict[str, Any]:
    """Measure every place with official heights and return the snapshot dict."""
    conn = _connect(db)
    try:
        areas = load_areas(conn)
        cells = load_cells(conn)
        with_heights = {
            str(r[0])
            for r in conn.execute("SELECT DISTINCT cell_key FROM items WHERE layer = 'heights'")
        }
        blocks = Blocks.load(typology_dir)
        used: set[tuple[str, str, str]] = set()
        results: list[PlaceResult] = []
        loaded_cells: set[str] = set()
        for area in areas:
            if not any(k in with_heights for k in area.cells):
                continue
            res = measure_place(conn, area, cells, blocks, measured_only=measured_only, used=used)
            if progress is not None:
                progress(area.name, res)
            if res is None:
                continue
            results.append(res)
            own = [cells[k] for k in area.cells if k in cells]
            grown = _grow(_bbox_union(own), MARGIN_M)
            loaded_cells.update(k for k, cb in cells.items() if _intersects(cb, grown))
        sources = _sources(conn, sorted(loaded_cells), used)
        place_index = []
        for a in areas:
            own = [cells[k] for k in a.cells if k in cells]
            if not own:
                continue
            bb = _bbox_union(own)
            place_index.append(
                [round((bb[0] + bb[2]) / 2, 3), round((bb[1] + bb[3]) / 2, 3), a.city, a.region]
            )
    finally:
        conn.close()
    place_index.sort(key=lambda r: (r[0], r[1], r[2], r[3]))
    n_est = sum(r.estimated for r in results)
    n_all = sum(r.measured for r in results)
    return {
        "dataset": "pingala-height-context",
        "extraction_version": EXTRACTION_VERSION,
        "built_at": built_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": (
            "Measured from Data Hub places (areas) whose cells carry official building "
            "footprints with heights. Each place is projected to its local UTM zone; features "
            f"are loaded from every cell within {MARGIN_M:.0f} m of the place, but only "
            "buildings whose centroid lies in the place's own cells are counted. Feature "
            "gradients compare median building height per distance band from water, parks, "
            "squares and transit stations with a 150-250 m reference band; street H/W is the "
            "height of a building facing a mapped street over the distance to the first "
            "building across that street. Places are aggregated with medians and quartiles, "
            "so a few very large places do not dominate."
        ),
        "height_basis": (
            f"heights layer only (sources {', '.join(HEIGHT_SOURCES)}), official records with "
            f"height_m >= {MIN_HEIGHT_M:g} m. "
            + (
                "Only measured heights (height_estimated false) are used."
                if measured_only
                else "Measured heights (3DBAG LiDAR, NYC photogrammetry, Berlin LoD2, IGN "
                "correlation/photogrammetry) plus IGN BD TOPO official interpolated heights "
                "(height_estimated true, most of Paris); per-place estimated_share says how much."
            )
            + f" {n_all} buildings counted, {n_est} of them official estimates."
        ),
        "sources": sources,
        "places": [
            {
                "name": r.area.name,
                "city": r.area.city,
                "region": r.area.region,
                "lonlat": list(r.lonlat),
                "measured_buildings": r.measured,
                "estimated_share": round(r.estimated / r.measured, 3),
            }
            for r in sorted(results, key=lambda r: r.area.name)
        ],
        "place_index": place_index,
        "features": {
            kind: {
                "definition": FEATURE_DEFINITIONS[kind] + " " + FEATURE_METHOD,
                "bands_m": [[int(lo), int(hi)] for lo, hi in BANDS_M],
                "reference_band": REFERENCE_BAND,
                "min_per_band": MIN_PER_BAND,
                "groups": feature_groups(results, kind),
            }
            for kind in FEATURE_KINDS
        },
        "street": {
            "definition": (
                "For each official building (height >= 3 m, centroid in the place): the nearest "
                f"mapped street within {STREET_MAX_SETBACK_M:g} m of its footprint (setback s = "
                "footprint to centreline; skipped when s < 1 m). A ray from the nearest footprint "
                "point p_b through the nearest street point p_s (within "
                f"{RAY_MAX_OBLIQUE_DEG:g} deg of the street normal) runs up to {RAY_M:g} m; W = "
                "distance from p_b to the first other building footprint it hits beyond p_s "
                "(official footprints plus OSM footprints not covered by one). No hit (open "
                f"side) is skipped; {W_RANGE_M[0]:g} m <= W <= {W_RANGE_M[1]:g} m. q = "
                "[q25, median, q75] of H/W over buildings, setback_q the same for s; entries "
                f"need n >= {MIN_STREET_N}. Block typology = the typology dataset block holding "
                "the building centroid (mixed / open_or_undeveloped ignored)."
            ),
            "classes": {k: list(v) for k, v in STREET_CLASSES.items()},
            "groups": street_groups(results),
        },
    }


def snapshot_json(snap: Mapping[str, Any]) -> str:
    return json.dumps(snap, indent=1, ensure_ascii=False) + "\n"
