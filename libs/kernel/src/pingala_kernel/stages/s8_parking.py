"""Stage 8 — parking: on-street, in the podiums actually built, and basements (kernel 0.7.0).

- **Required** spaces = ``ceil(max(intent ratio, code minimum) x FSI floor area / 100)``: the
  code's parking minimum (e.g. DCPR Reg. 44) is a hard limit and is always provided.
- **On-street**: none when the brief keeps cars out (``car_access_level: none``); otherwise the
  intent's on-street share of the requirement, at most the kerb capacity (collector and local
  streets with a carriageway of 4.5 m or more, one bay per :data:`BAY_LENGTH_M`).
- **Podium**: the parking floor area of the podiums stage 4 built, at :data:`SPACE_M2` gross per
  space (bay plus aisle; a documented default basis, not measured data), up to what is still
  required. Podium spaces beyond the requirement are reported as spare capacity.
- **Basement**: the rest, with the basement levels that takes under the buildings' plots at the
  same area per space (reported, so an unrealistic basement is visible).
"""

from __future__ import annotations

import math

from pingala_kernel.core import Ctx, pval

STAGE = 8
BAY_LENGTH_M = 6.0
#: gross parking floor area per space (m2): a 2.5 x 5 m bay plus its share of the aisle and ramps.
#: A default basis (no measured data), stated in the parking rule.
SPACE_M2 = 25.0


def run(ctx: Ctx) -> None:
    parking = ctx.intent["mobility"].get("parking", {})
    buildings = ctx.state["buildings"]
    built = sum(b.gross_area for b in buildings if b.counts_in_fsi)
    ratio = max(float(pval(parking.get("ratio_per_100m2"), 1.0)), ctx.limits.parking_min_per_100m2)
    required = math.ceil(ratio * built / 100.0)
    mix = parking.get("type_mix", {})
    car_free = pval(ctx.intent["mobility"].get("car_access_level"), "full") == "none"
    share_street = 0.0 if car_free else float(pval(mix.get("on_street"), 0.1))
    kerb = sum(
        e.geom.length
        for e in ctx.state["edges"]
        if e.cls in ("collector", "local") and e.carriageway >= 4.5
    )
    capacity = int(kerb / BAY_LENGTH_M)
    on_street = min(round(required * share_street), capacity)
    podium_m2 = sum(b.gross_area for b in buildings if b.structure == "podium")
    podium_capacity = int(podium_m2 // SPACE_M2)
    podium = min(podium_capacity, max(0, required - on_street))
    basement = max(0, required - on_street - podium)
    plots = {b.parcel_id for b in buildings if b.counts_in_fsi}
    plot_m2 = sum(q.geom.area for q in ctx.state["parcels"] if q.id in plots)
    levels = math.ceil(basement * SPACE_M2 / plot_m2 - 1e-9) if basement and plot_m2 > 0 else 0
    ctx.state["parking"] = {"on_street": on_street, "podium": podium, "basement": basement}
    ctx.state["parking_required"] = required
    ctx.state["parking_detail"] = {
        "required": required,
        "ratio_per_100m2": round(ratio, 3),
        "code_min_per_100m2": round(ctx.limits.parking_min_per_100m2, 3),
        "car_free": car_free,
        "on_street": on_street,
        "on_street_capacity": capacity,
        "podium": podium,
        "podium_floor_area_m2": round(podium_m2, 1),
        "podium_capacity": podium_capacity,
        "basement": basement,
        "basement_levels": levels,
        "space_m2": SPACE_M2,
        "space_basis": (
            f"{SPACE_M2:.0f} m² of parking floor per space (bay, aisle and ramps): a default "
            "basis, not measured data"
        ),
    }
