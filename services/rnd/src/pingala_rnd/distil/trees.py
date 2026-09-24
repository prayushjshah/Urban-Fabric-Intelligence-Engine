"""Gradient-boosted trees, numpy only, deterministic.

Why not a library: the product path must give the same answer for the same input on every machine
and in every release (constitution: determinism per seed). A histogram-boosted tree is small enough
to own, has no native dependency to pin, trains a few thousand rows in seconds on the CPU, and
saves as plain JSON that the engine can load without a machine-learning stack. There is no
randomness anywhere in here: no subsampling, no random feature choice, and ties in a split search
are broken by the lowest feature index and then the lowest bin, so two runs on the same rows give
byte-identical trees.

The maths is the usual second-order (Newton) boosting. For a node holding gradients ``g`` and
hessians ``h`` the leaf value is ``-sum(g) / (sum(h) + lambda)`` and a split's gain is

    GL^2/(HL+lambda) + GR^2/(HR+lambda) - G^2/(H+lambda)

with ``g = pred - y``, ``h = 1`` for squared loss, and ``g = p - y``, ``h = p(1-p)`` for logistic
loss. Features are bucketed into at most :data:`MAX_BINS` quantile bins once, up front, so a split
search is a histogram scan rather than a sort.

Multiclass is one-vs-rest: ``K`` logistic ensembles, the prediction is the highest score. That is
enough for the three label targets (typology, street pattern, car access) and keeps the saved model
readable.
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


@dataclass(frozen=True)
class Grid:
    """Bucketed rows laid out for one vectorised histogram per node.

    Every feature is padded to the same ``width`` bins and offset by its column, so one
    ``np.bincount`` over ``codes[rows]`` gives the gradient histogram of *all* features at once and
    the split search becomes a single array expression instead of a loop over features.
    """

    xb: np.ndarray
    codes: np.ndarray
    width: int
    counts: np.ndarray

    @classmethod
    def of(cls, xb: np.ndarray, n_bins: Sequence[int]) -> Grid:
        width = max(2, int(max(n_bins)) if len(n_bins) else 2)
        cols = np.arange(xb.shape[1], dtype=np.int64) * width
        return cls(xb, xb.astype(np.int64) + cols, width,
                   np.asarray(list(n_bins), dtype=np.int64))

    @property
    def n_features(self) -> int:
        return self.xb.shape[1]


def _histograms(grid: Grid, rows: np.ndarray, g: np.ndarray,
                h: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per-feature, per-bin sums of the gradient, the hessian and the row count."""
    p, w = grid.n_features, grid.width
    flat = grid.codes[rows].ravel()
    total = p * w
    gh = np.bincount(flat, weights=np.repeat(g[rows], p), minlength=total).reshape(p, w)
    hh = np.bincount(flat, weights=np.repeat(h[rows], p), minlength=total).reshape(p, w)
    ch = np.bincount(flat, minlength=total).reshape(p, w)
    return gh, hh, ch


def _best_split(grid: Grid, rows: np.ndarray, g: np.ndarray, h: np.ndarray, *, gs: float,
                hs: float, min_leaf: int, lam: float, min_gain: float) -> tuple[int, int] | None:
    gh, hh, ch = _histograms(grid, rows, g, h)
    gl, hl, cl = np.cumsum(gh, axis=1)[:, :-1], np.cumsum(hh, axis=1)[:, :-1], \
        np.cumsum(ch, axis=1)[:, :-1]
    gr, hr, cr = gs - gl, hs - hl, rows.size - cl
    parent = gs * gs / (hs + lam)
    bins = np.arange(grid.width - 1, dtype=np.int64)[None, :]
    usable = (cl >= min_leaf) & (cr >= min_leaf) & (bins < (grid.counts[:, None] - 1))
    gain = np.where(usable, gl * gl / (hl + lam) + gr * gr / (hr + lam) - parent, -np.inf)
    if not np.isfinite(gain).any():
        return None
    # argmax over the flattened (feature, bin) grid: the lowest feature index and then the lowest
    # bin win a tie, so the same rows always give the same split
    flat = int(np.argmax(gain))
    feature, bin_le = divmod(flat, grid.width - 1)
    if float(gain[feature, bin_le]) <= min_gain:
        return None
    return feature, bin_le


def _grow(grid: Grid, g: np.ndarray, h: np.ndarray, rows: np.ndarray, *, depth: int,
          max_depth: int, min_leaf: int, lam: float, min_gain: float,
          nodes: list[Node]) -> int:
    """Grow one node over ``rows`` and return its index in ``nodes``."""
    gs, hs = float(g[rows].sum()), float(h[rows].sum())
    here = len(nodes)
    nodes.append(Node(value=-gs / (hs + lam)))
    if depth >= max_depth or rows.size < 2 * min_leaf:
        return here
    split = _best_split(grid, rows, g, h, gs=gs, hs=hs, min_leaf=min_leaf, lam=lam,
                        min_gain=min_gain)
    if split is None:
        return here
    feature, bin_le = split
    mask = grid.xb[rows, feature] <= bin_le
    nodes[here].feature, nodes[here].bin_le = feature, bin_le
    nodes[here].left = _grow(grid, g, h, rows[mask], depth=depth + 1, max_depth=max_depth,
                             min_leaf=min_leaf, lam=lam, min_gain=min_gain, nodes=nodes)
    nodes[here].right = _grow(grid, g, h, rows[~mask], depth=depth + 1, max_depth=max_depth,
                              min_leaf=min_leaf, lam=lam, min_gain=min_gain, nodes=nodes)
    return here


def fit_tree(grid: Grid, g: np.ndarray, h: np.ndarray, *, max_depth: int = 3, min_leaf: int = 8,
             lam: float = 1.0, min_gain: float = 1e-9) -> Tree:
    nodes: list[Node] = []
    _grow(grid, g, h, np.arange(grid.xb.shape[0]), depth=0, max_depth=max_depth,
          min_leaf=min_leaf, lam=lam, min_gain=min_gain, nodes=nodes)
    return Tree(nodes)


# ------------------------------------------------------------------------------ the ensemble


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


def fit_booster(grid: Grid, y: np.ndarray, *, loss: Loss = "squared", rounds: int = 150,
                rate: float = 0.08, max_depth: int = 3, min_leaf: int = 8, lam: float = 1.0,
                valid: tuple[np.ndarray, np.ndarray] | None = None,
                patience: int = 20) -> tuple[Booster, dict[str, Any]]:
    """Fit an ensemble. With ``valid`` the trailing rounds that stopped improving it are dropped, so
    the number of trees is chosen on rows the trees were not fitted on rather than by hand."""
    if loss == "logistic":
        p = float(np.clip(y.mean(), 1e-6, 1 - 1e-6))
        base = float(np.log(p / (1 - p)))
    else:
        base = float(y.mean())
    boost = Booster(loss, base, rate, [])
    raw = np.full(y.shape[0], base, dtype=np.float64)
    vraw = (np.full(valid[1].shape[0], base, dtype=np.float64) if valid is not None else None)
    best = (np.inf, 0)
    for _ in range(rounds):
        if loss == "logistic":
            pr = _sigmoid(raw)
            g, h = pr - y, np.maximum(pr * (1 - pr), 1e-6)
        else:
            g, h = raw - y, np.ones_like(y)
        tree = fit_tree(grid, g, h, max_depth=max_depth, min_leaf=min_leaf, lam=lam)
        step = rate * tree.predict(grid.xb)
        if not np.any(step):
            break
        boost.trees.append(tree)
        raw += step
        if valid is not None and vraw is not None:
            vraw += rate * tree.predict(valid[0])
            score = _loss_value(loss, vraw, valid[1])
            if score < best[0] - 1e-9:
                best = (score, len(boost.trees))
            elif len(boost.trees) - best[1] >= patience:
                break
    info: dict[str, Any] = {"rounds": len(boost.trees)}
    if valid is not None and best[1] > 0:
        boost.trees = boost.trees[: best[1]]
        info.update(rounds=best[1], valid_loss=round(best[0], 6))
    return boost, info


def _loss_value(loss: Loss, raw: np.ndarray, y: np.ndarray) -> float:
    if loss == "logistic":
        p = np.clip(_sigmoid(raw), 1e-9, 1 - 1e-9)
        return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
    return float(np.mean((raw - y) ** 2))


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


def fit_classifier(grid: Grid, labels: Sequence[str], *,
                   valid: tuple[np.ndarray, Sequence[str]] | None = None,
                   **kw: Any) -> tuple[Classifier, dict[str, Any]]:
    classes = sorted(set(labels))
    out = Classifier(classes, [])
    info: dict[str, Any] = {"classes": len(classes), "rounds": {}}
    if len(classes) <= 1:
        return out, info
    ys = np.asarray(labels)
    for name in classes:
        y = (ys == name).astype(np.float64)
        vpair = None
        if valid is not None:
            vpair = (valid[0], (np.asarray(valid[1]) == name).astype(np.float64))
        booster, one = fit_booster(grid, y, loss="logistic", valid=vpair, **kw)
        out.boosters.append(booster)
        info["rounds"][name] = one["rounds"]
    return out, info


# ------------------------------------------------------------------------------ saving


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
    "Grid",
    "Node",
    "Tree",
    "bin_edges",
    "fit_booster",
    "fit_classifier",
    "fit_tree",
    "load_model",
    "save_model",
]
