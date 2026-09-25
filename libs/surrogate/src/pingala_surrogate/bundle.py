"""A trained bundle, and the one thing it refuses to do: run against a different kernel.

A surrogate learns a particular kernel's behaviour. The kernel is the ground truth, and when it
changes — a height-policy fix, a new typology, a different order of stages — the response surface
moves under the model. A stale surrogate then rejects candidates the new kernel would have built
well, silently, and nobody sees it in a metric because the metric is measured by the surrogate.

So the binding is mechanical, not a convention: every :class:`Bundle` stores the kernel version it
learned, and :meth:`Bundle.check` raises :class:`KernelMismatch` when the installed kernel differs.
The search stack calls it once per study and falls back to the plain kernel search if it raises.
The feature contract is bound the same way: a bundle trained on another feature list refuses too.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pingala_surrogate import SURROGATE_VERSION
from pingala_surrogate.features import FEATURE_NAMES, features_hash
from pingala_surrogate.targets import TARGET_BY_NAME
from pingala_surrogate.trees import Surrogate

BUNDLE_FILE = "surrogates.joblib"
CARD_FILE = "model-card.json"


class KernelMismatch(RuntimeError):
    """The installed kernel is not the kernel this bundle learned. Retrain before using it."""


class FeatureMismatch(RuntimeError):
    """The feature contract changed since this bundle was trained. Retrain before using it."""


@dataclass
class Bundle:
    """Trained surrogates plus the provenance that makes them safe to use."""

    kernel_version: str
    dataset_hash: str
    corpus_label: str
    trained_at: str
    rows_train: int
    rows_valid: int
    rows_heldout: int
    features: tuple[str, ...] = FEATURE_NAMES
    feature_hash: str = ""
    surrogate_version: str = SURROGATE_VERSION
    models: dict[str, Surrogate] = field(default_factory=dict)
    #: held-out error table, written by :mod:`pingala_surrogate.report`
    metrics: dict[str, Any] = field(default_factory=dict)
    notes: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.feature_hash:
            self.feature_hash = features_hash()

    # ------------------------------------------------------------------------------------ binding

    def check(self, kernel_version: str | None = None) -> None:
        """Raise unless this bundle may be used with the installed kernel and feature contract."""
        if kernel_version is None:
            from pingala_kernel import KERNEL_VERSION

            kernel_version = KERNEL_VERSION
        if kernel_version != self.kernel_version:
            raise KernelMismatch(
                f"surrogates were trained on kernel {self.kernel_version} but kernel "
                f"{kernel_version} is installed; retrain before using them "
                f"(pingala surrogate train)"
            )
        if self.feature_hash != features_hash():
            raise FeatureMismatch(
                f"surrogates were trained on feature contract {self.feature_hash} but "
                f"{features_hash()} is installed; retrain before using them"
            )

    def usable(self, kernel_version: str | None = None) -> bool:
        """``True`` when :meth:`check` would pass — for a caller that wants to degrade, not fail."""
        try:
            self.check(kernel_version)
        except (KernelMismatch, FeatureMismatch):
            return False
        return True

    # --------------------------------------------------------------------------------- predicting

    def predict(
        self,
        x: Any,
        *,
        names: Sequence[str] | None = None,
        intervals: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """The requested targets' predictions for the rows of ``x`` (kernel checked first).

        ``names`` limits which outputs are computed at all; ``intervals`` limits which of them pay
        for their quantile heads. Both default to everything, because a caller that has not thought
        about it should get the full, safe answer.
        """
        self.check()
        if names is None:
            names = list(self.models)
        wanted = list(self.models) if intervals is None else list(intervals)
        return {
            name: self.models[name].predict(x, interval=name in wanted)
            for name in names
            if name in self.models
        }

    def usable_targets(self) -> list[str]:
        """Targets whose held-out error is inside the threshold the metric needs.

        A surrogate that misses by more than the decision it feeds is not used for that decision.
        This is the list the rejection rule and the search stack are allowed to act on.
        """
        out = []
        for name, model in self.models.items():
            row = (self.metrics.get("targets") or {}).get(name) or {}
            error = row.get("mae" if model.target.kind == "regression" else "error_rate")
            if error is not None and float(error) <= model.target.threshold:
                out.append(name)
        return out

    # ------------------------------------------------------------------------------------ storage

    def save(self, directory: Path) -> Path:
        """Write the bundle and a human-readable model card beside it."""
        import joblib

        directory.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, directory / BUNDLE_FILE, compress=3)
        (directory / CARD_FILE).write_text(
            json.dumps(self.card(), indent=1, default=str) + "\n", encoding="utf-8"
        )
        return directory / BUNDLE_FILE

    @staticmethod
    def load(directory: Path) -> Bundle:
        import joblib

        bundle = joblib.load(directory / BUNDLE_FILE)
        if not isinstance(bundle, Bundle):
            raise TypeError(f"{directory / BUNDLE_FILE} does not hold a surrogate bundle")
        return bundle

    def card(self) -> dict[str, Any]:
        """The model card: what it learned, from what, how well, and what it may decide."""
        return {
            "surrogate_version": self.surrogate_version,
            "kernel_version": self.kernel_version,
            "corpus_label": self.corpus_label,
            "dataset_hash": self.dataset_hash,
            "feature_hash": self.feature_hash,
            "trained_at": self.trained_at,
            "rows": {
                "train": self.rows_train,
                "valid": self.rows_valid,
                "heldout": self.rows_heldout,
            },
            "features": len(self.features),
            "targets": sorted(self.models),
            "interval_scale": {
                name: model.interval_scale for name, model in sorted(self.models.items())
            },
            "usable_targets": self.usable_targets(),
            "thresholds": {
                name: {
                    "threshold": TARGET_BY_NAME[name].threshold,
                    "why": TARGET_BY_NAME[name].threshold_note,
                }
                for name in sorted(self.models)
                if name in TARGET_BY_NAME
            },
            "metrics": self.metrics,
            "notes": self.notes,
            "rules": [
                "surrogates filter; the kernel decides geometry and compliance",
                "nothing subjective is an input",
                "a kernel change blocks this bundle until it is retrained",
            ],
        }


def find_bundle(directory: Path | None = None) -> Bundle | None:
    """Load the bundle at ``directory`` (or ``PINGALA_SURROGATES``), or ``None`` if there is none.

    Returning ``None`` rather than raising is deliberate: the product must run with no surrogates
    at all, exactly as it does today.
    """
    import os

    root = directory or Path(os.environ.get("PINGALA_SURROGATES", ""))
    if not root or not (root / BUNDLE_FILE).exists():
        return None
    try:
        return Bundle.load(root)
    except Exception:
        return None


def describe(bundle: Mapping[str, Any] | Bundle) -> str:
    card = bundle.card() if isinstance(bundle, Bundle) else dict(bundle)
    return json.dumps(card, indent=1, default=str)


__all__ = [
    "BUNDLE_FILE",
    "CARD_FILE",
    "Bundle",
    "FeatureMismatch",
    "KernelMismatch",
    "describe",
    "find_bundle",
]
