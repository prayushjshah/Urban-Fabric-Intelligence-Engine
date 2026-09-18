"""Building intensity metrics (coverage, FSI, height statistics) and open-space ratio."""

from __future__ import annotations

from collections.abc import Sequence

import shapely
from shapely.geometry import MultiPolygon, Polygon

from pingala_analysis.context import AnalysisContext, Building
from pingala_analysis.form._util import (
    confidence_from_estimated_share,
    valid_areal,
    weighted_mean_std,
)
from pingala_analysis.registry import Analysis, Result, log_minmax, minmax, register


def building_coverage(buildings: Sequence[Building], tile: Polygon | MultiPolygon) -> float:
    """Share of the tile covered by the union of building footprints."""
    if not buildings:
        return 0.0
    footprints = [valid_areal(b.footprint) for b in buildings]
    covered = shapely.union_all([f for f in footprints if not f.is_empty]).intersection(tile).area
    return float(covered / tile.area)


def fsi_buildings(buildings: Sequence[Building]) -> list[Building]:
    """Buildings whose floor area counts in FSI: parking podiums are skipped (RFC-0007)."""
    return [b for b in buildings if b.counts_in_fsi]


def floor_space_index(buildings: Sequence[Building], tile: Polygon | MultiPolygon) -> float:
    """Gross floor area (footprint clipped to tile x floors) divided by tile area.

    Floors are the recorded ``floors`` (above any podium base) when known; podium buildings are
    not counted (parking floors earn no FSI, DCPR Reg. 31(1)(iii))."""
    gfa = sum(
        valid_areal(b.footprint).intersection(tile).area * b.floor_count()
        for b in fsi_buildings(buildings)
    )
    return float(gfa / tile.area)


def height_mean_std(buildings: Sequence[Building]) -> tuple[float, float]:
    """Footprint-area-weighted mean and population std of height; (0, 0) when empty."""
    rows = [(b.height_m, b.footprint.area) for b in buildings if b.footprint.area > 0]
    if not rows:
        return 0.0, 0.0
    return weighted_mean_std([h for h, _ in rows], [a for _, a in rows])


def open_space_ratio(open_space: Sequence[Polygon], tile: Polygon | MultiPolygon) -> float:
    """Share of the tile that is (the union of) open space."""
    if not open_space:
        return 0.0
    parts = [valid_areal(o) for o in open_space]
    union = shapely.union_all([p for p in parts if not p.is_empty])
    return float(union.intersection(tile).area / tile.area)


def _area_share(buildings: Sequence[Building], flag: str) -> float:
    total = sum(b.footprint.area for b in buildings)
    if total <= 0:
        return 0.0
    return float(sum(b.footprint.area for b in buildings if getattr(b, flag)) / total)


def _height_result(ctx: AnalysisContext, value: float) -> Result:
    share = _area_share(ctx.buildings, "height_estimated")
    return Result(
        scalar=value,
        estimated=share > 0,
        confidence=confidence_from_estimated_share(share) if ctx.buildings else 0.0,
    )


@register
class BuildingCoverage(Analysis):
    id = "form.building.coverage"
    category = "form"
    title = "Building coverage"
    inputs = ("buildings", "tile")
    unit = "share"

    def compute(self, ctx: AnalysisContext) -> Result:
        return Result(scalar=building_coverage(ctx.buildings, ctx.tile))


@register
class FloorSpaceIndex(Analysis):
    id = "form.fsi"
    version = "0.2.0"  # RFC-0007: recorded floors above the base; podium buildings skipped
    category = "form"
    title = "Built intensity (FSI)"
    inputs = ("buildings", "tile")
    unit = "ratio"
    normalisation = log_minmax(0.05, 10)

    def compute(self, ctx: AnalysisContext) -> Result:
        share = _area_share(fsi_buildings(ctx.buildings), "floors_estimated")
        return Result(
            scalar=floor_space_index(ctx.buildings, ctx.tile),
            estimated=share > 0,
            confidence=confidence_from_estimated_share(share),
        )


@register
class HeightMean(Analysis):
    id = "form.height.mean"
    category = "form"
    title = "Mean building height (footprint-weighted)"
    inputs = ("buildings",)
    unit = "m"
    normalisation = log_minmax(3, 150)

    def compute(self, ctx: AnalysisContext) -> Result:
        return _height_result(ctx, height_mean_std(ctx.buildings)[0])


@register
class HeightStd(Analysis):
    id = "form.height.std"
    category = "form"
    title = "Building height variation (footprint-weighted std)"
    inputs = ("buildings",)
    unit = "m"
    normalisation = minmax(0, 40)

    def compute(self, ctx: AnalysisContext) -> Result:
        return _height_result(ctx, height_mean_std(ctx.buildings)[1])


@register
class HeightMax(Analysis):
    id = "form.height.max"
    category = "form"
    title = "Tallest building height"
    inputs = ("buildings",)
    unit = "m"
    normalisation = log_minmax(3, 300)

    def compute(self, ctx: AnalysisContext) -> Result:
        return _height_result(ctx, max((b.height_m for b in ctx.buildings), default=0.0))


@register
class OpenSpaceRatio(Analysis):
    id = "form.open_space.ratio"
    category = "form"
    title = "Open-space ratio"
    inputs = ("open_space", "tile")
    unit = "share"

    def compute(self, ctx: AnalysisContext) -> Result:
        return Result(scalar=open_space_ratio(ctx.open_space, ctx.tile))
