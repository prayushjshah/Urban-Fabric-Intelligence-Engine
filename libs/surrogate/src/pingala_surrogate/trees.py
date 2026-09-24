"""Gradient-boosted trees, one model per measurable output, each with its own uncertainty.

Trees first, on purpose. The inputs are ~90 tabular numbers with missing values and hard
thresholds (a cap binds or it does not); histogram gradient boosting handles all three natively,
trains on a CPU in seconds, and needs no scaling. A neural model earns its place only if trees
plateau — see :mod:`pingala_surrogate.raster` for the dilated-convolution option and the condition
under which it is used.

**Uncertainty, two ways, and the wider of the two wins.**

* *Ensemble spread*: ``members`` boosters differ by seed and by the feature and row subsample they
  see, so their disagreement measures how little the data says about this corner of the space.
* *Quantile heads*: two more boosters fit the 5th and 95th percentile of the target directly, which
  catches the places where the kernel itself is noisy rather than the model ignorant.

The interval handed to the rejection rule is the union of the two, then widened by a factor
calibrated on a validation fold so that the nominal 90% band really covers about 90% of held-out
rows (:meth:`Surrogate.calibrate`). An over-confident interval is the one way this layer could
quietly cost a good design, so the calibration is measured, not assumed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from pingala_surrogate.targets import Target

#: boosters in the spread ensemble; 4 is enough for a usable spread and still trains in seconds
MEMBERS = 4
#: the nominal interval the rejection rule uses
LOW_Q, HIGH_Q = 0.05, 0.95
NOMINAL_COVERAGE = HIGH_Q - LOW_Q


@dataclass
class Prediction:
    """What a surrogate says about a batch of candidates."""

    mean: Any
    lo: Any
    hi: Any
    sigma: Any

    def __len__(self) -> int:
        return int(self.mean.shape[0])


@dataclass
class Surrogate:
    """One measurable output, its ensemble, its quantile heads and its calibrated interval."""

    target: Target
    members: list[Any] = field(default_factory=list)
    quantiles: list[Any] = field(default_factory=list)
    #: multiplier on the half-width, set by :meth:`calibrate` so the 90% band covers 90%
    interval_scale: float = 1.0
    n_train: int = 0

    # ------------------------------------------------------------------------------------ fitting

    def fit(self, x: Any, y: Any, *, seed: int = 0, max_iter: int = 300) -> Surrogate:
        """Fit the ensemble and the quantile heads. Deterministic for a given ``seed``."""
        import numpy as np
        from sklearn.ensemble import (
            HistGradientBoostingClassifier,
            HistGradientBoostingRegressor,
        )

        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        self.n_train = int(x.shape[0])
        self.members = []
        self.quantiles = []
        binary = self.target.kind == "binary"
        for k in range(MEMBERS):
            rng = np.random.default_rng(seed * 1000 + k)
            # bootstrap the rows so the members disagree where the data is thin
            idx = rng.integers(0, x.shape[0], size=x.shape[0]) if k else np.arange(x.shape[0])
            common = {
                "max_iter": max_iter,
                "learning_rate": 0.08,
                "max_leaf_nodes": 31,
                "min_samples_leaf": 20,
                "l2_regularization": 1.0,
                "max_features": 0.8,
                "early_stopping": False,
                "random_state": seed * 1000 + k,
            }
            model: Any = (
                HistGradientBoostingClassifier(**common)
                if binary
                else HistGradientBoostingRegressor(**common)
            )
            target = y[idx]
            if binary and len(np.unique(target)) < 2:
                target = y  # a bootstrap that drew one class only would not fit
                idx = np.arange(x.shape[0])
            model.fit(x[idx], target.astype(int) if binary else target)
            self.members.append(model)
        if not binary:
            for q in (LOW_Q, HIGH_Q):
                model = HistGradientBoostingRegressor(
                    loss="quantile",
                    quantile=q,
                    max_iter=max_iter,
                    learning_rate=0.08,
                    max_leaf_nodes=31,
                    min_samples_leaf=20,
                    early_stopping=False,
                    random_state=seed * 1000 + 900 + int(q * 100),
                )
                model.fit(x, y)
                self.quantiles.append(model)
        return self

    # --------------------------------------------------------------------------------- predicting

    def predict(self, x: Any) -> Prediction:
        """Mean, calibrated 90% interval and the ensemble sigma for every row of ``x``."""
        import numpy as np

        x = np.asarray(x, dtype=np.float64)
        if self.target.kind == "binary":
            stack = np.vstack([m.predict_proba(x)[:, 1] for m in self.members])
            mean = stack.mean(axis=0)
            sigma = stack.std(axis=0)
            half = self.interval_scale * 1.645 * sigma
            return Prediction(
                mean=mean,
                lo=np.clip(mean - half, 0.0, 1.0),
                hi=np.clip(mean + half, 0.0, 1.0),
                sigma=sigma,
            )
        stack = np.vstack([m.predict(x) for m in self.members])
        mean = stack.mean(axis=0)
        sigma = stack.std(axis=0)
        ens_lo, ens_hi = mean - 1.645 * sigma, mean + 1.645 * sigma
        if self.quantiles:
            q_lo, q_hi = self.quantiles[0].predict(x), self.quantiles[1].predict(x)
            lo, hi = np.minimum(ens_lo, q_lo), np.maximum(ens_hi, q_hi)
        else:
            lo, hi = ens_lo, ens_hi
        centre = mean
        half = self.interval_scale * np.maximum(hi - centre, centre - lo)
        return Prediction(mean=mean, lo=centre - half, hi=centre + half, sigma=sigma)

    # -------------------------------------------------------------------------------- calibrating

    def calibrate(self, x: Any, y: Any, *, target_coverage: float = NOMINAL_COVERAGE) -> float:
        """Widen (never narrow below 1.0) the interval until it covers ``target_coverage``.

        Measured on rows the ensemble did not train on. The scale is found by bisection over a
        small grid rather than fitted, so it cannot overfit the validation fold.
        """
        import numpy as np

        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        if x.shape[0] == 0:
            return self.interval_scale
        self.interval_scale = 1.0
        base = self.predict(x)
        centre = base.mean
        half = np.maximum(base.hi - centre, centre - base.lo)
        for scale in (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0, 6.0):
            covered = np.mean((y >= centre - scale * half) & (y <= centre + scale * half))
            if covered >= target_coverage:
                self.interval_scale = float(scale)
                return self.interval_scale
        self.interval_scale = 6.0
        return self.interval_scale

    def coverage(self, x: Any, y: Any) -> float:
        """Share of rows the calibrated interval actually contains."""
        import numpy as np

        p = self.predict(x)
        return float(np.mean((np.asarray(y) >= p.lo) & (np.asarray(y) <= p.hi)))


def fit_surrogate(
    target: Target,
    x_train: Any,
    y_train: Any,
    x_valid: Any,
    y_valid: Any,
    *,
    seed: int = 0,
    max_iter: int = 300,
) -> Surrogate:
    """Fit one surrogate and calibrate its interval on a validation fold it never saw."""
    model = Surrogate(target=target).fit(x_train, y_train, seed=seed, max_iter=max_iter)
    model.calibrate(x_valid, y_valid)
    return model


def importances(model: Surrogate, names: Sequence[str], x: Any, y: Any, *, top: int = 12) -> list[
    tuple[str, float]
]:
    """Permutation importance of the first ensemble member, as a sanity read on the inputs.

    It answers one question worth answering: does the model lean on the parameters an urbanist
    would expect? A surrogate whose FSI depends mostly on ``site_boundary_vertices`` has learned
    the corpus, not the kernel.
    """
    import numpy as np
    from sklearn.inspection import permutation_importance

    if not model.members:
        return []
    result = permutation_importance(
        model.members[0],
        np.asarray(x, dtype=np.float64),
        np.asarray(y),
        n_repeats=3,
        random_state=0,
        scoring=None,
    )
    order = np.argsort(result.importances_mean)[::-1][:top]
    return [(names[int(i)], round(float(result.importances_mean[int(i)]), 5)) for i in order]


__all__ = [
    "HIGH_Q",
    "LOW_Q",
    "MEMBERS",
    "NOMINAL_COVERAGE",
    "Prediction",
    "Surrogate",
    "fit_surrogate",
    "importances",
]
