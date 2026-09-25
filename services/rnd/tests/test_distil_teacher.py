"""Corpus and teacher pass: determinism, splits, the privacy contract, caching and the budget.

Nothing here calls a real model: the transport is a fake that answers from the prompt it is given.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pingala_rnd.distil import TEACHER_BATCH
from pingala_rnd.distil import corpus as dc
from pingala_rnd.distil.teacher import (
    PARAPHRASES,
    Teacher,
    import_oracle_answers,
    merge_labels,
    spec,
)


def fake_scenarios(n: int = 25) -> list[dict[str, Any]]:
    """Conformance-shaped scenarios: only the fields the corpus reads."""
    out = []
    for i in range(n):
        sid = f"C{i + 1:04d}"
        out.append({
            "id": sid,
            "split": "heldout" if i % 5 == 0 else "train",
            "tier": ["numbers", "place", "feel", "site_only", "mix"][i % 5],
            "brief": {"tier": "numbers", "text": f"FSI {1 + i % 5}.", "stated": {"fsi": 1 + i % 5},
                      "place": None, "place_name": None, "feel": [], "contradiction": None},
            "site_summary": {"city": "Pune", "area_ha": 2.0 + i / 10, "mode": "explore"},
        })
    return out


# ------------------------------------------------------------------------------ the corpus


def test_corpus_is_deterministic() -> None:
    scenarios = fake_scenarios()
    a = dc.build(scenarios, reading=40, expectation=30, paraphrase=6)
    b = dc.build(scenarios, reading=40, expectation=30, paraphrase=6)
    assert a == b


def test_expectation_items_inherit_the_scenario_split() -> None:
    """The conformance held-out split is the judge: an item built on a held-out site may never be
    trained on, so it inherits that split rather than getting one of its own."""
    scenarios = fake_scenarios()
    by_id = {s["id"]: s for s in scenarios}
    items = dc.expectation_items(scenarios, 60)
    assert items, "no expectation items"
    for item in items:
        assert item["split"] == by_id[item["site_ref"]]["split"]
    assert {i["split"] for i in items} == {"train", "heldout"}


def test_every_scenario_becomes_an_importable_item() -> None:
    scenarios = fake_scenarios()
    ids = {i["id"] for i in dc.expectation_items(scenarios, 0)}
    assert ids == {f"E{s['id']}" for s in scenarios}


def test_a_tier_balanced_prefix() -> None:
    """Any prefix of the corpus has every tier, so a teacher pass that stops early is not skewed."""
    items = dc.reading_items(600)
    assert len({i["tier"] for i in items[:60]}) >= 5


def test_paraphrase_items_prefer_heldout_and_skip_empty_briefs() -> None:
    reads = dc.reading_items(300)
    paras = dc.paraphrase_items(20, reads)
    assert len(paras) == 20
    assert all(p["brief"]["text"].strip() for p in paras)
    assert all(p["split"] == "heldout" for p in paras)


# ------------------------------------------------------------------------- the privacy contract


@pytest.mark.contract
@pytest.mark.parametrize("task", ["reading", "expectation", "paraphrase"])
def test_only_brief_text_and_numeric_site_summary_are_sent(task: str) -> None:
    """Constitution VIII / 2.1.1: the prompt carries the fixed system prompt, the answer schema,
    a batch-local key, the brief text and (expectation only) the numeric site summary. No ids."""
    scenarios = fake_scenarios()
    corpus = dc.build(scenarios, reading=40, expectation=30, paraphrase=6)
    items = corpus["items"][task]
    sp = spec(task)
    stdin, keys = sp.stdin(items[: sp.batch])
    for item in items[: sp.batch]:
        assert item["id"] not in stdin, f"{item['id']} leaked into the prompt"
        if item.get("site_ref"):
            assert item["site_ref"] not in stdin
    assert keys == [f"s{i + 1}" for i in range(min(sp.batch, len(items)))]
    for allowed in sp.payload(items[0], "s1"):
        assert allowed in ("key", "brief", "site")
    if task != "expectation":
        assert "site" not in sp.payload(items[0], "s1")


@pytest.mark.contract
def test_prompt_digests_are_stable_and_distinct() -> None:
    """A digest pins a prompt version: it must not drift between runs, and the three tasks must
    not share a cache."""
    digests = {t: spec(t).prompt_digest() for t in ("reading", "expectation", "paraphrase")}
    assert len(set(digests.values())) == 3
    assert digests == {t: spec(t).prompt_digest() for t in digests}


def test_the_reading_prompt_shows_the_ups_schema() -> None:
    sp = spec("reading")
    extra = sp.extra_schema()
    assert extra is not None
    assert "fsi_target" in extra[1] and "open_space_share" in extra[1]


# ------------------------------------------------------------------------------ the teacher loop


class FakeTransport:
    """Answers any batch from the keys in its prompt; counts calls; can fail on demand."""

    def __init__(self, task: str, fail_after: int | None = None) -> None:
        self.task = task
        self.calls = 0
        self.fail_after = fail_after

    async def __call__(self, stdin: str, system_prompt: str) -> tuple[str | None, str | None]:
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            return None, "quota"
        n = stdin.count('"key": "s')
        if self.task == "reading":
            body = {"readings": [{"key": f"s{i + 1}", "signals": {"fsi_target": 2.0}}
                                 for i in range(n)]}
        elif self.task == "paraphrase":
            body = {"paraphrases": [{"key": f"s{i + 1}",
                                     "paraphrases": [f"say {i}-{j}" for j in range(PARAPHRASES)]}
                                    for i in range(n)]}
        else:
            def rng(v: float) -> dict[str, Any]:
                return {"expected": v, "lo": v * 0.8, "hi": v * 1.2, "why": "fake"}

            body = {"expectations": [{
                "key": f"s{i + 1}", "fsi": rng(2.0), "height_max_m": rng(20.0),
                "block_area_m2": rng(6000.0), "block_aspect": rng(1.5),
                "open_share": {"expected": 0.2, "lo": 0.1, "hi": 0.3, "why": "fake"},
                "pedestrian_share": {"expected": 0.2, "lo": 0.1, "hi": 0.3, "why": "fake"},
                "typology": {"primary": "closed_perimeter_block"},
                "typology_mix": {"closed_perimeter_block": 100.0},
                "street_pattern": {"value": "grid"}, "car_access": {"value": "limited"},
            } for i in range(n)]}
        return json.dumps(body), None


def test_batches_are_twenty_and_labels_validate(tmp_path: Path) -> None:
    items = dc.reading_items(60)
    fake = FakeTransport("reading")
    status = Teacher(tmp_path, fake, "fake:1", budget=10).run("reading", items, log=lambda _: None)
    assert status["labelled"] == 60
    assert status["calls"] == 60 // TEACHER_BATCH == 3
    labels = Teacher(tmp_path, None, "fake:1").labels("reading")
    assert labels["R00001"]["signals"] == {"fsi_target": 2.0}


def test_unknown_signal_keys_are_dropped_not_the_whole_reading(tmp_path: Path) -> None:
    class Sloppy(FakeTransport):
        async def __call__(self, stdin: str, system_prompt: str) -> tuple[str | None, str | None]:
            self.calls += 1
            n = stdin.count('"key": "s')
            return json.dumps({"readings": [
                {"key": f"s{i + 1}", "signals": {"fsi_target": 3.0, "vibe": "nice"}}
                for i in range(n)]}), None

    items = dc.reading_items(20)
    Teacher(tmp_path, Sloppy("reading"), "fake:1", budget=5).run(
        "reading", items, log=lambda _: None)
    assert Teacher(tmp_path, None).labels("reading")["R00001"]["signals"] == {"fsi_target": 3.0}


def test_a_share_answered_in_percent_becomes_a_fraction(tmp_path: Path) -> None:
    scenarios = fake_scenarios()
    items = dc.expectation_items(scenarios, 20)[-20:]
    Teacher(tmp_path, FakeTransport("expectation"), "fake:1", budget=5).run(
        "expectation", items, log=lambda _: None)
    row = next(iter(Teacher(tmp_path, None).labels("expectation").values()))
    assert row["open_share"]["hi"] <= 1.0
    assert row["typology_mix"] == {"closed_perimeter_block": 1.0}  # 100 -> 1.0


def test_a_second_run_costs_nothing(tmp_path: Path) -> None:
    items = dc.reading_items(40)
    first = FakeTransport("reading")
    Teacher(tmp_path, first, "fake:1", budget=10).run("reading", items, log=lambda _: None)
    again = FakeTransport("reading")
    status = Teacher(tmp_path, again, "fake:1", budget=10).run(
        "reading", items, log=lambda _: None)
    assert again.calls == 0
    assert status["calls"] == 0 and status["labelled"] == 40


def test_the_budget_stops_the_loop_cleanly_and_says_where(tmp_path: Path) -> None:
    items = dc.reading_items(100)
    status = Teacher(tmp_path, FakeTransport("reading"), "fake:1", budget=2).run(
        "reading", items, workers=1, log=lambda _: None)
    assert status["stopped"] == "budget"
    assert status["stopped_at"] and status["labelled"] == 2 * TEACHER_BATCH


def test_a_quota_answer_stops_the_loop_and_keeps_what_was_labelled(tmp_path: Path) -> None:
    items = dc.reading_items(100)
    status = Teacher(tmp_path, FakeTransport("reading", fail_after=2), "fake:1", budget=50).run(
        "reading", items, workers=1, log=lambda _: None)
    assert status["stopped"] == "cli:quota"
    assert status["labelled"] == 2 * TEACHER_BATCH


def test_no_transport_never_invents_a_label(tmp_path: Path) -> None:
    status = Teacher(tmp_path, None, "fake:1").run(
        "reading", dc.reading_items(20), log=lambda _: None)
    assert status["stopped"] == "no_transport" and status["labelled"] == 0


def test_labels_are_refilled_from_the_cache_by_the_current_parser(tmp_path: Path) -> None:
    items = dc.reading_items(20)
    teacher = Teacher(tmp_path, FakeTransport("reading"), "fake:1", budget=5)
    teacher.run("reading", items, log=lambda _: None)
    teacher.labels_path("reading").unlink()
    assert len(Teacher(tmp_path, None, "fake:1").reparse("reading")) == 20


def test_workers_do_not_change_the_labels(tmp_path: Path) -> None:
    items = dc.reading_items(80)
    one = tmp_path / "one"
    many = tmp_path / "many"
    Teacher(one, FakeTransport("reading"), "fake:1", budget=10).run(
        "reading", items, workers=1, log=lambda _: None)
    Teacher(many, FakeTransport("reading"), "fake:1", budget=10).run(
        "reading", items, workers=3, log=lambda _: None)
    assert Teacher(one, None).labels("reading") == Teacher(many, None).labels("reading")


# ------------------------------------------------------------------------------ free labels


def test_oracle_answers_import_as_expectation_labels(tmp_path: Path) -> None:
    src = tmp_path / "answers.json"
    src.write_text(json.dumps({
        "version": "conformance-oracle/1.0.0", "prompt": "abc123", "model": "claude-code:default",
        "answers": {
            "C0001": {"key": "s1", "fsi": {"expected": 2.0, "lo": 1.8, "hi": 2.2},
                      "height_max_m": {"expected": 20.0, "lo": 18.0, "hi": 24.0},
                      "block_area_m2": {"expected": 6000.0, "lo": 4000.0, "hi": 8000.0},
                      "open_share": {"expected": 0.2, "lo": 0.1, "hi": 0.3},
                      "pedestrian_share": {"expected": 0.1, "lo": 0.0, "hi": 0.2},
                      "typology": {"primary": "slab"}, "street_pattern": {"value": "grid"},
                      "car_access": {"value": "full"}, "edit": {"effects": []}},
            "C0002": {"key": "s2", "fsi": {"expected": 1.0, "lo": 0.8, "hi": 1.2}},
        },
    }), encoding="utf-8")
    out = tmp_path / "labels.json"
    got = import_oracle_answers(src, out)
    assert got["imported"] == 1  # C0002 is incomplete and is not a label
    labels = merge_labels(out)
    assert set(labels) == {"EC0001"}
    assert labels["EC0001"]["teacher_prompt"] == "abc123"
    assert labels["EC0001"]["teacher_model"] == "claude-code:default"
    assert "edit" not in labels["EC0001"]


def test_merge_labels_stamps_every_row_with_the_teacher_and_prompt(tmp_path: Path) -> None:
    items = dc.reading_items(20)
    teacher = Teacher(tmp_path, FakeTransport("reading"), "claude-code:x", budget=5)
    teacher.run("reading", items, log=lambda _: None)
    for row in merge_labels(teacher.labels_path("reading")).values():
        assert row["teacher_model"] == "claude-code:x"
        assert row["teacher_prompt"] == spec("reading").prompt_digest()
