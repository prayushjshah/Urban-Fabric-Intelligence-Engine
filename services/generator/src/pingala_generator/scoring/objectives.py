"""Option scores computed from a finished ``DesignVariant`` (T130).

Every score reads only the variant's JSON (metrics from ``pingala_kernel.evaluate``), the site's
hard constraints and the *original* design intent, so the generator's mock, the real kernel and
the optimiser score options the same way.

- **Yield**: achieved FSI as a share of the permissible FSI (the strictest ``fsi_max`` hard
  constraint, e.g. DCPR 2034 Reg. 30 Table 12); the intent's FSI target when no code limit exists.
- **Walkability** (network access): the kernel's block-size and intersection-density measure
  (``evaluate.scores``): short block perimeters and many junctions make short, direct walks.
- **Daylight proxy**: the kernel's street height-to-width measure, which does not depend on the
  intent, so it is taken from the kernel's own score.
- **Open space**: provided public open space against the larger of the code minimum and the
  intent's target.
- **Context fit** (RFC-0012): the share of the surrounding streets reaching the site that the
  design continues (``street_continuity``); only when the site carries context streets.
- **Breathability** (RFC-0013): light and air between buildings, the kernel's
  ``metrics.buildable.breathability``; only when the kernel measured it.
"""

from __future__ import annotations

from typing import Any


def clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def r3(x: float) -> float:
    return round(float(x) + 0.0, 3) + 0.0


def site_limit(site: dict[str, Any] | None, kind: str, pick: Any = min) -> float | None:
    """The strictest site-wide hard constraint of one kind (``min`` for maximums, ``max`` for
    minimums). Code rules resolved per building (``depends_on_design``) are not site-wide."""
    values = [
        float(c["value"])
        for c in (site or {}).get("hard_constraints", [])
        if c["kind"] == kind and not c.get("depends_on_design")
    ]
    return float(pick(values)) if values else None


def pvalue(intent: dict[str, Any], group: str, name: str, default: float) -> float:
    node = (intent.get(group) or {}).get(name)
    if not isinstance(node, dict) or node.get("value") is None:
        return default
    return float(node["value"])


def permissible_fsi(site: dict[str, Any] | None) -> float | None:
    return site_limit(site, "fsi_max", min)


def explore(intent: dict[str, Any] | None) -> bool:
    """RFC-0018: Explore mode (the code is a baseline, never a cap)."""
    return (intent or {}).get("mode") == "explore"


def binding_fsi_cap(site: dict[str, Any] | None, intent: dict[str, Any] | None) -> float | None:
    """The site-wide FSI cap that binds the design: every ``fsi_max`` in Comply mode; in Explore
    mode only the user's own or a site cap (the code's is reported as a baseline)."""
    if not explore(intent):
        return permissible_fsi(site)
    values = [
        float(c["value"])
        for c in (site or {}).get("hard_constraints", [])
        if c["kind"] == "fsi_max"
        and not c.get("depends_on_design")
        and (c.get("provenance") or {}).get("source") != "code"
    ]
    return min(values) if values else None


def fsi_goal(intent: dict[str, Any], site: dict[str, Any] | None) -> float:
    """The FSI yield is measured against: the binding permissible FSI (Comply: the code's), else
    the intent's target (always in Explore mode, where the code does not cap it)."""
    permissible = binding_fsi_cap(site, intent)
    if permissible is not None and permissible > 0:
        return permissible
    return pvalue(intent, "massing", "fsi_target", 1.5)


def yield_score(
    variant: dict[str, Any], intent: dict[str, Any], site: dict[str, Any] | None
) -> float:
    goal = fsi_goal(intent, site)
    return clamp(float(variant["metrics"]["fsi_achieved"]) / goal) if goal > 0 else 0.0


def walkability(variant: dict[str, Any]) -> float:
    """Same formula as ``pingala_kernel.evaluate.scores`` (network access)."""
    bm = variant["metrics"].get("block_metrics") or {}
    perimeter = float(bm.get("mean_block_perimeter_m", 400.0))
    junctions = float(bm.get("intersections_per_km2", 0.0))
    return clamp(0.5 * clamp(1 - (perimeter - 200) / 600) + 0.5 * clamp(junctions / 120))


def daylight(variant: dict[str, Any]) -> float:
    return clamp(float(variant["scores"].get("daylight_proxy", 0.5)))


def open_space_target(intent: dict[str, Any], site: dict[str, Any] | None) -> float:
    required = site_limit(site, "open_space_min", max) or 0.0
    return max(required, pvalue(intent, "open_space", "ratio", 0.1))


def open_space_score(
    variant: dict[str, Any], intent: dict[str, Any], site: dict[str, Any] | None
) -> float:
    target = open_space_target(intent, site)
    ratio = float(variant["metrics"]["open_space_ratio"])
    return clamp(ratio / target) if target > 0 else 1.0


def context_fit(variant: dict[str, Any]) -> float | None:
    """Context fit (RFC-0012): the kernel's ``street_continuity``, the share of surrounding street
    ends at the boundary the design continues. None when the site carries no context streets
    reaching it (the objective then does not apply)."""
    value = (variant["metrics"].get("block_metrics") or {}).get("street_continuity")
    return clamp(float(value)) if isinstance(value, int | float) else None


def breathability(variant: dict[str, Any]) -> float | None:
    """Breathability (RFC-0013): gap-to-height, light wells, coverage and the spacing floor, as
    the kernel measured them (``metrics.buildable``); None for variants without the measure."""
    value = (variant["metrics"].get("buildable") or {}).get("breathability")
    return clamp(float(value)) if isinstance(value, int | float) else None


__all__ = [
    "breathability",
    "clamp",
    "context_fit",
    "daylight",
    "fsi_goal",
    "open_space_score",
    "open_space_target",
    "permissible_fsi",
    "pvalue",
    "r3",
    "site_limit",
    "walkability",
    "yield_score",
]
