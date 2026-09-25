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
from pingala_surrogate.threads import single_threaded

#: boosters in the spread ensemble; 4 is enough for a usable spread and still trains in seconds
MEMBERS = 4
#: the nominal interval the rejection rule uses
LOW_Q, HIGH_Q = 0.05, 0.95
NOMINAL_COVERAGE = HIGH_Q - LOW_Q


def usable_columns(x: Any) -> list[int]:
    """Columns a tree can actually split on: at least two distinct values that are not missing.

    The feature contract is deliberately wider than any one corpus — a site with no coverage cap
    has none, and ``corner_chamfer_m`` is absent until a brief names a place that has one. Such a
    column is all-NaN or constant in this corpus, carries no information, and the histogram binner
    cannot even bin it. The model records which columns it kept, so the contract stays fixed while
    the model only ever sees numbers that vary.
    """
    import numpy as np

    x = np.asarray(x, dtype=np.float64)
    keep: list[int] = []
    for j in range(x.shape[1]):
        column = x[:, j]
        finite = column[~np.isnan(column)]
        if finite.size >= 2 and np.unique(finite).size >= 2:
            keep.append(j)
    return keep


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
    #: indices into :data:`pingala_surrogate.features.FEATURE_NAMES` this model actually uses
    columns: list[int] = field(default_factory=list)
    #: index of ``target.offset_feature`` in the full feature vector, if the target has one
    offset_column: int | None = None

    def _slice(self, x: Any) -> Any:
        import numpy as np

        x = np.asarray(x, dtype=np.float64)
        return x[:, self.columns] if self.columns else x

    def _offset(self, x: Any) -> Any:
        """The value this output is measured against, per row (zeros when there is none).

        A row whose ask is missing gets an offset of zero, so it is still learnable — the model
        then predicts the absolute value for that row, which is what "no ask" means.
        """
        import numpy as np

        x = np.asarray(x, dtype=np.float64)
        if self.offset_column is None:
            return np.zeros(x.shape[0])
        return np.nan_to_num(x[:, self.offset_column], nan=0.0)

    # ------------------------------------------------------------------------------------ fitting

    def fit(self, x: Any, y: Any, *, seed: int = 0, max_iter: int = 300) -> Surrogate:
        """Fit the ensemble and the quantile heads. Deterministic for a given ``seed``."""
        import numpy as np
        from sklearn.ensemble import (
            HistGradientBoostingClassifier,
            HistGradientBoostingRegressor,
        )

        from pingala_surrogate.features import FEATURE_NAMES

        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        self.n_train = int(x.shape[0])
        self.columns = usable_columns(x)
        self.offset_column = (
            FEATURE_NAMES.index(self.target.offset_feature)
            if self.target.offset_feature in FEATURE_NAMES
            else None
        )
        y = y - self._offset(x)
        x = self._slice(x)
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
            with single_threaded():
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
                with single_threaded():
                    model.fit(x, y)
                self.quantiles.append(model)
        return self

    # --------------------------------------------------------------------------------- predicting

    def predict(self, x: Any, *, interval: bool = True) -> Prediction:
        """Mean, calibrated 90% interval and the ensemble sigma for every row of ``x``.

        ``interval=False`` skips the two quantile heads. The interval is only needed where a
        rejection decision rests on it; a candidate being *ranked* needs the mean alone, and on a
        hundred thousand candidates those two extra boosters per output are a third of the bill.
        The returned ``lo``/``hi`` then bound the ensemble spread only, which is narrower, so the
        flag is never passed where a discard could follow.
        """
        import numpy as np

        offset = self._offset(x)
        x = self._slice(x)
        with single_threaded():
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
            quantile_bounds = (
                (self.quantiles[0].predict(x), self.quantiles[1].predict(x))
                if self.quantiles and interval
                else None
            )
        mean = stack.mean(axis=0) + offset
        sigma = stack.std(axis=0)
        ens_lo, ens_hi = mean - 1.645 * sigma, mean + 1.645 * sigma
        if quantile_bounds is not None:
            q_lo, q_hi = (bound + offset for bound in quantile_bounds)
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

        y = np.asarray(y, dtype=np.float64)
        if np.asarray(x).shape[0] == 0:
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
    # the members learned ``y - offset``, so the importance must be measured against the same thing
    full = np.asarray(x, dtype=np.float64)
    target = np.asarray(y, dtype=np.float64) - model._offset(full)
    with single_threaded():
        result = permutation_importance(
            model.members[0],
            full[:, model.columns] if model.columns else full,
            target,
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
