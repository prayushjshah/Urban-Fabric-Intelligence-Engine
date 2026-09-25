"""What goes into an experiment record: intent parameters, site descriptors, measured outcomes.

Every function here reads UPS objects the kernel and the site service already write. Nothing is
invented: a value with no data is left out, so a training row shows a null rather than a guess
(constitution 2.3: "not considered: no data", never filled in).

- :func:`parameters_of` — the intent parameters of :data:`.records.PARAM_POINTERS`, by pointer.
- :func:`site_descriptors` — the site a surrogate conditions on (size, shape, roads, neighbours,
  the cap set in force).
- :func:`geometry_metrics` — the measurable outcomes (FSI, open share, daylight proxy, spacing
  violations, street continuity, intersection density, ...).
- :func:`code_metrics`, :func:`context_metrics`, :func:`judge_metrics` — the code, the context and
  judge v2's scores, kept apart because they are different kinds of truth (rule 3 of the plan:
  hard truth, machine metrics, human preference never mix).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from pingala_rnd.lab.records import PARAM_POINTERS

_POINTER_PARTS: dict[str, tuple[str, ...]] = {
    p: tuple(x for x in p.strip("/").split("/")) for p in PARAM_POINTERS
}


def _node(intent: Mapping[str, Any], parts: tuple[str, ...]) -> Mapping[str, Any] | None:
    node: Any = intent
    for part in parts:
        if not isinstance(node, Mapping):
            return None
        node = node.get(part)
    return node if isinstance(node, Mapping) else None


def _num(x: Any) -> float | None:
    if isinstance(x, bool):
        return float(x)
    if isinstance(x, int | float) and math.isfinite(float(x)):
        return float(x)
    return None


def parameters_of(intent: Mapping[str, Any] | None) -> dict[str, float]:
    """The intent's numeric parameters by UPS pointer (only those the record carries)."""
    if not intent:
        return {}
    out: dict[str, float] = {}
    for pointer, parts in _POINTER_PARTS.items():
        node = _node(intent, parts)
        value = _num((node or {}).get("value"))
        if value is not None:
            out[pointer] = value
    return out


def provenance_of(intent: Mapping[str, Any] | None) -> dict[str, str]:
    """Where each carried parameter came from (``user``, ``code``, ``data``, ``default``)."""
    if not intent:
        return {}
    out: dict[str, str] = {}
    for pointer, parts in _POINTER_PARTS.items():
        node = _node(intent, parts)
        source = ((node or {}).get("provenance") or {}).get("source")
        if source:
            out[pointer] = str(source)
    return out


# --------------------------------------------------------------------------------------- the site


def site_descriptors(
    site: Mapping[str, Any], *, city: str | None = None, ring_coverage: float | None = None
) -> dict[str, Any]:
    """Size, shape, roads, neighbours and the caps in force: what a surrogate conditions on."""
    from shapely.geometry import shape

    from pingala_rnd.conformance.measure import site_caps

    caps = site_caps(site)
    context = site.get("context") or {}
    roads = context.get("adjacent_roads") or []
    neighbours = context.get("neighbours") or []
    heights = [_num(n.get("height_m")) for n in neighbours]
    known = [h for h in heights if h is not None and h > 0]
    out: dict[str, Any] = {
        "area_ha": _num(site.get("area_ha")),
        "adjacent_roads": float(len(roads)),
        "widest_road_m": max((_num(r.get("width_m")) or 0.0 for r in roads), default=None) or None,
        "neighbours": float(len(neighbours)),
        "neighbour_mean_height_m": round(sum(known) / len(known), 2) if known else None,
        "neighbour_tallest_m": round(max(known), 2) if known else None,
        "context_streets": float(len(context.get("streets") or [])),
        "code_fsi": caps["code_fsi"],
        "code_height_m": caps["code_height_m"],
        "code_pack": caps["pack"],
        "cap_set": ",".join(
            sorted({str(c.get("kind")) for c in site.get("hard_constraints") or []})
        )
        or None,
        "city": city,
    }
    if ring_coverage is not None:
        out["ring_coverage"] = _num(ring_coverage)
    boundary = site.get("boundary")
    if boundary:
        try:
            poly = shape(boundary)
            poly = max(getattr(poly, "geoms", [poly]), key=lambda g: g.area)
            if poly.area > 0 and poly.length > 0:
                out["compactness"] = round(4 * math.pi * poly.area / poly.length**2, 4)
                rect = poly.minimum_rotated_rectangle
                coords = list(getattr(rect, "exterior", rect).coords)
                if len(coords) >= 3:
                    a = math.dist(coords[0], coords[1])
                    b = math.dist(coords[1], coords[2])
                    lo, hi = sorted((a, b))
                    out["elongation"] = round(hi / lo, 4) if lo > 0 else None
        except Exception:  # a broken boundary is the runner's failure, not the record's
            pass
    entropy = _context_entropy(context)
    if entropy is not None:
        out["context_entropy"] = entropy
    return {k: v for k, v in out.items() if v is not None}


def _context_entropy(context: Mapping[str, Any]) -> float | None:
    from pingala_analysis.form.network import orientation_entropy
    from shapely.geometry import LineString, shape

    lines = []
    for s in context.get("streets") or []:
        try:
            geom = shape(s["geometry"])
        except Exception:
            continue
        lines += [g for g in getattr(geom, "geoms", [geom]) if isinstance(g, LineString)]
    if not lines:
        return None
    try:
        return round(float(orientation_entropy(lines)), 4)
    except Exception:
        return None


# ---------------------------------------------------------------------------- measured outcomes


def geometry_metrics(
    variant: Mapping[str, Any] | None, measured: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The measurable outcomes of one design. ``measured`` is
    :func:`pingala_rnd.conformance.measure.measure_variant`'s output when it is already computed;
    the four objective proxies are read from the variant, which is where the kernel writes them."""
    out: dict[str, Any] = {}
    if measured:
        for key in ("fsi", "open_share", "height_max_m", "height_mean_m", "floors_max",
                    "coverage", "block_area_m2", "blocks", "buildings", "spacing_violations",
                    "street_issues", "narrow_edges", "orientation_entropy", "pedestrian_share",
                    "on_street_parking", "tower_share", "court_blocks", "tree_cover",
                    "built_area_m2", "edges", "heights_ok", "street_pattern",
                    "typology_dominant", "typology"):
            if key in measured and measured[key] is not None:
                out[key] = measured[key]
    if variant is None:
        return out
    bm = ((variant.get("metrics") or {}).get("block_metrics") or {})
    density = _num(bm.get("intersections_per_km2"))
    if density is not None:
        out["intersection_density"] = round(density, 2)
    try:
        from pingala_generator.scoring.form import measure_form
        from pingala_generator.scoring.objectives import breathability, context_fit, daylight

        if "height_std_m" not in out:
            form = measure_form(variant)
            out["height_std_m"] = round(float(form["height_std_m"]), 3)
            if "intersection_density" not in out:
                out["intersection_density"] = round(float(form["intersection_density"]), 2)
        out["daylight_proxy"] = round(float(daylight(variant)), 4)
        air = breathability(variant)
        if air is not None:
            out["breathability"] = round(float(air), 4)
        fit = context_fit(variant)
        if fit is not None:
            out["street_continuity"] = round(float(fit), 4)
    except Exception:  # a metric that cannot be measured is left out, never guessed
        pass
    return out


def code_metrics(
    variant: Mapping[str, Any] | None,
    caps: Mapping[str, Any] | None = None,
    *,
    mode: str | None = None,
) -> dict[str, Any]:
    """Hard truth: what the code says about this design (Comply binds; Explore reports a delta)."""
    out: dict[str, Any] = {}
    caps = caps or {}
    for key, name in (("code_fsi", "code_fsi"), ("code_height_m", "code_height_m"),
                      ("code_height_fixed_m", "code_height_fixed_m")):
        value = _num(caps.get(key))
        if value is not None:
            out[name] = value
    if caps.get("pack"):
        out["code_pack"] = str(caps["pack"])
    if variant is None:
        if mode:
            out["mode"] = mode
        return out
    report = variant.get("constraint_report") or {}
    out["compliant"] = bool(report.get("passed"))
    out["violations"] = float(len(report.get("violations") or []))
    baseline = report.get("baseline") or {}
    permissible = _num(baseline.get("fsi_permissible"))
    if permissible is not None:
        out["baseline_fsi_permissible"] = permissible
    out["mode"] = str(mode or variant.get("mode") or "")
    achieved = _num((variant.get("metrics") or {}).get("fsi_achieved"))
    code_fsi = out.get("code_fsi") or permissible
    if achieved is not None and code_fsi:
        out["fsi_vs_code"] = round(achieved / float(code_fsi), 4)
    return {k: v for k, v in out.items() if v != ""}


def context_metrics(
    variant: Mapping[str, Any] | None, *, ring_coverage: float | None = None
) -> dict[str, Any]:
    """Machine metrics about the surroundings (never hard truth, never a label)."""
    out: dict[str, Any] = {}
    if ring_coverage is not None:
        value = _num(ring_coverage)
        if value is not None:
            out["ring_coverage"] = value
    if variant is None:
        return out
    scores = variant.get("scores") or {}
    for key, name in (("context", "context_fit"), ("realism", "realism"),
                      ("context_similarity", "context_similarity")):
        value = _num(scores.get(key))
        if value is not None:
            out[name] = value
    return out


def judge_metrics(scores: Mapping[str, Any] | None) -> dict[str, Any]:
    """Judge v2's scores. A machine metric: it filters, it never labels (plan rule 3)."""
    if not scores:
        return {}
    keys = ("fidelity", "realism", "compliance", "continuity", "breathability", "liveability",
            "diversity", "metric_fit", "gated_total")
    out = {k: _num(scores.get(k)) for k in keys}
    return {k: v for k, v in out.items() if v is not None}


def fitness_of(
    variant: Mapping[str, Any] | None, judge: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The option's fitness as the optimiser saw it (its scores), with a single ``total``."""
    out: dict[str, Any] = {}
    scores = (variant or {}).get("scores") or {}
    for key, value in scores.items():
        number = _num(value)
        if number is not None:
            out[key] = number
    total = _num((judge or {}).get("gated_total")) or _num(scores.get("total"))
    if total is not None:
        out["total"] = total
    return out


__all__ = [
    "code_metrics",
    "context_metrics",
    "fitness_of",
    "geometry_metrics",
    "judge_metrics",
    "parameters_of",
    "provenance_of",
    "site_descriptors",
]
