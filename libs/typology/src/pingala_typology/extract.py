"""Blocks, plots and buildings of one area, with the plot / buildable-area metrics.

Input is an :class:`AreaInput` in local metres (the Data Hub reader builds it; tests build small
ones). Output rows are plain dicts (the parquet columns), deterministic for the same input.

Blocks
    Street-bounded land: the area minus the analysis streets buffered by half their right-of-way
    width (the Data Hub's own blocks when given). ``edge`` blocks touch the area boundary (they are
    truncated) and ``sliver`` blocks are thin leftovers; both are kept but left out of profiles.

Plots (``plot_origin``)
    ``official_parcels``     official parcel polygons (e.g. URA Master Plan 2019 land parcels)
                             clipped to the block, used when they cover >= 60 % of it;
    ``official_lot_points``  official lots given as points plus the official footprints tagged with
                             the lot id (NYC PLUTO BBL + NYC building footprints): the lot identity,
                             official lot area and FAR are official, the lot line is reconstructed
                             as the nearest-lot partition of the block (``plots_inferred`` false,
                             ``setbacks_basis`` = ``reconstructed_lot_line``; the reconstructed
                             area is compared with the official lot area in ``lot_area_error``);
    ``inferred_voronoi``     nearest-footprint (Voronoi) partition of the block, land-locked and
                             tiny cells merged into the neighbour with street frontage they share
                             most boundary with (``plots_inferred`` true, ``setbacks_basis`` =
                             ``voronoi_midline``: a side setback is half the gap to the neighbour).

Setbacks are the minimum distance from the plot's buildings to each edge class (front / side A /
side B / rear, see :mod:`pingala_typology.geometry`); 0 means built to the line.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Hashable, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

import numpy as np
import shapely
from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.strtree import STRtree

from pingala_typology import classify, geometry
from pingala_typology.places import climate_group

EXTRACTION_VERSION: Final = "0.1.0"

FLOOR_HEIGHT_M: Final = 3.2
MIN_BLOCK_AREA_M2: Final = 100.0
SLIVER_AREA_M2: Final = 400.0
SLIVER_MEAN_WIDTH_M: Final = 8.0
MIN_OPEN_SPACE_M2: Final = 200.0
SEED_MIN_FOOTPRINT_M2: Final = 25.0
MIN_PLOT_M2: Final = 30.0
MIN_FRONTAGE_M: Final = 2.0
MERGE_PASSES: Final = 6
OFFICIAL_PARCEL_MIN_SHARE: Final = 0.6
ATTACHED_MAX_M: Final = 0.3
WALL_TOL_M: Final = 3.0
BUILT_TOL_M: Final = 10.0
EDGE_BAND_M: Final = 15.0
INTERIOR_M: Final = 12.0
COURTYARD_MIN_M2: Final = 20.0
YARD_MIN_M2: Final = 10.0
#: gaps between buildings up to twice this are closed when looking for enclosed yards
YARD_CLOSE_M: Final = 2.0
#: enclosed open spaces up to this size count as courtyards (larger ones are block interiors)
COURTYARD_MAX_M2: Final = 800.0
TALL_M: Final = 30.0
PODIUM_MAX_M: Final = 16.0
SIDE_WALLED_MIN: Final = 0.6
SIDE_MIN_LENGTH_M: Final = 15.0
NON_PARCEL_ZONES: Final = frozenset(
    {"ROAD", "WATERBODY", "PARK", "OPEN SPACE", "BEACH AREA", "RAPID TRANSIT"}
)


@dataclass(frozen=True)
class StreetIn:
    geometry: LineString
    width_m: float
    street_class: str = "unclassified"
    analysis: bool = True
    width_estimated: bool = True


@dataclass(frozen=True)
class BuildingIn:
    footprint: Polygon
    height_m: float | None = None
    height_estimated: bool = True
    height_source: str = "unknown"
    floors: int | None = None
    use: str = "yes"
    ref: str = ""


@dataclass(frozen=True)
class LotIn:
    lot_id: str
    source_id: str
    geometry: BaseGeometry  # Polygon (parcel) or Point (lot centroid)
    lot_area_m2: float | None = None
    far_built: float | None = None
    far_max: float | None = None
    floors: float | None = None
    year_built: int | None = None
    land_use: str | None = None
    zone_code: str | None = None
    footprints: tuple[Polygon, ...] = ()


@dataclass(frozen=True)
class BlockIn:
    geometry: Polygon
    edge: bool = False
    sliver: bool = False


@dataclass
class AreaInput:
    key: str
    area_id: str
    name: str
    city: str
    tile: Polygon
    streets: list[StreetIn]
    buildings: list[BuildingIn]
    blocks: list[BlockIn] | None = None
    open_space: list[Polygon] = field(default_factory=list)
    lots: list[LotIn] = field(default_factory=list)
    country: str | None = None
    region: str | None = None
    climate_zone: str | None = None
    climate_source: str | None = None
    era: tuple[str, ...] = ()
    style: tuple[str, ...] = ()
    data_status: str = "provisional"
    treated_as_validated: bool = False
    source: str = ""
    licence_refs: tuple[str, ...] = ()
    crs: str = ""
    data_state: str = ""


@dataclass
class Extraction:
    blocks: list[dict[str, Any]]
    plots: list[dict[str, Any]]
    buildings: list[dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------------------------------------
# small helpers


def r2(v: float | None) -> float | None:
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), 2)


def r3(v: float | None) -> float | None:
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), 3)


def wkb(geom: BaseGeometry) -> bytes:
    return bytes(shapely.to_wkb(shapely.set_precision(geom, 0.01), hex=False))


def weighted_median(values: Sequence[float], weights: Sequence[float]) -> float | None:
    if not values:
        return None
    order = np.argsort(np.asarray(values, float), kind="stable")
    v = np.asarray(values, float)[order]
    w = np.asarray(weights, float)[order]
    if w.sum() <= 0:
        return float(np.median(v))
    cum = np.cumsum(w)
    return float(v[int(np.searchsorted(cum, 0.5 * cum[-1]))])


def quantiles(values: Sequence[float]) -> tuple[float | None, float | None, float | None]:
    if not values:
        return None, None, None
    q = np.percentile(np.asarray(values, float), [25, 50, 75])
    return float(q[0]), float(q[1]), float(q[2])


def building_height(b: BuildingIn) -> tuple[float | None, int | None]:
    h = b.height_m if b.height_m and b.height_m > 0 else None
    f = b.floors if b.floors and b.floors > 0 else None
    if h is None and f is not None:
        h = f * FLOOR_HEIGHT_M
    if f is None and h is not None:
        f = max(1, round(h / FLOOR_HEIGHT_M))
    return h, f


def compute_blocks(tile: Polygon, street_region: BaseGeometry) -> list[BlockIn]:
    remainder = tile.difference(street_region) if not street_region.is_empty else tile
    out = []
    for part in geometry.polygons(remainder, MIN_BLOCK_AREA_M2):
        edge = part.distance(tile.exterior) <= 0.5
        mean_width = 2.0 * part.area / part.exterior.length
        sliver = part.area < SLIVER_AREA_M2 or mean_width < SLIVER_MEAN_WIDTH_M
        out.append(BlockIn(part, edge, sliver))
    return out


@dataclass
class _Bldg:
    idx: int
    clip: Polygon
    src: BuildingIn
    height: float | None
    floors: int | None

    @property
    def area(self) -> float:
        return float(self.clip.area)


# ---------------------------------------------------------------------------------------------
# plot partition


def _frontage(g: BaseGeometry, street_zone: BaseGeometry) -> float:
    if g.is_empty or street_zone.is_empty:
        return 0.0
    return float(g.boundary.intersection(street_zone).length)


def _merge_small(
    plots: dict[Hashable, BaseGeometry], street_zone: BaseGeometry
) -> dict[Hashable, BaseGeometry]:
    """Merge land-locked (< MIN_FRONTAGE_M of street) and tiny (< MIN_PLOT_M2) plots into the
    neighbour they share most boundary with, preferring neighbours with street frontage."""
    plots = {k: v for k, v in plots.items() if not v.is_empty}
    for _ in range(MERGE_PASSES):
        labels = sorted(plots, key=str)
        if len(labels) < 2:
            break
        front = {k: _frontage(plots[k], street_zone) for k in labels}
        geoms = [plots[k] for k in labels]
        tree = STRtree(geoms)
        changed = False
        order = sorted(labels, key=lambda k: (plots[k].area, str(k)))
        for lab in order:
            if lab not in plots:
                continue
            g = plots[lab]
            if front[lab] >= MIN_FRONTAGE_M and g.area >= MIN_PLOT_M2:
                continue
            best: tuple[float, float, str] | None = None
            target = None
            for j in tree.query(g.buffer(0.05)):
                other = labels[int(j)]
                if other == lab or other not in plots:
                    continue
                shared = g.boundary.intersection(plots[other].buffer(0.05)).length
                if shared < 0.5:
                    continue
                key = (1.0 if front[other] >= MIN_FRONTAGE_M else 0.0, shared, str(other))
                if best is None or key > best:
                    best, target = key, other
            if target is None:
                continue
            if best is not None and best[0] == 0.0 and g.area >= MIN_PLOT_M2:
                continue  # land-locked chain: only merge tiny pieces into land-locked neighbours
            plots[target] = geometry.as_area(
                geometry.polygons(geometry.union([plots[target], g]), 0.01)
            )
            front[target] = _frontage(plots[target], street_zone)
            del plots[lab]
            changed = True
        if not changed:
            break
    return plots


# ---------------------------------------------------------------------------------------------
# extraction


def _base(area: AreaInput) -> dict[str, Any]:
    return {
        "area_key": area.key,
        "area_id": area.area_id,
        "area_name": area.name,
        "city": area.city,
        "country": area.country,
        "region": area.region,
        "climate_zone": area.climate_zone,
        "climate_group": climate_group(area.climate_zone),
        "era": list(area.era),
        "data_status": area.data_status,
        "treated_as_validated": area.treated_as_validated,
        "source": area.source,
        "licence_refs": sorted(set(area.licence_refs)),
        "extraction_version": EXTRACTION_VERSION,
        "crs": area.crs,
    }


def extract_area(area: AreaInput) -> Extraction:
    analysis_streets = [s for s in area.streets if s.analysis and s.width_m > 0]
    buffers = [s.geometry.buffer(s.width_m / 2.0, quad_segs=4) for s in analysis_streets]
    street_region = shapely.union_all(buffers) if buffers else Polygon()
    measured = [b for s, b in zip(analysis_streets, buffers, strict=True) if not s.width_estimated]
    measured_zone = (
        shapely.union_all(measured).buffer(geometry.STREET_TOL_M) if measured else Polygon()
    )
    blocks = area.blocks if area.blocks is not None else compute_blocks(area.tile, street_region)
    street_zone = (
        street_region.buffer(geometry.STREET_TOL_M) if not street_region.is_empty else Polygon()
    )
    cut_zone = area.tile.exterior.buffer(geometry.CUT_TOL_M)
    opens = [p for g in area.open_space for p in geometry.polygons(g, MIN_OPEN_SPACE_M2)]
    open_region = shapely.union_all(opens) if opens else Polygon()

    bldgs: list[BuildingIn] = []
    for b in area.buildings:
        for part in geometry.polygons(b.footprint, 2.0):
            bldgs.append(
                BuildingIn(
                    part, b.height_m, b.height_estimated, b.height_source, b.floors, b.use, b.ref
                )
            )
    bldgs.sort(key=lambda b: (b.ref, b.footprint.bounds))
    btree = STRtree([b.footprint for b in bldgs]) if bldgs else None

    parcel_lots = [
        lot
        for lot in area.lots
        if isinstance(lot.geometry, Polygon | shapely.MultiPolygon)
        and (lot.zone_code or "").upper() not in NON_PARCEL_ZONES
    ]
    point_lots = [lot for lot in area.lots if isinstance(lot.geometry, Point)]
    parcel_tree = STRtree([lot.geometry for lot in parcel_lots]) if parcel_lots else None
    lot_seed_geoms: list[BaseGeometry] = []
    lot_seed_ids: list[str] = []
    for lot in sorted(point_lots, key=lambda x: x.lot_id):
        lot_seed_geoms.append(lot.geometry)
        lot_seed_ids.append(lot.lot_id)
        for fp in lot.footprints:
            lot_seed_geoms.append(fp)
            lot_seed_ids.append(lot.lot_id)
    lot_by_id = {lot.lot_id: lot for lot in area.lots}
    seed_tree = STRtree(lot_seed_geoms) if lot_seed_geoms else None

    ordered = sorted(
        blocks,
        key=lambda b: (round(b.geometry.centroid.y, 1), round(b.geometry.centroid.x, 1)),
    )
    base = _base(area)
    block_rows: list[dict[str, Any]] = []
    plot_rows: list[dict[str, Any]] = []
    building_rows: list[dict[str, Any]] = []
    taken: set[int] = set()
    for n, blk in enumerate(ordered):
        block_id = f"{area.key}:b{n:04d}"
        poly = blk.geometry
        local_zone = (
            street_zone.intersection(poly.buffer(2.0)) if not street_zone.is_empty else Polygon()
        )
        local_cut = cut_zone.intersection(poly.buffer(2.0))
        # buildings of the block (more than half inside), clipped to it
        members: list[_Bldg] = []
        if btree is not None:
            for j in sorted(int(i) for i in btree.query(poly, predicate="intersects")):
                if j in taken:
                    continue
                fp = bldgs[j].footprint
                inter = fp.intersection(poly)
                if inter.area < 0.5 * fp.area:
                    continue
                parts = geometry.polygons(inter, 1.0)
                if not parts:
                    continue
                taken.add(j)
                h, f = building_height(bldgs[j])
                members.append(_Bldg(j, parts[0], bldgs[j], h, f))
        land = poly.difference(open_region) if poly.intersects(open_region) else poly
        land = geometry.as_area(geometry.polygons(land, 10.0))

        origin, plots = _partition(
            poly,
            land,
            members,
            parcel_lots,
            parcel_tree,
            lot_seed_geoms,
            lot_seed_ids,
            seed_tree,
            local_zone,
        )
        brow, prows, bldg_rows = _measure_block(
            block_id,
            blk,
            land,
            members,
            origin,
            plots,
            lot_by_id,
            local_zone,
            local_cut,
            base,
            measured_zone,
        )
        block_rows.append(brow)
        plot_rows.extend(prows)
        building_rows.extend(bldg_rows)
    return Extraction(block_rows, plot_rows, building_rows)


def _partition(
    block: Polygon,
    land: BaseGeometry,
    members: list[_Bldg],
    parcel_lots: list[LotIn],
    parcel_tree: STRtree | None,
    seed_geoms: list[BaseGeometry],
    seed_ids: list[str],
    seed_tree: STRtree | None,
    street_zone: BaseGeometry,
) -> tuple[str, dict[Hashable, BaseGeometry]]:
    if land.is_empty:
        return "none", {}
    # 1. official parcel polygons
    if parcel_tree is not None:
        pieces: dict[Hashable, BaseGeometry] = {}
        for j in sorted(int(i) for i in parcel_tree.query(land, predicate="intersects")):
            lot = parcel_lots[j]
            part = geometry.as_area(geometry.polygons(lot.geometry.intersection(land), 20.0))
            if not part.is_empty:
                pieces[lot.lot_id] = part
        covered = sum(p.area for p in pieces.values())
        if pieces and covered >= OFFICIAL_PARCEL_MIN_SHARE * land.area:
            return "official_parcels", pieces
    # 2. official lot points (+ footprints tagged with the lot id)
    if seed_tree is not None:
        idx = sorted(int(i) for i in seed_tree.query(block, predicate="intersects"))
        seeds = []
        for i in idx:
            g = seed_geoms[i]
            clipped = g if isinstance(g, Point) else g.intersection(block)
            if clipped.is_empty:
                continue
            seeds.append((seed_ids[i], clipped))
        if seeds:
            return "official_lot_points", geometry.voronoi_partition(land, seeds, _spacing(block))
    # 3. inferred: nearest footprint
    if not members:
        return "inferred_voronoi", {"open": land}
    seeds_b = [(m.idx, m.clip) for m in members if m.area >= SEED_MIN_FOOTPRINT_M2] or [
        (m.idx, m.clip) for m in members
    ]
    cells = geometry.voronoi_partition(land, seeds_b, _spacing(block))
    return "inferred_voronoi", _merge_small(cells, street_zone)


def _spacing(block: Polygon) -> float:
    return float(min(3.0, max(1.0, math.sqrt(block.area) / 60.0)))


def _orientation_dispersion(members: list[_Bldg]) -> float | None:
    if len(members) < 3:
        return None
    ang = []
    w = []
    for m in members:
        _, _, a = geometry.mrr(m.clip)
        ang.append(math.radians(a) * 4.0)
        w.append(m.area)
    wa = np.asarray(w)
    z = np.sum(wa * np.exp(1j * np.asarray(ang))) / wa.sum()
    return float(1.0 - abs(z))


def _side_groups(
    se_lines: list[LineString], orient_deg: float, centre: Point, covered: BaseGeometry
) -> tuple[int, int]:
    """Street-edge sides (4 groups in the block's own frame) and how many are walled."""
    th = math.radians(orient_deg)
    u = (math.cos(th), math.sin(th))
    nrm = (-u[1], u[0])
    groups: dict[tuple[int, int], list[LineString]] = {}
    for ln in se_lines:
        coords = list(ln.coords)
        for a, b in itertools.pairwise(coords):
            seg = LineString([a, b])
            if seg.length < 0.1:
                continue
            dx, dy = b[0] - a[0], b[1] - a[1]
            along = abs(dx * u[0] + dy * u[1]) >= abs(dx * nrm[0] + dy * nrm[1])
            mx, my = (a[0] + b[0]) / 2 - centre.x, (a[1] + b[1]) / 2 - centre.y
            side = (mx * nrm[0] + my * nrm[1]) if along else (mx * u[0] + my * u[1])
            groups.setdefault((int(along), int(side >= 0)), []).append(seg)
    sides = walled = 0
    for segs in groups.values():
        length = sum(s.length for s in segs)
        if length < SIDE_MIN_LENGTH_M:
            continue
        sides += 1
        ml = MultiLineString(segs)
        if ml.intersection(covered).length >= SIDE_WALLED_MIN * length:
            walled += 1
    return sides, walled


def _measure_block(
    block_id: str,
    blk: BlockIn,
    land: BaseGeometry,
    members: list[_Bldg],
    origin: str,
    plots: dict[Hashable, BaseGeometry],
    lot_by_id: dict[str, LotIn],
    street_zone: BaseGeometry,
    cut_zone: BaseGeometry,
    base: dict[str, Any],
    measured_zone: BaseGeometry,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    poly = blk.geometry
    area = float(poly.area)
    perim = float(poly.exterior.length)
    length, width, orient = geometry.mrr(poly)
    fps = [m.clip for m in members]
    union = geometry.union(fps)
    union_closed = union.buffer(0.5, quad_segs=2).buffer(-0.5, quad_segs=2) if fps else union
    fp_area = float(union.area)
    heights = [m.height for m in members if m.height is not None]
    h_w = [m.area for m in members if m.height is not None]
    measured_area = sum(
        m.area for m in members if m.height is not None and not m.src.height_estimated
    )
    floor_area = sum(m.area * (m.floors or 0) for m in members)

    # gaps and party walls
    gaps: list[float] = []
    touching = [0] * len(members)
    nn_gap: list[float | None] = [None] * len(members)
    if len(members) > 1:
        tree = STRtree(fps)
        (src, _nn), dist = tree.query_nearest(
            fps, exclusive=True, return_distance=True, all_matches=False
        )
        for i, d in zip(src, dist, strict=True):
            nn_gap[int(i)] = float(d)
        gaps = [g for g in nn_gap if g is not None]
        pairs = tree.query(fps, predicate="dwithin", distance=ATTACHED_MAX_M)
        for a, b in zip(pairs[0], pairs[1], strict=True):
            if a != b:
                touching[int(a)] += 1
    nb = len(members)
    party = sum(1 for t in touching if t >= 1) / nb if nb else None
    party1 = sum(1 for t in touching if t == 1) / nb if nb else None
    party2 = sum(1 for t in touching if t >= 2) / nb if nb else None

    # shapes, tall and slab shares, podiums
    slab_area = tall_area = 0.0
    podium = False
    for i, m in enumerate(members):
        ln, wd, _ = geometry.mrr(m.clip)
        if wd > 0 and ln / wd >= 3.0 and ln >= 40.0 and (m.height or 0) >= 10.0:
            slab_area += m.area
        if (m.height or 0) >= TALL_M:
            tall_area += m.area
            if touching[i] and not podium:
                for j, o in enumerate(members):
                    if (
                        j != i
                        and (o.height or 99) <= PODIUM_MAX_M
                        and o.area >= 0.5 * m.area
                        and m.clip.distance(o.clip) <= ATTACHED_MAX_M
                    ):
                        podium = True
                        break
    sum_area = sum(m.area for m in members) or 1.0

    # courtyards: holes in the built mass and yards enclosed by buildings
    court_holes = geometry.holes(union_closed, COURTYARD_MIN_M2)
    yards = []
    if fps:
        rest = poly.difference(union.buffer(YARD_CLOSE_M, quad_segs=2))
        for part in geometry.polygons(rest, YARD_MIN_M2):
            if part.distance(poly.exterior) > YARD_CLOSE_M + 0.5:
                yards.append(
                    part.buffer(YARD_CLOSE_M, quad_segs=2).intersection(poly).difference(union)
                )
    enclosed = geometry.union([*court_holes, *yards])
    court_parts = geometry.polygons(enclosed, COURTYARD_MIN_M2)
    n_court = sum(1 for p in court_parts if p.area <= COURTYARD_MAX_M2)
    inner = poly.buffer(-INTERIOR_M)
    interior_open = (
        float(land.difference(union).intersection(inner).area) if not inner.is_empty else 0.0
    )

    # street frontage of the block
    se = poly.exterior.intersection(street_zone) if not street_zone.is_empty else LineString()
    se_lines = geometry.lines(se)
    se_len = sum(s.length for s in se_lines)
    cont = built10 = edge_share = width_measured = None
    sides = walled = 0
    if se_len > 0:
        se_ml = MultiLineString(se_lines)
        width_measured = (
            float(se_ml.intersection(measured_zone).length / se_len)
            if not measured_zone.is_empty
            else 0.0
        )
        wall = union.buffer(WALL_TOL_M, quad_segs=2) if fps else Polygon()
        cont = float(se_ml.intersection(wall).length / se_len) if fps else 0.0
        built10 = (
            float(se_ml.intersection(union.buffer(BUILT_TOL_M, quad_segs=2)).length / se_len)
            if fps
            else 0.0
        )
        if fps and fp_area > 0:
            edge_share = float(
                union.intersection(se_ml.buffer(EDGE_BAND_M, quad_segs=2)).area / fp_area
            )
        sides, walled = _side_groups(se_lines, orient, poly.centroid, wall)

    fp_sizes = [m.area for m in members]
    q_gap = quantiles(gaps)
    h_med = weighted_median(heights, h_w)
    row: dict[str, Any] = {
        "block_id": block_id,
        **base,
        "precision": "vector",
        "edge": bool(blk.edge),
        "sliver": bool(blk.sliver),
        "area_m2": r2(area),
        "perimeter_m": r2(perim),
        "compactness": r3(4 * math.pi * area / perim**2 if perim else None),
        "rectangularity": r3(area / (length * width) if length * width > 0 else None),
        "elongation": r3(length / width if width > 0 else None),
        "orientation_deg": r2(orient),
        "mean_width_m": r2(2 * area / perim if perim else None),
        "street_frontage_m": r2(se_len),
        "cut_share": r3(poly.exterior.intersection(cut_zone).length / perim if perim else None),
        "street_width_measured_share": r3(width_measured),
        "plot_origin": origin,
        "plots_inferred": origin == "inferred_voronoi",
        "building_count": nb,
        "building_density_per_ha": r2(nb / (area / 10000.0)) if area else None,
        "coverage": r3(fp_area / area if area else None),
        "open_share": r3(1.0 - fp_area / area if area else None),
        "far": r3(floor_area / area if area else None),
        "frontage_continuity": r3(cont),
        "frontage_built_share_10m": r3(built10),
        "street_sides": sides,
        "sides_walled": walled,
        "edge_building_share": r3(edge_share),
        "gap_median_m": r2(q_gap[1]),
        "gap_q25_m": r2(q_gap[0]),
        "gap_q75_m": r2(q_gap[2]),
        "party_wall_share": r3(party),
        "party_wall_1_share": r3(party1),
        "party_wall_2_share": r3(party2),
        "courtyard_count": n_court,
        "courtyards_per_ha": r2(n_court / (area / 10000.0)) if area else None,
        "courtyard_share": r3(sum(p.area for p in court_parts) / area if area else None),
        "interior_open_share": r3(interior_open / area if area else None),
        "footprint_median_m2": r2(float(np.median(fp_sizes)) if fp_sizes else None),
        "footprint_cv": r3(
            float(np.std(fp_sizes) / np.mean(fp_sizes)) if len(fp_sizes) > 1 else None
        ),
        "height_median_m": r2(h_med),
        "height_mean_m": r2(float(np.average(heights, weights=h_w)) if heights else None),
        "height_max_m": r2(max(heights) if heights else None),
        "height_std_m": r2(float(np.std(heights)) if len(heights) > 1 else None),
        "height_cv": r3(
            float(np.std(heights) / np.mean(heights))
            if len(heights) > 1 and np.mean(heights) > 0
            else None
        ),
        "floors_median": r2(
            float(np.median([m.floors for m in members if m.floors]))
            if any(m.floors for m in members)
            else None
        ),
        "orientation_dispersion": r3(_orientation_dispersion(members)),
        "slab_share": r3(slab_area / sum_area if members else None),
        "tall_share": r3(tall_area / sum_area if members else None),
        "podium_tower": podium,
        "height_measured_share": r3(measured_area / sum_area if members else None),
    }

    # plots
    prows, plot_of = _measure_plots(
        block_id, row, plots, members, origin, lot_by_id, street_zone, cut_zone, court_parts, base
    )
    fronts = [p["setback_front_m"] for p in prows if p["setback_front_m"] is not None]
    sides_v = [p["setback_side_min_m"] for p in prows if p["setback_side_min_m"] is not None]
    rears = [p["setback_rear_m"] for p in prows if p["setback_rear_m"] is not None]
    row["plot_count"] = len(prows)
    row["plot_area_median_m2"] = r2(
        float(np.median([p["area_m2"] for p in prows])) if prows else None
    )
    row["setback_front_median_m"] = r2(float(np.median(fronts)) if fronts else None)
    row["setback_side_median_m"] = r2(float(np.median(sides_v)) if sides_v else None)
    row["setback_rear_median_m"] = r2(float(np.median(rears)) if rears else None)
    label = classify.classify_block(row)
    row["typology"] = label.typology
    row["typology_confidence"] = label.confidence
    row["typology_secondary"] = label.secondary
    row["typology_scores"] = ";".join(f"{k}={v:.3f}" for k, v in label.scores.items())
    row["typology_reasons"] = label.reasons
    row["grain"] = classify.grain(row["footprint_median_m2"])
    row["cluster"] = None
    row["geometry_wkb"] = wkb(poly)
    for p in prows:
        typ, conf, why = classify.classify_plot(p, label.typology)
        p["typology"] = typ
        p["typology_confidence"] = conf
        p["typology_reasons"] = why
        p["block_typology"] = label.typology
    brows = []
    for i, m in enumerate(members):
        brows.append(
            {
                "building_id": f"{block_id}:s{i:03d}",
                "block_id": block_id,
                "plot_id": plot_of.get(i),
                "area_key": base["area_key"],
                "ref": m.src.ref,
                "footprint_m2": r2(m.area),
                "height_m": r2(m.height),
                "floors": m.floors,
                "height_estimated": bool(m.src.height_estimated),
                "height_source": m.src.height_source,
                "use": m.src.use,
                "party_walls": touching[i],
                "gap_to_neighbour_m": r2(nn_gap[i]),
                "data_status": base["data_status"],
                "source": base["source"],
                "extraction_version": EXTRACTION_VERSION,
                "geometry_wkb": wkb(m.clip),
            }
        )
    return row, prows, brows


def _measure_plots(
    block_id: str,
    block_row: dict[str, Any],
    plots: dict[Hashable, BaseGeometry],
    members: list[_Bldg],
    origin: str,
    lot_by_id: dict[str, LotIn],
    street_zone: BaseGeometry,
    cut_zone: BaseGeometry,
    court_parts: list[Polygon],
    base: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[int, str]]:
    items = [(k, g) for k, g in plots.items() if not g.is_empty and g.area >= 1.0]
    items.sort(key=lambda kv: (round(kv[1].centroid.y, 1), round(kv[1].centroid.x, 1), str(kv[0])))
    if not items:
        return [], {}
    ptree = STRtree([g for _, g in items])
    split = origin.startswith("official")
    by_plot: dict[int, list[tuple[int, Polygon]]] = {}
    for bi, m in enumerate(members):
        hits = []
        for j in sorted(int(i) for i in ptree.query(m.clip, predicate="intersects")):
            piece = geometry.polygons(m.clip.intersection(items[j][1]), 1.0)
            if piece:
                hits.append((j, geometry.as_area(piece)))
        if not hits:
            continue
        if split:  # official lot lines cut a building mapped across several lots
            keep = [(j, p) for j, p in hits if p.area >= max(5.0, 0.1 * m.area)]
            hits = keep or [max(hits, key=lambda h: (h[1].area, -h[0]))]
        else:  # inferred plots: the building belongs to one plot, whole
            best = max(hits, key=lambda h: (h[1].area, -h[0]))
            hits = [(best[0], m.clip)]
        for j, p in hits:
            by_plot.setdefault(j, []).append((bi, p))
    fps = [m.clip for m in members]
    btree = STRtree(fps) if fps else None
    rows = []
    for j, (label, g) in enumerate(items):
        pieces = sorted(by_plot.get(j, []), key=lambda t: t[0])
        mine = [bi for bi, _ in pieces]
        foot = geometry.union([p for _, p in pieces]).intersection(g) if pieces else Polygon()
        edges = geometry.classify_edges(g, street_zone, cut_zone)
        sb = geometry.setbacks(foot, edges) if mine else geometry.Setbacks(None, None, None, None)
        area = float(g.area)
        frontage = edges.frontage_m
        attached = sum(1 for v in (sb.side_a, sb.side_b) if v is not None and v <= ATTACHED_MAX_M)
        main_piece = max(pieces, key=lambda t: (round(t[1].area, 3), -t[0]), default=None)
        main = main_piece[1] if main_piece else None
        bdepth = bwidth = None
        blen = belong = None
        if main is not None:
            ln, wd, _ = geometry.mrr(main)
            blen, belong = ln, (ln / wd if wd > 0 else None)
            if edges.front_dir is not None:
                bwidth, bdepth = geometry.extent_along(main, edges.front_dir)
        hs = [(members[bi].height, p.area) for bi, p in pieces if members[bi].height is not None]
        h = weighted_median([x for x, _ in hs], [w for _, w in hs]) if hs else None
        floor_area = sum(p.area * (members[bi].floors or 0) for bi, p in pieces)
        measured = sum(
            p.area
            for bi, p in pieces
            if not members[bi].src.height_estimated and members[bi].height is not None
        )
        barea = sum(p.area for _, p in pieces)
        gap = None
        if btree is not None and mine:
            others = [
                int(k)
                for k in btree.query(foot.buffer(60.0), predicate="intersects")
                if int(k) not in set(mine)
            ]
            if others:
                gap = min(foot.distance(fps[k]) for k in others)
        court = (
            bool(geometry.holes(foot, COURTYARD_MIN_M2))
            or any(
                g.contains(c.representative_point()) and c.distance(foot) <= 1.5
                for c in court_parts
            )
            if mine
            else False
        )
        lot = lot_by_id.get(str(label)) if origin.startswith("official") else None
        lot_err = None
        if lot is not None and lot.lot_area_m2:
            lot_err = (area - lot.lot_area_m2) / lot.lot_area_m2
        rows.append(
            {
                "plot_id": f"{block_id}:p{j:03d}",
                "block_id": block_id,
                **base,
                "plot_origin": origin,
                "plots_inferred": origin == "inferred_voronoi",
                "setbacks_basis": {
                    "official_parcels": "official_lot_line",
                    "official_lot_points": "reconstructed_lot_line",
                }.get(origin, "voronoi_midline"),
                "lot_id": lot.lot_id if lot else None,
                "lot_source": lot.source_id if lot else None,
                "block_edge": block_row["edge"],
                "area_m2": r2(area),
                "perimeter_m": r2(g.length),
                "frontage_m": r2(frontage),
                "street_frontage_m": r2(edges.street_m),
                "through": edges.through,
                "cut_m": r2(edges.cut_m),
                "landlocked": edges.street_m < MIN_FRONTAGE_M,
                "corner": edges.corner,
                "depth_m": r2(edges.depth_max),
                "mean_depth_m": r2(area / frontage if frontage >= MIN_FRONTAGE_M else None),
                "building_count": len(mine),
                "coverage": r3(foot.area / area if area else None),
                "open_share": r3(1.0 - foot.area / area if area else None),
                "setback_front_m": r2(sb.front),
                "setback_side_a_m": r2(sb.side_a),
                "setback_side_b_m": r2(sb.side_b),
                "setback_side_min_m": r2(sb.side_min),
                "setback_side_max_m": r2(sb.side_max),
                "setback_rear_m": r2(sb.rear),
                "setback_street_side_m": r2(sb.street_side),
                "attached_sides": attached,
                "main_building_area_m2": r2(main.area if main else None),
                "main_building_length_m": r2(blen),
                "main_building_elongation": r3(belong),
                "building_depth_m": r2(bdepth),
                "building_width_m": r2(bwidth),
                "height_m": r2(h),
                "height_max_m": r2(max((x for x, _ in hs), default=None) if hs else None),
                "floors": r2(h / FLOOR_HEIGHT_M if h else None),
                "far": r3(floor_area / area if area else None),
                "far_official": r3(lot.far_built) if lot else None,
                "far_max_official": r3(lot.far_max) if lot else None,
                "lot_area_official_m2": r2(lot.lot_area_m2) if lot else None,
                "lot_area_error": r3(lot_err),
                "coverage_official": r3(
                    sum(fp.area for fp in lot.footprints) / lot.lot_area_m2
                    if lot and lot.footprints and lot.lot_area_m2
                    else None
                ),
                "year_built": lot.year_built if lot else None,
                "courtyard": court,
                "gap_to_neighbour_m": r2(gap),
                "height_measured_share": r3(measured / barea if barea else None),
                "geometry_wkb": wkb(g),
            }
        )
    plot_of: dict[int, str] = {}
    best_piece: dict[int, float] = {}
    for j, pieces in by_plot.items():
        for bi, p in pieces:
            if p.area > best_piece.get(bi, -1.0):
                best_piece[bi] = p.area
                plot_of[bi] = f"{block_id}:p{j:03d}"
    return rows, plot_of
