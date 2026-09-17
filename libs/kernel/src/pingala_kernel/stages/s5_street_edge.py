"""Stage 5 — street edge: arcades along main streets (setbacks are applied in stage 4)."""

from __future__ import annotations

from pingala_kernel.core import Ctx, pval

STAGE = 5
ARCADE_CLASSES = {
    "none": set(),
    "partial": {"arterial", "collector"},
    "continuous": {"arterial", "collector", "local"},
}


def run(ctx: Ctx) -> None:
    arcade = pval(ctx.intent["street_edge"].get("arcade"), "none")
    classes = ARCADE_CLASSES.get(arcade, set())
    for b in ctx.state["buildings"]:
        if b.frontage_class in classes and b.floors >= 2:
            b.arcade = True
            b.rules.append("R-EDGE-ARCADE")
