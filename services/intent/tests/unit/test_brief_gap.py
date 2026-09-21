"""Brief drives design, brief-vs-code conflicts for design-dependent rules, and "asked vs
delivered" after generation (Constitution V: the gap between brief and code is never silent)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from pingala_codepacks import evaluate
from pingala_intent import app
from pingala_intent.app import retrieve
from pingala_intent.builder import Builder
from pingala_intent.conflicts import add_code_conflicts, apply_limits, collect_limits, parking_rule
from pingala_intent.estimate import CUE_QUANTILE
from pingala_intent.gap import brief_gap
from pingala_intent.mock import create_app
from pingala_intent.signals import BriefSignals, SignalView, merge_signals, read_brief_rules
from pingala_schema import iter_errors
from pingala_schema.factories import fid

REPO = Path(__file__).resolve().parents[4]
BRIEF_A = "medieval European city, modern twist, cars"
BRIEF_B = (
    "Dense tower district, 40-storey residential towers on a strict grid, big central park, "
    "no cars, lots of trees"
)
BRIEF_C = (
    "Low-rise courtyard housing, three floors maximum, narrow shaded lanes, pedestrian only, "
    "markets on every corner"
)
INPUTS = {
    "area_type": "suburbs",
    "zone": "residential",
    "road_width_m": 18,
    "plot_area_m2": 115770,
    "plot_width_m": 330,
    "plot_depth_m": 360,
}
STREET_CLAUSE = "Reg. 19(2), Table No 6; Reg. 19(3)(b)(i)"


def _site() -> dict[str, Any]:
    ev = evaluate("dcpr", INPUTS, subject_id="S1")
    return {
        "id": fid("site:gap"),
        "code_pack": {"id": "dcpr", "version": ev.version, "inputs": dict(INPUTS)},
        "hard_constraints": [*ev.hard_constraints, *ev.design_constraints],
    }


def _intent(brief: str, site: dict[str, Any] | None = None) -> dict[str, Any]:
    signals = read_brief_rules(brief)
    intent = Builder(retrieve(app.knowledge_store(), brief, signals), signals, None).build(
        project_id=fid("p"), brief_id=fid("b"), site_context_id=fid("s"), model_id="rules:test"
    )
    if site is not None:
        apply_limits(intent, collect_limits(site, None, fid("u")))
        add_code_conflicts(intent, site)
    assert [e.message for e in iter_errors("DesignIntent", intent)] == []
    return intent


# ------------------------------------------------------------------------ brief drives design


def test_rule_reader_picks_up_design_cues() -> None:
    b = SignalView(read_brief_rules(BRIEF_B))
    assert {"central-park", "tree-lined", "grid"} <= set(b.style_keywords)
    assert b.car_access == "none" and b.storeys_max == 40 and b.height == "high"
    c = SignalView(read_brief_rules(BRIEF_C))
    assert "shaded" in c.style_keywords and c.car_access == "none" and c.storeys_max == 3
    a = SignalView(read_brief_rules(BRIEF_A))
    assert not {"central-park", "tree-lined", "shaded"} & set(a.style_keywords)


def test_model_keywords_keep_the_rule_readers_design_cues() -> None:
    model = BriefSignals(style_keywords=["towers", "park"], car_access="none")
    merged, filled = merge_signals(model, read_brief_rules(BRIEF_B))
    keywords = SignalView(merged).style_keywords
    assert keywords[:2] == ["towers", "park"]
    assert {"central-park", "tree-lined", "grid"} <= set(keywords)
    assert "high-rise" not in keywords  # only design cues are added, not every rule keyword
    assert "style_keywords" not in filled


def _cue(param: dict[str, Any], quantile: float) -> None:
    """A brief cue: ``user`` (the brief author) provenance, the value a stated quantile of the
    measured library distribution (RFC-0014 ``data_ref``)."""
    prov = param["provenance"]
    assert prov["source"] == "user" and prov["note"].startswith("The brief")
    assert prov["data_ref"]["statistic"] == "quantile"
    assert prov["data_ref"]["quantile"] == quantile and prov["data_ref"]["n"] >= 3


def test_brief_moves_open_space_trees_grid_and_parking() -> None:
    a, b, c = _intent(BRIEF_A), _intent(BRIEF_B), _intent(BRIEF_C)
    _cue(b["open_space"]["ratio"], CUE_QUANTILE["central-park"])
    assert b["open_space"]["ratio"]["value"] > a["open_space"]["ratio"]["value"]
    assert b["open_space"]["hierarchy"][0] == "green"  # the kernel carves a central park
    tree_b = b["open_space"]["tree_cover_target"]
    assert tree_b["provenance"]["source"] == "user" and tree_b["provenance"]["data_ref"]
    _cue(b["network"]["organicness"], CUE_QUANTILE["grid"])
    assert b["network"]["organicness"]["value"] < 0.2 < a["network"]["organicness"]["value"]
    mix = b["mobility"]["parking"]["type_mix"]
    assert mix["on_street"]["value"] == 0 and mix["basement"]["value"] > mix["podium"]["value"]
    assert b["mobility"]["car_access_level"]["value"] == "none"
    assert c["mobility"]["car_access_level"]["value"] == "none"
    _cue(c["mobility"]["pedestrian_only_share"], CUE_QUANTILE["car-free"])
    # the plain brief keeps its data: no cue, no brief provenance
    assert a["open_space"]["hierarchy"][0] != "green"
    for param in (a["open_space"]["tree_cover_target"], a["open_space"]["ratio"]):
        assert param["provenance"]["source"] == "data"
    assert a["mobility"]["parking"]["type_mix"]["on_street"]["value"] > 0


# ------------------------------------------------------------------------ conflicts at Review


def test_tall_car_free_brief_gets_street_and_parking_conflicts() -> None:
    intent = _intent(BRIEF_B, _site())
    by_kind = {c.get("rule_kind"): c for c in intent["conflicts"]}
    street = by_kind["road_width_min"]
    assert street["kind"] == "brief_vs_code"
    assert street["code_ref"] == {
        "pack": "dcpr",
        "clause": STREET_CLAUSE,
        "rule_id": "dcpr.19.table6.min_road_width",
    }
    assert "18 m wide" in street["message"] and "32 m (10 floors)" in street["message"]
    assert "car-free lanes" in street["message"]
    assert street["constraint_ref"] in {h["id"] for h in _site()["hard_constraints"]}
    parking = by_kind["parking_min"]
    assert parking["code_ref"]["rule_id"] == "dcpr.44.2.table21.residential_tenements_per_space"
    assert parking["code_ref"]["clause"] == "Reg. 44(2), Table No 21, Sr. 1(i)"
    assert "no cars" in parking["message"] and "underground" in parking["message"]
    # values are never changed by these conflicts: the kernel caps per building
    assert intent["massing"]["height_max"]["value"] == 128.0


def test_no_design_conflicts_for_modest_briefs_or_without_a_code_pack() -> None:
    a = _intent(BRIEF_A, _site())
    assert "parking_min" not in {c.get("rule_kind") for c in a["conflicts"]}
    for conflict in a["conflicts"]:  # the data-driven heights may meet the code: always cited
        if conflict.get("rule_kind") == "road_width_min":
            assert conflict["code_ref"]["pack"] == "dcpr"
    c = _intent(BRIEF_C, _site())
    assert "road_width_min" not in {x.get("rule_kind") for x in c["conflicts"]}
    assert "parking_min" in {x.get("rule_kind") for x in c["conflicts"]}  # pedestrian only
    b = _intent(BRIEF_B, {"hard_constraints": []})
    assert not {"road_width_min", "parking_min"} & {x.get("rule_kind") for x in b["conflicts"]}


def test_parking_rule_matches_the_pack_file() -> None:
    rule = parking_rule("dcpr")
    assert rule is not None
    docs = yaml.safe_load((REPO / "libs/codepacks/rules/dcpr/44-parking.yaml").read_text("utf-8"))
    found = next(r for r in docs["rules"] if r["id"] == rule["rule_id"])
    assert found["clause"] == rule["clause"] and found["applies_to"]["use"] == "residential"
    assert rule["review_status"] == found["review"]["status"]


# ------------------------------------------------------------------------ asked vs delivered


def _square(x: float, y: float, size: float = 20.0) -> dict[str, Any]:
    ring = [[x, y], [x + size, y], [x + size, y + size], [x, y + size], [x, y]]
    return {"type": "Polygon", "coordinates": [ring]}


def _variant(intent: dict[str, Any], **metrics: Any) -> dict[str, Any]:
    floors = metrics.pop("floors", 10)
    block = {
        "tree_count": 1061,
        "tree_cover_ratio": 0.419,
        "central_park_m2": 32000.0,
        "height_limited_buildings": 28,
        "height_limit_clause": STREET_CLAUSE,
        "street_needed_m": 18.0,
        "widest_street_m": 6.6,
    }
    block.update(metrics.pop("block", {}))
    return {
        "id": fid("variant:gap"),
        "intent_id": intent["id"],
        "buildings": [
            {"id": "bl-1", "floors": floors, "height_m": floors * 3.2, "footprint": _square(0, 0)},
            {
                "id": "bl-2",
                "floors": min(5, floors),
                "height_m": min(5, floors) * 3.2,
                "footprint": _square(40, 0),
            },
            {
                "id": "bl-3",
                "floors": 3,
                "height_m": 9.6,
                "structure": "podium",
                "use": "parking",
                "footprint": _square(80, 0),
            },
        ],
        "network": {
            "edges": [
                {
                    "class": "lane",
                    "geometry": {"type": "LineString", "coordinates": [[0, 0], [100, 0]]},
                },
                {
                    "class": "pedestrian",
                    "geometry": {"type": "LineString", "coordinates": [[0, 0], [0, 300]]},
                },
            ]
        },
        "parking": {"on_street": 0, "podium": 424, "basement": 788},
        "metrics": {
            "fsi_achieved": 1.261,
            "open_space_ratio": 0.386,
            "parking_provided": 1212,
            "block_metrics": block,
            **metrics,
        },
        "constraint_report": {"passed": True, "violations": []},
    }


def test_gap_explains_towers_parking_and_density_for_brief_b() -> None:
    site = _site()
    intent = _intent(BRIEF_B, site)
    gap = brief_gap(intent, _variant(intent), site)
    items = {i["topic"]: i for i in gap["items"]}
    height = items["height"]
    assert height["status"] == "limited"
    assert height["text"] == (
        "You asked for 40-storey towers. Here the rules allow about 10 floors: DCPR Reg. 19(2), "
        "Table No 6 asks for an 18 m access street for that height, and the car-free lanes are "
        "6.6 m wide. So towers stop at 32 m."
    )
    reason = height["reason"]
    assert reason["kind"] == "road_width_min" and reason["source"] == "code"
    assert reason["code_ref"]["rule_id"] == "dcpr.19.table6.min_road_width"
    assert reason["review_status"] == "needs_expert_review"
    assert gap["headline"] == height["text"] and gap["limited"] == 3

    cars = items["cars"]
    assert cars["status"] == "limited" and "1,212 spaces" in cars["text"]
    assert "DCPR Reg. 44(2), Table No 21, Sr. 1(i) still requires parking" in cars["text"]
    assert "none on the streets" in cars["text"]
    assert cars["reason"]["kind"] == "parking_min"
    assert cars["reason"]["review_status"] == "needs_expert_review"

    assert items["density"]["status"] == "limited"
    assert "FSI 1.3" in items["density"]["text"] and "held back" in items["density"]["text"]
    assert items["open_space"]["status"] == "met" and "3.2 ha park" in items["open_space"]["text"]
    assert items["trees"] == {
        "topic": "trees",
        "asked": "Lots of trees",
        "delivered": "1,061 trees, 42% shade",
        "status": "met",
        "text": "Lots of trees: about 1,061 trees shade 42% of the site.",
    }
    assert [i["topic"] for i in gap["items"]] == [
        "height",
        "cars",
        "density",
        "open_space",
        "trees",
    ]


def test_gap_explains_a_typology_density_shortfall() -> None:
    """RFC-0013: when the block typologies' open space holds FSI back, the gap says so."""
    site = _site()
    intent = _intent("Dense courtyard houses, FSI 2.5", site)
    text = "The block typologies keep buildings low and open (courtyard houses up to 4 floors)."
    variant = _variant(
        intent,
        floors=4,
        block={
            "height_limited_buildings": 0,
            "height_limit_clause": None,
            "fsi_shortfall": {"goal_fsi": 2.4, "achieved_fsi": 1.26, "text": text},
        },
    )
    density = {i["topic"]: i for i in brief_gap(intent, variant, site)["items"]}["density"]
    assert density["status"] == "limited" and text in density["text"]
    assert density["reason"]


def test_gap_explains_the_precedents_fsi_it_cannot_reach() -> None:
    """W2b: a brief that names no density still gets the precedents' FSI it implies, and why the
    design falls short of it, with the kernel's numbers."""
    site = _site()
    intent = _intent(BRIEF_A, site)
    text = (
        "The block typologies keep buildings low and open (fine-grain organic fabric up to 6 "
        "floors). Streets take 27% of the site and public open space 27%; built plots are 35%."
    )
    variant = _variant(
        intent,
        floors=6,
        block={
            "height_limited_buildings": 0,
            "height_limit_clause": None,
            "fsi_shortfall": {"goal_fsi": 2.25, "achieved_fsi": 1.12, "text": text},
        },
    )
    density = {i["topic"]: i for i in brief_gap(intent, variant, site)["items"]}["density"]
    assert density["status"] == "limited"
    assert density["asked"] == "The precedents' built intensity (FSI 2.25)"
    assert text in density["text"]


def test_gap_is_quiet_when_the_brief_is_met() -> None:
    site = _site()
    c = _intent(BRIEF_C, site)
    variant = _variant(c, floors=3, block={"height_limited_buildings": 0})
    variant["metrics"]["block_metrics"].pop("height_limit_clause")
    variant["metrics"]["parking_provided"] = 0
    gap = brief_gap(c, variant, site)
    items = {i["topic"]: i for i in gap["items"]}
    assert items["height"]["status"] == "met"
    assert items["height"]["text"] == "Three floors at most: buildings are up to 3 floors (9.6 m)."
    assert items["cars"]["status"] == "met"
    assert gap["headline"] is None and gap["limited"] == 0

    a = _intent(BRIEF_A, site)
    assert brief_gap(a, _variant(a), site) == {
        "intent_id": a["id"],
        "variant_id": fid("variant:gap"),
        "headline": None,
        "limited": 0,
        "items": [],
    }


def test_gap_names_a_site_wide_height_cap() -> None:
    site = _site()
    site["hard_constraints"].append(
        {
            "id": fid("hc:airport"),
            "kind": "height_max",
            "value": 45.0,
            "unit": "m",
            "applies_to": {"scope": "site"},
            "provenance": {
                "source": "code",
                "code_ref": {"pack": "dcpr", "clause": "Reg. 45", "rule_id": "dcpr.45.aerodrome"},
            },
            "review_status": "extracted",
        }
    )
    intent = _intent(BRIEF_B, site)
    assert "height_max" in {c.get("rule_kind") for c in intent["conflicts"]}
    variant = _variant(intent, floors=14)
    variant["metrics"]["block_metrics"].pop("height_limit_clause")
    height = brief_gap(intent, variant, site)["items"][0]
    assert height["status"] == "limited" and "DCPR Reg. 45 caps height" in height["text"]
    assert height["reason"]["review_status"] == "extracted"


def test_gap_explains_a_building_type_the_code_adapted() -> None:
    """W2a: courtyard houses asked for under DCPR are built free-standing with Table A open
    spaces and their court; the gap says so, citing the code, instead of dropping them."""
    site = _site()
    c = _intent(BRIEF_C, site)
    note = (
        "Courtyard houses adapted to DCPR open spaces: free-standing, with the code's marginal "
        "open space on every side with the court kept inside each building (DCPR Reg. 41 ...)"
    )
    variant = _variant(c, floors=3, block={"typology_adapted": {"courtyard_house": note}})
    items = {i["topic"]: i for i in brief_gap(c, variant, site)["items"]}
    item = items["typology"]
    assert item["asked"] == "Courtyard houses" and item["status"] == "limited"
    assert item["text"].startswith("Courtyard houses adapted to DCPR open spaces")
    assert "(DCPR Reg. 41 ...)" not in item["text"]
    assert item["reason"]["source"] == "code" and item["reason"]["kind"] == "setback_side"


def test_gap_is_deterministic_and_does_not_change_its_inputs() -> None:
    site = _site()
    intent = _intent(BRIEF_B, site)
    variant = _variant(intent)
    before = copy.deepcopy((intent, variant, site))
    assert brief_gap(intent, variant, site) == brief_gap(intent, variant, site)
    assert (intent, variant, site) == before


@pytest.mark.asyncio
async def test_gap_route_checks_the_variant_belongs_to_the_intent() -> None:
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://intent.test") as client:
        created = await client.post(
            "/intents",
            json={
                "brief_id": fid("brief:gap"),
                "site_context_id": fid("site:gap"),
                "brief_text": BRIEF_B,
            },
        )
        intent = created.json()
        ok = await client.post(
            f"/intents/{intent['id']}/brief-gap",
            json={"variant": _variant(intent), "site_context": _site()},
        )
        assert ok.status_code == 200 and ok.json()["headline"]
        other = {**_variant(intent), "intent_id": fid("intent:other")}
        wrong = await client.post(f"/intents/{intent['id']}/brief-gap", json={"variant": other})
        assert wrong.status_code == 422
