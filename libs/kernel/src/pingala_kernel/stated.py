"""What the user stated binds (owner's rule, 2026-09-22).

What the user states explicitly is the top of the hierarchy and is honoured; data fills in only
what the user did not say. A value is **stated** when its provenance is ``user`` (the brief, a
chat edit, a value edited on Review) or it is locked.

- **A stated FSI** is the goal: BUA = FSI x site area. The data-suggested limits yield to it:

  - the precedents' upper height (``massing.height_max`` from data) stops being a cap; heights
    are then capped only by :data:`MAX_HEIGHT_M` (the tallest building UPS describes), a stated
    maximum height or, in Comply mode, the code;
  - the model-suggested height policy (the street envelope and the measured context gradient)
    shapes the suggested heights but caps nothing (``heightpolicy.Policy.explicit``);
  - the typology's climate gap-to-height (0.3-0.5 x H between buildings and inside plots) gives
    way to the global safety floor (:data:`SAFETY_GAP_TO_HEIGHT`, ``validation.required_gap``:
    max(3 m, 0.25 H) up to 15 m, max(6 m, 0.3 H) above, max(12 m, 0.3 H) above 24 m);
  - plots are sized for the height the BUA needs (:func:`needed_height_m`), not for the
    precedents' mean height.

- **A stated maximum height** is the cap; no data lowers it (``heightpolicy.explicit_height``).
  The buildings rise to it where the built-up area needs it: the plots are sized for the height
  the FSI goal needs (up to the stated height) with the safety floor's gaps
  (:func:`sized_for_goal`).
- **A typology the data suggests** yields to a stated FSI it could hold only far above its
  character height (``typology.evidence_scores``); a typology the brief names never does.

Only the safety floors, the user's own limits and, in Comply mode, the code pack bind a stated
value, and the design's shortfall names the cap that binds.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pingala_kernel.core import FLOOR_HEIGHT_M, Ctx, pval

#: the tallest building UPS describes (``massing.height_max`` maximum): the height cap when the
#: user states an FSI and no height
MAX_HEIGHT_M = 300.0
#: the safety floor's gap-to-height ratio above 15 m (``validation.required_gap``)
SAFETY_GAP_TO_HEIGHT = 0.3
#: share of the site the buildable blocks take when the blocks are not laid out yet
BLOCK_SHARE_FALLBACK = 0.55
#: lots are sized to hold this multiple of the net FSI needed: real lots are not squares (street
#: set-backs, irregular blocks) and neighbours are placed first
LOT_MARGIN = 1.25


def _stated(node: Any) -> bool:
    if not isinstance(node, dict):
        return False
    src = (node.get("provenance") or {}).get("source")
    return bool(node.get("locked")) or src in ("user", "brief")


def fsi_stated(ctx: Ctx) -> bool:
    """The user stated the FSI (brief, chat edit or Review), or locked it. In Comply mode a
    stated FSI the code capped (provenance ``code``, the brief's reading states an FSI or an
    amount) is still the user's: the code's FSI is then the goal, and the data's suggestions
    yield to it as they would to the stated value."""
    return fsi_stated_in(ctx.intent)


def fsi_stated_in(intent: Mapping[str, Any]) -> bool:
    """:func:`fsi_stated` on an intent (the typology evidence reads the intent alone)."""
    node = (intent.get("massing") or {}).get("fsi_target")
    if _stated(node):
        return True
    if (node or {}).get("provenance", {}).get("source") != "code":
        return False
    said = ((intent.get("brief_reading") or {}).get("signals")) or {}
    return bool(said.get("fsi_target") or said.get("quantities"))


def height_stated(ctx: Ctx) -> bool:
    """The user stated the maximum height, or locked it."""
    return _stated(ctx.intent["massing"].get("height_max"))


def height_from_code(ctx: Ctx) -> bool:
    node = ctx.intent["massing"].get("height_max") or {}
    return (node.get("provenance") or {}).get("source") == "code"


def height_cap_m(ctx: Ctx) -> float:
    """The height cap (m): the stated maximum height, the code's (Comply) or, when the user
    stated the FSI and no height, :data:`MAX_HEIGHT_M` (the data's upper height yields);
    otherwise the intent's maximum height. Never above the site's height limit."""
    hmax = float(pval(ctx.intent["massing"].get("height_max"), 18.0))
    if fsi_stated(ctx) and not height_stated(ctx) and not height_from_code(ctx):
        hmax = max(hmax, MAX_HEIGHT_M)
    return min(hmax, ctx.limits.height_max_m)


def data_height_yields(ctx: Ctx) -> bool:
    """The intent's data-suggested maximum height is not the cap (module doc)."""
    return fsi_stated(ctx) and not height_stated(ctx) and not height_from_code(ctx)


def sized_for_goal(ctx: Ctx) -> bool:
    """The plots are sized for the height the built-up area needs, with the safety floor's gaps
    only: the user stated the FSI, or stated a maximum height (then the data's FSI target is the
    goal the buildings rise to, up to the stated height)."""
    return fsi_stated(ctx) or height_stated(ctx)


def needed_height_m(ctx: Ctx, coverage: float) -> float | None:
    """The height (m) the FSI goal needs on the buildable blocks at ``coverage`` (None unless
    :func:`sized_for_goal`): FSI x site area / (block area x coverage) floors."""
    if not sized_for_goal(ctx):
        return None
    fsi = float(pval(ctx.intent["massing"].get("fsi_target"), 1.5))
    fsi = min(fsi, ctx.limits.fsi_max)
    # the buildable block area stage 3 laid out (``s3_parcels.assign_typologies``)
    area = float(ctx.state.get("buildable_m2") or 0.0)
    if area <= 0:
        area = ctx.site_area * BLOCK_SHARE_FALLBACK
    cov = max(0.05, min(1.0, coverage))
    floors = fsi * ctx.site_area / (area * cov)
    return floors * FLOOR_HEIGHT_M


def net_fsi_needed(ctx: Ctx) -> float | None:
    """The FSI the buildable blocks must carry for the goal (None unless :func:`sized_for_goal`)."""
    if not sized_for_goal(ctx):
        return None
    fsi = min(float(pval(ctx.intent["massing"].get("fsi_target"), 1.5)), ctx.limits.fsi_max)
    area = float(ctx.state.get("buildable_m2") or 0.0) or ctx.site_area * BLOCK_SHARE_FALLBACK
    return fsi * ctx.site_area / area


def free_standing_net_fsi(side: float, cap_m: float) -> float:
    """The most FSI a square lot of ``side`` m holds with one free-standing building whose gap to
    its neighbours is the safety floor (half of it inside the lot on every side), up to
    ``cap_m`` tall: max over floors n of n x (side - required_gap(H, H))^2 / side^2."""
    from pingala_kernel.validation import required_gap

    best = 0.0
    for n in range(1, int(cap_m / FLOOR_HEIGHT_M + 1e-9) + 1):
        plate = side - required_gap(n * FLOOR_HEIGHT_M, n * FLOOR_HEIGHT_M)
        if plate < 12.0:
            break
        best = max(best, n * plate * plate / (side * side))
    return best


def lot_side_m(ctx: Ctx, least: float, margin: float = LOT_MARGIN) -> float:
    """The lot side (m) a free-standing typology needs so its lots hold the stated FSI
    (:func:`free_standing_net_fsi`), at least ``least``; ``least`` when the FSI is not stated or
    no lot up to 200 m holds it (the shortfall then names the plot size)."""
    need = net_fsi_needed(ctx)
    if need is None:
        return least
    cap = height_cap_m(ctx)
    side = max(least, 20.0)
    while side <= 200.0:
        if free_standing_net_fsi(side, cap) >= need * margin:
            return side
        side += 2.0
    return max(least, 200.0)


__all__ = [
    "BLOCK_SHARE_FALLBACK",
    "MAX_HEIGHT_M",
    "SAFETY_GAP_TO_HEIGHT",
    "data_height_yields",
    "free_standing_net_fsi",
    "fsi_stated",
    "height_cap_m",
    "height_from_code",
    "height_stated",
    "lot_side_m",
    "needed_height_m",
    "net_fsi_needed",
    "sized_for_goal",
]
