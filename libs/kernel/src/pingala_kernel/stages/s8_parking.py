"""Stage 8 — parking allocation by type (on-street, podium, basement)."""

from __future__ import annotations

import math

from pingala_kernel.core import Ctx, pval

STAGE = 8
BAY_LENGTH_M = 6.0


def run(ctx: Ctx) -> None:
    parking = ctx.intent["mobility"].get("parking", {})
    built = sum(b.gross_area for b in ctx.state["buildings"] if b.counts_in_fsi)
    ratio = max(float(pval(parking.get("ratio_per_100m2"), 1.0)), ctx.limits.parking_min_per_100m2)
    required = math.ceil(ratio * built / 100.0)
    mix = parking.get("type_mix", {})
    share_street = float(pval(mix.get("on_street"), 0.1))
    share_podium = float(pval(mix.get("podium"), 0.2))
    kerb = sum(
        e.geom.length
        for e in ctx.state["edges"]
        if e.cls in ("collector", "local") and e.carriageway >= 4.5
    )
    capacity = int(kerb / BAY_LENGTH_M)
    on_street = min(round(required * share_street), capacity)
    podium = round(required * share_podium)
    basement = max(0, required - on_street - podium)
    ctx.state["parking"] = {"on_street": on_street, "podium": podium, "basement": basement}
    ctx.state["parking_required"] = required
