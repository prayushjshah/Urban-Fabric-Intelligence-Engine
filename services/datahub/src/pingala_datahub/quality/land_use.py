"""Land-use checks: missing land use, and overlapping land uses that disagree."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from shapely.geometry import shape

from pingala_datahub.quality.base import FlagSpec, item_view

#: Share of the smaller polygon two different land uses must overlap to count as a conflict.
CONFLICT_SHARE = 0.2


def check_land_use(items: Iterable[Any], *, cell_key: str) -> list[FlagSpec]:
    views = [item_view(i) for i in items]
    if not views:
        return [
            FlagSpec(
                kind="missing",
                severity="warn",
                layer="land_use",
                message=(
                    "No land use is mapped in this part of the area. Add the zone or land use "
                    "from the Development Plan or local knowledge."
                ),
                evidence={"cell_key": cell_key, "items": 0},
            )
        ]
    flags: list[FlagSpec] = []
    shapes = [(v, shape(v["geometry"])) for v in views if v.get("geometry")]
    for i, (a, ga) in enumerate(shapes):
        for b, gb in shapes[i + 1 :]:
            kind_a, kind_b = a["attributes"].get("kind"), b["attributes"].get("kind")
            if kind_a == kind_b or not ga.intersects(gb):
                continue
            smaller = min(ga.area, gb.area)
            if smaller <= 0:
                continue
            share = ga.intersection(gb).area / smaller
            if share >= CONFLICT_SHARE:
                flags.append(
                    FlagSpec(
                        kind="conflict",
                        severity="warn",
                        layer="land_use",
                        item_ref=a["external_ref"],
                        message=(
                            f"Land use is mapped as both '{kind_a}' and '{kind_b}' here. "
                            "Choose the one that applies."
                        ),
                        evidence={
                            "other_ref": b["external_ref"],
                            "kinds": [kind_a, kind_b],
                            "overlap_share": round(share, 3),
                        },
                    )
                )
    return flags
