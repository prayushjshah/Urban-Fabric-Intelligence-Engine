"""Heavy-layer height checks (T064, research D8): flag a building when its height sources
disagree by 3 floors or more.

Sources compared per building of the primary footprint layer (OpenStreetMap):
- the building's own height (OpenStreetMap tags, or the pipeline's estimate);
- matching footprints from other building sources that carry a height (Overture, Microsoft Global
  ML Building Footprints; Google Open Buildings v3 has no heights) — matched when the footprints
  overlap by at least :data:`MATCH_IOU` or one contains the other's centroid;
- the GHSL built-height pixel (100 m, average net building height) containing the building's
  centroid, when that pixel is built up.

Heights are compared in floors (``height_m / 3.2``). Deterministic and explainable: the flag lists
every source value; nothing is estimated here (FR-005, FR-014).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from shapely.geometry import shape
from shapely.strtree import STRtree

from pingala_datahub.quality.base import FlagSpec, item_view

STOREY_M = 3.2
DISAGREEMENT_FLOORS = 3.0
MATCH_IOU = 0.3
CHECK = "height_disagreement"

SOURCE_NAMES = {
    "osm_overpass": "OpenStreetMap",
    "overture_buildings": "Overture Maps",
    "ms_footprints": "Microsoft footprints",
    "google_open_buildings": "Google Open Buildings",
    "ghsl_built_h": "GHSL built height",
}


@dataclass(frozen=True)
class HeightSource:
    """One height value from another source with the footprint (or pixel) it belongs to."""

    source_id: str
    geometry: dict[str, Any]
    height_m: float
    estimated: bool = True
    ref: str = ""


def floors_of(height_m: float) -> float:
    return float(height_m) / STOREY_M


def _describe(source_id: str, height_m: float, floors: float | None = None) -> str:
    name = SOURCE_NAMES.get(source_id, source_id)
    storeys = floors if floors is not None else round(floors_of(height_m))
    if floors is not None:
        return f"{name} {int(storeys)} floors"
    return f"{name} {height_m:g} m (about {int(storeys)} floors)"


def ghsl_sources(items: Iterable[Any]) -> list[HeightSource]:
    """GHSL pixel items (``ghsl_built_h:<cell>:px..``) with a built-up height."""
    out = []
    for raw in items:
        view = item_view(raw)
        attrs = view["attributes"]
        height = attrs.get("anbh_m")
        if view.get("geometry") and height is not None and float(height) > 0:
            out.append(
                HeightSource(
                    "ghsl_built_h", view["geometry"], float(height), True, view["external_ref"]
                )
            )
    return out


def footprint_sources(items: Iterable[Any], source_id: str) -> list[HeightSource]:
    out = []
    for raw in items:
        view = item_view(raw)
        height = view["attributes"].get("height_m")
        if view.get("geometry") and height is not None and float(height) > 0:
            out.append(
                HeightSource(
                    source_id,
                    view["geometry"],
                    float(height),
                    bool(view["attributes"].get("height_estimated", True)),
                    view["external_ref"],
                )
            )
    return out


def check_heights(
    buildings: Iterable[Any],
    others: Sequence[HeightSource],
    *,
    primary_source: str = "osm_overpass",
) -> list[FlagSpec]:
    """Flags for primary buildings whose height sources differ by >= 3 floors."""
    footprints = [o for o in others if o.source_id != "ghsl_built_h"]
    pixels = [o for o in others if o.source_id == "ghsl_built_h"]
    fp_shapes = [shape(o.geometry) for o in footprints]
    px_shapes = [shape(o.geometry) for o in pixels]
    fp_tree = STRtree(fp_shapes) if fp_shapes else None
    px_tree = STRtree(px_shapes) if px_shapes else None

    flags: list[FlagSpec] = []
    for raw in buildings:
        view = item_view(raw)
        attrs = view["attributes"]
        if not view.get("geometry") or attrs.get("height_m") is None:
            continue
        geom = shape(view["geometry"])
        if geom.is_empty or not geom.is_valid:
            continue
        centroid = geom.centroid
        own_floors = attrs.get("floors")
        values: list[dict[str, Any]] = [
            {
                "source": primary_source,
                "height_m": float(attrs["height_m"]),
                "floors": round(floors_of(float(attrs["height_m"])), 1),
                "estimated": bool(attrs.get("height_estimated")),
                "text": _describe(
                    primary_source,
                    float(attrs["height_m"]),
                    float(own_floors) if own_floors else None,
                ),
            }
        ]
        if fp_tree is not None:
            for index in fp_tree.query(geom):
                other = fp_shapes[int(index)]
                union = geom.union(other).area
                iou = geom.intersection(other).area / union if union > 0 else 0.0
                if iou >= MATCH_IOU or other.contains(centroid) or geom.contains(other.centroid):
                    src = footprints[int(index)]
                    values.append(
                        {
                            "source": src.source_id,
                            "ref": src.ref,
                            "height_m": src.height_m,
                            "floors": round(floors_of(src.height_m), 1),
                            "estimated": src.estimated,
                            "text": _describe(src.source_id, src.height_m),
                        }
                    )
        if px_tree is not None:
            for index in px_tree.query(centroid):
                if px_shapes[int(index)].contains(centroid):
                    src = pixels[int(index)]
                    values.append(
                        {
                            "source": src.source_id,
                            "ref": src.ref,
                            "height_m": src.height_m,
                            "floors": round(floors_of(src.height_m), 1),
                            "estimated": True,
                            "text": _describe(src.source_id, round(src.height_m, 1)),
                        }
                    )
                    break
        if len(values) < 2:
            continue
        floors = [v["floors"] for v in values]
        spread = max(floors) - min(floors)
        if spread < DISAGREEMENT_FLOORS:
            continue
        flags.append(
            FlagSpec(
                kind="conflict",
                severity="warn",
                layer="buildings",
                item_ref=view["external_ref"],
                message=(
                    "Sources disagree on this building's height: "
                    + ", ".join(v["text"] for v in values)
                    + ". Check the height or floors."
                ),
                evidence={
                    "check": CHECK,
                    "values": [{k: v[k] for k in v if k != "text"} for v in values],
                    "spread_floors": round(spread, 1),
                    "threshold_floors": DISAGREEMENT_FLOORS,
                },
            )
        )
    return flags
