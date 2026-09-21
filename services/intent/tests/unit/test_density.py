"""RFC-0018: the data-driven density hierarchy and Explore vs Comply in the intent.

Against the committed fixture library (``tests/conftest.py``) and the CEPT case studies that
ship with ``libs/typology``: primary amounts are converted with data-derived factors (or said to
have no data), named places and feel words take their numbers from measured places, the site's
surroundings come next, and the code comes last: a baseline in Explore mode, a cap in Comply.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from pingala_codepacks.baseline import NOT_EVALUATED, baseline_fsi, baseline_text
from pingala_intent import app
from pingala_intent.app import retrieve
from pingala_intent.builder import Builder, data_context
from pingala_intent.conflicts import (
    add_code_conflicts,
    apply_limits,
    binding_limits,
    collect_limits,
)
from pingala_intent.density import (
    case_studies,
    factor,
    gfa_per_dwelling,
    gfa_per_person,
    persons_per_dwelling,
)
from pingala_intent.mock import explain
from pingala_intent.signals import read_brief_rules, reading, signal_values
from pingala_schema import iter_errors
from pingala_schema.factories import fid

#: the Mumbai demo site of the W1 tests, with DCPR's FSI evaluated through the code pack
MUMBAI: dict[str, Any] = {
    "id": str(fid("site:density")),
    "crs": "EPSG:32643",
    "area_ha": 6.125,
    "boundary": {
        "type": "Polygon",
        "coordinates": [
            [
                [272600, 2115300],
                [272950, 2115300],
                [272950, 2115650],
                [272600, 2115650],
                [272600, 2115300],
            ]
        ],
    },
    "code_pack": {
        "id": "dcpr",
        "version": "2034",
        "inputs": {"area_type": "suburbs", "road_width_m": 18.0, "plot_area_m2": 61250.0},
        "zone": "residential",
    },
}


def _site(**extra: Any) -> dict[str, Any]:
    from pingala_codepacks import evaluate

    site = copy.deepcopy(MUMBAI)
    ins = {**site["code_pack"]["inputs"], "zone": site["code_pack"]["zone"]}
    site["hard_constraints"] = evaluate("dcpr", ins, subject_id=site["id"]).hard_constraints
    site.update(extra)
    return site


def build(brief: str, site: dict[str, Any] | None = None, mode: str = "explore") -> dict[str, Any]:
    site = _site() if site is None else site
    signals = read_brief_rules(brief)
    store = app.knowledge_store()
    chosen = retrieve(store, brief, signals)
    data = data_context(chosen, signals, store=store, brief_text=brief, site_context=site)
    intent = Builder(chosen, signals, None, data=data, site_context=site).build(
        project_id=fid("p"),
        brief_id=fid(f"brief:{brief}"),
        site_context_id=site["id"],
        model_id="rules:test",
        mode=mode,
    )
    apply_limits(intent, collect_limits(site, None, fid("u")))
    add_code_conflicts(intent, site)
    errors = [f"{list(e.absolute_path)}: {e.message}" for e in iter_errors("DesignIntent", intent)]
    assert errors == []
    return intent


def basis(intent: dict[str, Any]) -> dict[str, Any]:
    return intent["massing"]["fsi_basis"]


def steps(intent: dict[str, Any], status: str | None = None) -> list[dict[str, Any]]:
    return [s for s in basis(intent)["chain"] if status is None or s["status"] == status]


# ------------------------------------------------------------------------------ the reader


def test_rule_reader_reads_amounts_places_and_feel() -> None:
    s = signal_values(read_brief_rules("housing for 5,000 people"))
    assert s["quantities"] == [{"kind": "population", "value": 5000.0}]
    s = signal_values(
        read_brief_rules(
            "1,200 homes at 250 du/ha, 45,000 m2 built-up area, revenue of Rs 500 crore"
        )
    )
    got = {q["kind"]: q for q in s["quantities"]}
    assert got["homes"]["value"] == 1200 and got["dwellings_per_ha"]["value"] == 250
    assert got["built_up_area_m2"]["value"] == 45000
    assert got["revenue"] == {"kind": "revenue", "value": 5e9, "currency": "INR"}
    assert "quantities" not in signal_values(read_brief_rules("FSI 2 homes"))
    assert signal_values(read_brief_rules("Barcelona-style blocks"))["precedent_places"] == [
        "Barcelona"
    ]
    feel = signal_values(read_brief_rules("a cozy neighbourhood"))["feel"]
    assert {"word": "cozy", "dimension": "height", "direction": "down"} in feel
    lux = signal_values(read_brief_rules("luxurious and expensive, feels one of a kind"))
    assert {f["dimension"] for f in lux["feel"]} == {"spacing", "open_space", "green"}
    # words with no measurable form are said, never turned into numbers
    assert any("expensive" in n and "one of a kind" in n for n in lux["notes"])


def test_restricted_readings_drop_the_feel_words() -> None:
    signals = read_brief_rules("a cozy neighbourhood")
    stored = reading(fid("b"), signals, "rules:brief-reader-v1", confidentiality="restricted")
    assert stored["signals"]["feel"] and all("word" not in f for f in stored["signals"]["feel"])
    assert not list(iter_errors("BriefReading", stored))


# ------------------------------------------------------------------------------ primary


def test_case_study_factors_are_data() -> None:
    records = case_studies()
    assert records, "the CEPT case studies ship with libs/typology"
    per_home = [v for r in records if (v := gfa_per_dwelling(r))]
    per_person = [v for r in records if (v := gfa_per_person(r))]
    assert len(per_home) >= 3 and len(per_person) >= 3
    assert any(persons_per_dwelling(r) for r in records)
    f = factor("gfa_per_dwelling", "south_asia")
    assert f is not None and f.level == "region" and f.n >= 3
    assert f.datasets[0].kind == "case_study" and "CEPT" in f.note
    assert factor("gfa_per_dwelling", "nowhere").level == "global"  # type: ignore[union-attr]
    assert factor("gfa_per_person", None, records=[]) is None


def test_population_becomes_fsi_through_a_measured_factor() -> None:
    intent = build("housing for 5,000 people")
    fsi = intent["massing"]["fsi_target"]
    f = factor("gfa_per_person", "south_asia")
    assert f is not None
    assert basis(intent)["tier"] == "primary"
    assert fsi["value"] == pytest.approx(5000 * f.median / 61250.0, abs=0.01)
    assert fsi["provenance"]["source"] == "user"
    assert fsi["provenance"]["data_ref"]["datasets"][0]["kind"] == "case_study"
    keys = [s["key"] for s in steps(intent, "used")]
    assert keys == ["population", "gfa_per_person", "population_fsi"]


def test_built_up_area_and_homes_per_hectare() -> None:
    intent = build("90,000 m2 of built-up area")
    assert intent["massing"]["fsi_target"]["value"] == pytest.approx(90000 / 61250, abs=0.01)
    dph = build("200 homes per hectare")
    f = factor("gfa_per_dwelling", "south_asia")
    assert f is not None
    assert dph["massing"]["fsi_target"]["value"] == pytest.approx(200 * f.median / 1e4, abs=0.01)


def test_revenue_has_no_sale_rates_and_asks_quietly() -> None:
    intent = build("a scheme with revenue of Rs 500 crore")
    missing = [s for s in steps(intent, "no_data") if s["key"] == "sale_rate"]
    assert missing and "IGR" in missing[0]["note"] and missing[0]["ask"]
    assert basis(intent)["tier"] != "primary"  # the next tier sets the target instead


# ------------------------------------------------------------------------------ secondary


def test_named_place_takes_its_measured_density() -> None:
    intent = build("like New York")
    used = steps(intent, "used")[0]
    assert basis(intent)["tier"] == "secondary" and used["key"] == "named_place"
    assert "New York (the city" in used["note"]
    prov = intent["massing"]["fsi_target"]["provenance"]
    assert prov["source"] == "data" and prov["data_ref"]["datasets"][0]["id"].startswith(
        "library:place:new_york"
    )
    # heights come from the same place, not from unrelated precedents
    assert "New York" in intent["massing"]["height_mean"]["provenance"]["note"]
    hood = build("like Jordaan")
    assert "the neighbourhood" in steps(hood, "used")[0]["note"]


def test_unknown_place_says_so_and_falls_through() -> None:
    intent = build("like Atlantis")
    gone = [s for s in steps(intent, "no_data") if s["key"] == "named_place"]
    assert gone and "not in the measured library" in gone[0]["note"] and gone[0]["ask"]


# ------------------------------------------------------------------------------ tertiary


def test_feel_words_take_numbers_from_matching_places() -> None:
    cozy = build("a cozy neighbourhood")
    used = steps(cozy, "used")[0]
    assert basis(cozy)["tier"] == "tertiary" and used["key"] == "feel"
    assert "'cozy'" in used["note"] and "height" in used["note"]
    assert "(n=" in used["note"]
    assert used["data_ref"]["datasets"][0]["kind"] == "library"
    # the height the word implies is a lower quantile of measured heights, never typed in
    mean = cozy["massing"]["height_mean"]["provenance"]
    assert "25th percentile" in mean["note"]
    lux = build("luxurious and expensive, feels one of a kind")
    cov = lux["massing"]["ground_coverage"]
    assert cov["provenance"]["source"] == "user" and "25th percentile" in cov["provenance"]["note"]
    assert cov["value"] < cozy["massing"]["ground_coverage"]["value"] + 0.2


def test_feel_reading_is_not_quoted_for_restricted_briefs() -> None:
    signals = read_brief_rules("a cozy neighbourhood")
    site = _site()
    store = app.knowledge_store()
    chosen = retrieve(store, "a cozy neighbourhood", signals)
    data = data_context(chosen, signals, store=store, site_context=site)
    intent = Builder(chosen, signals, None, data=data, site_context=site).build(
        project_id=fid("p"),
        brief_id=fid("b"),
        site_context_id=site["id"],
        model_id="rules:test",
        confidentiality="restricted",
        mode="explore",
    )
    assert "'cozy'" not in str(intent["massing"]["fsi_basis"])


# ------------------------------------------------------------------------------ context


def test_surroundings_set_the_density_when_the_brief_says_nothing() -> None:
    ring = [[272580, 2115280], [272970, 2115280], [272970, 2115670], [272580, 2115670]]
    neighbours = []
    for i in range(30):  # 30 buildings, 10 x 10 m, just outside the site; heights not measured
        x, y = 272585 + (i % 15) * 25, 2115285 + (i // 15) * 370
        neighbours.append(
            {
                "footprint": {
                    "type": "Polygon",
                    "coordinates": [[[x, y], [x + 10, y], [x + 10, y + 10], [x, y + 10], [x, y]]],
                },
                "height_m": 9.6,
                "height_estimated": True,
            }
        )
    assert ring
    site = _site(context={"neighbours": neighbours})
    intent = build("a new neighbourhood", site)
    used = steps(intent, "used")[0]
    assert basis(intent)["tier"] == "context" and used["key"] == "surroundings"
    assert "mapped buildings" in used["note"] and "floors" in used["note"]
    assert used["data_ref"]["datasets"][0]["kind"] == "site_context"
    bare = build("a new neighbourhood")  # no neighbours: the library at the local level first
    assert basis(bare)["tier"] == "context"
    assert steps(bare, "used")[0]["key"].startswith("library_")


# ------------------------------------------------------------------------------ modes


def test_explore_reports_the_code_as_a_baseline_and_comply_caps() -> None:
    brief = "FSI 3.5 mixed-use"
    base = baseline_fsi(_site())
    assert base is not None and base["conditions"] == [NOT_EVALUATED["dcpr"]]
    assert "base Table 12 only" in baseline_text(base)
    explore = build(brief, mode="explore")
    comply = build(brief, mode="comply")
    assert explore["mode"] == "explore" and comply["mode"] == "comply"
    assert explore["massing"]["fsi_target"]["value"] == 3.5
    assert comply["massing"]["fsi_target"]["value"] == base["value"]
    code_step = next(s for s in basis(explore)["chain"] if s["tier"] == "statutory")
    assert code_step["status"] == "baseline" and "not applied" in code_step["note"]
    assert next(s for s in basis(comply)["chain"] if s["tier"] == "statutory")["status"] == "cap"
    fsi = [c for c in explore["conflicts"] if c.get("rule_kind") == "fsi_max"]
    assert fsi and fsi[0]["resolution"] == "reported_as_baseline"
    assert "FSI 3.5" in fsi[0]["message"] and "+46%" in fsi[0]["message"]
    assert "not yet evaluated" in fsi[0]["message"]
    assert all(
        c["resolution"] == "reported_as_baseline"
        for c in explore["conflicts"]
        if c["kind"] == "brief_vs_code"
    )
    capped = [c for c in comply["conflicts"] if c.get("rule_kind") == "fsi_max"]
    assert capped and capped[0]["resolution"] == "auto_resolved_by_constraint"


def test_chat_edit_caps_follow_the_mode() -> None:
    site = _site()
    limits = collect_limits(site, {"height_max_m": 30.0}, fid("u"))
    kinds = {lim.kind for lim in binding_limits(limits, "explore")}
    assert kinds == {"height_max"}  # only the designer's own limit binds in Explore
    assert {lim.kind for lim in binding_limits(limits, "comply")} >= {"fsi_max", "height_max"}


def test_why_shows_the_whole_chain() -> None:
    intent = build("housing for 5,000 people")
    why = explain(intent, "/massing/fsi_target")
    tiers = [r["tier"] for r in why["reasoning"]]
    assert tiers[0] == "primary" and "statutory" in tiers
    assert any("CEPT" in r["note"] for r in why["reasoning"])
