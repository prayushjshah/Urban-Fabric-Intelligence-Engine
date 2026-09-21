"""Brief-faithful precedents and headline (Review): regression for the three showcase briefs.

The fixture library (``tests/fixtures/precedent_library.json``) holds 15 Data Hub samples with
their real measured metrics: high-rise (Hudson Yards, Upper West Side, Punggol, Kop van Zuid),
perimeter blocks (Eixample, Prenzlauer Berg, Haussmann's 9th) and courtyard / winding fabric
(Fort Kochi, Marrakech, Khadia pols, Yazd, Siena, Zurich Altstadt, Yanaka, Patan). It is built into
an in-memory store here, so the tests never read or write ``data/cache/library``.

Before this change brief B ("40-storey towers on a strict grid") matched Fort Kochi on word
overlap and the headline pasted Kochi's courtyard-house narrative.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pingala_intent.builder import Builder
from pingala_intent.precedents import (
    CLOSE_MATCH,
    WEIGHTS,
    FormTarget,
    RankedSample,
    brief_regions,
    combine,
    display_name,
    form_target,
    measured_height_share,
    place_phrase,
    rank_precedents,
    sample_form,
)
from pingala_intent.signals import read_brief_rules
from pingala_intent.summary import compose_summary
from pingala_knowledge.analysed import PROVISIONAL_LABEL
from pingala_knowledge.embedding import sample_text, text_embedding
from pingala_knowledge.store import InMemoryStore, SampleRecord, SampleVectors
from pingala_knowledge.synthetic import synthetic_feel_vector, synthetic_form_vector
from pingala_schema import iter_errors
from pingala_schema.factories import fid

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "precedent_library.json"
BRIEF_A = "medieval European city, modern twist, cars"
BRIEF_B = (
    "Dense tower district, 40-storey residential towers on a strict grid, big central park, "
    "no cars, lots of trees"
)
BRIEF_C = (
    "Low-rise courtyard housing, three floors maximum, narrow shaded lanes, pedestrian only, "
    "markets on every corner"
)
HIGH_RISE = {
    "dh-new-york-hudson-yards-chelsea",
    "dh-new-york-upper-west-side-grid",
    "dh-singapore-punggol",
    "dh-rotterdam-kop-van-zuid",
}
COURTYARD_OR_WINDING = {
    "dh-kochi-fort-kochi",
    "dh-marrakech-medina",
    "dh-ahmedabad-khadia-pols",
    "dh-yazd-old-city",
    "dh-siena-terzo-di-citta",
    "dh-tokyo-yanaka",
    "dh-lalitpur-patan-durbar-and-bahals",
}


def _record(entry: dict[str, Any], **overrides: Any) -> tuple[SampleRecord, SampleVectors]:
    entry = {**entry, **overrides}
    sid = fid(f"sample:{entry['key']}")
    name = entry["name"] + (PROVISIONAL_LABEL if entry["data_status"] == "provisional" else "")
    metrics = [
        {"analysis_id": aid, "scalar": value, "confidence": conf, "estimated": conf < 1.0}
        for aid, (value, conf) in sorted(entry["metrics"].items())
    ]
    record = SampleRecord(
        id=sid,
        key=entry["key"],
        name=name,
        city=entry["city"],
        country=entry["country"],
        region=entry["region"],
        climate_zone=entry["climate_zone"],
        style_tags=tuple(entry["style_tags"]),
        era_tags=tuple(entry["era_tags"]),
        description=entry["description"],
        licences=(),
        vectors_provenance="analysed",
        metadata={"metrics": metrics, "data_status": entry["data_status"], "origin": "datahub"},
    )
    tags = [*entry["style_tags"], *entry["era_tags"]]
    text = sample_text(
        name,
        entry["city"],
        entry["country"],
        entry["region"],
        entry["style_tags"],
        entry["era_tags"],
        entry["description"],
    )
    vectors = SampleVectors(
        form=synthetic_form_vector(sid, entry["key"], tags),
        feel=synthetic_feel_vector(sid, entry["key"], tags, entry["description"]),
        text=text_embedding(text),
        source_text=text,
    )
    return record, vectors


def _entries() -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = json.loads(FIXTURE.read_text(encoding="utf-8"))["samples"]
    return samples


def _store(entries: list[dict[str, Any]] | None = None) -> InMemoryStore:
    store = InMemoryStore()
    for entry in entries if entries is not None else _entries():
        store.upsert(*_record(entry))
    return store


def _top(brief: str, store: InMemoryStore | None = None, k: int = 3) -> list[RankedSample]:
    return rank_precedents(store or _store(), brief, read_brief_rules(brief), k=k)


def _keys(ranked: list[RankedSample]) -> list[str]:
    return [r.record.key for r in ranked]


def _intent(brief: str, store: InMemoryStore | None = None) -> dict[str, Any]:
    from pingala_intent.app import retrieve

    signals = read_brief_rules(brief)
    intent = Builder(retrieve(store or _store(), brief, signals), signals, None).build(
        project_id=fid("p"), brief_id=fid("b"), site_context_id=fid("s"), model_id="rules:test"
    )
    assert [e.message for e in iter_errors("DesignIntent", intent)] == []
    return intent


# ------------------------------------------------------------------------ the three briefs


def test_tower_brief_prefers_measured_high_rise_grids() -> None:
    top = _top(BRIEF_B)
    assert _keys(top) == [
        "dh-new-york-upper-west-side-grid",
        "dh-new-york-hudson-yards-chelsea",
        "dh-rotterdam-kop-van-zuid",
    ]
    assert set(_keys(top)) <= HIGH_RISE
    assert top[0].score >= CLOSE_MATCH
    # the precedent that led before (word overlap on "trees", "grid", "car") is now far down
    ranked = _keys(_top(BRIEF_B, k=15))
    last_high_rise = max(ranked.index(k) for k in HIGH_RISE)
    assert ranked.index("dh-kochi-fort-kochi") > last_high_rise
    assert ranked.index("dh-marrakech-medina") > last_high_rise
    # measured high-rise beats every courtyard / winding sample on height and on the total
    by_key = {r.record.key: r for r in _top(BRIEF_B, k=15)}
    for key in COURTYARD_OR_WINDING:
        assert (
            by_key[key].components["height"]
            < by_key["dh-new-york-hudson-yards-chelsea"].components["height"]
        )
        assert by_key[key].score < top[-1].score


def test_tower_brief_headline_describes_the_brief_not_the_precedent() -> None:
    intent = _intent(BRIEF_B)
    assert intent["summary"] == (
        "A dense district of 40-storey residential towers on a strict grid around a big central "
        "park. Streets are tree-lined and kept free of cars. With cues from Upper West Side grid, "
        "New York."
    )
    for word in ("courtyard", "Kochi", "provisional", "Inspired by", "shaded lanes"):
        assert word not in intent["summary"]
    # provisional status stays on the precedent card (its name), never in prose
    assert intent["precedents"][0]["name"] == "New York — Upper West Side grid" + PROVISIONAL_LABEL
    assert intent["precedents"][0]["similarity"] >= CLOSE_MATCH


def test_medieval_brief_prefers_winding_european_cores() -> None:
    top = _top(BRIEF_A)
    assert _keys(top) == [
        "dh-siena-terzo-di-citta",
        "dh-zurich-altstadt",
        "dh-yazd-old-city",
    ]
    assert top[0].score >= CLOSE_MATCH
    assert top[0].components["region"] == 1.0 and top[0].components["cues"] == 1.0
    # untagged Zurich counts as winding from its measured street orientation
    assert top[1].components["cues"] == 1.0 and not top[1].record.style_tags
    assert not set(_keys(top)) & HIGH_RISE
    intent = _intent(BRIEF_A)
    assert intent["summary"] == (
        "A medieval-style district of winding streets and small squares. A contemporary layer of "
        "taller, more glazed buildings adds a modern twist. With cues from Terzo di Città, Siena."
    )


def test_low_rise_courtyard_brief_prefers_courtyard_fabric() -> None:
    top = _top(BRIEF_C)
    assert _keys(top) == [
        "dh-tokyo-yanaka",
        "dh-lalitpur-patan-durbar-and-bahals",
        "dh-yazd-old-city",
    ]
    assert set(_keys(top)) <= COURTYARD_OR_WINDING
    assert top[0].score >= CLOSE_MATCH
    ranked = _keys(_top(BRIEF_C, k=15))
    assert all(ranked.index(k) >= 8 for k in HIGH_RISE)
    intent = _intent(BRIEF_C)
    assert intent["summary"] == (
        "A district of low-rise courtyard houses, up to 3 storeys high. Narrow shaded lanes are "
        "kept free of cars. Markets and small squares give the neighbourhood its meeting places. "
        "With cues from Yanaka, Tokyo."
    )


# ------------------------------------------------------------------------ score components


def test_score_components_explained_for_the_tower_brief() -> None:
    """Hudson Yards vs Fort Kochi, component by component, for brief B."""
    signals = read_brief_rules(BRIEF_B)
    target = form_target(signals, BRIEF_B)
    assert target == FormTarget(
        height_mean_m=pytest.approx(37.6),
        height_max_m=pytest.approx(128.0),
        fsi=4.0,
        organicness=0.0,
        intersections_per_km2=90.0,
        cues=("towers", "grid", "car-free"),
    )
    store = _store()
    by_key = {r.record.key: r for r in rank_precedents(store, BRIEF_B, signals, k=15)}
    hudson, kochi = by_key["dh-new-york-hudson-yards-chelsea"], by_key["dh-kochi-fort-kochi"]
    # the brief gives a target for every form component, but names no place or region
    assert set(hudson.components) == {"text", "height", "fsi", "layout", "streets", "cues"}
    # height: 98% measured, mean 29.8 m / max 275 m vs asked mean 37.6 m / max 128 m
    assert hudson.components["height"] > 0.8
    # Kochi: 1% measured, so its modelled 9.6 m heights barely count and its "low-rise" tag
    # contradicts the brief: well under the neutral 0.5
    assert kochi.components["height"] < 0.45
    # FSI 4.86 (confidence 0.58) vs 4.0 asked; Kochi 0.62
    assert hudson.components["fsi"] > 0.7 > 0.4 > kochi.components["fsi"]
    # grid regularity from street orientation entropy (0.47 vs Kochi's 0.85)
    assert hudson.components["layout"] > 0.7 > 0.1 > kochi.components["layout"]
    # towers + grid in the tags / measurements, car-free unknown (0.3)
    assert hudson.components["cues"] == pytest.approx((1 + 1 + 0.3) / 3)
    # word overlap is small either way and weighs least
    assert WEIGHTS["text"] < min(WEIGHTS[k] for k in ("height", "cues", "layout"))
    # the score is the weighted mean of the components present
    for r in (hudson, kochi):
        expected = sum(WEIGHTS[k] * v for k, v in r.components.items()) / sum(
            WEIGHTS[k] for k in r.components
        )
        assert r.score == pytest.approx(expected, abs=1e-6) == pytest.approx(combine(r.components))
    assert hudson.score - kochi.score > 0.3


def test_measured_heights_beat_the_same_heights_modelled() -> None:
    """Same metrics, same tags: the sample whose heights were measured ranks higher."""
    entry = next(e for e in _entries() if e["key"] == "dh-new-york-hudson-yards-chelsea")
    modelled = {
        **entry,
        "key": "dh-test-modelled-towers",
        "name": "Testville — Modelled Towers",
        "city": "Testville",
        "description": entry["description"].replace(
            "98% with measured heights", "0% with measured heights"
        ),
    }
    store = _store([entry, modelled])
    ranked = rank_precedents(store, BRIEF_B, read_brief_rules(BRIEF_B), k=2)
    assert _keys(ranked) == ["dh-new-york-hudson-yards-chelsea", "dh-test-modelled-towers"]
    assert ranked[0].components["height"] > ranked[1].components["height"]
    assert measured_height_share(ranked[0].record) == pytest.approx(0.98)
    assert measured_height_share(ranked[1].record) == 0.0
    assert sample_form(ranked[1].record).heights_measured == 0.0


def test_weak_matches_are_scored_low_and_not_named_in_the_headline() -> None:
    towers_only = [e for e in _entries() if e["key"] in HIGH_RISE]
    store = _store(towers_only)
    top = _top(BRIEF_C, store)
    assert top and top[0].score < CLOSE_MATCH  # "no close match" is shown only here
    intent = _intent(BRIEF_C, store)
    assert "With cues from" not in intent["summary"]
    assert intent["summary"].startswith("A district of low-rise courtyard houses")


def test_named_place_and_region_components() -> None:
    brief = "six-storey perimeter blocks like Barcelona"
    top = _top(brief)
    assert top[0].record.key == "dh-barcelona-eixample" and top[0].components["place"] == 1.0
    assert brief_regions("a medieval European city") == ("europe",)
    assert brief_regions("Latin American plazas") == ("latin_america",)
    assert brief_regions("dense Indian bazaar and East Asian shophouses") == (
        "south_asia",
        "east_asia",
    )
    assert brief_regions("no region here") == ()


# ------------------------------------------------------------------------ determinism, diversity


def test_ranking_is_deterministic_and_diverse() -> None:
    first = [(r.record.key, r.score) for r in _top(BRIEF_B, k=15)]
    again = [
        (r.record.key, r.score) for r in _top(BRIEF_B, _store(list(reversed(_entries()))), k=15)
    ]
    assert first == again
    extra = {
        **next(e for e in _entries() if e["key"] == "dh-new-york-upper-west-side-grid"),
        "key": "dh-new-york-third-grid",
        "name": "New York — Third Grid",
    }
    top = _top(BRIEF_B, _store([*_entries(), extra]), k=5)
    cities = [r.record.city for r in top]
    assert cities.count("New York") == 2  # at most two samples from one city
    # a seed and a Data Hub copy of one place never both appear
    dup = {**extra, "key": "uws-seed-copy", "name": "New York — Upper West Side grid"}
    names = [display_name(r.record.name) for r in _top(BRIEF_B, _store([*_entries(), dup]), k=5)]
    assert len(names) == len(set(names))


# ------------------------------------------------------------------------ prose helpers


def test_names_in_prose_drop_the_provisional_label() -> None:
    name = "Kochi — Fort Kochi" + PROVISIONAL_LABEL
    assert display_name(name) == "Kochi — Fort Kochi"
    assert place_phrase(name) == "Fort Kochi, Kochi"
    assert place_phrase("Siena") == "Siena"


@pytest.mark.parametrize(
    ("brief", "expected"),
    [
        ("", "A balanced, walkable mixed-use district."),
        (
            "A medieval European city with a modern twist that supports car traffic",
            "A medieval-style district of winding streets and small squares. Main streets carry "
            "car traffic while inner lanes stay quiet. A contemporary layer of taller, more glazed "
            "buildings adds a modern twist.",
        ),
        (
            "six-storey perimeter blocks with 30% green space",
            "A district of perimeter blocks around shared courtyards of up to 6 storeys with 30% "
            "open space.",
        ),
        ("car-free streets", "A walkable district. Streets are kept free of cars."),
    ],
)
def test_headline_composition(brief: str, expected: str) -> None:
    assert compose_summary(read_brief_rules(brief)) == expected


def test_headline_names_a_close_lead_only() -> None:
    intent = _intent(BRIEF_B)
    lead = intent["precedents"][0]
    assert lead["similarity"] >= CLOSE_MATCH and "With cues from" in intent["summary"]
    signals = read_brief_rules(BRIEF_B)
    from pingala_intent.builder import Precedent

    weak = [Precedent(fid("x"), "Kochi — Fort Kochi" + PROVISIONAL_LABEL, 0.4, 1.0, ("courtyard",))]
    summary = Builder(weak, signals, None)._summary()
    assert "Kochi" not in summary and "courtyard" not in summary


def test_weights_are_explained_in_the_module_docstring() -> None:
    import pingala_intent.precedents as module

    doc = module.__doc__ or ""
    for name, weight in WEIGHTS.items():
        assert f"``{name}``" in doc and f"{weight:.2f}" in doc


def test_sample_form_uses_measured_metrics() -> None:
    entry = next(e for e in _entries() if e["key"] == "dh-new-york-upper-west-side-grid")
    form = sample_form(_record(entry)[0])
    assert form.height_mean is not None and form.height_mean.value == pytest.approx(
        27.787, abs=0.01
    )
    assert form.heights_measured == pytest.approx(0.99)
    assert form.organicness is not None and form.organicness.value < 0.1
    no_metrics = replace(_record(entry)[0], metadata={}, description="")
    assert sample_form(no_metrics).height_mean is None
