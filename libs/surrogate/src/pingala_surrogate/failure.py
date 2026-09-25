"""The failure predictor: candidate parameters + site descriptors -> P(failure) per class.

It runs before any geometry exists, so it is the cheapest layer in the cost ladder and the only
one that can save the kernel from being called at all. It is also the layer with the most power to
do harm, so it is the most tightly bound:

* Only a **hard** class (``spacing``, ``code``) may discard, and only at
  ``P(failure) > 0.95`` (:data:`pingala_surrogate.targets.DISCARD_P`). A soft class — an FSI miss,
  a weak connection, a dark courtyard — is a design judgement, not a safety fact, and it never
  discards anything on its own. It is reported and it re-orders, nothing more.
* Probabilities are **calibrated** on a fold the classifier did not train on, because "0.95" has
  to mean 0.95. An uncalibrated booster routinely reports 0.99 for a class it gets wrong one time
  in five.
* Every discard is **logged** (:class:`DiscardLog`), with the class, the probability and the
  candidate's identity, so the discard rate can be audited afterwards and a bad gate can be found.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pingala_surrogate.targets import DISCARD_P, FAILURE_CLASSES, HARD_CLASSES
from pingala_surrogate.threads import single_threaded

#: A class with fewer than this many examples of either outcome is not modelled: it would learn
#: the majority answer and report it with confidence.
MIN_EXAMPLES = 25


@dataclass
class FailurePredictor:
    """One calibrated classifier per failure class, plus the gate that may discard."""

    kernel_version: str
    feature_hash: str
    classes: dict[str, Any] = field(default_factory=dict)
    #: indices into ``FEATURE_NAMES`` the classifiers use (a column that never varies is dropped)
    columns: list[int] = field(default_factory=list)
    #: classes with too little signal to model, and why
    skipped: dict[str, str] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    discard_p: float = DISCARD_P

    # ------------------------------------------------------------------------------------ fitting

    def fit(
        self,
        x_train: Any,
        y_train: Mapping[str, Any],
        x_valid: Any,
        y_valid: Mapping[str, Any],
        *,
        seed: int = 0,
        max_iter: int = 250,
    ) -> FailurePredictor:
        """Fit and calibrate one classifier per failure class present in the data."""
        import numpy as np
        from sklearn.calibration import CalibratedClassifierCV
        from sklearn.ensemble import HistGradientBoostingClassifier

        from pingala_surrogate.trees import usable_columns

        self.columns = usable_columns(x_train)
        x_train = self._slice(x_train)
        x_valid = self._slice(x_valid)
        for name in FAILURE_CLASSES:
            y = np.asarray(y_train.get(name, []), dtype=np.float64)
            if y.size == 0:
                self.skipped[name] = "no rows"
                continue
            positives = int((y >= 0.5).sum())
            if min(positives, int(y.size) - positives) < MIN_EXAMPLES:
                self.skipped[name] = (
                    f"only {positives} of {int(y.size)} rows fail this way; too few to model "
                    f"without learning the majority answer"
                )
                continue
            base = HistGradientBoostingClassifier(
                max_iter=max_iter,
                learning_rate=0.08,
                max_leaf_nodes=31,
                min_samples_leaf=20,
                l2_regularization=1.0,
                early_stopping=False,
                random_state=seed,
            )
            with single_threaded():
                base.fit(x_train, (y >= 0.5).astype(int))
            vy = np.asarray(y_valid.get(name, []), dtype=np.float64)
            model: Any = base
            if vy.size >= 2 * MIN_EXAMPLES and len(np.unique(vy >= 0.5)) == 2:
                # calibrate on the validation fold: "0.95" must mean 0.95. The booster is frozen,
                # so calibration reshapes its probabilities without refitting it.
                from sklearn.frozen import FrozenEstimator

                calibrated = CalibratedClassifierCV(
                    FrozenEstimator(base), method="isotonic"
                )
                with single_threaded():
                    calibrated.fit(x_valid, (vy >= 0.5).astype(int))
                model = calibrated
            self.classes[name] = model
        return self

    # --------------------------------------------------------------------------------- predicting

    def _slice(self, x: Any) -> Any:
        import numpy as np

        x = np.asarray(x, dtype=np.float64)
        return x[:, self.columns] if self.columns else x

    def predict(self, x: Any) -> dict[str, Any]:
        """P(failure) per modelled class for every row of ``x``."""
        import numpy as np

        x = self._slice(x)
        with single_threaded():
            return {
                name: np.asarray(model.predict_proba(x)[:, 1], dtype=np.float64)
                for name, model in self.classes.items()
            }

    def discard(self, x: Any) -> tuple[Any, list[list[str]]]:
        """(discard mask, reasons) — a hard class above the gate, and nothing else, discards."""
        import numpy as np

        probs = self.predict(x)
        size = int(np.asarray(x).shape[0])
        mask = np.zeros(size, dtype=bool)
        reasons: list[list[str]] = [[] for _ in range(size)]
        for name in HARD_CLASSES:
            p = probs.get(name)
            if p is None:
                continue
            hit = p > self.discard_p
            mask |= hit
            for i in np.nonzero(hit)[0]:
                reasons[int(i)].append(f"{name} p={float(p[int(i)]):.3f}")
        return mask, reasons

    def usable(self, kernel_version: str | None = None) -> bool:
        if kernel_version is None:
            from pingala_kernel import KERNEL_VERSION

            kernel_version = KERNEL_VERSION
        from pingala_surrogate.features import features_hash

        return kernel_version == self.kernel_version and self.feature_hash == features_hash()

    def check(self, kernel_version: str | None = None) -> None:
        from pingala_surrogate.bundle import KernelMismatch

        if not self.usable(kernel_version):
            raise KernelMismatch(
                f"the failure predictor was trained on kernel {self.kernel_version}; "
                f"retrain before using it"
            )


# ------------------------------------------------------------------------------------- audit log


@dataclass
class DiscardLog:
    """Append-only record of every candidate thrown away before geometry.

    The point is auditability: the discard rate is a number someone must be able to check later
    without rerunning anything. One JSON object per line, so a crash truncates at most one entry.
    """

    path: Path | None = None
    counts: dict[str, int] = field(default_factory=dict)
    seen: int = 0

    def record(
        self,
        *,
        stage: str,
        study: str,
        candidates: int,
        discarded: Sequence[int],
        reasons: Sequence[Sequence[str]],
        kernel_version: str,
    ) -> dict[str, Any]:
        self.seen += candidates
        entry: dict[str, Any] = {
            "at": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "stage": stage,
            "study": study,
            "candidates": candidates,
            "discarded": len(discarded),
            "kernel_version": kernel_version,
            "reasons": {},
        }
        for index in discarded:
            for reason in reasons[index] if index < len(reasons) else []:
                key = reason.split(" p=")[0]
                entry["reasons"][key] = entry["reasons"].get(key, 0) + 1
                self.counts[key] = self.counts.get(key, 0) + 1
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, sort_keys=True) + "\n")
        return entry

    def rate(self) -> float:
        total = sum(self.counts.values())
        return round(total / self.seen, 5) if self.seen else 0.0


def audit(path: Path) -> dict[str, Any]:
    """Read a discard log back: how many candidates, how many discarded, by which class."""
    candidates = discarded = 0
    reasons: dict[str, int] = {}
    stages: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        candidates += int(entry.get("candidates") or 0)
        discarded += int(entry.get("discarded") or 0)
        stages[str(entry.get("stage"))] = stages.get(str(entry.get("stage")), 0) + 1
        for key, count in (entry.get("reasons") or {}).items():
            reasons[key] = reasons.get(key, 0) + int(count)
    return {
        "candidates": candidates,
        "discarded": discarded,
        "discard_rate": round(discarded / candidates, 5) if candidates else 0.0,
        "by_reason": dict(sorted(reasons.items())),
        "entries_by_stage": dict(sorted(stages.items())),
    }


__all__ = ["MIN_EXAMPLES", "DiscardLog", "FailurePredictor", "audit"]
