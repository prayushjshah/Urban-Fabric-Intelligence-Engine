"""Stage 6 — facade parameters: window-to-wall ratios, bays, base-middle-top split, roof."""

from __future__ import annotations

from pingala_kernel.core import Ctx, pval, r3

STAGE = 6


def run(ctx: Ctx) -> None:
    fac = ctx.intent["facade"]
    roof = pval(fac.get("roof_form"), "flat")
    base = int(pval(fac.get("base_floors"), 1))
    top = int(pval(fac.get("top_floors"), 1))
    for b in ctx.state["buildings"]:
        b_base = min(base, b.floors)
        b_top = min(top, max(0, b.floors - b_base))
        b_roof = ("pitched" if b.floors <= 4 else "flat") if roof == "mixed" else roof
        b.facade = {
            "wwr_ground": r3(pval(fac.get("wwr_ground"), 0.4)),
            "wwr_middle": r3(pval(fac.get("wwr_middle"), 0.3)),
            "wwr_top": r3(pval(fac.get("wwr_top"), 0.25)),
            "bay_width_m": r3(pval(fac.get("bay_width"), 5.0)),
            "base_floors": b_base,
            "top_floors": b_top,
            "roof_form": b_roof,
        }
        b.rules.append("R-FAC-WWR")
