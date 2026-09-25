"""What the user states binds in the kernel (owner, 2026-09-22; RFC-0020).

- A stated FSI is built: in Explore mode the achieved FSI is within 5% of it (up to FSI 7), the
  data's suggested caps (the precedents' upper height, the street envelope, the typology's
  character and climate gaps) yield, and only the safety floors bind (no spacing violation).
- A stated maximum height is the cap: no building above it, and no data-suggested cap is named.
- A named place's block form: chamfered corners and superblocks are built.
- Same inputs, same seed: the same design.
"""

from __future__ import annotations

import copy
import math
from typing import Any

import pytest
from pingala_kernel import STAGES, generate, stated
from pingala_kernel.core import make_ctx
from pingala_kernel.stages.s3_parcels import chamfered
from pingala_kernel.validation import spacing_pairs
from pingala_schema import factories as f
from pingala_schema import iter_errors
from shapely.geometry import box, shape


def _generic_site() -> dict[str, Any]:
    """The factory site (12 ha) with no code pack and no limits of the user's own."""
    s = copy.deepcopy(f.site_context("user-values"))
    s.pop("code_pack", None)
    s.pop("buildable_envelope", None)
    s["user_limits"], s["hard_constraints"] = {}, []
    return s


def _user(value: float, unit: str) -> dict[str, Any]:
    return {
        "value": value,
        "unit": unit,
        "provenance": {"source": "user", "user_ref": {"user_id": f.fid("user:t")}, "note": "t"},
        "locked": False,
    }


def _intent(**massing: dict[str, Any]) -> dict[str, Any]:
    it = copy.deepcopy(f.design_intent("user-values", "confirmed"))
    it["mode"] = "explore"
    it["massing"].update(massing)
    return it


class _B:
    def __init__(self, b: dict[str, Any]) -> None:
        self.id, self.parcel_id = b["id"], b["parcel_id"]
        self.footprint, self.height = shape(b["footprint"]), float(b["height_m"])


def _spacing_violations(v: dict[str, Any]) -> int:
    pairs, _ = spacing_pairs([_B(b) for b in v["buildings"]])
    return len(pairs)


@pytest.mark.parametrize("fsi", [4.0, 7.0])
def test_a_stated_fsi_is_built(fsi: float) -> None:
    site = _generic_site()
    v = generate(_intent(fsi_target=_user(fsi, "ratio")), site, 1)
    assert not list(iter_errors("DesignVariant", v))
    got = v["metrics"]["fsi_achieved"]
    bm = v["metrics"]["block_metrics"]
    assert bm["stated_fsi"]["binds"] is True
    if got < fsi * 0.95:
        # what binds is a safety floor, and it is said with numbers. This is the rule the
        # conformance harness scores the stated FSI by (``checks.SAFETY_CAPS``): a stated amount is
        # either built or its shortfall is named and attributed to a floor the user cannot waive.
        # RFC-0021 moved the FSI 7 case onto this branch: the network now delivers the pedestrian
        # share the intent states, the plots that follow are larger, and on two of them the tower
        # plate shrinks with height (a safety floor) before the last 7% of the floor area fits.
        text = bm["fsi_shortfall"]["text"]
        assert text.startswith(f"You stated FSI {fsi:g}")
        assert "safety" in text or "open spaces that grow with height" in text
        caps = set((bm.get("volume") or {}).get("plots_at_cap") or {})
        assert caps and caps <= {"plot_size", "plate_shrinks_with_height", "brief_height"}
    else:
        assert got == pytest.approx(fsi, rel=0.05), bm.get("fsi_shortfall")
    # the safety floor holds between every pair of buildings
    assert _spacing_violations(v) == 0
    # no data-suggested cap is named
    caps = set((bm.get("volume") or {}).get("plots_at_cap") or {})
    assert not caps & {"intent_height", "street_envelope", "context_gradient"}


def test_a_data_fsi_keeps_the_data_caps() -> None:
    """The same FSI from data (not stated) keeps the precedents' upper height as the cap."""
    site = _generic_site()
    it = _intent()
    node = it["massing"]["fsi_target"]
    node["value"] = 7.0
    assert node["provenance"]["source"] != "user"
    v = generate(it, site, 1)
    top = max(float(b["height_m"]) for b in v["buildings"])
    assert top <= it["massing"]["height_max"]["value"] + 1e-6
    assert "stated_fsi" not in v["metrics"]["block_metrics"]


def test_a_stated_height_is_the_cap() -> None:
    site = _generic_site()
    v = generate(
        _intent(fsi_target=_user(5.0, "ratio"), height_max=_user(60.0, "m")), site, 1
    )
    heights = [float(b["height_m"]) for b in v["buildings"] if b.get("structure") != "podium"]
    assert max(heights) <= 60.0 + 1e-6
    caps = set((v["metrics"]["block_metrics"].get("volume") or {}).get("plots_at_cap") or {})
    assert "intent_height" not in caps


@pytest.mark.parametrize("cap", [30.0, 40.0, 56.0, 72.0])
def test_a_podium_never_lifts_a_tower_past_the_stated_cap(cap: float) -> None:
    """A parking podium lifts the tower it stands under. Without a code pack the podium was
    added with no height check, so a stated cap could be passed by the podium's own height
    (conformance C0101: 56 m stated, 57.6 m built = 17 floors on a 3.2 m podium). A tower can
    also gain floors in the top-up *after* its podium was allowed, which is how C0143 reached
    32.0 m of a stated 30 m; such a tower loses its podium, never its floor area."""
    site = _generic_site()
    v = generate(_intent(fsi_target=_user(7.0, "ratio"), height_max=_user(cap, "m")), site, 1)
    for b in v["buildings"]:
        assert float(b["height_m"]) <= cap + 1e-6, b
        # the podium's height is inside the tower's, not on top of the cap
        assert float(b.get("base_m") or 0.0) + float(b["floors"]) * 3.2 <= cap + 1e-6


def test_height_cap_rules() -> None:
    site = _generic_site()
    ctx = make_ctx(_intent(fsi_target=_user(7.0, "ratio")), site, 1)
    assert stated.fsi_stated(ctx) and stated.data_height_yields(ctx)
    assert stated.height_cap_m(ctx) == stated.MAX_HEIGHT_M
    ctx = make_ctx(_intent(fsi_target=_user(7.0, "ratio"), height_max=_user(90.0, "m")), site, 1)
    assert stated.height_cap_m(ctx) == 90.0 and not stated.data_height_yields(ctx)
    ctx = make_ctx(_intent(), site, 1)
    assert not stated.fsi_stated(ctx)
    assert stated.height_cap_m(ctx) == ctx.intent["massing"]["height_max"]["value"]


def test_free_standing_lots_hold_the_needed_fsi() -> None:
    # a 90 m lot at the safety floor holds about FSI 13; a 40 m lot far less
    assert stated.free_standing_net_fsi(90.0, 300.0) > 12.0
    assert stated.free_standing_net_fsi(40.0, 300.0) < 7.0


# ------------------------------------------------------------------ a named place's block form


def test_chamfered_corners_cut_street_corners() -> None:
    square = box(0, 0, 100, 100)
    cut = chamfered(square, 20.0)
    # four corner triangles of legs 20 / sqrt(2): 4 x 100 m2
    assert square.area - cut.area == pytest.approx(400.0, abs=1.0)
    legs = [
        math.dist(a, b)
        for a, b in zip(cut.exterior.coords[:-1], cut.exterior.coords[1:], strict=True)
    ]
    assert sum(1 for x in legs if abs(x - 20.0) < 0.5) == 4
    # a corner away from any street stays square
    street = box(-10, 0, 0, 100)  # a street along the west side only
    part = chamfered(square, 20.0, street)
    assert square.area - part.area == pytest.approx(200.0, abs=1.0)


def test_chamfer_and_superblocks_are_built() -> None:
    site = _generic_site()
    it = _intent()
    it["blocks"]["corner_chamfer_m"] = _user(20.0, "m")
    it["network"]["superblock"] = _user(3, "count")
    ctx = make_ctx(it, site, 1)
    for _, _, run in STAGES[:3]:
        run(ctx)
    assert ctx.state["corner_chamfer_m"] == 20.0
    sb = ctx.state["superblock"]
    assert sb["blocks_per_side"] == 3
    assert sb["interior_streets"] >= 1
    assert any(e.cls == "pedestrian" for e in ctx.state["edges"])
    v = generate(it, site, 1)
    assert not list(iter_errors("DesignVariant", v))
    bm = v["metrics"]["block_metrics"]
    assert bm["corner_chamfer_m"] == 20.0
    assert bm["superblock"]["blocks_per_side"] == 3


def test_stated_designs_are_deterministic() -> None:
    site = _generic_site()
    it = _intent(fsi_target=_user(6.0, "ratio"))
    it["network"]["superblock"] = _user(3, "count")
    a = generate(it, site, 7)
    b = generate(copy.deepcopy(it), site, 7)
    assert a["content_hash"] == b["content_hash"]
