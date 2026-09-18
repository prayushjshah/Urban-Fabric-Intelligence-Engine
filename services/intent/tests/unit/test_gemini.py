"""Gemini brief reader: schema conversion, retries, fallback, merge, key never logged, data
boundary (only the brief text is sent) and the recorded reading (RFC-0003)."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest
from pingala_intent import app as app_module
from pingala_intent import gemini_llm
from pingala_intent.app import merge_signals, read_brief
from pingala_intent.builder import Builder
from pingala_intent.gemini_llm import GeminiIntentModel, IntentModelSettings, to_gemini_schema
from pingala_intent.local_llm import SYSTEM_PROMPT
from pingala_intent.signals import (
    FREE_TEXT_FIELDS,
    BriefSignals,
    SignalView,
    normalise_signals,
    read_brief_rules,
)
from pingala_schema import iter_errors
from pingala_schema.factories import fid
from pingala_schema.invariants import check_intent_brief_reading
from pingala_schema.models import BriefSignals as UpsBriefSignals
from pydantic import SecretStr

FAKE_KEY = "test-key-should-never-appear-in-logs"
#: ``_patch`` replaces ``httpx.AsyncClient`` for Gemini; the test's own client must stay real.
_RealAsyncClient = httpx.AsyncClient


def _settings() -> IntentModelSettings:
    return IntentModelSettings(
        llm_provider="gemini", gemini_api_key=SecretStr(FAKE_KEY), gemini_model="gemini-test"
    )


def _patch(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    real = httpx.AsyncClient

    def factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(gemini_llm.httpx, "AsyncClient", factory)
    monkeypatch.setattr(gemini_llm, "BACKOFF_S", 0.0)


def _ok(signals: BriefSignals) -> httpx.Response:
    return httpx.Response(
        200,
        json={"candidates": [{"content": {"parts": [{"text": signals.model_dump_json()}]}}]},
    )


def test_schema_conversion_is_gemini_compatible() -> None:
    schema = to_gemini_schema(BriefSignals.model_json_schema())
    text = json.dumps(schema)
    assert schema["type"] == "OBJECT"
    for banned in ("$ref", "anyOf", "$defs", "additionalProperties", '"null"'):
        assert banned not in text
    assert schema["properties"]["car_access"]["enum"] == ["none", "limited", "full"]
    # "not said" = the property is left out (UPS BriefSignals), so nothing is nullable
    assert "nullable" not in text and "required" not in schema
    assert schema["properties"]["uses"]["items"]["enum"] == [
        "residential",
        "commercial",
        "civic",
        "mixed",
        "industrial",
    ]


@pytest.mark.asyncio
async def test_structured_request_and_key_header(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["key"] = request.headers["x-goog-api-key"]
        seen["body"] = json.loads(request.content)
        seen["url"] = str(request.url)
        return _ok(BriefSignals(style_keywords=["bazaar"], density="high"))

    _patch(monkeypatch, handler)
    got = await GeminiIntentModel(_settings()).read_brief("a dense bazaar")
    assert got is not None and SignalView(got).density == "high"
    assert seen["key"] == FAKE_KEY and "gemini-test:generateContent" in seen["url"]
    config = seen["body"]["generationConfig"]
    assert config["responseMimeType"] == "application/json" and config["temperature"] == 0
    # Only the brief text is sent as user content.
    assert seen["body"]["contents"] == [{"role": "user", "parts": [{"text": "a dense bazaar"}]}]


@pytest.mark.asyncio
async def test_retries_on_overload_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] < 3 else _ok(BriefSignals(height="low"))

    _patch(monkeypatch, handler)
    got = await GeminiIntentModel(_settings()).read_brief("low buildings")
    assert got is not None and SignalView(got).height == "low" and calls["n"] == 3


@pytest.mark.asyncio
async def test_falls_back_and_never_logs_key(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _patch(monkeypatch, lambda request: httpx.Response(403, json={"error": "denied"}))
    caplog.set_level(logging.DEBUG)
    model = GeminiIntentModel(_settings())
    got, model_id, _, reason = await read_brief("car-free streets", model)
    assert model_id == "rules:brief-reader-v1" and SignalView(got).car_access == "none"
    assert reason == "unavailable"
    assert FAKE_KEY not in caplog.text


def test_missing_key_is_refused() -> None:
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiIntentModel(IntentModelSettings(llm_provider="gemini", gemini_api_key=None))


def test_merge_keeps_model_values_and_fills_gaps_from_rules() -> None:
    model = BriefSignals(style_keywords=["medieval"], car_access="full", modern_twist=True)
    rules = read_brief_rules(
        "A medieval European city with a modern twist that supports car traffic"
    )
    merged, filled = merge_signals(model, rules)
    view = SignalView(merged)
    assert view.car_access == "full" and view.style_keywords == ["medieval"]
    assert view.through_traffic is True  # filled from the rule reader
    assert filled == ["through_traffic"]


# --------------------------------------------------------------------------- data boundary (VIII)


def test_response_schema_comes_from_the_generated_binding() -> None:
    assert BriefSignals is UpsBriefSignals  # the service has no hand-written copy (RFC-0003)
    model = GeminiIntentModel(_settings())
    assert model._schema == to_gemini_schema(UpsBriefSignals.model_json_schema())
    assert set(model._schema["properties"]) == set(UpsBriefSignals.model_fields)


def _strings(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [s for v in node.values() for s in _strings(v)]
    if isinstance(node, list):
        return [s for v in node for s in _strings(v)]
    return []


@pytest.mark.asyncio
async def test_request_body_holds_only_the_system_prompt_and_brief_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Contract (constitution VIII, RFC-0003 section 4): a whole intent request goes through the
    real service with ids, user limits and a site; Gemini sees the system prompt and the brief
    text (plus output settings) and nothing else."""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return _ok(BriefSignals(density="high"))

    _patch(monkeypatch, handler)
    model = GeminiIntentModel(_settings())
    monkeypatch.setattr(app_module, "select_model", lambda *args: model)
    brief = "A dense bazaar district with shaded lanes"
    ids = {
        "brief_id": fid("brief:boundary"),
        "site_context_id": fid("site:boundary"),
        "project_id": fid("project:boundary"),
        "actor_user_id": fid("user:boundary"),
    }
    site = {"project_id": ids["project_id"], "hard_constraints": [], "name": "Client plot 7"}
    transport = httpx.ASGITransport(app=app_module.create_app())
    async with _RealAsyncClient(transport=transport, base_url="http://intent.test") as client:
        response = await client.post(
            "/intents",
            json={
                **ids,
                "brief_text": brief,
                "user_limits": {"height_max_m": 27.5},
                "site_context": site,
                "confidentiality": "restricted",
            },
        )
    assert response.status_code == 201, response.text
    assert response.json()["brief_reading"]["reader"] == "gemini:gemini-test+rules:brief-reader-v1"

    assert len(bodies) == 1
    body = bodies[0]
    assert body == {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": brief}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": model._schema,
        },
    }
    # Belt and braces: none of the other request values appears anywhere in what was sent.
    sent = json.dumps(body)
    for private in [*ids.values(), "27.5", "Client plot 7", "restricted", FAKE_KEY]:
        assert private not in sent
    prose = _strings({k: v for k, v in body.items() if k != "generationConfig"})
    assert [s for s in prose if s != "user"] == [SYSTEM_PROMPT, brief]


# --------------------------------------------------------------------------- recorded reading


@pytest.mark.asyncio
async def test_read_brief_reports_fields_filled_by_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, lambda request: _ok(BriefSignals(style_keywords=["medieval"])))
    read = await read_brief(
        "A medieval town with a modern twist that supports car traffic",
        GeminiIntentModel(_settings()),
    )
    assert read.reader == "gemini:gemini-test+rules:brief-reader-v1"
    assert read.filled_by_rules == ["car_access", "through_traffic", "modern_twist"]
    assert SignalView(read.signals).style_keywords == ["medieval"]


def test_model_nulls_and_empty_lists_are_omitted() -> None:
    raw = {"density": "low", "height": None, "uses": [], "notes": []}
    got = normalise_signals(BriefSignals.model_validate(raw))
    assert got.model_dump(exclude_none=True, mode="json") == {"density": "low"}


def _built(confidentiality: str, filled: list[str]) -> dict[str, Any]:
    signals = read_brief_rules("")  # an empty brief always carries a note
    intent = Builder([], signals, None).build(
        project_id=fid("p"),
        brief_id=fid("b"),
        site_context_id=fid("s"),
        model_id="gemini:gemini-test+rules:brief-reader-v1",
        filled_by_rules=filled,
        confidentiality=confidentiality,  # type: ignore[arg-type]
    )
    assert [e.message for e in iter_errors("DesignIntent", intent)] == []
    check_intent_brief_reading(intent)
    return intent


def test_builder_records_the_reading() -> None:
    intent = _built("standard", ["notes"])
    reading = intent["brief_reading"]
    assert reading["reader"] == intent["version_stamp"]["intent_model"]
    assert reading["brief_id"] == intent["brief_id"]
    assert reading["signals"]["notes"] and reading["filled_by_rules"] == ["notes"]
    assert reading["confidentiality"] == "standard" and reading["read_at"].endswith("Z")
    assert not list(iter_errors("BriefReading", reading))
    massing = intent["massing"]
    assert massing["plot_amalgamation"]["value"] == massing["podium"]["value"] == "auto"
    assert massing["podium"]["provenance"]["source"] == "default"


def test_restricted_reading_omits_free_text() -> None:
    intent = _built("restricted", ["notes"])
    reading = intent["brief_reading"]
    assert reading["confidentiality"] == "restricted"
    assert "notes" not in reading["signals"]
    assert "filled_by_rules" not in reading  # it would only name the dropped field
    assert not list(iter_errors("BriefReading", reading))
    assert set(FREE_TEXT_FIELDS) <= set(UpsBriefSignals.model_fields)
