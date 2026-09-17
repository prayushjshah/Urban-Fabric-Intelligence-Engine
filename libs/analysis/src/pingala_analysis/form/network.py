"""Street network metrics: intersection density and orientation entropy."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence

import numpy as np
import shapely
from shapely.geometry import LineString, MultiLineString

from pingala_analysis.context import AnalysisContext
from pingala_analysis.registry import Analysis, Result, log_minmax, register

NODE_SNAP_M = 1e-3
ORIENTATION_BINS = 36


def _key(x: float, y: float) -> tuple[float, float]:
    return (round(x / NODE_SNAP_M) * NODE_SNAP_M, round(y / NODE_SNAP_M) * NODE_SNAP_M)


def node_degrees(lines: Sequence[LineString]) -> dict[tuple[float, float], int]:
    """Node the network (split at crossings) and count incident segment ends per node."""
    if not lines:
        return {}
    noded = shapely.node(MultiLineString([list(ln.coords) for ln in lines]))
    degrees: Counter[tuple[float, float]] = Counter()
    for part in getattr(noded, "geoms", ()):
        coords = list(part.coords)
        for c in (coords[0], coords[-1]):
            degrees[_key(c[0], c[1])] += 1
    return dict(sorted(degrees.items()))


def intersection_count(lines: Sequence[LineString]) -> int:
    """Nodes where three or more street segments meet (bends and dead ends excluded)."""
    return sum(1 for d in node_degrees(lines).values() if d >= 3)


def intersection_density(lines: Sequence[LineString], area_m2: float) -> float:
    """Intersections per km2."""
    if area_m2 <= 0:
        raise ValueError("area must be positive")
    return intersection_count(lines) / (area_m2 / 1e6)


def orientation_entropy(lines: Sequence[LineString], bins: int = ORIENTATION_BINS) -> float:
    """Boeing (2019) street orientation entropy, normalised by ln(bins) to [0, 1].

    Each straight segment contributes its compass bearing and the reverse bearing, weighted by
    length, to ``bins`` equal bins centred on 0 degrees. A perfect N-S/E-W grid gives
    ln(4)/ln(36) ~= 0.387; a uniform spread gives 1. Returns 0 with no segments.
    """
    width = 360.0 / bins
    hist = np.zeros(bins)
    for ln in lines:
        xy = np.asarray(ln.coords, dtype=float)[:, :2]
        d = np.diff(xy, axis=0)
        lengths = np.hypot(d[:, 0], d[:, 1])
        keep = lengths > 0
        bearings = np.degrees(np.arctan2(d[keep, 0], d[keep, 1])) % 360.0
        for b in (bearings, (bearings + 180.0) % 360.0):
            idx = np.floor(((b + width / 2.0) % 360.0) / width).astype(int) % bins
            np.add.at(hist, idx, lengths[keep])
    total = hist.sum()
    if total <= 0:
        return 0.0
    p = hist[hist > 0] / total
    return float(-(p * np.log(p)).sum() / math.log(bins))


@register
class IntersectionDensity(Analysis):
    id = "form.network.intersection_density"
    category = "form"
    title = "Intersection density"
    inputs = ("streets", "tile")
    unit = "per_km2"
    normalisation = log_minmax(1, 1000)

    def compute(self, ctx: AnalysisContext) -> Result:
        lines = [s.geometry for s in ctx.clipped_streets]
        return Result(
            scalar=intersection_density(lines, ctx.tile_area_m2),
            confidence=1.0 if lines else 0.0,
        )


@register
class OrientationEntropy(Analysis):
    id = "form.network.orientation_entropy"
    category = "form"
    title = "Street orientation entropy (normalised)"
    inputs = ("streets",)
    unit = "ratio"

    def compute(self, ctx: AnalysisContext) -> Result:
        lines = [s.geometry for s in ctx.clipped_streets]
        return Result(scalar=orientation_entropy(lines), confidence=1.0 if lines else 0.0)
