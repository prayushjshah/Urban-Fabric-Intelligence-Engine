"""Fitting the boosted trees. The prediction side lives in the product
(:mod:`pingala_intent.distilled.trees`), so a student trained here and a student serving a designer
run the same code over the same saved JSON.

Why not a library: the product path must give the same answer for the same input on every machine
and in every release (constitution: determinism per seed). A histogram-boosted tree is small enough
to own, has no native dependency to pin, trains a few thousand rows in seconds on the CPU, and saves
as plain JSON. There is no randomness anywhere in here: no subsampling, no random feature choice,
and ties in a split search are broken by the lowest feature index and then the lowest bin, so two
runs on the same rows give byte-identical trees.

The maths is the usual second-order (Newton) boosting. For a node holding gradients ``g`` and
hessians ``h`` the leaf value is ``-sum(g) / (sum(h) + lambda)`` and a split's gain is

    GL^2/(HL+lambda) + GR^2/(HR+lambda) - G^2/(H+lambda)

with ``g = pred - y``, ``h = 1`` for squared loss, and ``g = p - y``, ``h = p(1-p)`` for logistic
loss. Features are bucketed into at most ``MAX_BINS`` quantile bins once, up front, so a split
search is a histogram scan rather than a sort.

Multiclass is one-vs-rest: ``K`` logistic ensembles, the prediction is the highest score.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from pingala_intent.distilled.trees import (
    MAX_BINS,
    Binner,
    Booster,
    Classifier,
    Loss,
    Node,
    Tree,
    _sigmoid,
    bin_edges,
    load_model,
    save_model,
)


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
