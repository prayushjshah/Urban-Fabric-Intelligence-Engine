"""The rejection rule: discard a candidate only when the surrogate is *confident* it fails.

The asymmetry is the whole design. A candidate wrongly kept costs one kernel run — a second of
CPU. A candidate wrongly discarded may have been the best design on the site, and nobody will ever
know, because it was never built. So the rule never looks at the prediction; it looks at the
calibrated interval, and discards only when the entire interval sits on the failing side. Anything
that straddles the line goes to the kernel.

Two further guards:

* A requirement can only reject on a target whose held-out error is inside the error *that
  requirement* needs (:meth:`Requirement.error_budget`, :meth:`Rule.from_bundle`). This is a
  per-requirement test, not a per-target one, because the same surrogate can be far too coarse for
  one decision and plenty for another: telling 1.4 FSI from 1.7 needs an error under 0.15, but
  telling "roughly what was asked" from "less than half of it" needs only an error under about a
  quarter of the FSI. A surrogate that cannot do the fine decision is still allowed the coarse one.
* :func:`false_rejection_rate` measures the cost against the kernel on held-out rows, and the
  search stack refuses to enable rejection when the measured rate is above
  :data:`MAX_FALSE_REJECTION`. The number is published, not assumed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

#: The ceiling the consultants set and the search stack enforces.
MAX_FALSE_REJECTION = 0.02
#: Margins tried when tuning how bold the rule may be, smallest (boldest) first.
MARGIN_GRID: tuple[float, ...] = (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 5.0)
#: The tuner aims at half the budget on validation, so held-out has somewhere to drift to.
TUNING_TARGET = MAX_FALSE_REJECTION / 2

Comparison = Literal["min", "max", "band", "binary_true"]


@dataclass(frozen=True)
class Requirement:
    """One thing a design must do, as the rejection rule sees it.

    ``min``: the value must be at least ``value``. ``max``: at most ``value``. ``band``: within
    ``band`` (relative) of ``value``. ``binary_true``: the binary target must be 1.
    ``hard`` marks a safety or code requirement — it is never relaxed, in any mode.
    """

    target: str
    comparison: Comparison
    value: float
    band: float = 0.0
    hard: bool = False

    def met(self, measured: float | None) -> bool | None:
        """Does a measured (kernel) value meet this requirement? ``None`` when not measured."""
        if measured is None:
            return None
        if self.comparison == "min":
            return measured >= self.value
        if self.comparison == "max":
            return measured <= self.value
        if self.comparison == "binary_true":
            return measured >= 0.5
        lo = self.value * (1 - self.band)
        hi = self.value * (1 + self.band)
        return lo <= measured <= hi

    def error_budget(self, fallback: float) -> float:
        """The largest held-out error a surrogate may have and still decide *this* requirement.

        For a band, it is a third of the half-width — the same margin the FSI threshold uses, so a
        wrong call needs three times the model's typical error. For a floor or a ceiling there is no
        width to work with, so the target's own threshold stands.
        """
        if self.comparison == "band" and self.band > 0:
            return abs(self.value) * self.band / 3.0
        return fallback

    def confidently_failed(self, lo: Any, hi: Any) -> Any:
        """Boolean array: the whole interval ``[lo, hi]`` lies on the failing side."""
        if self.comparison == "min":
            return hi < self.value
        if self.comparison == "max":
            return lo > self.value
        if self.comparison == "binary_true":
            return hi < 0.5
        return (hi < self.value * (1 - self.band)) | (lo > self.value * (1 + self.band))


@dataclass(frozen=True)
class Rule:
    """A set of requirements, and the targets the bundle is allowed to reject on."""

    requirements: tuple[Requirement, ...]
    allowed: frozenset[str]
    #: How much of the calibrated interval the rule insists on before it discards. 1.0 is the
    #: interval as calibrated (a 90% band); below 1.0 the rule is bolder and discards more; above
    #: 1.0 it is more cautious. It is chosen by measurement, not by taste — see :func:`tune_margin`.
    margin: float = 1.0

    @staticmethod
    def build(
        requirements: Sequence[Requirement], allowed: Sequence[str], margin: float = 1.0
    ) -> Rule:
        return Rule(tuple(requirements), frozenset(allowed), margin)

    def with_margin(self, margin: float) -> Rule:
        return Rule(self.requirements, self.allowed, margin)

    @staticmethod
    def from_bundle(intent: Mapping[str, Any], bundle: Any, margin: float | None = None) -> Rule:
        """The rule for one intent, keeping only the requirements this bundle has earned.

        A requirement survives when the bundle has a surrogate for its target *and* that
        surrogate's held-out error is inside the requirement's own error budget. Everything else is
        dropped, silently as far as the candidate is concerned but recorded on the rule.
        """
        from pingala_surrogate.targets import TARGET_BY_NAME

        table = (getattr(bundle, "metrics", None) or {}).get("targets") or {}
        requirements = requirements_for(intent)
        allowed: list[str] = []
        for requirement in requirements:
            row = table.get(requirement.target) or {}
            target = TARGET_BY_NAME.get(requirement.target)
            if target is None:
                continue
            error = row.get("mae" if target.kind == "regression" else "error_rate")
            if error is None:
                continue
            if float(error) <= requirement.error_budget(target.threshold):
                allowed.append(requirement.target)
        if margin is None:
            margin = float((getattr(bundle, "notes", None) or {}).get("reject_margin") or 1.0)
        return Rule(tuple(requirements), frozenset(allowed), margin)

    def active(self) -> tuple[Requirement, ...]:
        return tuple(r for r in self.requirements if r.target in self.allowed)

    def reject(self, predictions: Mapping[str, Any]) -> tuple[Any, list[list[str]]]:
        """(boolean discard mask, one reason list per row) for a batch of predictions."""
        import numpy as np

        active = self.active()
        size = 0
        for p in predictions.values():
            size = int(np.asarray(p.mean).shape[0])
            break
        mask = np.zeros(size, dtype=bool)
        reasons: list[list[str]] = [[] for _ in range(size)]
        for req in active:
            p = predictions.get(req.target)
            if p is None:
                continue
            mean = np.asarray(p.mean)
            lo = mean - self.margin * (mean - np.asarray(p.lo))
            hi = mean + self.margin * (np.asarray(p.hi) - mean)
            failed = np.asarray(req.confidently_failed(lo, hi))
            mask |= failed
            for i in np.nonzero(failed)[0]:
                reasons[int(i)].append(f"{req.target} {req.comparison} {req.value:g}")
        return mask, reasons

    def met_by_kernel(self, measured: Mapping[str, float | None]) -> bool | None:
        """Does a kernel-measured row meet every active requirement? ``None`` if undecidable."""
        verdicts = [r.met(measured.get(r.target)) for r in self.active()]
        known = [v for v in verdicts if v is not None]
        if not known:
            return None
        return all(known)


def requirements_for(
    intent: Mapping[str, Any],
    *,
    fsi_band: float = 0.15,
    daylight_floor: float = 0.45,
    open_space_band: float = 0.5,
) -> list[Requirement]:
    """The requirements implied by one intent: what the brief asked for, and compliance in Comply.

    The bands are generous, because the rule exists to skip the hopeless rather than to narrow the
    search: a design outside a brief's band is a miss, not a danger, and the kernel decides anyway.

    **Spacing is deliberately absent.** It is a hard failure class and it belongs to the failure
    predictor (:mod:`pingala_surrogate.failure`), which owns it with a calibrated probability and a
    0.95 gate. Putting it here as a regression requirement was measured and was a mistake: the
    spacing surrogate's honest prediction on a compliant design is a small positive number, so a
    ``max 0`` requirement rejected 1,448 perfectly good designs out of 3,468 validation rows —
    a 55% false-rejection rate — while the same signal in the failure predictor rejects none of
    them. A count is not the shape of that decision; a probability is.
    """
    from pingala_surrogate.features import param_value

    out: list[Requirement] = []
    if str(intent.get("mode") or "explore") == "comply":
        out.append(Requirement("hard_rule_compliance", "binary_true", 1.0, hard=True))
    fsi = param_value(intent, "/massing/fsi_target")
    if fsi is not None and fsi > 0:
        out.append(Requirement("fsi", "band", fsi, band=max(fsi_band, 0.5)))
    share = param_value(intent, "/open_space/ratio")
    if share is not None and share > 0:
        out.append(Requirement("open_space_share", "band", share, band=open_space_band))
    out.append(Requirement("daylight_proxy", "min", daylight_floor * 0.5))
    return out


# ------------------------------------------------------------------------------------- measuring


@dataclass
class FalseRejection:
    """What the rejection rule costs and saves, measured against the kernel on held-out rows."""

    rows: int
    good: int
    discarded: int
    discarded_good: int
    #: the headline: share of the candidates the kernel called good that the rule threw away
    false_rejection_rate: float
    #: share of all candidates wrongly thrown away
    wrong_share_of_all: float
    #: share of candidates the rule sends to the kernel
    kept_share: float
    #: of the candidates it threw away, the share that really were bad
    discard_precision: float
    by_reason: dict[str, int]

    def within_budget(self, budget: float = MAX_FALSE_REJECTION) -> bool:
        return self.false_rejection_rate <= budget

    def to_json(self) -> dict[str, Any]:
        return {
            "rows": self.rows,
            "good": self.good,
            "discarded": self.discarded,
            "discarded_good": self.discarded_good,
            "false_rejection_rate": round(self.false_rejection_rate, 5),
            "wrong_share_of_all": round(self.wrong_share_of_all, 5),
            "kept_share": round(self.kept_share, 5),
            "discard_precision": round(self.discard_precision, 5),
            "budget": MAX_FALSE_REJECTION,
            "within_budget": self.within_budget(),
            "by_reason": dict(sorted(self.by_reason.items())),
        }


def false_rejection_rate(
    rule: Any,
    predictions: Mapping[str, Any],
    measured: Sequence[Mapping[str, float | None]],
    *,
    verdicts: tuple[Any, Any] | None = None,
) -> FalseRejection:
    """Run the rule on predicted rows and score it against what the kernel actually measured.

    ``false_rejection_rate`` is the share of the candidates the **kernel** called good that the
    rule discarded. That is the number that matters: it is the design quality the layer costs.

    ``verdicts`` lets a caller that applied a different rule per row (because each row's brief
    asked for a different FSI) hand in the kernel's verdicts it already computed, as
    ``(good, decidable)`` boolean arrays.
    """
    import numpy as np

    mask, reasons = rule.reject(predictions)
    if verdicts is not None:
        good_in, decidable_in = verdicts
        decidable = np.asarray(decidable_in, dtype=bool)
        good = np.asarray(good_in, dtype=bool) & decidable
    else:
        raw = [rule.met_by_kernel(row) for row in measured]
        decidable = np.array([v is not None for v in raw])
        good = np.array([bool(v) for v in raw]) & decidable
    discarded = np.asarray(mask)
    wrong = discarded & good
    by_reason: dict[str, int] = {}
    for i in np.nonzero(wrong)[0]:
        for reason in reasons[int(i)] or ["(no reason recorded)"]:
            by_reason[reason] = by_reason.get(reason, 0) + 1
    rows = len(measured)
    n_good = int(good.sum())
    n_discarded = int(discarded.sum())
    return FalseRejection(
        rows=rows,
        good=n_good,
        discarded=n_discarded,
        discarded_good=int(wrong.sum()),
        false_rejection_rate=float(wrong.sum() / n_good) if n_good else 0.0,
        wrong_share_of_all=float(wrong.sum() / rows) if rows else 0.0,
        kept_share=float((rows - n_discarded) / rows) if rows else 1.0,
        discard_precision=float((discarded & ~good).sum() / n_discarded) if n_discarded else 1.0,
        by_reason=by_reason,
    )


def tune_margin(
    score: Any,
    *,
    grid: Sequence[float] = MARGIN_GRID,
    target: float = TUNING_TARGET,
) -> tuple[float, list[dict[str, Any]]]:
    """The boldest margin whose false-rejection rate on *validation* rows stays inside ``target``.

    ``score`` is a callable taking a margin and returning a :class:`FalseRejection`. The grid runs
    from bold to cautious and the first margin inside the target wins, because a bolder rule sends
    fewer candidates to the kernel and that is the whole point of the layer. If nothing is inside
    the target, the most cautious margin is returned and the sweep is reported, so the decision to
    reject nothing is visible rather than silent.
    """
    sweep: list[dict[str, Any]] = []
    chosen: float | None = None
    for margin in grid:
        result = score(margin)
        sweep.append({"margin": margin, **result.to_json()})
        if chosen is None and result.false_rejection_rate <= target:
            chosen = float(margin)
    return (chosen if chosen is not None else float(grid[-1])), sweep


__all__ = [
    "MARGIN_GRID",
    "MAX_FALSE_REJECTION",
    "TUNING_TARGET",
    "FalseRejection",
    "Requirement",
    "Rule",
    "false_rejection_rate",
    "requirements_for",
    "tune_margin",
]
