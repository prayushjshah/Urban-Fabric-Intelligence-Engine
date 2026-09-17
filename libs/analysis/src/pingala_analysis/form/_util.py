"""Small numeric helpers shared by form metrics."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import shapely
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry


def weighted_median(values: Sequence[float], weights: Sequence[float]) -> float:
    """Lower weighted median: the smallest value whose cumulative weight reaches half the total.

    Deterministic for ties (stable sort). Raises on empty input or non-positive total weight.
    """
    if len(values) == 0 or len(values) != len(weights):
        raise ValueError("values and weights must be non-empty and of equal length")
    v = np.asarray(values, dtype=float)
    w = np.asarray(weights, dtype=float)
    total = float(w.sum())
    if total <= 0:
        raise ValueError("total weight must be positive")
    order = np.argsort(v, kind="stable")
    cum = np.cumsum(w[order])
    idx = int(np.searchsorted(cum, total / 2.0 * (1.0 - 1e-12), side="left"))
    return float(v[order][min(idx, len(v) - 1)])


def weighted_mean_std(values: Sequence[float], weights: Sequence[float]) -> tuple[float, float]:
    """Weighted mean and population standard deviation."""
    v = np.asarray(values, dtype=float)
    w = np.asarray(weights, dtype=float)
    total = float(w.sum())
    if len(v) == 0 or total <= 0:
        raise ValueError("values must be non-empty with positive total weight")
    mean = float((v * w).sum() / total)
    var = float((w * (v - mean) ** 2).sum() / total)
    return mean, float(np.sqrt(max(var, 0.0)))


def confidence_from_estimated_share(share: float) -> float:
    """Measured inputs give 1.0; fully estimated inputs give 0.5."""
    return round(1.0 - 0.5 * min(1.0, max(0.0, share)), 6)


def valid_areal(geom: BaseGeometry) -> Polygon | MultiPolygon | GeometryCollection:
    """Polygonal part of ``geom``, repaired with ``make_valid`` when invalid (bow-ties,
    self-touching rings in surveyed data). Empty collection when nothing areal remains."""
    if geom.is_empty:
        return GeometryCollection()
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    if isinstance(geom, Polygon | MultiPolygon):
        return geom
    polys: list[Polygon] = []
    stack = [geom]
    while stack:
        g = stack.pop()
        if isinstance(g, Polygon):
            polys.append(g)
        elif isinstance(g, MultiPolygon | GeometryCollection):
            stack.extend(g.geoms)
    if not polys:
        return GeometryCollection()
    return MultiPolygon(polys) if len(polys) > 1 else polys[0]
