"""Kernel core: seeded RNG, canonical geometry output, parameters and the shared stage context.

Determinism rules (Constitution IV, research R2):
- every stage draws randomness only from ``stage_rng(seed, stage)``;
- inputs are read by key, never by dict iteration order;
- all output coordinates are rounded to the millimetre and rings are normalised;
- collections are sorted by geometry before ids are assigned.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import shapely
import shapely.errors
from shapely import affinity, make_valid, set_precision
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, shape
from shapely.geometry.base import BaseGeometry
from shapely.geometry.polygon import orient

KERNEL_VERSION = "0.2.0"
PRECISION_M = 0.001
FLOOR_HEIGHT_M = 3.2
MIN_PARCEL_AREA_M2 = 40.0
MIN_EDGE_LENGTH_M = 12.0


def stage_rng(seed: int, stage: int) -> np.random.Generator:
    """Independent, platform-stable random stream per (seed, stage)."""
    return np.random.default_rng(np.random.SeedSequence([seed & 0xFFFFFFFFFFFFFFFF, stage]))


# ------------------------------------------------------------------------------ geometry I/O


def r3(value: float) -> float:
    return round(float(value) + 0.0, 3) + 0.0  # "+ 0.0" normalises -0.0


def snap(geom: BaseGeometry) -> BaseGeometry:
    return set_precision(geom, PRECISION_M)


def overlay(op: str, a: BaseGeometry, b: BaseGeometry) -> BaseGeometry:
    """Robust ``intersection``/``difference``/``union``.

    Floating-point overlays occasionally raise GEOS ``TopologyException`` on near-coincident
    edges. Retry deterministically on the millimetre grid with repaired inputs, so generation never
    fails on numerical noise (results are identical for every run with the same inputs).
    """
    fn = {
        "intersection": shapely.intersection,
        "difference": shapely.difference,
        "union": shapely.union,
    }[op]
    try:
        return fn(a, b)
    except shapely.errors.GEOSException:
        return fn(make_valid(snap(a)), make_valid(snap(b)), grid_size=PRECISION_M)


def polygon_json(poly: Polygon) -> dict[str, Any]:
    poly = orient(poly, sign=1.0)
    ext = _ring(poly.exterior.coords)
    holes = [_ring(orient(Polygon(h), sign=-1.0).exterior.coords) for h in poly.interiors]
    return {"type": "Polygon", "coordinates": [ext, *holes]}


def _ring(coords: Any) -> list[list[float]]:
    pts = [[r3(x), r3(y)] for x, y, *_ in coords]
    if pts[0] != pts[-1]:
        pts.append(list(pts[0]))
    body = pts[:-1]
    start = min(range(len(body)), key=lambda i: (body[i][0], body[i][1]))  # canonical start vertex
    body = body[start:] + body[:start]
    return [*body, list(body[0])]


def line_json(line: LineString) -> dict[str, Any]:
    pts = [[r3(x), r3(y)] for x, y, *_ in line.coords]
    if pts[-1] < pts[0]:  # canonical direction
        pts.reverse()
    return {"type": "LineString", "coordinates": pts}


def point_json(pt: Point) -> dict[str, Any]:
    return {"type": "Point", "coordinates": [r3(pt.x), r3(pt.y)]}


def polygons(geom: BaseGeometry) -> list[Polygon]:
    """Flatten any geometry into valid polygons."""
    if geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    if hasattr(geom, "geoms"):
        return [p for g in geom.geoms for p in polygons(g)]
    return []


def lines(geom: BaseGeometry) -> list[LineString]:
    if geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    if hasattr(geom, "geoms"):
        return [ln for g in geom.geoms for ln in lines(g)]
    return []


def geom_key(geom: BaseGeometry) -> tuple[float, float, float]:
    c = geom.centroid
    return (round(c.x, 2), round(c.y, 2), round(geom.area or geom.length, 2))


# ------------------------------------------------------------------------------ frame


@dataclass(frozen=True)
class Frame:
    """Local orthonormal frame aligned with the site's minimum rotated rectangle."""

    origin: tuple[float, float]
    angle_deg: float

    def to_local(self, geom: BaseGeometry) -> BaseGeometry:
        moved = affinity.translate(geom, -self.origin[0], -self.origin[1])
        return affinity.rotate(moved, -self.angle_deg, origin=(0, 0))

    def to_world(self, geom: BaseGeometry) -> BaseGeometry:
        rotated = affinity.rotate(geom, self.angle_deg, origin=(0, 0))
        return affinity.translate(rotated, self.origin[0], self.origin[1])


def site_frame(boundary: BaseGeometry) -> Frame:
    rect = boundary.minimum_rotated_rectangle
    coords = list(rect.exterior.coords)[:4]
    edges = [(coords[i], coords[(i + 1) % 4]) for i in range(4)]
    (ax, ay), (bx, by) = max(edges, key=lambda e: (math.dist(*e), e[0][0], e[0][1]))
    angle = math.degrees(math.atan2(by - ay, bx - ax))
    angle = ((angle + 90) % 180) - 90  # keep within [-90, 90)
    c = boundary.centroid
    return Frame(origin=(round(c.x, 3), round(c.y, 3)), angle_deg=round(angle, 6))


# ------------------------------------------------------------------------------ parameters


def pval(node: dict[str, Any] | None, default: Any) -> Any:
    """Read ``value`` from a UPS Param, falling back to ``default``."""
    if not node or "value" not in node:
        return default
    return node["value"]


@dataclass
class Limits:
    """Hard constraints resolved to the strictest applicable value."""

    fsi_max: float = math.inf
    height_max_m: float = math.inf
    coverage_max: float = 1.0
    setback_front_m: float = 0.0
    setback_side_m: float = 0.0
    road_width_min_m: float = 0.0
    parking_min_per_100m2: float = 0.0
    open_space_min: float = 0.0
    ids: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_site(cls, site: dict[str, Any]) -> Limits:
        lim = cls()
        mapping = {
            "fsi_max": ("fsi_max", min),
            "height_max": ("height_max_m", min),
            "coverage_max": ("coverage_max", min),
            "setback_front": ("setback_front_m", max),
            "setback_side": ("setback_side_m", max),
            "setback_rear": ("setback_side_m", max),
            "road_width_min": ("road_width_min_m", max),
            "parking_min": ("parking_min_per_100m2", max),
            "open_space_min": ("open_space_min", max),
        }
        for hc in sorted(site.get("hard_constraints", []), key=lambda h: h["id"]):
            if hc["kind"] not in mapping:
                continue
            attr, pick = mapping[hc["kind"]]
            new = pick(getattr(lim, attr), float(hc["value"]))
            if new != getattr(lim, attr):
                lim.ids[attr] = hc["id"]
            setattr(lim, attr, new)
        env = site.get("buildable_envelope")
        if env:
            lim.height_max_m = min(lim.height_max_m, float(env["height_cap_m"]))
        return lim


@dataclass(frozen=True)
class KernelOptions:
    """Kernel-level switches for code-aware typologies (not UPS parameters; see RFC-0007).

    Both only act when the site carries a code pack the kernel can check (e.g. DCPR 2034):

    - ``amalgamate``: merge adjacent small plots of a block into larger development plots (through
      plots, or rows deepened into a courtyard) where that raises the floor area the code permits;
    - ``podium``: put a parking podium under a set-back tower on plots where the pack permits a
      podium and it costs no FSI floor area or height allowance.
    """

    amalgamate: bool = True
    podium: bool = True


DEFAULT_OPTIONS = KernelOptions()


@dataclass
class Ctx:
    """Everything a stage may read. Stages add their outputs to ``state``."""

    intent: dict[str, Any]
    site: dict[str, Any]
    seed: int
    limits: Limits
    boundary: Polygon
    frame: Frame
    state: dict[str, Any] = field(default_factory=dict)
    options: KernelOptions = DEFAULT_OPTIONS

    @property
    def site_area(self) -> float:
        return float(self.boundary.area)

    def locks(self, kind: str) -> list[dict[str, Any]]:
        return sorted(
            (lk for lk in self.intent.get("locks", []) if lk["kind"] == kind),
            key=lambda lk: lk["id"],
        )


def make_ctx(
    intent: dict[str, Any],
    site: dict[str, Any],
    seed: int,
    options: KernelOptions | None = None,
) -> Ctx:
    boundary_geom = shape(site["boundary"])
    parts = polygons(boundary_geom.buffer(0))
    if not parts:
        raise ValueError("Site boundary is empty")
    boundary = max(parts, key=lambda p: (p.area, geom_key(p)))
    return Ctx(
        intent=intent,
        site=site,
        seed=seed,
        limits=Limits.from_site(site),
        boundary=snap(boundary),
        frame=site_frame(boundary),
        options=options or DEFAULT_OPTIONS,
    )
