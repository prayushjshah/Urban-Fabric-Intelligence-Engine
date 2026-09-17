"""Block metrics: size and shape."""

from __future__ import annotations

import math
from collections.abc import Sequence

from shapely.geometry import Polygon

from pingala_analysis.context import AnalysisContext
from pingala_analysis.form._util import confidence_from_estimated_share
from pingala_analysis.registry import Analysis, Result, log_minmax, register


def block_mean_area(blocks: Sequence[Polygon]) -> float:
    """Mean block area in m2 (0 when there are no blocks)."""
    if not blocks:
        return 0.0
    return float(sum(b.area for b in blocks) / len(blocks))


def isoperimetric_quotient(polygon: Polygon) -> float:
    """4*pi*A / P^2: 1 for a circle, pi/4 for a square, towards 0 for slivers."""
    perimeter = polygon.length  # exterior + holes
    if perimeter <= 0 or polygon.is_empty:
        return 0.0
    return float(4.0 * math.pi * polygon.area / perimeter**2)


def mean_shape_compactness(blocks: Sequence[Polygon]) -> float:
    if not blocks:
        return 0.0
    return sum(isoperimetric_quotient(b) for b in blocks) / len(blocks)


def _block_result(ctx: AnalysisContext, value: float) -> Result:
    share = ctx.blocks_estimated_share
    return Result(
        scalar=value,
        estimated=bool(ctx.blocks) and share > 0,
        confidence=confidence_from_estimated_share(share) if ctx.blocks else 0.0,
    )


@register
class BlockMeanArea(Analysis):
    id = "form.block.mean_area"
    category = "form"
    title = "Mean block area"
    inputs = ("blocks",)
    unit = "m2"
    normalisation = log_minmax(100, 100_000)

    def compute(self, ctx: AnalysisContext) -> Result:
        return _block_result(ctx, block_mean_area(ctx.blocks))


@register
class BlockShapeCompactness(Analysis):
    id = "form.block.shape_compactness"
    category = "form"
    title = "Block shape compactness (mean isoperimetric quotient)"
    inputs = ("blocks",)
    unit = "ratio"

    def compute(self, ctx: AnalysisContext) -> Result:
        return _block_result(ctx, mean_shape_compactness(ctx.blocks))
