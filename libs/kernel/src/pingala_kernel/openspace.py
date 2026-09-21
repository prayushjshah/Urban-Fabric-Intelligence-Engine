"""Open space by walking catchment, water kept out of the blocks (kernel 0.7.0, W2b).

**Where parks and squares go** (audit row #18). The methods dataset's facility-location records
(``libs/methods``: ``os.grid-setcover`` "draw 200-300 m catchments around neighbourhood parks and
add parks until every home is covered", ``os.coverage-hierarchy`` "all land within 300 m, small
spaces every 200-250 m, all fronting streets") replace "60 % central park + smallest blocks":

1. squares the brief or the attractors ask for, then a central park when the brief asks for one
   (the central blocks, up to the open-space budget);
2. **catchment**: homes are the buildable block land, sampled on a :data:`CELL_M` grid; while a
   home is further than the catchment (``open_space.catchment_m``, straight line) from every
   public open space, the block (or, in a large block, a square carved at the block edge nearest
   the unserved homes, so it fronts a street) that serves the most unserved homes becomes a park
   (ties: the smaller, then the id). Catchment parks may take the budget up to
   :data:`BUDGET_CAP` x the target: every home within reach is worth more than the exact share;
3. **fill**: while the open space is below the target (the intent's share, at least the code's
   minimum), the block furthest from the existing open spaces is added (spreading the parks),
   within the same cap.

Nothing here is random: blocks and cells are visited in a fixed order.

**Water** (audit row #26): mapped water bodies in ``SiteContext.context.features`` (``kind:
water``; lines are rivers and streams, taken :data:`STREAM_WIDTH_M` wide) are cut out of the
buildable blocks and kept as ``water`` open space. Flood and drainage are not modelled: there is
no hydrology data, and the report says so.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import shapely
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points

from pingala_kernel.core import Ctx, overlay, polygons, pval, snap

#: catchment used when the intent carries none (``open_space.catchment_m`` absent, UPS < 1.8):
#: the middle of the methods dataset's 200-300 m cover radius (``os.grid-setcover``)
DEFAULT_CATCHMENT_M = 250.0
#: home sampling grid (m)
CELL_M = 15.0
#: catchment and fill parks keep the open space within this multiple of the target
BUDGET_CAP = 1.6
#: least carved park (m2): the kernel's plaza square minimum (a 30 m square)
MIN_CARVED_M2 = 900.0
#: a carved park takes at most this share of its block
MAX_CARVE_SHARE = 0.4
#: open-space kinds a person can walk into from a street (courts are shared by their block)
PUBLIC_KINDS = ("plaza", "square", "pocket", "green")
#: an open space this close (m) to a street corridor fronts it (is public)
STREET_TOUCH_M = 1.5
#: mapped waterways without a width (lines) are kept this wide (m)
STREAM_WIDTH_M = 6.0
FLOOD_NOTE = "Flood and drainage not considered: no hydrology data (only mapped water bodies are)."


def catchment_m(ctx: Ctx) -> float:
    node = (ctx.intent.get("open_space") or {}).get("catchment_m")
    return float(pval(node, DEFAULT_CATCHMENT_M))


def catchment_source(ctx: Ctx) -> str:
    node = (ctx.intent.get("open_space") or {}).get("catchment_m")
    if node and "provenance" in node:
        return str(node["provenance"].get("note") or node["provenance"].get("source"))
    return (
        "Pingala default: the middle of the methods dataset's 200-300 m park catchment "
        "(os.grid-setcover); the intent sets none."
    )


# ------------------------------------------------------------------------------------ water


@dataclass(frozen=True)
class Water:
    geom: BaseGeometry | None
    known: bool
    features: int
    removed_m2: float

    def note(self) -> str:
        if not self.known:
            return (
                "Water not considered: no hydrology or water-body data for this site. "
                + FLOOD_NOTE
            )
        if self.features == 0:
            return "No mapped water body in the site's context. " + FLOOD_NOTE
        return (
            f"{self.features} mapped water bod{'y' if self.features == 1 else 'ies'} kept out of "
            f"the blocks ({self.removed_m2:,.0f} m² inside the site). " + FLOOD_NOTE
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "data": self.known,
            "features": self.features,
            "removed_m2": round(self.removed_m2, 1),
            "note": self.note(),
        }


def water(ctx: Ctx) -> Water:
    """Mapped water bodies inside the site (``context.features`` of kind ``water``)."""
    context = ctx.site.get("context") or {}
    feats = context.get("features")
    if feats is None:
        return Water(None, False, 0, 0.0)
    parts: list[BaseGeometry] = []
    count = 0
    for f in sorted(
        (f for f in feats if f.get("kind") == "water"),
        key=lambda f: str(f.get("geometry", {}).get("coordinates"))[:200],
    ):
        try:
            g = shape(f["geometry"])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if isinstance(g, LineString | MultiLineString):
            g = g.buffer(STREAM_WIDTH_M / 2)
        if g.is_empty or not g.is_valid:
            g = g.buffer(0)
        inside = overlay("intersection", g, ctx.boundary)
        if inside.is_empty or inside.area < 1.0:
            continue
        count += 1
        parts.append(inside)
    if not parts:
        return Water(None, True, 0, 0.0)
    geom = snap(shapely.union_all(parts))
    return Water(geom, True, count, float(geom.area))


# ------------------------------------------------------------------------------------ catchment


def home_cells(pieces: Sequence[Polygon]) -> np.ndarray:
    """Grid points (``CELL_M``) inside the buildable land: where homes will be."""
    pts: list[tuple[float, float]] = []
    for g in pieces:
        minx, miny, maxx, maxy = g.bounds
        xs = np.arange(math.floor(minx / CELL_M) * CELL_M + CELL_M / 2, maxx, CELL_M)
        ys = np.arange(math.floor(miny / CELL_M) * CELL_M + CELL_M / 2, maxy, CELL_M)
        if not len(xs) or not len(ys):
            c = g.representative_point()
            pts.append((c.x, c.y))
            continue
        mx, my = np.meshgrid(xs, ys)
        gx, gy = mx.ravel(), my.ravel()
        inside = shapely.contains_xy(g, gx, gy)
        if not inside.any():
            c = g.representative_point()
            pts.append((c.x, c.y))
            continue
        pts += list(zip(gx[inside].tolist(), gy[inside].tolist(), strict=True))
    return np.array(sorted(set(pts)), dtype=float).reshape(-1, 2)


def within(points: np.ndarray, geoms: Sequence[BaseGeometry], reach: float) -> np.ndarray:
    """Which points lie within ``reach`` (m, straight line) of any of ``geoms``."""
    if not len(points) or not geoms:
        return np.zeros(len(points), dtype=bool)
    union = shapely.union_all(list(geoms))
    d = shapely.distance(shapely.points(points), union)
    return np.asarray(d <= reach + 1e-9)


def carve_square(block: Polygon, toward: Point, area: float) -> Polygon | None:
    """A square park of about ``area`` inside ``block``, as near ``toward`` as the block allows
    (so, for homes outside the block, it touches the block edge and fronts its street)."""
    side = math.sqrt(max(area, 1.0))
    for _ in range(6):
        inner = block.buffer(-side / 2)
        if not inner.is_empty:
            c = toward if inner.contains(toward) else nearest_points(inner, toward)[0]
            sq = box(c.x - side / 2, c.y - side / 2, c.x + side / 2, c.y + side / 2)
            piece = max(
                polygons(snap(overlay("intersection", block, sq))),
                key=lambda p: p.area,
                default=None,
            )
            return piece
        side *= 0.85
    return None


def touches_street(ctx: Ctx, geom: BaseGeometry) -> bool:
    roads = ctx.state.get("road_union")
    if roads is None or roads.is_empty:
        return True
    return bool(geom.distance(roads) <= STREET_TOUCH_M)


def served_share(
    ctx: Ctx, homes: Sequence[tuple[BaseGeometry, float]], spaces: Sequence[BaseGeometry]
) -> float | None:
    """Share of the home floor area (``homes``: footprint, floor area) within the catchment of a
    public open space; None when there are no homes."""
    total = sum(w for _, w in homes)
    if total <= 0:
        return None
    if not spaces:
        return 0.0
    reach = catchment_m(ctx)
    union = shapely.union_all(list(spaces))
    ok = sum(w for g, w in homes if g.distance(union) <= reach + 1e-9)
    return ok / total


__all__ = [
    "BUDGET_CAP",
    "CELL_M",
    "DEFAULT_CATCHMENT_M",
    "PUBLIC_KINDS",
    "Water",
    "carve_square",
    "catchment_m",
    "catchment_source",
    "home_cells",
    "served_share",
    "touches_street",
    "water",
    "within",
]
