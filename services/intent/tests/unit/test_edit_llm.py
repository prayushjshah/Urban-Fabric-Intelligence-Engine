"""Language-model chat edits (constitution 2.1.1, VIII): no real CLI calls.

A fake ``claude`` (a small Python script pointed at by ``CLAUDE_CODE_PATH``) prints a canned
``EditReading`` for each phrasing and records what it received. The intent is built by the real
service from a brief and a site with code-pack limits (FSI and front setback by the building rules)
and a user height limit, then edited through ``POST /intents/{id}/edits``.

Covers: varied phrasings (less dense, a few floors, narrow streets, trees on one road, no cars, more
housing but keep the park, Hindi), clarifying questions and the answer with its context,
unsupported requests, locked values, code caps, clamping, direct dependencies, invalid output (rule
fallback), caching (restricted never), the catalogue size, and the data boundary (contract).
"""

from __future__ import annotations

import json
import textwrap
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from pingala_intent import app as app_module
from pingala_intent.claude_code_llm import ClaudeCodeIntentModel, edit_prompt_text
from pingala_intent.edits import (
    CANT_DO_MARKER,
    EDIT_SYSTEM_PROMPT,
    SPECS,
    EditPrompt,
    EditReading,
    FollowUp,
    catalogue,
    catalogue_text,
    edit_schema_json,
    estimate_tokens,
)
from pingala_intent.gemini_llm import IntentModelSettings, edit_request_body, edit_response_schema
from pingala_schema.factories import fid, site_context

SECRET = "gemini-secret-should-never-reach-the-cli"
BRIEF = "Confidential towers for client Zeta: a dense tall district with a big central park"

FAKE_CLI = textwrap.dedent(
    """
    import json, os, sys
    from pathlib import Path

    here = Path(__file__).parent
    stdin = sys.stdin.buffer.read().decode("utf-8")
    cwd = Path.cwd()
    record = {
        "argv": sys.argv[1:],
        "stdin": stdin,
        "env": sorted(os.environ),
        "env_values": list(os.environ.values()),
        "cwd_files": sorted(p.name for p in cwd.iterdir()),
        "system_prompt": (cwd / "system-prompt.txt").read_text("utf-8"),
    }
    with (here / "calls.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\\n")
    reply = json.loads((here / "reply.json").read_text("utf-8"))
    sys.stdout.write(reply["raw"] if "raw" in reply else json.dumps(reply["envelope"]))
    sys.exit(0)
    """
)


def _envelope(result: str) -> dict[str, Any]:
    return {"type": "result", "subtype": "success", "is_error": False, "result": result}


class Fake:
    """The fake CLI: briefs get a canned BriefSignals, edits the reading set with :meth:`reads`."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "claude_fake.py"
        self.path.write_text(FAKE_CLI, encoding="utf-8")
        self.brief()

    def brief(self) -> None:
        signals = {"density": "high", "height": "high", "green": True}
        self._write({"envelope": _envelope(json.dumps(signals))})

    def reads(self, **reading: Any) -> None:
        text = EditReading.model_validate(reading).model_dump_json(exclude_none=True)
        self._write({"envelope": _envelope(f"```json\n{text}\n```")})

    def raw(self, text: str) -> None:
        self._write({"raw": text})

    def _write(self, reply: dict[str, Any]) -> None:
        (self.root / "reply.json").write_text(json.dumps(reply), encoding="utf-8")

    @property
    def calls(self) -> list[dict[str, Any]]:
        path = self.root / "calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text("utf-8").splitlines()]

    @property
    def edit_calls(self) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["system_prompt"] == EDIT_SYSTEM_PROMPT]


SITE = site_context("GS-01")  # FSI 2.5 and a 3 m front setback by the building rules
LIMITS = {"height_max_m": 45}


class World:
    def __init__(self, client: httpx.AsyncClient, fake: Fake, model: ClaudeCodeIntentModel) -> None:
        self.client = client
        self.fake = fake
        self.model = model

    async def intent(self, confidentiality: str = "standard", brief: str = BRIEF) -> dict[str, Any]:
        self.fake.brief()
        response = await self.client.post(
            "/intents",
            json={
                "brief_id": fid("brief:edit"),
                "site_context_id": fid("site:edit"),
                "project_id": fid("project:edit"),
                "actor_user_id": fid("user:edit"),
                "brief_text": brief,
                "user_limits": LIMITS,
                "site_context": SITE,
                "confidentiality": confidentiality,
            },
        )
        assert response.status_code == 201, response.text
        intent: dict[str, Any] = response.json()
        return intent

    async def edit(self, intent: dict[str, Any], text: str, **extra: Any) -> httpx.Response:
        return await self.client.post(
            f"/intents/{intent['id']}/edits",
            json={"text": text, "actor_user_id": fid("user:edit"), **extra},
        )

    async def child(self, intent: dict[str, Any], text: str, **extra: Any) -> dict[str, Any]:
        response = await self.edit(intent, text, **extra)
        assert response.status_code == 201, response.text
        child: dict[str, Any] = response.json()
        return child


@pytest_asyncio.fixture
async def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[World]:
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    fake = Fake(tmp_path / "cli")
    model = ClaudeCodeIntentModel(
        IntentModelSettings(
            llm_provider="claude_code",
            claude_code_path=str(fake.path),
            claude_code_cache_dir=str(tmp_path / "cache"),
        )
    )
    monkeypatch.setattr(app_module, "select_model", lambda *args: model)
    transport = httpx.ASGITransport(app=app_module.create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://intent.test") as client:
        yield World(client, fake, model)


def value(intent: dict[str, Any], path: str) -> Any:
    node: Any = intent
    for part in path.strip("/").split("/"):
        node = node[part]
    return node["value"]


def changed_paths(child: dict[str, Any]) -> list[str]:
    return sorted(op["path"] for op in child["diff"])


# --------------------------------------------------------------------------- phrasings


@pytest.mark.asyncio
async def test_make_it_feel_less_dense(world: World) -> None:
    parent = await world.intent()
    world.fake.reads(
        understood="Lowered the built intensity and ground coverage so it feels less dense.",
        changes=[
            {"path": "/massing/fsi_target", "op": "scale", "factor": 0.8, "reason": "less dense"},
            {"path": "/massing/ground_coverage", "op": "decrease", "value": 0.1},
        ],
    )
    child = await world.child(parent, "make it feel less dense")
    assert value(child, "/massing/fsi_target") == pytest.approx(
        value(parent, "/massing/fsi_target") * 0.8, abs=0.01
    )
    assert value(child, "/massing/ground_coverage") == pytest.approx(
        value(parent, "/massing/ground_coverage") - 0.1, abs=0.001
    )
    assert changed_paths(child) == ["/massing/fsi_target", "/massing/ground_coverage"]
    assert child["change_summary"].startswith("Lowered the built intensity")
    assert child["parent_intent_id"] == parent["id"] and child["affected_stages"]
    prov = child["massing"]["fsi_target"]["provenance"]
    assert prov["source"] == "user" and prov["user_ref"]["user_id"] == fid("user:edit")
    assert prov["note"] == 'From the edit "make it feel less dense".'


@pytest.mark.asyncio
async def test_bump_the_towers_up_a_few_floors_respects_the_height_limit(world: World) -> None:
    parent = await world.intent()
    assert value(parent, "/massing/height_max") == 45  # the user limit already holds it
    mean = value(parent, "/massing/height_mean")
    world.fake.reads(
        understood="Raised the towers by three floors (about 9.6 m).",
        changes=[
            {"path": "/massing/height_max", "op": "increase", "value": 9.6},
            {"path": "/massing/height_mean", "op": "increase", "value": "3 floors"},
        ],
    )
    child = await world.child(parent, "bump the towers up a few floors")
    assert value(child, "/massing/height_max") == 45
    assert value(child, "/massing/height_mean") == pytest.approx(min(45, mean + 9.6), abs=0.05)
    assert "stops at 45 m" in child["change_summary"]
    assert "your limit" in child["change_summary"]


@pytest.mark.asyncio
async def test_the_streets_feel_too_narrow(world: World) -> None:
    parent = await world.intent()
    world.fake.reads(
        understood="Widened local streets and lanes by about a fifth.",
        changes=[
            {"path": "/network/row_width_by_level/local", "op": "scale", "factor": 1.2},
            {"path": "network.row_width_by_level.lane", "op": "scale", "factor": 1.2},
        ],
    )
    child = await world.child(parent, "the streets feel too narrow")
    assert changed_paths(child) == [
        "/network/row_width_by_level/lane",
        "/network/row_width_by_level/local",
    ]
    local = value(parent, "/network/row_width_by_level/local")
    assert value(child, "/network/row_width_by_level/local") == pytest.approx(local * 1.2, abs=0.1)


@pytest.mark.asyncio
async def test_more_trees_along_the_main_road_is_partly_supported(world: World) -> None:
    parent = await world.intent()
    world.fake.reads(
        understood="Raised tree cover across the district.",
        changes=[{"path": "/open_space/tree_cover_target", "op": "increase", "value": 0.1}],
        unsupported="Trees can't be placed along one particular road yet.",
    )
    child = await world.child(parent, "can we have more trees along the main road")
    assert child["change_summary"] == (
        "Raised tree cover across the district. "
        f"{CANT_DO_MARKER} Trees can't be placed along one particular road yet."
    )
    assert value(child, "/open_space/tree_cover_target") == pytest.approx(
        value(parent, "/open_space/tree_cover_target") + 0.1
    )


@pytest.mark.asyncio
async def test_no_cars_please(world: World) -> None:
    parent = await world.intent()
    world.fake.reads(
        understood="Cars are kept out and most streets become pedestrian-only.",
        changes=[
            {"path": "/mobility/car_access_level", "op": "set", "value": "None"},
            {"path": "/mobility/pedestrian_only_share", "op": "set", "value": "80%"},
        ],
    )
    child = await world.child(parent, "no cars please")
    assert value(child, "/mobility/car_access_level") == "none"
    assert value(child, "/mobility/pedestrian_only_share") == 0.8
    assert 1 in child["affected_stages"]


@pytest.mark.asyncio
async def test_more_housing_but_keep_the_park_stays_within_the_building_rules(
    world: World,
) -> None:
    parent = await world.intent()
    assert value(parent, "/massing/fsi_target") == 2.5  # at the code-pack cap
    world.fake.reads(
        understood="Added homes by raising FSI and coverage; the park is kept.",
        changes=[
            {"path": "/massing/fsi_target", "op": "scale", "factor": 1.2},
            {"path": "/massing/ground_coverage", "op": "increase", "value": 0.05},
        ],
    )
    child = await world.child(parent, "I want more housing but keep the park")
    assert value(child, "/massing/fsi_target") == 2.5  # never beyond the building rules
    assert changed_paths(child) == ["/massing/ground_coverage"]
    assert value(child, "/open_space/ratio") == value(parent, "/open_space/ratio")
    assert "the most the building rules allow" in child["change_summary"]


@pytest.mark.asyncio
async def test_hindi_request(world: World) -> None:
    parent = await world.intent()
    world.fake.reads(
        understood="Made the buildings a bit taller.",
        changes=[{"path": "/massing/height_mean", "op": "scale", "factor": 1.1}],
    )
    text = "इमारतें थोड़ी ऊँची करो"
    child = await world.child(parent, text)
    assert value(child, "/massing/height_mean") > value(parent, "/massing/height_mean")
    assert world.fake.edit_calls[-1]["stdin"].endswith(f"Designer's request:\n{text}")
    assert child["massing"]["height_mean"]["provenance"]["note"] == f'From the edit "{text}".'


# --------------------------------------------------------------------------- questions, unsupported


@pytest.mark.asyncio
async def test_ambiguous_request_asks_and_the_answer_carries_the_context(world: World) -> None:
    parent = await world.intent()
    question = "What should feel better: more greenery, lower buildings or quieter streets?"
    world.fake.reads(question=question)
    response = await world.edit(parent, "make it better")
    assert response.status_code == 200
    assert response.json() == {"question": question}
    stored = await world.client.get(f"/intents/{parent['id']}")
    assert stored.json()["status"] == "awaiting_review"  # no child: the parent is still current

    world.fake.reads(
        understood="Added more greenery: open space and tree cover are up.",
        changes=[{"path": "/open_space/tree_cover_target", "op": "increase"}],
    )
    child = await world.child(
        parent, "more greenery", follow_up={"request": "make it better", "question": question}
    )
    assert child["change_summary"].startswith("Added more greenery")
    stdin = world.fake.edit_calls[-1]["stdin"]
    assert stdin.endswith(
        "Designer's earlier request:\nmake it better\n\n"
        f"Your question:\n{question}\n\nDesigner's answer:\nmore greenery"
    )
    # no amount given: the plain step (+0.1 on a share)
    assert value(child, "/open_space/tree_cover_target") == pytest.approx(
        value(parent, "/open_space/tree_cover_target") + 0.1
    )


@pytest.mark.asyncio
async def test_moving_the_park_is_unsupported(world: World) -> None:
    parent = await world.intent()
    world.fake.reads(
        unsupported="Parks can't be moved to a particular corner yet; open space is placed by "
        "the generator."
    )
    response = await world.edit(parent, "move the park to the north corner")
    assert response.status_code == 200
    assert response.json() == {
        "unsupported": "Parks can't be moved to a particular corner yet; open space is placed by "
        "the generator."
    }


@pytest.mark.asyncio
async def test_model_explains_a_limit_without_changes(world: World) -> None:
    """Seen in the real smoke run: the model itself says the towers are at the limit."""
    parent = await world.intent()
    said = "The tallest buildings are already at 45 m, your height limit, so they stay."
    world.fake.reads(understood=said)
    response = await world.edit(parent, "bump the towers up a few floors")
    assert response.status_code == 200
    assert response.json() == {"understood": said}


@pytest.mark.asyncio
async def test_empty_reading_falls_back_to_the_rules(world: World) -> None:
    parent = await world.intent()
    world.fake.reads()
    child = await world.child(parent, "fewer cars")
    assert value(child, "/mobility/car_access_level") == "none"


@pytest.mark.asyncio
async def test_locked_value_is_never_changed(world: World) -> None:
    parent = await world.intent()
    locked = await world.client.post(
        f"/intents/{parent['id']}/edits",
        json={"patch": [{"op": "replace", "path": "/massing/height_mean/locked", "value": True}]},
    )
    assert locked.status_code == 201
    parent = locked.json()
    world.fake.reads(
        understood="Raised the typical height.",
        changes=[{"path": "/massing/height_mean", "op": "scale", "factor": 1.2}],
    )
    response = await world.edit(parent, "make the buildings taller on average")
    assert response.status_code == 200
    assert response.json()["notes"] == [
        f"The typical height is locked, so it stays at {value(parent, '/massing/height_mean'):g} m."
    ]
    assert "/massing/height_mean|typical height|" in world.fake.edit_calls[-1]["stdin"]
    line = next(
        ln
        for ln in world.fake.edit_calls[-1]["stdin"].splitlines()
        if "/massing/height_mean|" in ln
    )
    assert "locked" in line


@pytest.mark.asyncio
async def test_clamping_and_direct_dependencies(world: World) -> None:
    parent = await world.intent()
    world.fake.reads(
        understood="Capped heights at 20 m, full coverage and a strict grid.",
        changes=[
            {"path": "/massing/height_max", "op": "set", "value": 20},
            {"path": "/massing/ground_coverage", "op": "set", "value": 1.4},
            {"path": "/network/organicness", "op": "decrease", "value": 5},
            {"path": "/brief_id", "op": "set", "value": "x"},  # not editable: ignored
        ],
    )
    child = await world.child(parent, "cap heights at 20 m, cover the plots, strict grid")
    assert value(child, "/massing/height_max") == 20
    assert value(child, "/massing/height_mean") == 15  # follows: 0.75 x the new maximum
    assert value(child, "/massing/height_min") <= 15
    assert value(child, "/massing/ground_coverage") == 1  # schema range
    assert value(child, "/network/organicness") == 0
    assert child["brief_id"] == parent["brief_id"]
    assert "typical height follows to 15 m" in child["change_summary"]


@pytest.mark.asyncio
async def test_code_set_setback_cannot_go_below_the_rule(world: World) -> None:
    parent = await world.intent()
    world.fake.reads(
        understood="Brought the fronts to the street.",
        changes=[{"path": "/street_edge/setback", "op": "set", "value": 0}],
    )
    response = await world.edit(parent, "build right up to the pavement")
    assert response.status_code == 200
    assert response.json()["notes"] == [
        "The front setback stays at least 3 m: the building rules require it."
    ]


@pytest.mark.asyncio
async def test_invalid_model_output_falls_back_to_the_rules(world: World) -> None:
    parent = await world.intent()
    world.fake.raw("not json at all")
    child = await world.child(parent, "make the buildings taller")
    assert world.model.last_fallback_reason == "unavailable"
    assert "Raised the maximum height" in child["change_summary"]
    assert child["massing"]["height_max"]["provenance"]["note"].startswith("From the edit")


@pytest.mark.asyncio
async def test_rules_alone_when_no_model_is_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_module, "select_model", lambda *args: None)
    transport = httpx.ASGITransport(app=app_module.create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://intent.test") as client:
        created = await client.post(
            "/intents",
            json={
                "brief_id": fid("brief:rules"),
                "site_context_id": fid("site:rules"),
                "brief_text": "a quiet village",
            },
        )
        response = await client.post(
            f"/intents/{created.json()['id']}/edits", json={"text": "fewer cars"}
        )
    assert response.status_code == 201
    assert response.json()["mobility"]["car_access_level"]["value"] == "none"


# --------------------------------------------------------------------------- cache


@pytest.mark.asyncio
async def test_edit_readings_are_cached(world: World, tmp_path: Path) -> None:
    parent = await world.intent()
    world.fake.reads(question="Which part should change?")
    for _ in range(2):
        assert (await world.edit(parent, "make it better")).status_code == 200
    assert len(world.fake.edit_calls) == 1
    [cached] = list((tmp_path / "cache" / "edits").iterdir())
    assert "make it better" not in cached.read_text("utf-8")
    # another text, or the same text after the design changed, is read afresh
    await world.edit(parent, "make it nicer")
    assert len(world.fake.edit_calls) == 2


@pytest.mark.asyncio
async def test_restricted_projects_edit_but_are_never_cached(world: World, tmp_path: Path) -> None:
    parent = await world.intent("restricted")
    world.fake.reads(question="Which part should change?")
    for _ in range(2):
        assert (await world.edit(parent, "make it better")).status_code == 200
    assert len(world.fake.edit_calls) == 2
    assert not (tmp_path / "cache" / "edits").exists()
    world.fake.reads(
        understood="Raised tree cover.",
        changes=[{"path": "/open_space/tree_cover_target", "op": "increase", "value": 0.05}],
    )
    child = await world.child(parent, "more trees for client Zeta")
    # restricted: the request is not quoted on the stored values
    assert child["open_space"]["tree_cover_target"]["provenance"]["note"] == (
        "Changed by a chat edit."
    )


# --------------------------------------------------------------------------- data boundary (VIII)


@pytest.mark.asyncio
async def test_only_the_catalogue_and_edit_text_reach_the_cli(world: World) -> None:
    """Contract (constitution VIII, 2.1.1): an edit of a restricted project with ids, a user limit
    and a site with code-pack rules; the CLI's stdin holds the output instructions, the
    EditReading schema, the editable-parameter catalogue and the edit text, its system prompt is
    the fixed edit prompt, and nothing else: no ids, geometry, site data, brief text, provenance
    notes, precedent names or clause text."""
    parent = await world.intent("restricted")
    world.fake.reads(
        understood="Lowered the built intensity.",
        changes=[{"path": "/massing/fsi_target", "op": "scale", "factor": 0.9}],
    )
    text = "make it a little less dense"
    child = await world.child(parent, text)
    [call] = world.fake.edit_calls
    expected_catalogue = catalogue_text(
        catalogue(parent, app_caps(parent), text)  # the same catalogue the service built
    )
    assert call["stdin"] == edit_prompt_text(
        EditPrompt(text, expected_catalogue), edit_schema_json()
    )
    assert call["system_prompt"] == EDIT_SYSTEM_PROMPT
    assert call["cwd_files"] == ["mcp.json", "system-prompt.txt"]
    assert "GEMINI_API_KEY" not in call["env"] and SECRET not in call["env_values"]

    sent = json.dumps([call["stdin"], call["argv"], call["system_prompt"]], ensure_ascii=False)
    ids = {parent[k] for k in ("id", "project_id", "brief_id", "site_context_id")}
    ids |= {fid("user:edit"), child["id"]}
    ids |= {p["sample_id"] for p in parent["precedents"]}
    ids |= {a["id"] for a in parent["attractors"]}
    ids |= {c["id"] for c in parent["conflicts"]}
    private = [*ids, BRIEF, "Zeta", "central park", SECRET, SITE["id"]]
    private += [p["name"] for p in parent["precedents"] if p.get("name")]
    private += [c["message"] for c in parent["conflicts"]]
    for hc in SITE["hard_constraints"]:
        ref = hc["provenance"].get("code_ref")
        if ref:
            private += [ref["clause"], ref["pack"].upper()]
    private += [str(xy) for xy in SITE["boundary"]["coordinates"][0][:3]]
    for item in private:
        assert str(item) not in sent, f"{item!r} reached the CLI"
    assert "The brief" not in sent  # provenance notes stay home
    assert "limited by the building rules" in call["stdin"]  # the cap flag, not the clause


def app_caps(parent: dict[str, Any]) -> Any:
    from pingala_intent.conflicts import collect_limits
    from pingala_intent.edits import caps_from_limits

    return caps_from_limits(collect_limits(SITE, LIMITS, fid("user:edit")))


def test_gemini_edit_request_holds_only_the_prompt_catalogue_and_text() -> None:
    prompt = EditPrompt("more trees", "path|label\n/open_space/tree_cover_target|tree cover|0.2")
    body = edit_request_body(prompt, edit_response_schema())
    assert set(body) == {"systemInstruction", "contents", "generationConfig"}
    assert body["systemInstruction"]["parts"][0]["text"] == EDIT_SYSTEM_PROMPT
    assert body["contents"] == [{"role": "user", "parts": [{"text": prompt.user_text()}]}]
    change = body["generationConfig"]["responseSchema"]["properties"]["changes"]["items"]
    assert change["properties"]["value"]["type"] == "STRING"  # numbers or options as text


def test_follow_up_prompt_carries_the_question() -> None:
    prompt = EditPrompt("taller", "cat", FollowUp("make it better", "What should change?"))
    assert prompt.user_text() == (
        "Editable parameters:\ncat\n\nDesigner's earlier request:\nmake it better\n\n"
        "Your question:\nWhat should change?\n\nDesigner's answer:\ntaller"
    )


# --------------------------------------------------------------------------- catalogue


@pytest.mark.asyncio
async def test_catalogue_is_token_lean(world: World) -> None:
    parent = await world.intent()
    caps = app_caps(parent)
    plain = catalogue_text(catalogue(parent, caps, "make it feel less dense"))
    everything = catalogue_text(
        catalogue(
            parent,
            caps,
            "feel parking facade glass roof blocks plots streets junction one-way dead ends "
            "transit hierarchy variety depth build-to line",
        )
    )
    assert estimate_tokens(plain) <= 800
    assert estimate_tokens(everything) <= 1500
    assert "/feel_targets/" not in catalogue_text(catalogue(parent, caps, "taller please"))
    assert "/feel_targets/enclosure" in plain  # "feel" mentioned


def test_catalogue_ranges_match_the_schema() -> None:
    schema = json.loads(
        (
            Path(__file__).resolve().parents[4]
            / "packages/schema/jsonschema/design-intent.schema.json"
        ).read_text("utf-8")
    )

    def bounds(path: str) -> tuple[Any, Any, Any]:
        node = schema
        for part in path.strip("/").split("/"):
            node = node["properties"][part]
        value = node["allOf"][1]["properties"]["value"]
        return value.get("minimum"), value.get("maximum"), value.get("enum")

    for spec in SPECS:
        lo, hi, enum = bounds(spec.path)
        if spec.options:
            if enum is not None:
                assert tuple(enum) == spec.options, spec.path
        else:
            assert (spec.lo, spec.hi) == (lo, hi), spec.path
