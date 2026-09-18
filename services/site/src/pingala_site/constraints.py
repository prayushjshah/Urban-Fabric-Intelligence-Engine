"""Constraint merge and buildable envelope (T107).

1. Code-pack inputs are merged: explicit ``inputs`` < ``zone`` field < nothing guessed. Values the
   site knows are added only when the designer didn't give them: ``plot_area_m2`` (boundary area)
   and ``road_width_m`` (widest adjacent road).
2. The pack is evaluated (``pingala_codepacks.evaluate``); inputs it still needs are reported by
   ``GET /sites/{id}/code-check``, never guessed.
3. Code constraints and the designer's limits are merged per ``(kind, applies_to)``; the STRICTER
   value wins (FSI / height / coverage: lower; setbacks / road width / parking / open space:
   higher). The winner lists the ids it replaced in ``strictest_of``. Ties keep the code value.
   ``use_restriction`` constraints are never merged, nor are code rules that depend on the design
   (``depends_on_design``, RFC-0006): those are resolved building by building by the kernel and
   are listed with their base-case value so every violation cites a real constraint id.
4. Buildable envelope (documented simplification): the boundary inset uniformly by the LARGEST
   applicable setback of any kind (front, side or rear) — conservative until per-edge setbacks
   land with the road-facing edge detection. Height cap: the lowest ``height_max``, or
   :data:`DEFAULT_HEIGHT_CAP_M` when no code or user limit caps height.
"""

from __future__ import annotations

import json
from typing import Any, Final

from pingala_codepacks import Evaluation, evaluate
from pingala_codepacks.evaluator import PackError
from pingala_common.errors import PingalaError
from pingala_common.geometry import to_geojson
from pingala_schema.factories import fid
from shapely.geometry import MultiPolygon, shape
from shapely.geometry.base import BaseGeometry

from pingala_site import catalogue
from pingala_site.repair import finish, polygons_of

DEFAULT_HEIGHT_CAP_M: Final = 300.0
MIN_ENVELOPE_PART_M2: Final = 1.0

#: user limit field -> (constraint kind, unit)
USER_LIMIT_KINDS: Final[dict[str, tuple[str, str]]] = {
    "fsi_max": ("fsi_max", "ratio"),
    "height_max_m": ("height_max", "m"),
    "ground_coverage_max": ("coverage_max", "share"),
    "setback_front_m": ("setback_front", "m"),
    "setback_side_m": ("setback_side", "m"),
    "setback_rear_m": ("setback_rear", "m"),
    "parking_min_per_100m2": ("parking_min", "spaces_per_100m2"),
}

#: kind -> True when a LOWER value is stricter.
LOWER_IS_STRICTER: Final[dict[str, bool]] = {
    "fsi_max": True,
    "coverage_max": True,
    "height_max": True,
    "setback_front": False,
    "setback_side": False,
    "setback_rear": False,
    "road_width_min": False,
    "parking_min": False,
    "open_space_min": False,
}

SETBACK_KINDS: Final = ("setback_front", "setback_side", "setback_rear")


def resolve_inputs(
    *,
    explicit: dict[str, Any],
    zone: str | None,
    area_ha: float,
    widest_road_m: float | None,
    boundary: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Merged pack inputs and, for each site-derived value, where it came from."""
    inputs = {k: v for k, v in explicit.items() if v is not None}
    if zone:
        inputs["zone"] = zone
    derived: dict[str, str] = {}
    if "plot_area_m2" not in inputs:
        inputs["plot_area_m2"] = round(area_ha * 10_000, 1)
        derived["plot_area_m2"] = catalogue.SITE_DERIVED["plot_area_m2"]
    if "road_width_m" not in inputs and widest_road_m is not None:
        inputs["road_width_m"] = widest_road_m
        derived["road_width_m"] = catalogue.SITE_DERIVED["road_width_m"]
    if boundary is not None and ("plot_width_m" not in inputs or "plot_depth_m" not in inputs):
        width, depth = plot_dimensions(boundary)
        for name, value in (("plot_width_m", width), ("plot_depth_m", depth)):
            if name not in inputs:
                inputs[name] = value
                derived[name] = catalogue.SITE_DERIVED[name]
    return inputs, derived


def plot_dimensions(boundary: dict[str, Any]) -> tuple[float, float]:
    """Average width and depth from the minimum rotated rectangle (short side = width).

    An approximation for irregular plots; the designer can override both in Site details."""
    rect = shape(boundary).minimum_rotated_rectangle
    xs = list(rect.exterior.coords)[:4]
    sides = sorted(
        round(((xs[i][0] - xs[i - 1][0]) ** 2 + (xs[i][1] - xs[i - 1][1]) ** 2) ** 0.5, 1)
        for i in (1, 2)
    )
    return sides[0], sides[1]


def check_inputs(summary: dict[str, Any], inputs: dict[str, Any]) -> None:
    """Reject values outside a declared enum or non-numbers for numeric inputs, in plain words."""
    problems = []
    for spec in summary.get("inputs", []):
        name = spec["name"]
        if name not in inputs:
            continue
        value = inputs[name]
        if "enum" in spec and value not in spec["enum"]:
            labels = spec.get("labels") or {}
            options = ", ".join(f"{labels.get(v, v)} ({v})" for v in spec["enum"])
            problems.append(f"'{value}' isn't a valid {name.replace('_', ' ')}; use {options}")
        elif spec.get("type") == "number" and (
            isinstance(value, bool) or not isinstance(value, int | float) or value < 0
        ):
            problems.append(f"{name.replace('_', ' ')} must be a positive number")
    if problems:
        raise PingalaError(
            "VALIDATION_FAILED",
            "Some code inputs don't look right: " + "; ".join(problems) + ".",
        )


def run_pack(pack: str, inputs: dict[str, Any], site_id: str) -> Evaluation | None:
    if pack == catalogue.GENERIC_ID:
        return None
    try:
        return evaluate(pack, inputs, subject_id=site_id)
    except (PackError, OSError, KeyError, ValueError, TypeError) as exc:
        raise catalogue.load_error(pack, exc) from exc


def user_constraints(site_id: str, limits: dict[str, Any], user_id: str) -> list[dict[str, Any]]:
    out = []
    for name, (kind, unit) in USER_LIMIT_KINDS.items():
        value = limits.get(name)
        if isinstance(value, bool) or not isinstance(value, int | float):
            continue
        out.append(
            {
                "id": fid(f"hc:{site_id}:{kind}:user"),
                "kind": kind,
                "value": float(value),
                "unit": unit,
                "applies_to": {"scope": "site"},
                "provenance": {
                    "source": "user",
                    "user_ref": {"user_id": user_id},
                    "note": f"Your limit: {name.replace('_', ' ')} {value:g}",
                },
            }
        )
    return out


def _group_key(constraint: dict[str, Any]) -> str:
    scope = {k: v for k, v in constraint["applies_to"].items() if k != "geometry"}
    geometry = constraint["applies_to"].get("geometry")
    return json.dumps([constraint["kind"], scope, geometry], sort_keys=True)


def _rank(constraint: dict[str, Any]) -> tuple[float, int, str]:
    lower = LOWER_IS_STRICTER[constraint["kind"]]
    value = float(constraint["value"])
    code_first = 0 if constraint["provenance"]["source"] == "code" else 1
    return (value if lower else -value, code_first, constraint["id"])


def merge(constraints: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Stricter wins per ``(kind, applies_to)``; ``strictest_of`` lists the replaced ids."""
    groups: dict[str, list[dict[str, Any]]] = {}
    merged: list[dict[str, Any]] = []
    for constraint in constraints:
        if constraint["kind"] not in LOWER_IS_STRICTER or constraint.get("depends_on_design"):
            merged.append(dict(constraint))
            continue
        groups.setdefault(_group_key(constraint), []).append(constraint)
    for members in groups.values():
        ordered = sorted(members, key=_rank)
        winner = dict(ordered[0])
        if len(ordered) > 1:
            replaced = {c["id"] for c in ordered[1:]}
            for loser in ordered[1:]:
                replaced.update(loser.get("strictest_of", []))
            replaced.discard(winner["id"])
            winner["strictest_of"] = sorted(replaced | set(winner.get("strictest_of", [])))
        merged.append(winner)
    return sorted(merged, key=lambda c: (c["kind"], c["id"]))


def site_wide(constraints: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Constraints known from the site alone (design-dependent code rules left out)."""
    return [c for c in constraints if not c.get("depends_on_design")]


def envelope_constraint(site_id: str, envelope: dict[str, Any]) -> dict[str, Any]:
    """The buildable envelope's default height cap as a hard constraint (RFC-0006 decision 2)."""
    cap = float(envelope["height_cap_m"])
    return {
        "id": fid(f"hc:{site_id}:height_max:envelope"),
        "kind": "height_max",
        "value": cap,
        "unit": "m",
        "applies_to": {"scope": "site"},
        "provenance": {
            "source": "default",
            "note": f"Height cap of the buildable envelope: no code or user limit caps height "
            f"here, so buildings stop at {cap:g} m.",
        },
    }


def with_envelope_cap(
    site_id: str, merged: list[dict[str, Any]], envelope: dict[str, Any]
) -> list[dict[str, Any]]:
    """``merged`` plus the envelope's default height cap when no code or user limit sets it."""
    if any(c["kind"] == "height_max" for c in site_wide(merged)):
        return merged
    return sorted(
        [*merged, envelope_constraint(site_id, envelope)], key=lambda c: (c["kind"], c["id"])
    )


def buildable_envelope(boundary: BaseGeometry, constraints: list[dict[str, Any]]) -> dict[str, Any]:
    constraints = site_wide(constraints)
    setback = max(
        (float(c["value"]) for c in constraints if c["kind"] in SETBACK_KINDS), default=0.0
    )
    inner = boundary.buffer(-setback, join_style="mitre") if setback > 0 else boundary
    parts = [p for p in polygons_of(inner) if p.area >= MIN_ENVELOPE_PART_M2]
    if not parts:
        raise PingalaError(
            "CONSTRAINT_VIOLATION",
            f"A {setback:g} m setback leaves no buildable area on this site. Check the setback "
            "limits, or confirm a larger site boundary.",
            detail=f"setback_m={setback}",
        )
    footprint = MultiPolygon(polygons_of(finish(MultiPolygon(parts))))
    heights = [float(c["value"]) for c in constraints if c["kind"] == "height_max"]
    cap = min(heights) if heights else DEFAULT_HEIGHT_CAP_M
    if cap <= 0:
        raise PingalaError(
            "CONSTRAINT_VIOLATION",
            "The height limit leaves no room to build. Check the height limits.",
        )
    return {"footprint": to_geojson(footprint, ndigits=3), "height_cap_m": cap}
