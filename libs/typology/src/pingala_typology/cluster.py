"""Optional sub-type discovery: k-means on standardised block features (seeded, deterministic).

Reported in ``clusters.json`` (size, centre in real units, rule-label mix) and as the ``cluster``
column of ``blocks.parquet``. Never used for the typology labels: labels stay rule-based and
explainable.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any, Final

import numpy as np

FEATURES: Final = (
    ("coverage", "id"),
    ("frontage_continuity", "id"),
    ("party_wall_share", "id"),
    ("footprint_median_m2", "log"),
    ("height_median_m", "log"),
    ("gap_median_m", "log1p"),
    ("courtyards_per_ha", "log1p"),
    ("orientation_dispersion", "id"),
    ("slab_share", "id"),
    ("building_density_per_ha", "log1p"),
)
SEED: Final = 20260921


def _vector(row: Mapping[str, Any]) -> list[float] | None:
    out = []
    for name, tr in FEATURES:
        v = row.get(name)
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return None
        v = float(v)
        out.append(
            math.log(max(v, 1e-3))
            if tr == "log"
            else math.log1p(max(v, 0.0))
            if tr == "log1p"
            else v
        )
    return out


def kmeans(
    x: np.ndarray, k: int, iters: int = 60, seed: int = SEED
) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    n = len(x)
    centres = [x[int(rng.integers(n))]]
    for _ in range(1, k):  # k-means++
        d2 = np.min(((x[:, None, :] - np.array(centres)[None]) ** 2).sum(-1), axis=1)
        total = d2.sum()
        idx = int(rng.choice(n, p=d2 / total)) if total > 0 else int(rng.integers(n))
        centres.append(x[idx])
    c = np.array(centres)
    labels = np.zeros(n, int)
    for _ in range(iters):
        labels = ((x[:, None, :] - c[None]) ** 2).sum(-1).argmin(1)
        new = np.array([x[labels == j].mean(0) if (labels == j).any() else c[j] for j in range(k)])
        if np.allclose(new, c):
            break
        c = new
    return labels, c


def discover(
    blocks: Sequence[Mapping[str, Any]], k: int = 12
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """``(block_id -> cluster, cluster summaries)`` for blocks with every feature present."""
    rows = [
        (b["block_id"], v, b)
        for b in sorted(blocks, key=lambda r: r["block_id"])
        if (b.get("building_count") or 0) >= 2
        and not b.get("sliver")
        and (v := _vector(b)) is not None
    ]
    if len(rows) < k * 5:
        return {}, []
    x = np.array([v for _, v, _ in rows])
    mu, sd = x.mean(0), x.std(0)
    sd[sd == 0] = 1.0
    labels, _ = kmeans((x - mu) / sd, k)
    assign = {bid: int(lab) for (bid, _, _), lab in zip(rows, labels, strict=True)}
    summaries = []
    for j in range(k):
        members = [b for (_, _, b), lab in zip(rows, labels, strict=True) if lab == j]
        if not members:
            continue
        centre = {
            name: round(float(np.median([float(m[name]) for m in members])), 3)
            for name, _ in FEATURES
        }
        summaries.append(
            {
                "cluster": j,
                "n_blocks": len(members),
                "centre_median": centre,
                "rule_labels": dict(Counter(m["typology"] for m in members).most_common()),
                "cities": dict(Counter(str(m["city"]) for m in members).most_common(6)),
            }
        )
    return assign, summaries
