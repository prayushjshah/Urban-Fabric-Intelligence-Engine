"""W2a (data-driven plan): brief-faithful typologies, no silently empty plots, towers with air.

The live journey on the Mumbai demo site (DCPR) showed a courtyard brief built as informal
fabric with most plots empty, a medieval brief built as slabs (its modelled heights outweighed its
measured form), and towers of which only 39% of the floor area kept k x height to the next
building. These tests pin the fixes on the committed Mumbai demo fixtures.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from pingala_kernel import generate
from pingala_kernel import typology as typ
from pingala_schema import iter_errors
from shapely.geometry import shape

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def mumbai_site() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_site.json").read_text(encoding="utf-8"))


@pytest.fixture
def mumbai_intent() -> dict[str, Any]:
    return json.loads((FIXTURES / "mumbai_demo_intent.json").read_text(encoding="utf-8"))


def _data(value: float, share: float | None = None, kind: str = "precedent") -> dict[str, Any]:
    ref: dict[str, Any] = {
        "level": "global",
        "statistic": "weighted_median",
        "n": 3,
        "datasets": [{"kind": kind, "id": "x"}],
    }
    if share is not None:
        ref["measured_share"] = share
    return {"source": "data", "note": "measured", "data_ref": ref}


def brief(intent: dict[str, Any], text: str, **signals: Any) -> dict[str, Any]:
    out = copy.deepcopy(intent)
    out["summary"] = text
    out["precedents"] = []
    out["brief_reading"] = {
        "brief_id": out["brief_id"],
        "signals": signals,
        "reader": "rules:brief-reader-v1",
    }
    return out


def medieval(intent: dict[str, Any]) -> dict[str, Any]:
    """The medieval brief as W1 built it: Siena / Zurich / Gamla stan measured form, heights
    mostly modelled (28% measured), plot values echoing the typology the builder expected."""
    it = brief(
        intent,
        "A medieval European city with a modern twist that supports car traffic",
        style_keywords=["medieval"],
        car_access="full",
    )
    m, b, e = it["massing"], it["blocks"], it["street_edge"]
    m["height_mean"].update(value=21.2, provenance=_data(21.2, 0.28))
    m["height_max"].update(value=43.0, provenance=_data(43.0, 0.28))
    m["ground_coverage"].update(value=0.46, provenance=_data(0.46, 1.0))
    m["fsi_target"].update(value=2.22, provenance=_data(2.22, 0.66))
    it["network"]["organicness"].update(value=0.96, provenance=_data(0.96, 1.0))
    b["size_min"].update(value=2362.0, provenance=_data(2362.0))
    b["size_max"].update(value=6291.0, provenance=_data(6291.0))
    # values read from the slab profile: they only echo the expected typology
    e["wall_continuity"].update(value=0.05, provenance=_data(0.05, kind="typology_profile"))
    b["parcel_frontage"].update(value=25.5, provenance=_data(25.5, kind="typology_profile"))
    return it


COURTYARD = (
    "Low-rise courtyard housing, three floors maximum, narrow shaded lanes, pedestrian only, "
    "markets on every corner"
)


def courtyard(intent: dict[str, Any]) -> dict[str, Any]:
    it = brief(
        intent,
        COURTYARD,
        style_keywords=["narrow-lanes", "courtyard", "low-rise", "market", "shaded"],
        height="low",
        storeys_max=3,
        courtyards=True,
        car_access="none",
    )
    m = it["massing"]
    m["height_max"]["value"], m["height_mean"]["value"], m["height_min"]["value"] = 9.6, 6.4, 3.2
    return it


# ------------------------------------------------------------------------------ evidence


def test_measured_form_outweighs_modelled_heights(mumbai_intent: dict) -> None:
    it = medieval(mumbai_intent)
    assert typ.evidence_weight(it, "height_mean") == pytest.approx(0.28)
    assert typ.evidence_weight(it, "wall_continuity") == 0.0  # an echo of the expected typology
    assert typ.evidence_weight(it, "ground_coverage") == 1.0
    ev = typ.evidence_scores(it, "hot_humid")
    ranked = sorted(ev.scores, key=lambda t: -ev.scores[t])
    assert ranked[0] == "informal_organic"
    assert ev.scores["slab"] < 0.5 * ev.scores["informal_organic"]
    assert ev.scores["tower_in_park"] < 0.5 * ev.scores["informal_organic"]
    # a measured tall mean height still favours tall typologies
    tall = copy.deepcopy(it)
    tall["massing"]["height_mean"]["provenance"] = {"source": "user", "note": "The brief"}
    tall["summary"], tall["brief_reading"]["signals"] = "towers", {"height": "high"}
    ev_tall = typ.evidence_scores(tall, "hot_humid")
    assert ev_tall.scores["tower_in_park"] > ev_tall.scores["slab"]


def test_medieval_brief_on_dcpr_is_not_slabs(mumbai_intent: dict, mumbai_site: dict) -> None:
    v = generate(medieval(mumbai_intent), mumbai_site, seed=1)
    types = {b.get("typology") for b in v["buildings"]}
    assert "slab" not in types and "tower_in_park" not in types
    assert types & {"informal_organic", "courtyard_house", "closed_perimeter_block"}


def test_street_words_do_not_name_the_buildings(mumbai_intent: dict) -> None:
    it = brief(mumbai_intent, "winding lanes and courtyard houses")
    named = typ.named_in_brief(it)
    assert "courtyard_house" in named and "informal_organic" not in named


# ------------------------------------------------------------------------------ courtyard + DCPR


def test_courtyard_brief_gets_the_dcpr_form_of_courtyard_houses(
    mumbai_intent: dict, mumbai_site: dict
) -> None:
    v = generate(courtyard(mumbai_intent), mumbai_site, seed=1)
    assert not list(iter_errors("DesignVariant", v))
    houses = [b for b in v["buildings"] if b.get("typology") == "courtyard_house"]
    assert len(houses) >= len(v["buildings"]) // 2
    assert all(b["floors"] <= 3 for b in houses)
    with_court = [b for b in houses if len(b["footprint"]["coordinates"]) > 1]
    assert with_court, "courtyard houses keep a court inside each building"
    bm = v["metrics"]["block_metrics"]
    note = bm["typology_adapted"]["courtyard_house"]
    assert note.startswith("Courtyard houses adapted to DCPR open spaces")
    assert v["metrics"]["buildable"]["courtyard_share"] > 0
    # DCPR still wins: every checked rule holds and nothing is left unchecked with the zone set
    assert v["constraint_report"]["passed"] and not v["constraint_report"].get("unchecked")
    rule = next(r for r in v["rules"] if r["id"] == "R-BLK-TYPOLOGY")
    assert "adapted to DCPR open spaces" in rule["rationale"]


def test_no_plot_is_left_empty_silently(mumbai_intent: dict, mumbai_site: dict) -> None:
    for it in (courtyard(mumbai_intent), medieval(mumbai_intent)):
        v = generate(it, mumbai_site, seed=7)
        built = {b["parcel_id"] for b in v["buildings"]}
        pockets = {s["id"] for s in v["open_spaces"]}
        empty = [p["id"] for p in v["parcels"] if p["id"] not in built]
        assert all(f"os-pocket-plot-{pid}" in pockets for pid in empty), empty
        bm = v["metrics"]["buildable"]
        assert bm["plots_open"] == len(empty)
        for pid in empty:  # the pocket open space is the plot itself
            space = next(s for s in v["open_spaces"] if s["id"] == f"os-pocket-plot-{pid}")
            parcel = next(p for p in v["parcels"] if p["id"] == pid)
            assert shape(space["geometry"]).equals_exact(shape(parcel["geometry"]), 0.01)


# ------------------------------------------------------------------------------ towers


def test_towers_keep_air_between_them(mumbai_intent: dict, mumbai_site: dict) -> None:
    it = brief(
        mumbai_intent,
        "Slender residential towers of 20 to 30 storeys standing in a large central park",
        style_keywords=["high-rise"],
        height="high",
        storeys_max=30,
    )
    m = it["massing"]
    m["height_max"]["value"], m["height_mean"]["value"] = 96.0, 31.4
    m["height_variance"]["value"], m["fsi_target"]["value"] = 21.4, 2.4
    v = generate(it, mumbai_site, seed=1)
    bm = v["metrics"]["buildable"]
    assert bm["spacing_violations"] == 0
    assert bm["gap_to_height_ok_share"] >= 0.9
    assert v["constraint_report"]["passed"]
    trade = v["metrics"]["block_metrics"].get("tower_trade")
    assert trade is None or trade["plates_moved"] >= 0
