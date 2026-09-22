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

#: 0.9.0: user-stated values bind (``stated``), block size face to face, chamfered corners and
#: superblocks (RFC-0020)
KERNEL_VERSION = "0.9.0"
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
        pass
    va, vb = make_valid(snap(a)), make_valid(snap(b))
    try:
        return fn(va, vb, grid_size=PRECISION_M)
    except shapely.errors.GEOSException:
        # "Overlay input is mixed-dimension": a repair left a polygon with a dangling line or
        # point; keep the areal parts (only reached where the overlay would otherwise fail)
        return fn(_areal(va), _areal(vb), grid_size=PRECISION_M)


def _areal(geom: BaseGeometry) -> BaseGeometry:
    """The polygonal parts of a mixed collection (the geometry itself when it has none)."""
    parts = [
        p
        for p in getattr(geom, "geoms", [geom])
        if p.geom_type in ("Polygon", "MultiPolygon") and not p.is_empty
    ]
    return shapely.union_all(parts) if parts else geom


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
    """Hard constraints resolved to the strictest applicable value.

    Only site-wide limits are resolved here; code rules that depend on the design
    (``depends_on_design``) are checked building by building in :mod:`pingala_kernel.codecheck`.
    ``ids`` maps an attribute to the id of the constraint that set it and ``constraints`` to that
    constraint itself (its provenance, clause and review status label the violation, RFC-0006).
    """

    fsi_max: float = math.inf
    height_max_m: float = math.inf
    coverage_max: float = 1.0
    setback_front_m: float = 0.0
    setback_side_m: float = 0.0
    setback_rear_m: float = 0.0
    road_width_min_m: float = 0.0
    parking_min_per_100m2: float = 0.0
    open_space_min: float = 0.0
    ids: dict[str, str] = field(default_factory=dict)
    constraints: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def from_site(cls, site: dict[str, Any]) -> Limits:
        lim = cls()
        mapping = {
            "fsi_max": ("fsi_max", min),
            "height_max": ("height_max_m", min),
            "coverage_max": ("coverage_max", min),
            "setback_front": ("setback_front_m", max),
            "setback_side": ("setback_side_m", max),
            "setback_rear": ("setback_rear_m", max),
            "road_width_min": ("road_width_min_m", max),
            "parking_min": ("parking_min_per_100m2", max),
            "open_space_min": ("open_space_min", max),
        }
        site_wide = [
            hc for hc in site.get("hard_constraints", []) if not hc.get("depends_on_design")
        ]
        for hc in sorted(site_wide, key=lambda h: h["id"]):
            if hc["kind"] not in mapping:
                continue
            attr, pick = mapping[hc["kind"]]
            new = pick(getattr(lim, attr), float(hc["value"]))
            if new != getattr(lim, attr):
                lim.ids[attr] = hc["id"]
                lim.constraints[attr] = hc
            setattr(lim, attr, new)
        env = site.get("buildable_envelope")
        if env and float(env["height_cap_m"]) < lim.height_max_m:
            cap = float(env["height_cap_m"])
            lim.height_max_m = cap
            # the envelope cap is a hard constraint of its own (the site service lists it)
            same = [
                hc
                for hc in sorted(site_wide, key=lambda h: h["id"])
                if hc["kind"] == "height_max" and float(hc["value"]) == cap
            ]
            lim.ids.pop("height_max_m", None)
            lim.constraints.pop("height_max_m", None)
            if same:
                lim.ids["height_max_m"] = same[0]["id"]
                lim.constraints["height_max_m"] = same[0]
        return lim


@dataclass(frozen=True)
class KernelOptions:
    """Internal adapter for the UPS massing switches (RFC-0007).

    ``DesignIntent.massing.plot_amalgamation`` and ``.podium`` (``auto | off``, absent = ``auto``)
    are read into this; both only act when the site carries a code pack the kernel can check
    (e.g. DCPR 2034):

    - ``amalgamate``: merge adjacent small plots of a block into larger development plots (through
      plots, or rows deepened into a courtyard) where that raises the floor area the code permits;
    - ``podium``: put a parking podium under a set-back tower on plots where the pack permits a
      podium and it costs no FSI floor area or height allowance.

    - ``typology`` (kernel 0.6.0, RFC-0013): blocks get a block typology and plots a buildable
      area inside them (set-backs per side, gaps, coverage, courtyards; :mod:`pingala_kernel.
      typology`). Off (``blocks.typology: off``) = buildings fill their plots to the intent's
      coverage and depth, exactly as kernel 0.5.0 did.

    The options a variant was made with are written to ``VersionStamp.kernel_options``
    (``typology`` only when off, so stamps of the defaults keep their shape).
    """

    amalgamate: bool = True
    podium: bool = True
    typology: bool = True

    @classmethod
    def from_intent(cls, intent: dict[str, Any]) -> KernelOptions:
        massing = intent.get("massing") or {}
        blocks = intent.get("blocks") or {}
        return cls(
            amalgamate=pval(massing.get("plot_amalgamation"), "auto") != "off",
            podium=pval(massing.get("podium"), "auto") != "off",
            typology=pval(blocks.get("typology"), "auto") != "off",
        )

    def to_json(self) -> dict[str, bool]:
        out = {"amalgamate": self.amalgamate, "podium": self.podium}
        if not self.typology:
            out["typology"] = False
        return out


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


def design_mode(intent: dict[str, Any]) -> str:
    """RFC-0018: ``explore`` or ``comply``; an intent without a mode (UPS < 1.9.0) is Comply."""
    return "explore" if intent.get("mode") == "explore" else "comply"


def binding_site(site: dict[str, Any]) -> dict[str, Any]:
    """The site as the kernel designs on it in Explore mode (RFC-0018): the statutory code is
    not binding, so its limits, its code pack (the per-building code check) and a buildable
    envelope height cap that came from it are left out. The user's own limits and site limits
    stay, and Pingala's safety floors (spacing by height, workable streets, every building has
    a height) do not depend on the site and always apply. The full site is kept for the
    baseline report."""
    out = {k: v for k, v in site.items() if k not in ("code_pack", "hard_constraints")}
    kept = [
        hc
        for hc in site.get("hard_constraints", [])
        if (hc.get("provenance") or {}).get("source") != "code"
    ]
    out["hard_constraints"] = kept
    env = site.get("buildable_envelope")
    if env:
        code_heights = {
            float(hc["value"])
            for hc in site.get("hard_constraints", [])
            if hc["kind"] == "height_max" and (hc.get("provenance") or {}).get("source") == "code"
        }
        env = dict(env)
        if float(env.get("height_cap_m", math.inf)) in code_heights:
            others = [float(hc["value"]) for hc in kept if hc["kind"] == "height_max"]
            env["height_cap_m"] = min(others) if others else math.inf
        out["buildable_envelope"] = env
    return out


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
        options=options if options is not None else KernelOptions.from_intent(intent),
    )
