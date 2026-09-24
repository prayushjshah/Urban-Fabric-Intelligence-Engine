"""The saved boosted trees at run time: bucket a row, walk a tree, score a class.

A model is plain JSON — bin edges, and one flat node table per tree — so the product loads a student
without a machine-learning framework, a GPU or a network call. Fitting is not here; it lives in
``pingala_rnd.distil.trees``, and it writes exactly what this module reads.

The prediction is a vectorised walk down the node table, so scoring a batch costs one pass per level
rather than a Python loop per row. A missing value goes to bin 0, which is a bucket of its own: "the
brief did not say" is a value the trees were fitted on, not a zero standing in for one.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np

MAX_BINS = 32
Loss = Literal["squared", "logistic"]


# ------------------------------------------------------------------------------ binning


def bin_edges(x: np.ndarray, max_bins: int = MAX_BINS) -> np.ndarray:
    """Quantile split points for one feature (strictly increasing, at most ``max_bins - 1``)."""
    finite = x[np.isfinite(x)]
    if finite.size == 0:
        return np.array([], dtype=np.float64)
    uniq = np.unique(finite)
    if uniq.size <= max_bins:
        # the mid-points between the values that actually occur
        return ((uniq[:-1] + uniq[1:]) / 2.0).astype(np.float64)
    qs = np.linspace(0.0, 1.0, max_bins + 1)[1:-1]
    return np.unique(np.quantile(finite, qs)).astype(np.float64)


@dataclass
class Binner:
    """Feature bucketing fitted on the training rows. A missing value goes to bin 0."""

    edges: list[list[float]] = field(default_factory=list)

    @classmethod
    def fit(cls, x: np.ndarray, max_bins: int = MAX_BINS) -> Binner:
        return cls([bin_edges(x[:, j], max_bins).tolist() for j in range(x.shape[1])])

    @property
    def n_bins(self) -> list[int]:
        return [len(e) + 1 for e in self.edges]

    def apply(self, x: np.ndarray) -> np.ndarray:
        out = np.zeros(x.shape, dtype=np.int16)
        for j, e in enumerate(self.edges):
            col = x[:, j]
            col = np.where(np.isfinite(col), col, -np.inf)
            out[:, j] = np.searchsorted(np.asarray(e, dtype=np.float64), col, side="left")
        return out


# ------------------------------------------------------------------------------ one tree


@dataclass
class Node:
    """A split (``feature`` / ``bin_le``: go left when the bin is <= it) or a leaf (``value``)."""

    value: float = 0.0
    feature: int = -1
    bin_le: int = -1
    left: int = -1
    right: int = -1

    def to_json(self) -> list[Any]:
        return [self.value, self.feature, self.bin_le, self.left, self.right]

    @classmethod
    def from_json(cls, row: Sequence[Any]) -> Node:
        return cls(float(row[0]), int(row[1]), int(row[2]), int(row[3]), int(row[4]))


@dataclass
class Tree:
    nodes: list[Node] = field(default_factory=list)
    _flat: tuple[np.ndarray, ...] | None = field(default=None, repr=False, compare=False)

    def flat(self) -> tuple[np.ndarray, ...]:
        """The nodes as five arrays, so a prediction is a vectorised walk, not a Python loop."""
        if self._flat is None:
            self._flat = (
                np.array([n.value for n in self.nodes], dtype=np.float64),
                np.array([n.feature for n in self.nodes], dtype=np.int64),
                np.array([n.bin_le for n in self.nodes], dtype=np.int64),
                np.array([n.left for n in self.nodes], dtype=np.int64),
                np.array([n.right for n in self.nodes], dtype=np.int64),
            )
        return self._flat

    def predict(self, xb: np.ndarray) -> np.ndarray:
        if not self.nodes:
            return np.zeros(xb.shape[0], dtype=np.float64)
        value, feature, bin_le, left, right = self.flat()
        rows = np.arange(xb.shape[0])
        idx = np.zeros(xb.shape[0], dtype=np.int64)
        for _ in range(len(self.nodes)):
            here = feature[idx]
            leaf = here < 0
            if bool(leaf.all()):
                break
            go_left = xb[rows, np.where(leaf, 0, here)] <= bin_le[idx]
            idx = np.where(leaf, idx, np.where(go_left, left[idx], right[idx]))
        return value[idx]

    def to_json(self) -> list[list[Any]]:
        return [n.to_json() for n in self.nodes]

    @classmethod
    def from_json(cls, rows: Sequence[Sequence[Any]]) -> Tree:
        return cls([Node.from_json(r) for r in rows])




def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))


@dataclass
class Booster:
    """One ensemble: squared loss for a number, logistic for one class against the rest."""

    loss: Loss = "squared"
    base: float = 0.0
    rate: float = 0.08
    trees: list[Tree] = field(default_factory=list)

    def raw(self, xb: np.ndarray) -> np.ndarray:
        out = np.full(xb.shape[0], self.base, dtype=np.float64)
        for tree in self.trees:
            out += self.rate * tree.predict(xb)
        return out

    def predict(self, xb: np.ndarray) -> np.ndarray:
        raw = self.raw(xb)
        return _sigmoid(raw) if self.loss == "logistic" else raw

    def to_json(self) -> dict[str, Any]:
        return {"loss": self.loss, "base": self.base, "rate": self.rate,
                "trees": [t.to_json() for t in self.trees]}

    @classmethod
    def from_json(cls, doc: Mapping[str, Any]) -> Booster:
        return cls(doc.get("loss", "squared"), float(doc.get("base", 0.0)),
                   float(doc.get("rate", 0.08)),
                   [Tree.from_json(rows) for rows in doc.get("trees") or []])


@dataclass
class Classifier:
    """One-vs-rest boosters over ``classes``; the prediction is the highest score."""

    classes: list[str] = field(default_factory=list)
    boosters: list[Booster] = field(default_factory=list)

    def scores(self, xb: np.ndarray) -> np.ndarray:
        if not self.boosters:
            return np.zeros((xb.shape[0], 0))
        return np.column_stack([b.raw(xb) for b in self.boosters])

    def predict(self, xb: np.ndarray) -> list[str]:
        if not self.classes:
            return [""] * xb.shape[0]
        if len(self.classes) == 1:
            return [self.classes[0]] * xb.shape[0]
        return [str(self.classes[int(i)]) for i in np.argmax(self.scores(xb), axis=1)]

    def to_json(self) -> dict[str, Any]:
        return {"classes": self.classes, "boosters": [b.to_json() for b in self.boosters]}

    @classmethod
    def from_json(cls, doc: Mapping[str, Any]) -> Classifier:
        return cls(list(doc.get("classes") or []),
                   [Booster.from_json(b) for b in doc.get("boosters") or []])


def save_model(doc: Mapping[str, Any], path: Path) -> str:
    import hashlib

    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(doc, sort_keys=True, separators=(",", ":"))
    path.write_text(body, encoding="utf-8", newline="\n")
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def load_model(path: Path) -> dict[str, Any]:
    return dict(json.loads(path.read_text(encoding="utf-8")))


__all__ = [
    "MAX_BINS",
    "Binner",
    "Booster",
    "Classifier",
    "Loss",
    "Node",
    "Tree",
    "bin_edges",
    "load_model",
    "save_model",
]
