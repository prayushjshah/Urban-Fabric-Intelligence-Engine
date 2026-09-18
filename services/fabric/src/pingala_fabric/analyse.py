"""M2 fabric analysis on real (ingested) tiles.

``context_from_layers`` turns an M1 layer bundle (``pingala-layers/0.1``, local projected metres)
into the shared ``AnalysisContext``; ``analyse_context`` runs the whole form catalogue plus the
``FormVector`` — exactly the code M7 uses to re-analyse generated variants (constitution III).

Estimated inputs stay visible: street widths and building heights carry their flags into the
context, and blocks inherit the estimated share of the street widths that cut them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pingala_analysis import (
    CATALOGUE_VERSION,
    AnalysisContext,
    Building,
    Street,
    feature_analysis_versions,
    form_vector,
    run_many,
)
from pingala_schema import UPS_VERSION
from shapely.geometry import LineString, MultiPolygon, Polygon, shape

LAYERS_FORMAT = "pingala-layers/0.1"
#: Use interior blocks for block metrics when at least this many exist (edge blocks are cut by the
#: tile boundary and would drag the mean area down).
MIN_INTERIOR_BLOCKS = 3
SCHEMA_VERSION = UPS_VERSION  # stamped on vectors; follows the UPS bindings (RFC-0005)


@dataclass(frozen=True, slots=True)
class ContextBasis:
    """How the context was assembled (recorded next to the metrics for traceability)."""

    streets_used: int
    streets_display_only: int
    blocks_used: int
    blocks_basis: str
    blocks_estimated_share: float
    buildings: int
    open_space: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "streets_used": self.streets_used,
            "streets_display_only": self.streets_display_only,
            "blocks_used": self.blocks_used,
            "blocks_basis": self.blocks_basis,
            "blocks_estimated_share": self.blocks_estimated_share,
            "buildings": self.buildings,
            "open_space": self.open_space,
        }


def _polygons(geojson: Mapping[str, Any]) -> list[Polygon]:
    g = shape(geojson)
    if isinstance(g, Polygon):
        return [g]
    if isinstance(g, MultiPolygon):
        return list(g.geoms)
    return []


def context_from_layers(
    bundle: Mapping[str, Any], subject_id: str
) -> tuple[AnalysisContext, ContextBasis]:
    if bundle.get("format") != LAYERS_FORMAT:
        raise ValueError(f"expected a {LAYERS_FORMAT} bundle, got {bundle.get('format')!r}")
    tile = shape(bundle["tile"])
    if not isinstance(tile, Polygon | MultiPolygon):
        raise ValueError("tile must be polygonal")

    streets: list[Street] = []
    length = estimated_length = 0.0
    for s in bundle["streets"]:
        if not s["analysis"]:
            continue
        line = shape(s["geometry"])
        if not isinstance(line, LineString) or line.length <= 0:
            continue
        streets.append(
            Street(
                line, float(s["width_m"]), bool(s["width_estimated"]), s["class"], str(s["osm_id"])
            )
        )
        length += line.length
        estimated_length += line.length if s["width_estimated"] else 0.0

    blocks_all = [(b, p) for b in bundle["blocks"] for p in _polygons(b["geometry"])]
    solid = [(b, p) for b, p in blocks_all if not b.get("sliver", False)]
    interior = [p for b, p in solid if not b["edge"]]
    if len(interior) >= MIN_INTERIOR_BLOCKS:
        blocks, basis = interior, "interior blocks (edge blocks and traffic islands excluded)"
    elif solid:
        blocks, basis = [p for _, p in solid], "all blocks incl. tile-edge blocks (few interior)"
    else:
        blocks, basis = [p for _, p in blocks_all], "all remainders (no street-bounded blocks)"

    buildings = [
        Building(
            footprint=poly,
            height_m=float(b["height_m"]),
            height_estimated=bool(b["height_estimated"]),
            floors=b.get("floors"),
            use=b.get("use"),
            id=str(b.get("osm_id")),
        )
        for b in bundle["buildings"]
        for poly in _polygons(b["geometry"])
    ]
    open_space = [p for o in bundle["open_space"] for p in _polygons(o["geometry"])]
    share = round(estimated_length / length, 6) if length > 0 else 0.0
    ctx = AnalysisContext(
        subject_id=subject_id,
        tile=tile,
        crs=str(bundle["crs"]),
        streets=tuple(streets),
        blocks=tuple(blocks),
        buildings=tuple(buildings),
        open_space=tuple(open_space),
        blocks_estimated_share=share if blocks else 0.0,
    )
    return ctx, ContextBasis(
        streets_used=len(streets),
        streets_display_only=len(bundle["streets"]) - len(streets),
        blocks_used=len(blocks),
        blocks_basis=basis,
        blocks_estimated_share=share,
        buildings=len(buildings),
        open_space=len(open_space),
    )


def analyse_context(ctx: AnalysisContext) -> dict[str, Any]:
    """Run every registered analysis and build the FormVector.

    Returns ``{"metrics": [MetricValue...], "form_vector": FormVector}`` (both UPS-valid).
    """
    metrics = run_many(ctx)
    fv = form_vector(
        ctx,
        version_stamp={
            "schema": SCHEMA_VERSION,
            "analysis_catalogue": CATALOGUE_VERSION,  # deprecated (RFC-0005), kept until UPS 2.0
            "analysis_versions": feature_analysis_versions(),
        },
    )
    return {"metrics": [metrics[k] for k in sorted(metrics)], "form_vector": fv}


def analyse_layers(bundle: Mapping[str, Any], subject_id: str) -> dict[str, Any]:
    ctx, basis = context_from_layers(bundle, subject_id)
    out = analyse_context(ctx)
    out["basis"] = basis.as_dict()
    return out
