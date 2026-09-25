"""The surrogate output contract: one measurable output per surrogate, and the failure classes.

Every target is read from the design variant the **kernel** built. The kernel decides; a surrogate
only guesses ahead of it. Nothing here is a judge score, a realism score or a preference.

Each :class:`Target` carries the **decision threshold** the metric needs — the error below which
a prediction is good enough to act on. The threshold is not a hope: it comes from how the product
uses the number.

* ``fsi``: the product's own FSI hit rule is "within 15% of the request" (gate 3). A surrogate that
  is to pre-screen on FSI must be well inside that band, so the threshold is a mean absolute error
  of 0.15 FSI on designs around FSI 1-3, i.e. about a third of the 15% band.
* ``open_space_share``: the brief states shares in whole percents and the kernel reports 3 decimals;
  0.03 (three points of share) is the smallest difference a designer would act on.
* ``daylight_proxy``: a 0-1 score; 0.05 is the step between two adjacent option cards.
* ``spacing_violations``: a count, and a safety matter. The surrogate is only allowed to say
  "many" or "none"; the threshold is on the *classifier* (violations > 0), not the count.
* ``street_continuity``: 0-1, reported to the user in tenths; 0.10.
* ``intersection_density``: junctions per km2, used in walkability bands ~40 apart; 20.
* ``hard_rule_compliance``: binary. Compliance is never *taken* from a surrogate (rule: geometry
  and compliance come from the kernel); the surrogate is used only to order candidates and to
  reject the confidently non-compliant.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

Kind = Literal["regression", "binary"]


@dataclass(frozen=True)
class Target:
    """One measurable output: how to read it from a variant and how good a guess must be."""

    name: str
    kind: Kind
    #: mean-absolute-error (regression) or error-rate (binary) below which the surrogate is usable
    threshold: float
    threshold_note: str
    #: True when a *low* value is the failure (so the rejection rule looks at the upper bound)
    fail_low: bool = True
    #: the target is undefined on some designs (e.g. continuity without surrounding streets)
    maskable: bool = False
    #: A feature this output is measured *against*. When set, the surrogate learns
    #: ``measured - asked`` and adds the ask back, so it spends its capacity on the kernel's
    #: shortfall rather than on re-deriving a level that is already an input. It is the same
    #: measured output either way; only the parameterisation changes.
    offset_feature: str | None = None


TARGETS: tuple[Target, ...] = (
    Target(
        "fsi",
        "regression",
        0.15,
        "a third of the product's 15% FSI band",
        offset_feature="p_massing_fsi_target",
    ),
    Target(
        "open_space_share",
        "regression",
        0.03,
        "three points of share",
        offset_feature="p_open_space_ratio",
    ),
    Target("daylight_proxy", "regression", 0.05, "one step between option cards"),
    Target(
        "spacing_violations",
        "regression",
        0.5,
        "half a violation; the safety decision uses the binary any-violation head",
        fail_low=False,
    ),
    Target("street_continuity", "regression", 0.10, "a tenth, as the user sees it", maskable=True),
    Target("intersection_density", "regression", 20.0, "half a walkability band"),
    Target(
        "hard_rule_compliance",
        "binary",
        0.05,
        "a 5% error rate; compliance itself always comes from the kernel",
    ),
)
TARGET_BY_NAME = {t.name: t for t in TARGETS}
TARGET_NAMES: tuple[str, ...] = tuple(t.name for t in TARGETS)

#: Failure classes. ``hard`` classes may cause a discard before geometry (P > 0.95); the rest are
#: reported but never decide on their own — a soft miss is a design choice, not a safety matter.
HARD_CLASSES: tuple[str, ...] = ("spacing", "code")
SOFT_CLASSES: tuple[str, ...] = ("fsi_miss", "connectivity", "daylight")
FAILURE_CLASSES: tuple[str, ...] = (*HARD_CLASSES, *SOFT_CLASSES)

#: P(failure) above which a hard class discards a candidate before any geometry is built.
DISCARD_P = 0.95
#: |fsi - goal| / goal above which the design has missed the FSI it was asked for (gate 3 band).
FSI_MISS_BAND = 0.15
#: daylight proxy below which the design is called dark
DAYLIGHT_FLOOR = 0.45


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def measure(variant: Mapping[str, Any]) -> dict[str, float | None]:
    """The measurable outputs of one kernel-built variant, keyed by :data:`TARGET_NAMES`.

    ``None`` means the kernel did not measure it on this design (street continuity without
    surrounding streets). A masked target is dropped from that row's training data, never zeroed.
    """
    metrics = variant.get("metrics") or {}
    bm = metrics.get("block_metrics") or {}
    buildable = metrics.get("buildable") or {}
    designed = (variant.get("previews") or {}).get("as_designed") or {}
    report = variant.get("constraint_report") or {}
    spacing = max(
        int(_num(designed.get("spacing_violations")) or 0),
        int(_num(buildable.get("spacing_violations")) or 0),
    )
    return {
        "fsi": _num(metrics.get("fsi_achieved")),
        "open_space_share": _num(metrics.get("open_space_ratio")),
        "daylight_proxy": _num((variant.get("scores") or {}).get("daylight_proxy")),
        "spacing_violations": float(spacing),
        "street_continuity": _num(bm.get("street_continuity")),
        "intersection_density": _num(bm.get("intersections_per_km2")),
        "hard_rule_compliance": 1.0 if report.get("passed") else 0.0,
    }


def fsi_goal(variant: Mapping[str, Any], intent: Mapping[str, Any] | None = None) -> float | None:
    """The FSI the design was aiming at: the kernel's own shortfall goal, else the intent target."""
    bm = (variant.get("metrics") or {}).get("block_metrics") or {}
    goal = _num((bm.get("fsi_shortfall") or {}).get("goal_fsi"))
    if goal is not None:
        return goal
    if intent is None:
        return None
    node = (intent.get("massing") or {}).get("fsi_target")
    return _num(node.get("value")) if isinstance(node, Mapping) else None


def failures(
    variant: Mapping[str, Any], intent: Mapping[str, Any] | None = None
) -> dict[str, float]:
    """1.0 / 0.0 per failure class for one kernel-built variant.

    * ``spacing``  — the kernel counted a height-scaled spacing violation (safety floor).
    * ``code``     — the constraint report holds at least one hard-rule violation.
    * ``fsi_miss`` — delivered FSI is more than 15% from the goal the design was aiming at.
    * ``connectivity`` — a street the design made is unusable (too narrow), the kernel flagged a
      street issue, or the design dropped surrounding streets it could have continued.
    * ``daylight`` — the kernel's daylight proxy is below the floor.
    """
    m = measure(variant)
    metrics = variant.get("metrics") or {}
    bm = metrics.get("block_metrics") or {}
    buildable = metrics.get("buildable") or {}
    report = variant.get("constraint_report") or {}
    edges = (variant.get("network") or {}).get("edges") or []
    narrow = sum(1 for e in edges if (_num(e.get("row_width_m")) or 99.0) < 3.0)
    continuity = m["street_continuity"]
    goal = fsi_goal(variant, intent)
    delivered = m["fsi"]
    fsi_miss = (
        goal is not None
        and goal > 0
        and delivered is not None
        and abs(delivered - goal) / goal > FSI_MISS_BAND
    )
    daylight = m["daylight_proxy"]
    return {
        "spacing": float((m["spacing_violations"] or 0.0) > 0),
        "code": float(len(report.get("violations") or []) > 0),
        "fsi_miss": float(bool(fsi_miss)),
        "connectivity": float(
            narrow > 0
            or int(_num(buildable.get("street_issues")) or 0) > 0
            or (continuity is not None and continuity < 0.5)
            or int(_num(bm.get("blocks")) or 1) == 0
        ),
        "daylight": float(daylight is not None and daylight < DAYLIGHT_FLOOR),
    }


__all__ = [
    "DAYLIGHT_FLOOR",
    "DISCARD_P",
    "FAILURE_CLASSES",
    "FSI_MISS_BAND",
    "HARD_CLASSES",
    "SOFT_CLASSES",
    "TARGETS",
    "TARGET_BY_NAME",
    "TARGET_NAMES",
    "Target",
    "failures",
    "fsi_goal",
    "measure",
]
