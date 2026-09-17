"""Building checks: estimated heights, implausible heights, partial overlaps between sources."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from pingala_datahub.quality.base import FlagSpec, item_view

MIN_HEIGHT_M = 2.5
MAX_HEIGHT_M = 250.0


def _how(source: str) -> str:
    if "tile_median" in source:
        return "assumed from nearby tagged buildings"
    if "class_default" in source or "default_floors" in source:
        return "assumed from the building type"
    return "estimated"


def check_buildings(
    items: Iterable[Any], conflicts: Mapping[str, Mapping[str, Any]] | None = None
) -> list[FlagSpec]:
    """``conflicts``: ``{candidate external_ref: {ref, iou}}`` from footprint deduplication."""
    flags: list[FlagSpec] = []
    for raw in items:
        item = item_view(raw)
        attrs = item["attributes"]
        ref = item["external_ref"]
        height = attrs.get("height_m")
        if height is not None and not (MIN_HEIGHT_M <= float(height) <= MAX_HEIGHT_M):
            flags.append(
                FlagSpec(
                    kind="outlier",
                    severity="high",
                    layer="buildings",
                    item_ref=ref,
                    message=(
                        f"Building height {float(height):g} m is implausible (expected "
                        f"{MIN_HEIGHT_M:g}-{MAX_HEIGHT_M:g} m). Check the height or floors."
                    ),
                    evidence={
                        "height_m": height,
                        "floors": attrs.get("floors"),
                        "height_source": attrs.get("height_source"),
                        "limits_m": [MIN_HEIGHT_M, MAX_HEIGHT_M],
                    },
                )
            )
        if attrs.get("height_estimated"):
            source = str(attrs.get("height_source", ""))
            flags.append(
                FlagSpec(
                    kind="estimated",
                    severity="info",
                    layer="buildings",
                    item_ref=ref,
                    message=(
                        f"Building height {float(height or 0):g} m is {_how(source)}, "
                        "not measured."
                    ),
                    evidence={
                        "height_m": height,
                        "method": source,
                        "estimation": item.get("estimation"),
                    },
                )
            )
        conflict = (conflicts or {}).get(ref)
        if conflict:
            flags.append(
                FlagSpec(
                    kind="conflict",
                    severity="warn",
                    layer="buildings",
                    item_ref=ref,
                    message=(
                        "Two sources draw this building differently (they overlap by "
                        f"{round(float(conflict['iou']) * 100)}%). Keep the better outline."
                    ),
                    evidence={"other_ref": conflict["ref"], "iou": conflict["iou"]},
                )
            )
    return flags
