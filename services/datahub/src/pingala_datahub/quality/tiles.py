"""Cell-level checks: missing layers and sparse mapping compared with neighbouring cells."""

from __future__ import annotations

from collections.abc import Mapping
from statistics import median

from pingala_datahub.quality.base import FlagSpec

LAYER_WORDS = {
    "streets": "streets",
    "buildings": "buildings",
    "land_use": "land use",
    "open_space": "parks and open space",
    "trees": "trees",
    "pois": "places",
    "transit": "transit stops",
}
#: A cell is sparse when it has fewer than this share of the neighbours' median building count.
SPARSE_SHARE = 0.25
SPARSE_MIN_NEIGHBOUR_MEDIAN = 20


def check_missing(cell_key: str, layer: str, source_name: str, message: str = "") -> FlagSpec:
    words = LAYER_WORDS.get(layer, layer.replace("_", " "))
    return FlagSpec(
        kind="missing",
        severity="warn" if layer in ("streets", "buildings") else "info",
        layer=layer,
        message=message or f"No {words} came from {source_name} for this part of the area.",
        evidence={"cell_key": cell_key, "source": source_name},
    )


def check_sparse(
    building_counts: Mapping[str, int], street_counts: Mapping[str, int]
) -> list[FlagSpec]:
    """Flag cells whose building count is far below their neighbours' (sparse mapping).

    A cell with streets but no buildings at all is also sparse. Deterministic order by cell key.
    """
    flags: list[FlagSpec] = []
    keys = sorted(building_counts)
    for key in keys:
        count = building_counts[key]
        others = [building_counts[k] for k in keys if k != key]
        neighbour_median = median(others) if others else 0
        streets = street_counts.get(key, 0)
        below_neighbours = (
            neighbour_median >= SPARSE_MIN_NEIGHBOUR_MEDIAN
            and count < SPARSE_SHARE * neighbour_median
        )
        if below_neighbours or (count == 0 and streets >= 3):
            flags.append(
                FlagSpec(
                    kind="sparse",
                    severity="warn",
                    layer="buildings",
                    message=(
                        "Few buildings are mapped here compared with the surroundings, so the "
                        "context may be incomplete. Check against imagery or local knowledge."
                    ),
                    evidence={
                        "cell_key": key,
                        "buildings": count,
                        "neighbour_median": neighbour_median,
                        "streets": streets,
                        "share_threshold": SPARSE_SHARE,
                    },
                )
            )
    return flags
