"""The distilled reader at run time: the provider, the chain, the cache and the schema constraint.

No model is trained here and none is called: the reader model is a hand-written JSON document, which
is also the point — the runtime only ever loads JSON.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pingala_intent.app import ChainedReader, read_brief, select_model
from pingala_intent.distilled import reader as rt
from pingala_intent.distilled.text import candidates, place_slug
from pingala_intent.distilled_llm import DistilledIntentModel
from pingala_intent.gemini_llm import IntentModelSettings
from pingala_intent.signals import BriefSignals


def _one_tree(value: float) -> list[list[Any]]:
    """A single-leaf tree: whatever the row, this value."""
    return [[value, -1, -1, -1, -1]]


def picky_model(*, says_yes_after: str = "fsi") -> dict[str, Any]:
    """A reader that takes the number after one word, and always answers car_access "none".

    Two number features carry it: ``b1:<word>`` (the word just before the number) and the rest is a
    constant. That is enough to exercise choosing a candidate without training anything.
    """
    numbers = [f"b1:{says_yes_after}", "u:m"]
    words = ["1:green"]
    yes_when_b1 = {"loss": "logistic", "base": -4.0, "rate": 1.0,
                   "trees": [[[8.0, 0, 0, 2, 1], [0.0, -1, -1, -1, -1], [0.0, -1, -1, -1, -1]]]}
    # bin 1 of feature 0 (the word is present) -> right child, value 8; otherwise 0
    yes_when_b1["trees"] = [[[0.0, 0, 0, 1, 2], [0.0, -1, -1, -1, -1], [8.0, -1, -1, -1, -1]]]
    no_always = {"loss": "logistic", "base": 0.0, "rate": 1.0, "trees": []}
    binner_numbers = {"binner": [[0.5], [0.5]]}
    return {
        "student": "reader/1.0.0", "teacher_model": "fake:teacher", "teacher_prompt": "p/1.0.0",
        "trained_on": 10, "words": words, "numbers": numbers,
        "numeric": {
            "fsi_target": {**binner_numbers,
                           "classifier": {"classes": ["no", "yes"],
                                          "boosters": [no_always, yes_when_b1]}},
        },
        "enums": {
            "car_access": {"binner": [[0.5]],
                           "classifier": {"classes": ["-", "none"], "boosters": [
                               {"loss": "logistic", "base": 0.0, "rate": 1.0, "trees": []},
                               {"loss": "logistic", "base": 1.0, "rate": 1.0,
                                "trees": [_one_tree(1.0)]}]}},
        },
        "flags": {}, "places": {}, "feel": {},
    }


def write_model(path: Path, doc: dict[str, Any] | None = None) -> Path:
    path.write_text(json.dumps(doc if doc is not None else picky_model()), encoding="utf-8")
    return path


def settings(path: Path | None, **extra: Any) -> IntentModelSettings:
    return IntentModelSettings(
        llm_provider="distilled", distilled_reader_path=str(path) if path else None,
        distilled_cache_dir=str((path or Path("x")).parent / "cache"), **extra)


# ------------------------------------------------------------------------------ the runtime


def test_the_reader_chooses_one_of_the_briefs_own_numbers(tmp_path: Path) -> None:
    """The student cannot invent a number: it picks one the brief contains, or none."""
    model = rt.ReaderModel.from_json(picky_model())
    signals, how = model.read("FSI 4.6 but nothing taller than 9 m.")
    assert signals.fsi_target == 4.6
    assert how["fsi_target"]["from_number"] == 4.6
    assert signals.car_access is not None and str(signals.car_access.value) == "none"


def test_a_brief_with_no_numbers_leaves_the_field_out() -> None:
    model = rt.ReaderModel.from_json(picky_model())
    signals, how = model.read("Something green and pleasant.")
    assert signals.fsi_target is None
    assert "fsi_target" not in how


def test_the_reading_is_always_a_valid_brief_signals() -> None:
    """The output is built as the contract, so a value the schema refuses is dropped, not raised."""
    got, dropped = rt.assemble({"fsi_target": 99.0, "height_max_m": 40.0})
    assert isinstance(got, BriefSignals)
    assert got.height_max_m == 40.0
    assert "fsi_target" in dropped  # UPS caps fsi_target at 10
    assert got.fsi_target is None


def test_a_height_below_the_ups_floor_is_dropped_not_written() -> None:
    got, dropped = rt.assemble({"height_max_m": 1.0})
    assert got.height_max_m is None and dropped == ["height_max_m"]


def test_a_percentage_becomes_a_share() -> None:
    from pingala_intent.distilled.text import as_field

    assert as_field("open_space_share", 30.0) == 0.3
    assert as_field("open_space_share", 0.3) == 0.3
    assert as_field("fsi_target", 30.0) == 30.0


def test_the_candidates_of_a_brief_carry_their_units() -> None:
    got = candidates("FSI 4.6 but nothing taller than 9 m, and 800 homes.")
    assert [c.value for c in got] == [4.6, 9.0, 800.0]
    assert got[1].unit == "m" and got[2].unit == "homes" and got[0].unit == ""


def test_a_place_folds_to_the_same_slug_however_it_was_said() -> None:
    assert place_slug("Barcelona Eixample") == "barcelona_eixample"
    assert place_slug("Eixample-style chamfered blocks") == "barcelona_eixample"
    assert place_slug("Bloomsbury-style terraces and squares") == "london_georgian"
    assert place_slug("Chandigarh") == "other"


def test_a_place_the_brief_never_named_is_refused() -> None:
    """A named place drives the whole design toward that place's measured character, so a classifier
    may not invent one: the brief's own words have to refer to it."""
    assert rt.named_in("Make it like Barcelona's Eixample", "barcelona_eixample")
    assert rt.named_in("a Cerda grid, please", "barcelona_eixample")
    assert rt.named_in("Bloomsbury terraces", "london_georgian")
    assert rt.named_in("Haussmannian boulevards", "paris_haussmann")
    assert not rt.named_in("Something cosy and green, low-rise, with courtyards.", "singapore")
    assert not rt.named_in("A dense neighbourhood.", "manhattan")


def test_an_invented_place_is_dropped_and_said(monkeypatch: Any) -> None:
    """The classifier says Singapore for a brief that names nowhere; the reading must not."""
    doc = picky_model()
    doc["places"] = {"singapore": {"binner": [[0.5]], "classifier": {
        "classes": ["no", "yes"], "boosters": [
            {"loss": "logistic", "base": 0.0, "rate": 1.0, "trees": []},
            {"loss": "logistic", "base": 5.0, "rate": 1.0, "trees": []}]}}}
    model = rt.ReaderModel.from_json(doc)
    signals, how = model.read("Something cosy and green, low-rise, with courtyards.")
    assert signals.precedent_places is None
    assert how["places_not_in_the_brief"] == ["singapore"]
    said, _ = model.read("Make it like Singapore.")
    assert said.precedent_places is not None
    assert [str(p.root) for p in said.precedent_places] == ["Singapore"]


def test_the_density_tier_and_style_class_of_a_reading() -> None:
    assert rt.density_tier({"fsi_target": 0.5}) == "very_low"
    assert rt.density_tier({"fsi_target": 7.0}) == "very_high"
    assert rt.density_tier({"quantities": [{"kind": "homes", "value": 800}]}) == "amount:homes"
    assert rt.density_tier({"density": "high"}) == "level:high"
    assert rt.density_tier({}) == "unsaid"
    assert rt.style_class({"precedent_places": ["Siena"]}) == "place:siena"
    assert rt.style_class({"feel": [{"dimension": "green", "direction": "up"}]}) == "feel:green"
    assert rt.style_class({}) == "none"


# ------------------------------------------------------------------------------ the provider


@pytest.mark.asyncio
async def test_the_provider_reads_in_process_and_says_who_answered(tmp_path: Path) -> None:
    model = DistilledIntentModel(settings(write_model(tmp_path / "r.json")))
    got = await model.read_brief("FSI 4.6 on this site.")
    assert got is not None and got.fsi_target == 4.6
    assert model.last_answered_by == "student"
    again = await model.read_brief("FSI 4.6 on this site.")
    assert again is not None and again.fsi_target == 4.6
    assert model.last_answered_by == "cache", "the second read must come from the cache"


@pytest.mark.asyncio
async def test_a_restricted_brief_is_never_cached(tmp_path: Path) -> None:
    model = DistilledIntentModel(settings(write_model(tmp_path / "r.json")))
    await model.read_brief("FSI 4.6 for a restricted client.", cache=False)
    assert model.last_answered_by == "student"
    left = list(model.cache_dir.rglob("*.json"))
    assert not left, "nothing may be cached for a restricted brief"


def test_the_model_id_names_the_weights(tmp_path: Path) -> None:
    model = DistilledIntentModel(settings(write_model(tmp_path / "r.json")))
    assert model.model_id.startswith("local:distilled-reader-")
    assert model.teacher == {"model": "fake:teacher", "prompt": "p/1.0.0"}
    assert model.provenance()["source"] == "default"
    assert "teacher=fake:teacher" in model.provenance()["note"]


def test_a_new_model_is_a_new_cache(tmp_path: Path) -> None:
    """A retrained student must not serve a reading its predecessor cached."""
    first = DistilledIntentModel(settings(write_model(tmp_path / "a.json")))
    other = picky_model(says_yes_after="far")
    second = DistilledIntentModel(settings(write_model(tmp_path / "b.json", other)))
    assert first.digest != second.digest
    assert first._cache_path("same brief") != second._cache_path("same brief")


def test_a_missing_model_is_refused_not_guessed(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no distilled reader"):
        DistilledIntentModel(settings(tmp_path / "nope.json"))
    with pytest.raises(ValueError, match="no distilled reader"):
        DistilledIntentModel(settings(None))


def test_an_unreadable_model_is_refused(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"features": ["a"], "numeric": "not a mapping"}', encoding="utf-8")
    with pytest.raises(ValueError):
        DistilledIntentModel(settings(bad))


@pytest.mark.asyncio
async def test_edits_are_not_distilled_yet(tmp_path: Path) -> None:
    model = DistilledIntentModel(settings(write_model(tmp_path / "r.json")))
    assert await model.read_edit(object()) is None
    assert model.last_fallback_reason == "not_configured"


# ------------------------------------------------------------------------------ the chain


class Silent:
    """A reader that never answers."""

    model_id = "fake:silent"

    def __init__(self, reason: str = "quota") -> None:
        self.last_fallback_reason = reason
        self.calls = 0

    async def read_brief(self, text: str) -> None:
        self.calls += 1
        return None

    async def read_edit(self, *args: Any, **kwargs: Any) -> None:
        return None


class Loud:
    """A reader that always answers."""

    model_id = "fake:loud"

    def __init__(self) -> None:
        self.last_fallback_reason = None
        self.calls = 0

    async def read_brief(self, text: str) -> BriefSignals:
        self.calls += 1
        return BriefSignals(fsi_target=2.0)

    async def read_edit(self, *args: Any, **kwargs: Any) -> None:
        return None


@pytest.mark.asyncio
async def test_the_chain_stops_at_the_first_reader_that_answers() -> None:
    loud, after = Loud(), Silent()
    chain = ChainedReader([loud, after])
    got = await chain.read_brief("anything")
    assert got is not None and got.fsi_target == 2.0
    assert after.calls == 0, "a reader after the one that answered must not be called"
    assert chain.model_id == "fake:loud"


@pytest.mark.asyncio
async def test_the_chain_falls_through_and_the_reading_says_the_rules_read_it() -> None:
    chain = ChainedReader([Silent("quota"), Silent("unavailable")])
    got = await read_brief("car-free streets", chain)
    assert got.reader == "rules:brief-reader-v1"
    assert got.fallback_reason == "unavailable"


@pytest.mark.asyncio
async def test_the_chain_names_the_reader_that_answered_in_the_reading() -> None:
    chain = ChainedReader([Silent(), Loud()])
    got = await read_brief("a dense neighbourhood", chain)
    assert got.reader == "fake:loud+rules:brief-reader-v1"
    assert got.fallback_reason is None


@pytest.mark.asyncio
async def test_the_student_comes_before_the_hosted_reader(tmp_path: Path) -> None:
    student = DistilledIntentModel(settings(write_model(tmp_path / "r.json")))
    hosted = Loud()
    chain = ChainedReader([student, hosted])
    got = await chain.read_brief("FSI 4.6 here.")
    assert got is not None and got.fsi_target == 4.6
    assert hosted.calls == 0


def test_the_provider_is_selected_by_llm_provider(tmp_path: Path, monkeypatch: Any) -> None:
    path = write_model(tmp_path / "r.json")
    monkeypatch.setenv("LLM_PROVIDER", "distilled")
    monkeypatch.setenv("DISTILLED_READER_PATH", str(path))
    monkeypatch.setenv("DISTILLED_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    got = select_model(None, "m", 1.0)
    assert isinstance(got, DistilledIntentModel)


def test_a_missing_student_falls_through_to_the_rule_reader(tmp_path: Path,
                                                            monkeypatch: Any) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "distilled")
    monkeypatch.setenv("DISTILLED_READER_PATH", str(tmp_path / "absent.json"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert select_model(None, "m", 1.0) is None
