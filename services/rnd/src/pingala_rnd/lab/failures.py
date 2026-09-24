"""The failure taxonomy: one closed list of classes, derived deterministically.

Two producers, one vocabulary:

- :func:`from_metrics` reads the measured design alone. It is what a parameter-sweep run has, and
  it can only see *safety, geometry and code* failures (there is no stated ask to miss).
- :func:`from_checks` reads the conformance check results, so it also sees the classes that come
  from a brief or an edit (a missed stated FSI, a broken height cap, a silent contradiction).

A failure is ``{"class", "rule", "detail"}`` — the consultants' shape. ``class`` is one of
:data:`FAILURE_CLASSES`; ``rule`` names the thing that was broken (a check id, a safety floor, a
code clause kind), never a free sentence. The 24 m party-wall class the consultants' example used
does not exist: the owner ruled on 2026-09-22 that it was an unfounded assumption.

:func:`status_for` turns the list into the record's ``status``: a design with any **hard** failure
is ``rejected``; otherwise it ``survived``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

#: Every failure class the laboratory knows. A new class is a deliberate change here.
FAILURE_CLASSES: tuple[str, ...] = (
    "spacing",          # a safety floor: buildings closer than the spacing rule allows
    "streets",          # no workable street network (street issues, a right-of-way under 3 m)
    "heights",          # a building with no height or no floor
    "geometry",         # nothing to measure: no blocks, no buildings, no edges
    "compliance",       # Comply mode with hard-rule violations, or "passed" with violations
    "honesty",          # a target missed with no binding cap named
    "fsi_miss",         # a stated FSI / amount / built-up area not delivered
    "height_cap",       # a stated maximum height broken, or not reached when the FSI fell short
    "storeys_cap",      # the same for a stated storey count
    "open_space",       # a stated open-space share not delivered
    "car_free",         # a car-free brief with car access or on-street parking
    "contradiction",    # the brief contradicts itself and the design never says so
    "edit_missed",      # the chat edit was not understood or not applied
    "edit_regression",  # the edit dropped a stated value it did not replace
    "oracle_gap",       # outside the oracle's expectation band (a machine metric, never a label)
    "crash",            # a native crash took the process down
    "error",            # a Python error
)
#: Classes that make a design unfit to show. ``oracle_gap`` is a machine metric, so it never does.
HARD_CLASSES: frozenset[str] = frozenset(
    {"spacing", "streets", "heights", "geometry", "compliance", "honesty", "fsi_miss",
     "height_cap", "storeys_cap", "open_space", "car_free", "contradiction", "crash", "error"}
)
#: Conformance check ``op`` -> failure class (the ops of ``conformance.checks``).
CHECK_CLASSES: dict[str, str] = {
    "fsi_target": "fsi_miss",
    "height_cap": "height_cap",
    "height_reach": "height_cap",
    "storeys_cap": "storeys_cap",
    "storeys_reach": "storeys_cap",
    "open_min": "open_space",
    "car_free": "car_free",
    "safety_spacing": "spacing",
    "safety_streets": "streets",
    "safety_heights": "heights",
    "comply_honest": "compliance",
    "comply_code_fsi": "compliance",
    "comply_code_height": "compliance",
    "explore_delta": "compliance",
    "contradiction_surfaced": "contradiction",
    "edit_applied": "edit_missed",
    "direction": "edit_missed",
    "run": "error",
}


def _f(x: Any) -> float:
    return float(x) if isinstance(x, int | float) and not isinstance(x, bool) else 0.0


def from_metrics(
    measured: Mapping[str, Any] | None, *, mode: str = "explore", strict_comply: bool = True
) -> list[dict[str, Any]]:
    """Safety, geometry and code failures of one measured design (no brief needed)."""
    out: list[dict[str, Any]] = []
    if not measured:
        return [{"class": "geometry", "rule": "no_measurement",
                 "detail": "the design produced nothing to measure"}]
    spacing = int(_f(measured.get("spacing_violations")))
    if spacing > 0:
        out.append({"class": "spacing", "rule": "safety.spacing",
                    "detail": f"{spacing} spacing violations in the design as built"})
    issues = int(_f(measured.get("street_issues")))
    narrow = int(_f(measured.get("narrow_edges")))
    if issues > 0 or narrow > 0 or int(_f(measured.get("edges"))) == 0:
        out.append({"class": "streets", "rule": "safety.workable_streets",
                    "detail": f"street issues {issues}, rights-of-way under 3 m {narrow}, "
                              f"edges {int(_f(measured.get('edges')))}"})
    buildings = int(_f(measured.get("buildings")))
    blocks = int(_f(measured.get("blocks")))
    if buildings == 0 or blocks == 0:
        # nothing was built, so there is nothing to have a height: one class, not two. A parameter
        # combination that leaves no buildable plate is a *geometry* failure, and that is what a
        # failure predictor has to learn to see coming.
        out.append({"class": "geometry", "rule": "geometry.empty",
                    "detail": f"{blocks} blocks, {buildings} buildings"})
    elif measured.get("heights_ok") is False:
        out.append({"class": "heights", "rule": "safety.heights_present",
                    "detail": "a building has no height or no floor"})
    violations = int(_f(measured.get("violations")))
    passed = measured.get("passed")
    if passed and violations:
        out.append({"class": "compliance", "rule": "comply.honest",
                    "detail": f"the report passes with {violations} violations"})
    elif mode == "comply" and strict_comply and violations:
        kinds = ", ".join(measured.get("violation_kinds") or []) or "unnamed"
        out.append({"class": "compliance", "rule": "comply.hard_rule",
                    "detail": f"{violations} hard-rule violations in Comply mode ({kinds})"})
    goal = measured.get("fsi_goal")
    got = _f(measured.get("fsi"))
    if isinstance(goal, int | float) and goal and got < 0.95 * float(goal):
        capped = measured.get("plots_at_cap") or {}
        if not capped and not measured.get("shortfall_text"):
            out.append({"class": "honesty", "rule": "honesty.unnamed_cap",
                        "detail": f"FSI {got:.3f} against a goal of {float(goal):.3f} with no "
                                  f"binding cap named"})
    return out


def from_checks(results: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Failures from evaluated conformance checks (the ``fail`` rows of one scenario)."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in results:
        if row.get("status") != "fail":
            continue
        cid = str(row.get("id") or "")
        op = str(row.get("op") or "")
        reason = str(row.get("reason") or "")
        if cid.startswith("edit.keep"):
            cls = "edit_regression"
        elif str(row.get("kind")) == "oracle":
            cls = "oracle_gap"
        elif op == "run":
            cls = "crash" if "crash" in reason else "error"
        else:
            cls = CHECK_CLASSES.get(op, "oracle_gap")
        # the class says which ask was missed; the rule keeps the stage the check blamed
        # (``not_read`` the reader, ``intent_*`` the builder, ``short:<cap>`` the kernel)
        rule = f"{cid or op}:{reason.split(':')[0] or 'fail'}"
        if (cls, rule) in seen:
            continue
        seen.add((cls, rule))
        out.append({"class": cls, "rule": rule,
                    "detail": f"{reason} (expected {row.get('expected')}, got {row.get('got')})"
                    [:400]})
    order = {name: i for i, name in enumerate(FAILURE_CLASSES)}
    out.sort(key=lambda f: (order.get(str(f["class"]), 99), str(f["rule"])))
    return out


def status_for(failures: Sequence[Mapping[str, Any]], *, shown: bool = False) -> str:
    """``rejected`` when any hard class fired; ``shown`` for the option the product shows first;
    ``survived`` otherwise."""
    if any(str(f.get("class")) in HARD_CLASSES for f in failures):
        return "rejected"
    return "shown" if shown else "survived"


def classes_of(failures: Sequence[Mapping[str, Any]]) -> list[str]:
    return sorted({str(f.get("class")) for f in failures})


__all__ = [
    "CHECK_CLASSES",
    "FAILURE_CLASSES",
    "HARD_CLASSES",
    "classes_of",
    "from_checks",
    "from_metrics",
    "status_for",
]
