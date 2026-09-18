"""Plot amalgamation for code-aware massing (stage 4; ``massing.plot_amalgamation``, RFC-0007).

Stage 3 cuts each block piece into rows of small plots (front row, rear row, and a middle row or
an open courtyard between them). Under a code such as DCPR 2034 every plot keeps its own side and
rear marginal open spaces (Reg. 41, Table A), so rear open spaces between back-to-back rows and the
unowned courtyard land eat most of a small plot. Real development amalgamates plots.

For each block piece this module builds one alternative to the row plots of
:func:`pingala_kernel.stages.s4_massing.combine_plots` and keeps it only when the code permits more
floor area on it:

- **through plots** where the rows touch (front, optional middle and rear rows): the piece is cut
  across its whole depth into strips about the row plot width, so each plot fronts the streets on
  both sides and has no rear boundary;
- **deepened rows** where a courtyard (or a narrow unallocated gap) separates the rows: each row
  takes the courtyard land behind it up to the midline and is re-cut into plots, so their rear
  open spaces lie in the courtyard, which stays open because footprints keep to the building
  depth behind the street.

Strips have equal widths: the count nearest the street-wall target width (see ``combine_plots``),
never wider than the longest building the character allows.

The comparison uses the same code-aware plot plans as massing (front set-back, Table A side and rear
open spaces, Reg. 19 street width, coverage and building depth) at one reference height, so an
alternative is chosen only when it honestly yields more. Plots below the pack's minimum plot size
(DCPR Reg. 26, Table No 10) are never created. Pure and deterministic: no randomness; pieces,
plots and ids are processed in sorted order.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from itertools import combinations

from shapely import union_all
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.geometry.base import BaseGeometry

from pingala_kernel.core import MIN_PARCEL_AREA_M2, Ctx, overlay, polygons, snap
from pingala_kernel.stages.s3_parcels import Block, Parcel

#: an alternative must beat the row plots by this share of floor area (keeps layouts stable)
MIN_GAIN = 0.02
#: rows closer than this are treated as touching (through plots); wider gaps are courtyards
TOUCH_M = 0.05
OVERLAP_M2 = 0.001
MIDLINE_GAP_M = 0.01


@dataclass(frozen=True)
class MinPlot:
    """Smallest development plot the code allows (area and least dimension), with clauses."""

    area_m2: float = MIN_PARCEL_AREA_M2
    dimension_m: float = 0.0
    clauses: tuple[str, ...] = ()


@dataclass
class Decision:
    piece: str
    kind: str  # "rows", "through" or "deepened"
    before_m2: float
    after_m2: float


def _piece_key(parcel: Parcel) -> str | None:
    if parcel.row.count(":") != 2:
        return None
    return parcel.row.rsplit(":", 1)[0]


def _row_no(parcel: Parcel) -> int:
    return int(parcel.row.rsplit(":", 1)[1])


def _short_side(poly: Polygon) -> float:
    rect = poly.minimum_rotated_rectangle
    if not isinstance(rect, Polygon):
        return 0.0
    xs = list(rect.exterior.coords)
    return float(min(math.dist(xs[0], xs[1]), math.dist(xs[1], xs[2])))


def _valid_plots(plots: list[Parcel], minimum: MinPlot) -> bool:
    for plot in plots:
        g = plot.geom
        if not isinstance(g, Polygon) or not g.is_valid or g.is_empty:
            return False
        if g.area < minimum.area_m2 or _short_side(g) < minimum.dimension_m:
            return False
    for a, b in combinations(plots, 2):
        if a.geom.intersects(b.geom) and overlay("intersection", a.geom, b.geom).area > OVERLAP_M2:
            return False
    return True


def _band(geoms: list[BaseGeometry]) -> list[Polygon]:
    return [g for g in polygons(snap(union_all(geoms))) if g.area >= MIN_PARCEL_AREA_M2]


def _cut(
    ctx: Ctx, key: str, block_id: str, band: list[Polygon], ids: list[str], count: int, tag: str
) -> list[Parcel] | None:
    """``count`` strips of equal width (along the street) across the band's whole depth."""
    minx, miny, maxx, maxy = ctx.frame.to_local(MultiPolygon(band)).bounds
    step = (maxx - minx) / count
    plots: list[Parcel] = []
    for i in range(count):
        x0 = minx + i * step
        x1 = maxx if i == count - 1 else x0 + step
        strip = ctx.frame.to_world(box(x0, miny - 1.0, x1, maxy + 1.0))
        parts = [
            part
            for poly in band
            for part in polygons(snap(overlay("intersection", poly, strip)))
            if part.area >= MIN_PARCEL_AREA_M2
        ]
        for part in sorted(parts, key=lambda g: (-g.area, g.centroid.x, g.centroid.y)):
            if len(plots) >= len(ids):
                return None
            plots.append(
                Parcel(ids[len(plots)], block_id, part, x1 - x0, maxy - miny, f"{key}:{tag}")
            )
    return plots


def _strips(
    ctx: Ctx,
    key: str,
    block_id: str,
    band: list[Polygon],
    ids: list[str],
    widths: tuple[float, float],
    tag: str,
    score: Callable[[Parcel], float],
    minimum: MinPlot,
) -> tuple[float, list[Parcel]] | None:
    """A band cut into equal strips, with the floor area the code permits on them.

    The strip count is the one nearest the street-wall target width, raised until no strip is
    wider than the maximum (``widths`` = target, maximum; see ``combine_plots``). Also trying one
    strip fewer or more changed the demo yield by under 0.5% for a third more generation time.
    """
    if not band or not ids:
        return None
    target, widest = widths
    minx, _, maxx, _ = ctx.frame.to_local(MultiPolygon(band)).bounds
    length = maxx - minx
    count = max(1, round(length / max(target, 1.0)), math.ceil(length / max(widest, 1.0) - 1e-9))
    if count > len(ids):
        return None
    plots = _cut(ctx, key, block_id, band, ids, count, tag)
    if plots is None or not _valid_plots(plots, minimum):
        return None
    return sum(score(p) for p in plots), plots


def _alternative(
    ctx: Ctx,
    key: str,
    block: Block,
    members: list[Parcel],
    score: Callable[[Parcel], float],
    widths: tuple[float, float],
    minimum: MinPlot,
) -> tuple[str, float, list[Parcel]] | None:
    """Through plots (rows touch) or deepened rows (a courtyard or gap between them)."""
    piece_no = int(key.split(":")[1])
    numbers = {_row_no(p) for p in members}
    if not {0, 1} <= numbers or piece_no >= len(block.buildable):
        return None
    by_row = {n: [p for p in members if _row_no(p) == n] for n in sorted(numbers)}
    ya = max(ctx.frame.to_local(p.geom).bounds[3] for p in by_row[0])
    yb = min(ctx.frame.to_local(p.geom).bounds[1] for p in by_row[1])
    if 2 in numbers or yb - ya <= TOUCH_M:
        band = _band([p.geom for p in members])
        found = _strips(
            ctx, key, block.id, band, [p.id for p in members], widths, "t", score, minimum
        )
        return ("through", *found) if found else None
    if yb <= ya:
        return None
    piece = block.buildable[piece_no]
    minx, _, maxx, _ = ctx.frame.to_local(piece).bounds
    mid = (ya + yb) / 2
    total, plots = 0.0, []
    # a hair's gap at the midline: millimetre snapping of the rotated halves must not overlap
    for row, (y0, y1) in ((0, (ya, mid - MIDLINE_GAP_M)), (1, (mid + MIDLINE_GAP_M, yb))):
        reach = snap(
            overlay("intersection", ctx.frame.to_world(box(minx - 1, y0, maxx + 1, y1)), piece)
        )
        band = _band([p.geom for p in by_row[row]] + polygons(reach))
        found = _strips(
            ctx, key, block.id, band, [p.id for p in by_row[row]], widths, f"{row}d", score, minimum
        )
        if found is None:
            return None
        total += found[0]
        plots += found[1]
    if not _valid_plots(plots, minimum):
        return None
    return ("deepened", total, plots)


def amalgamate(
    ctx: Ctx,
    raw: list[Parcel],
    rows: list[Parcel],
    score: Callable[[Parcel], float],
    width: Callable[[Parcel], tuple[float, float]],
    minimum: MinPlot,
) -> tuple[list[Parcel], list[Decision]]:
    """Development plots for every block piece: the row plots, or a better amalgamation.

    ``raw`` are the stage-3 plots, ``rows`` the row-combined plots; ``score`` returns the floor area
    the code permits on a plot at the reference height; ``width`` the target and widest plot width
    along the street for a plot's row (street-wall continuity). An amalgamation replaces a piece's
    row plots only when it permits :data:`MIN_GAIN` more.
    """
    blocks: dict[str, Block] = {b.id: b for b in ctx.state["blocks"]}
    raw_by: dict[str, list[Parcel]] = {}
    for parcel in raw:
        key = _piece_key(parcel)
        if key is not None:
            raw_by.setdefault(key, []).append(parcel)
    rows_by: dict[str, list[Parcel]] = {}
    out: list[Parcel] = []
    for parcel in rows:
        key = _piece_key(parcel)
        if key is None or key not in raw_by or key.split(":")[0] not in blocks:
            out.append(parcel)
        else:
            rows_by.setdefault(key, []).append(parcel)

    decisions: list[Decision] = []
    for key in sorted(rows_by, key=lambda k: min(p.id for p in raw_by[k])):
        members = sorted(raw_by[key], key=lambda p: p.id)
        base = rows_by[key]
        before = sum(score(p) for p in base)
        alt = _alternative(
            ctx, key, blocks[key.split(":")[0]], members, score, width(members[0]), minimum
        )
        if alt is not None and alt[1] > before * (1.0 + MIN_GAIN) + 1e-6:
            out += alt[2]
            decisions.append(Decision(key, alt[0], before, alt[1]))
        else:
            out += base
            decisions.append(Decision(key, "rows", before, before))
    out.sort(key=lambda parcel: parcel.id)
    return out, decisions


__all__ = ["MIN_GAIN", "Decision", "MinPlot", "amalgamate"]
