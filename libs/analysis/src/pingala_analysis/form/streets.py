"""Street cross-section metrics: widths and height-to-width ratio."""

from __future__ import annotations

import statistics
from collections.abc import Sequence

import numpy as np
from shapely import STRtree

from pingala_analysis.context import AnalysisContext, Building, Street
from pingala_analysis.form._util import confidence_from_estimated_share, weighted_median
from pingala_analysis.registry import Analysis, Distribution, Result, log_minmax, register

# Right-open bins [a, b) in metres; the last bin is [45, 100] and absorbs wider streets.
WIDTH_BIN_EDGES: tuple[float, ...] = (0.0, 4.0, 6.0, 8.0, 10.0, 12.0, 15.0, 20.0, 30.0, 45.0, 100.0)

# Buildings whose footprint lies within (width / 2 + depth) of the centreline front the street.
FRONTAGE_DEPTH_M = 12.0


def _estimated_length_share(streets: Sequence[Street]) -> float:
    total = sum(s.geometry.length for s in streets)
    if total <= 0:
        return 0.0
    return float(sum(s.geometry.length for s in streets if s.width_estimated) / total)


def street_median_width(streets: Sequence[Street]) -> float:
    """Length-weighted (lower) median right-of-way width in metres (0 with no streets)."""
    if not streets:
        return 0.0
    return weighted_median([s.width_m for s in streets], [s.geometry.length for s in streets])


def street_width_distribution(
    streets: Sequence[Street], edges: Sequence[float] = WIDTH_BIN_EDGES
) -> tuple[float, ...]:
    """Share of street length per width bin (sums to 1, or all zeros with no streets)."""
    counts = np.zeros(len(edges) - 1)
    for s in streets:
        w = min(max(s.width_m, edges[0]), edges[-1])
        idx = min(int(np.searchsorted(edges, w, side="right")) - 1, len(counts) - 1)
        counts[idx] += s.geometry.length
    total = counts.sum()
    return tuple(float(c) for c in (counts / total if total > 0 else counts))


def street_hw_ratios(
    streets: Sequence[Street], buildings: Sequence[Building], depth_m: float = FRONTAGE_DEPTH_M
) -> list[tuple[Street, float, bool]]:
    """Per street: (street, median fronting building height / width, estimated).

    Fronting buildings intersect a flat-capped buffer of ``width / 2 + depth_m`` around the
    centreline. Streets without fronting buildings are omitted.
    """
    if not streets or not buildings:
        return []
    tree = STRtree([b.footprint for b in buildings])
    out: list[tuple[Street, float, bool]] = []
    for s in streets:
        if s.width_m <= 0:
            continue
        zone = s.geometry.buffer(s.width_m / 2.0 + depth_m, cap_style="flat")
        hits = sorted(int(i) for i in tree.query(zone, predicate="intersects"))
        if not hits:
            continue
        heights = [buildings[i].height_m for i in hits]
        estimated = s.width_estimated or any(buildings[i].height_estimated for i in hits)
        out.append((s, statistics.median(heights) / s.width_m, estimated))
    return out


@register
class StreetMedianWidth(Analysis):
    id = "form.street.median_width"
    category = "form"
    title = "Median street width (length-weighted)"
    inputs = ("streets",)
    unit = "m"
    normalisation = log_minmax(2, 80)

    def compute(self, ctx: AnalysisContext) -> Result:
        streets = ctx.clipped_streets
        share = _estimated_length_share(streets)
        return Result(
            scalar=street_median_width(streets),
            estimated=share > 0,
            confidence=confidence_from_estimated_share(share) if streets else 0.0,
        )


@register
class StreetWidthDistribution(Analysis):
    id = "form.street.width_distribution"
    category = "form"
    title = "Street width distribution (share of street length per width band)"
    inputs = ("streets",)
    output_kind = "distribution"
    unit = "share"

    def compute(self, ctx: AnalysisContext) -> Result:
        streets = ctx.clipped_streets
        share = _estimated_length_share(streets)
        return Result(
            distribution=Distribution(WIDTH_BIN_EDGES, street_width_distribution(streets)),
            estimated=share > 0,
            confidence=confidence_from_estimated_share(share) if streets else 0.0,
        )


@register
class StreetHeightWidthRatio(Analysis):
    id = "form.street.hw_ratio"
    category = "form"
    title = "Street height-to-width ratio (length-weighted median over streets)"
    inputs = ("streets", "buildings")
    unit = "ratio"
    normalisation = log_minmax(0.1, 5)

    def compute(self, ctx: AnalysisContext) -> Result:
        rows = street_hw_ratios(ctx.clipped_streets, ctx.buildings)
        if not rows:
            return Result(scalar=0.0, confidence=0.0)
        lengths = [s.geometry.length for s, _, _ in rows]
        value = weighted_median([r for _, r, _ in rows], lengths)
        est_len = sum(ln for ln, (_, _, e) in zip(lengths, rows, strict=True) if e)
        share = est_len / sum(lengths)
        return Result(
            scalar=value, estimated=share > 0, confidence=confidence_from_estimated_share(share)
        )
