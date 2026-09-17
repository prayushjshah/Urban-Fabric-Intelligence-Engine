"""Stage 7 — open space and the non-motorised (walking/cycling) network.

Open space was reserved in stage 3 so parcels avoid it; this stage measures the result and records
the walking network (pedestrian edges plus the footpaths of every street).
"""

from __future__ import annotations

from pingala_kernel.core import Ctx

STAGE = 7


def run(ctx: Ctx) -> None:
    spaces = ctx.state["open_spaces"]
    ctx.state["open_space_ratio"] = min(1.0, sum(s.geom.area for s in spaces) / ctx.site_area)
    edges = ctx.state["edges"]
    ctx.state["nmt_length_m"] = sum(
        e.geom.length * (1 if e.cls == "pedestrian" else 2)
        for e in edges
        if e.cls == "pedestrian" or e.row_width - e.carriageway >= 3.0
    )
