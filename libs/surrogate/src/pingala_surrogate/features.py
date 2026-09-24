"""The surrogate input contract: intent parameters + site descriptors, nothing subjective.

Two rules decide what may be a feature (consultants' handover, 2026-09-23; flywheel plan rule 3):

1. **Objective only.** A feature is a number the brief, the site or the code states, or a number
   measured from the site's own geometry. No judge score, no realism, no preference, no feel
   target — those are machine metrics or human preference and they never enter a surrogate.
2. **Available before geometry.** Every feature is readable from ``(intent, site)`` alone, so the
   failure predictor and the surrogates can run on a candidate the kernel has not built.

``feature_row`` returns a plain ``dict[str, float | None]`` keyed by :data:`FEATURE_NAMES`;
``None`` means "this site or intent does not have that number" and reaches the trees as NaN,
which ``HistGradientBoosting`` handles natively. A missing number is never filled in with an
invented value (constitution: "not considered: no data").

The excluded intent parameters are listed in :data:`EXCLUDED_PARAMS` with the reason, so a reader
can see that the omission was a decision and not an oversight.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

#: Objective intent parameters the kernel reads, by UPS pointer. Order is the feature order.
INTENT_PARAMS: tuple[str, ...] = (
    "/blocks/size_min",
    "/blocks/size_max",
    "/blocks/shape_irregularity",
    "/blocks/parcel_frontage",
    "/blocks/parcel_depth",
    "/blocks/courtyard_presence",
    "/blocks/corner_chamfer_m",
    "/massing/fsi_target",
    "/massing/ground_coverage",
    "/massing/height_min",
    "/massing/height_max",
    "/massing/height_mean",
    "/massing/height_variance",
    "/massing/building_depth",
    "/mobility/one_way_ratio",
    "/mobility/pedestrian_only_share",
    "/mobility/transit_stops",
    "/mobility/parking/ratio_per_100m2",
    "/mobility/parking/type_mix/on_street",
    "/mobility/parking/type_mix/podium",
    "/mobility/parking/type_mix/basement",
    "/network/hierarchy_levels",
    "/network/row_width_by_level/arterial",
    "/network/row_width_by_level/collector",
    "/network/row_width_by_level/local",
    "/network/row_width_by_level/lane",
    "/network/row_width_by_level/pedestrian",
    "/network/carriageway_split/arterial",
    "/network/carriageway_split/collector",
    "/network/carriageway_split/local",
    "/network/intersection_spacing",
    "/network/block_perimeter_max",
    "/network/connectivity_index",
    "/network/organicness",
    "/network/dead_end_ratio",
    "/open_space/ratio",
    "/open_space/tree_cover_target",
    "/open_space/catchment_m",
    "/street_edge/wall_continuity",
    "/street_edge/build_to_line",
    "/street_edge/setback",
    "/street_edge/hw_ratio",
    "/street_edge/active_frontage_share",
    "/uses/shares/commercial",
    "/uses/shares/civic",
    "/uses/shares/residential",
    "/uses/active_frontage/arterial",
    "/uses/active_frontage/collector",
    "/uses/active_frontage/local",
    "/uses/active_frontage/lane",
    "/uses/active_frontage/pedestrian",
    "/uses/corner_active",
)

#: Intent parameters deliberately left out of every surrogate, and why.
EXCLUDED_PARAMS: dict[str, str] = {
    "/feel_targets/*": "subjective scores (enclosure, complexity, legibility, human scale, "
    "transparency, liveliness) — rule 1: nothing subjective enters a surrogate",
    "/facade/*": "facade detail (window-to-wall, bay width, base/top floors) does not move "
    "any measurable output the surrogates predict; left out to keep the input space objective "
    "and small",
}

#: Categorical intent switches, as one-hot / flag features.
CAR_ACCESS_LEVELS: tuple[str, ...] = ("none", "limited", "full")
SWITCHES: tuple[str, ...] = ("plot_amalgamation", "podium")

#: Site descriptors. ``cap_*`` is the cap set in force (code, user or envelope).
SITE_FEATURES: tuple[str, ...] = (
    "site_area_m2",
    "site_log_area",
    "site_compactness",
    "site_elongation",
    "site_convexity",
    "site_rect_fill",
    "site_boundary_vertices",
    "site_perimeter_m",
    "ring_buildings_per_ha",
    "ring_mean_height_m",
    "ring_height_sd_m",
    "ring_coverage",
    "adjacent_roads",
    "widest_road_m",
    "context_stubs",
    "context_street_length_m",
    "cap_fsi_max",
    "cap_height_max_m",
    "cap_height_fixed_m",
    "cap_coverage_max",
    "cap_open_space_min",
    "cap_road_width_min_m",
    "cap_setback_m",
    "cap_ground_coverage_max",
    "caps_design_dependent",
    "caps_total",
    "envelope_height_cap_m",
    "envelope_area_share",
    "pack_dcpr",
    "pack_udcpr",
    "pack_gdcr",
    "pack_generic",
    "mode_comply",
)

#: 60 m ring around the site, as the design-memory context vector uses.
RING_M = 60.0

#: constraint kinds read as caps, and how several values of one kind resolve to one number
_CAP_KINDS: dict[str, tuple[str, str]] = {
    "cap_fsi_max": ("fsi_max", "min"),
    "cap_height_max_m": ("height_max", "min"),
    "cap_coverage_max": ("coverage_max", "min"),
    "cap_ground_coverage_max": ("ground_coverage_max", "min"),
    "cap_open_space_min": ("open_space_min", "max"),
    "cap_road_width_min_m": ("road_width_min", "max"),
    "cap_setback_m": ("setback_front", "max"),
}

FEATURE_NAMES: tuple[str, ...] = (
    *(f"p{path.replace('/', '_')}" for path in INTENT_PARAMS),
    *(f"car_access_{level}" for level in CAR_ACCESS_LEVELS),
    *(f"switch_{name}_off" for name in SWITCHES),
    "network_superblock",
    *SITE_FEATURES,
)


# ---------------------------------------------------------------------------------------- intent


def _node(intent: Mapping[str, Any], path: str) -> Mapping[str, Any] | None:
    node: Any = intent
    for part in path.strip("/").split("/"):
        if not isinstance(node, Mapping):
            return None
        node = node.get(part)
    return node if isinstance(node, Mapping) else None


def param_value(intent: Mapping[str, Any], path: str) -> float | None:
    """The numeric ``value`` of a UPS Param at ``path``; ``None`` when absent or not a number."""
    node = _node(intent, path)
    if node is None:
        return None
    value = node.get("value")
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _plain(intent: Mapping[str, Any], group: str, name: str) -> Any:
    node = _node(intent, f"/{group}/{name}")
    if node is not None:
        return node.get("value")
    raw = (intent.get(group) or {}).get(name) if isinstance(intent.get(group), Mapping) else None
    return raw


def intent_features(intent: Mapping[str, Any]) -> dict[str, float | None]:
    """The objective intent half of a feature row."""
    out: dict[str, float | None] = {
        f"p{path.replace('/', '_')}": param_value(intent, path) for path in INTENT_PARAMS
    }
    car = _plain(intent, "mobility", "car_access_level")
    for level in CAR_ACCESS_LEVELS:
        out[f"car_access_{level}"] = 1.0 if car == level else 0.0
    for name in SWITCHES:
        out[f"switch_{name}_off"] = 1.0 if _plain(intent, "massing", name) == "off" else 0.0
    superblock = _plain(intent, "network", "superblock")
    out["network_superblock"] = 1.0 if superblock else 0.0
    return out


# ------------------------------------------------------------------------------------------ site


def _resolve(site: Mapping[str, Any], kind: str, how: str) -> tuple[float | None, int]:
    """(strictest value of that constraint kind, how many of them depend on the design)."""
    values: list[float] = []
    dependent = 0
    for c in site.get("hard_constraints") or []:
        if c.get("kind") != kind:
            continue
        value = c.get("value")
        if isinstance(value, bool) or not isinstance(value, int | float):
            continue
        if c.get("depends_on_design"):
            dependent += 1
            continue
        values.append(float(value))
    if not values:
        return None, dependent
    return (min(values) if how == "min" else max(values)), dependent


def _fixed_height(site: Mapping[str, Any]) -> float | None:
    values = [
        float(c["value"])
        for c in site.get("hard_constraints") or []
        if c.get("kind") == "height_max"
        and not c.get("depends_on_design")
        and isinstance(c.get("value"), int | float)
        and not isinstance(c.get("value"), bool)
    ]
    return min(values) if values else None


def _shape_factors(boundary: Any) -> dict[str, float | None]:
    from shapely.geometry import shape

    geom = shape(boundary)
    area, length = float(geom.area), float(geom.length)
    mrr = geom.minimum_rotated_rectangle
    coords = list(mrr.exterior.coords)[:5] if hasattr(mrr, "exterior") else []
    sides = [math.dist(coords[i], coords[i + 1]) for i in range(min(4, max(0, len(coords) - 1)))]
    positive = [s for s in sides if s > 0]
    long_side = max(positive) if positive else 0.0
    short_side = min(positive) if positive else 0.0
    hull = float(geom.convex_hull.area) or 1.0
    vertices = 0
    for poly in getattr(geom, "geoms", [geom]):
        ring = getattr(poly, "exterior", None)
        if ring is not None:
            vertices += max(0, len(ring.coords) - 1)
    return {
        "site_area_m2": round(area, 2),
        "site_log_area": round(math.log(max(area, 1.0)), 6),
        "site_compactness": round(4 * math.pi * area / max(length**2, 1e-9), 6),
        "site_elongation": round(long_side / short_side, 6) if short_side > 0 else None,
        "site_convexity": round(area / hull, 6),
        "site_rect_fill": round(area / float(mrr.area), 6) if float(mrr.area) > 0 else None,
        "site_boundary_vertices": float(vertices),
        "site_perimeter_m": round(length, 2),
    }


def _ring(site: Mapping[str, Any]) -> dict[str, float | None]:
    from shapely.geometry import shape

    boundary = shape(site["boundary"])
    ring = boundary.buffer(RING_M).difference(boundary)
    ring_area_ha = float(ring.area) / 10_000
    footprint = 0.0
    weighted: list[tuple[float, float]] = []
    count = 0
    for n in (site.get("context") or {}).get("neighbours") or []:
        try:
            piece = shape(n["footprint"]).intersection(ring)
        except Exception:  # a broken neighbour footprint is data, not a crash
            continue
        area = float(piece.area)
        if area <= 0:
            continue
        count += 1
        footprint += area
        height = n.get("height_m")
        if isinstance(height, int | float) and not isinstance(height, bool):
            weighted.append((area, float(height)))
    measured = sum(a for a, _ in weighted)
    mean = sum(a * h for a, h in weighted) / measured if measured else None
    sd = (
        math.sqrt(sum(a * (h - mean) ** 2 for a, h in weighted) / measured)
        if measured and mean is not None
        else None
    )
    return {
        "ring_buildings_per_ha": round(count / ring_area_ha, 4) if ring_area_ha > 0 else None,
        "ring_mean_height_m": round(mean, 3) if mean is not None else None,
        "ring_height_sd_m": round(sd, 3) if sd is not None else None,
        "ring_coverage": round(footprint / float(ring.area), 5) if float(ring.area) > 0 else None,
    }


def _context_streets(site: Mapping[str, Any]) -> dict[str, float | None]:
    from shapely.geometry import shape

    streets = (site.get("context") or {}).get("streets") or []
    total = 0.0
    for s in streets:
        geom = s.get("geometry") if isinstance(s, Mapping) else None
        if geom is None:
            continue
        try:
            total += float(shape(geom).length)
        except Exception:
            continue
    return {
        "context_stubs": float(len(streets)),
        "context_street_length_m": round(total, 2),
    }


def site_features(site: Mapping[str, Any], *, mode: str = "explore") -> dict[str, float | None]:
    """The site half of a feature row: shape, surroundings and the cap set in force."""
    out: dict[str, float | None] = {}
    out.update(_shape_factors(site["boundary"]))
    out.update(_ring(site))
    out.update(_context_streets(site))
    roads = (site.get("context") or {}).get("adjacent_roads") or []
    widths = [
        float(r["width_m"])
        for r in roads
        if isinstance(r, Mapping) and isinstance(r.get("width_m"), int | float)
    ]
    out["adjacent_roads"] = float(len(roads))
    out["widest_road_m"] = max(widths) if widths else None
    dependent = 0
    for name, (kind, how) in _CAP_KINDS.items():
        value, dep = _resolve(site, kind, how)
        out[name] = value
        dependent += dep
    out["cap_height_fixed_m"] = _fixed_height(site)
    out["caps_design_dependent"] = float(dependent)
    out["caps_total"] = float(len(site.get("hard_constraints") or []))
    envelope = site.get("buildable_envelope") or {}
    cap = envelope.get("height_cap_m")
    out["envelope_height_cap_m"] = (
        float(cap) if isinstance(cap, int | float) and not isinstance(cap, bool) else None
    )
    out["envelope_area_share"] = _envelope_share(site, envelope)
    pack = (site.get("code_pack") or {}).get("id")
    for name in ("dcpr", "udcpr", "gdcr", "generic"):
        out[f"pack_{name}"] = 1.0 if pack == name else 0.0
    out["mode_comply"] = 1.0 if mode == "comply" else 0.0
    return out


def _envelope_share(site: Mapping[str, Any], envelope: Mapping[str, Any]) -> float | None:
    from shapely.geometry import shape

    footprint = envelope.get("footprint")
    if footprint is None:
        return None
    try:
        area = float(shape(footprint).area)
        total = float(shape(site["boundary"]).area)
    except Exception:
        return None
    return round(area / total, 5) if total > 0 else None


# ------------------------------------------------------------------------------------------- row


def feature_row(
    intent: Mapping[str, Any],
    site: Mapping[str, Any],
    *,
    site_cache: Mapping[str, float | None] | None = None,
) -> dict[str, float | None]:
    """One feature row for ``(intent, site)``, keyed by :data:`FEATURE_NAMES`.

    ``site_cache`` lets a search re-use the site half across the thousands of candidates that
    share one site; the site half never depends on the intent except through ``mode``.
    """
    mode = str(intent.get("mode") or "explore")
    half = dict(site_cache) if site_cache is not None else site_features(site, mode=mode)
    half["mode_comply"] = 1.0 if mode == "comply" else 0.0
    row: dict[str, float | None] = {**intent_features(intent), **half}
    return {name: row.get(name) for name in FEATURE_NAMES}


def matrix(rows: list[Mapping[str, float | None]]) -> Any:
    """Feature rows as a float64 array in :data:`FEATURE_NAMES` order (``None`` -> NaN)."""
    import numpy as np

    out = np.full((len(rows), len(FEATURE_NAMES)), np.nan, dtype=np.float64)
    for i, row in enumerate(rows):
        for j, name in enumerate(FEATURE_NAMES):
            value = row.get(name)
            if value is not None:
                out[i, j] = float(value)
    return out


def features_hash() -> str:
    """Hash of the feature contract; a bundle refuses a row set built by another version."""
    import hashlib

    return hashlib.sha256("\n".join(FEATURE_NAMES).encode()).hexdigest()[:16]


__all__ = [
    "CAR_ACCESS_LEVELS",
    "EXCLUDED_PARAMS",
    "FEATURE_NAMES",
    "INTENT_PARAMS",
    "RING_M",
    "SITE_FEATURES",
    "SWITCHES",
    "feature_row",
    "features_hash",
    "intent_features",
    "matrix",
    "param_value",
    "site_features",
]
