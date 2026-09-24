"""The rejection rule: discard a candidate only when the surrogate is *confident* it fails.

The asymmetry is the whole design. A candidate wrongly kept costs one kernel run — a second of
CPU. A candidate wrongly discarded may have been the best design on the site, and nobody will ever
know, because it was never built. So the rule never looks at the prediction; it looks at the
calibrated interval, and discards only when the entire interval sits on the failing side. Anything
that straddles the line goes to the kernel.

Two further guards:

* A requirement can only reject on a target whose held-out error is inside the decision threshold
  that requirement needs (``Bundle.usable_targets``). A surrogate that cannot tell 1.4 FSI from
  1.7 does not get a vote on an FSI band.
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

    @staticmethod
    def build(requirements: Sequence[Requirement], allowed: Sequence[str]) -> Rule:
        return Rule(tuple(requirements), frozenset(allowed))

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
            failed = np.asarray(req.confidently_failed(np.asarray(p.lo), np.asarray(p.hi)))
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
    """The requirements implied by one intent: what the brief asked for and what safety demands.

    Hard requirements (never relaxed): no spacing violation, and in Comply mode the hard-rule
    check must pass. The rest come from the brief; a design outside them is a miss, not a danger,
    so the bands are generous — the rule is there to skip the hopeless, not to narrow the search.
    """
    from pingala_surrogate.features import param_value

    out: list[Requirement] = [
        Requirement("spacing_violations", "max", 0.0, hard=True),
    ]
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
    rule: Rule,
    predictions: Mapping[str, Any],
    measured: Sequence[Mapping[str, float | None]],
) -> FalseRejection:
    """Run the rule on predicted rows and score it against what the kernel actually measured.

    ``false_rejection_rate`` is the share of the candidates the **kernel** called good that the
    rule discarded. That is the number that matters: it is the design quality the layer costs.
    """
    import numpy as np

    mask, reasons = rule.reject(predictions)
    verdicts = [rule.met_by_kernel(row) for row in measured]
    decidable = np.array([v is not None for v in verdicts])
    good = np.array([bool(v) for v in verdicts])
    good &= decidable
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


__all__ = [
    "MAX_FALSE_REJECTION",
    "FalseRejection",
    "Requirement",
    "Rule",
    "false_rejection_rate",
    "requirements_for",
]
