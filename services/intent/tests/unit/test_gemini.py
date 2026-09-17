"""Gemini brief reader: schema conversion, retries, fallback, merge, key never logged."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest
from pingala_intent import gemini_llm
from pingala_intent.app import merge_signals, read_brief
from pingala_intent.gemini_llm import GeminiIntentModel, IntentModelSettings, to_gemini_schema
from pingala_intent.signals import BriefSignals, read_brief_rules
from pydantic import SecretStr

FAKE_KEY = "test-key-should-never-appear-in-logs"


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
    assert schema["properties"]["car_access"]["nullable"] is True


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
    assert got is not None and got.density == "high"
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
    assert got is not None and got.height == "low" and calls["n"] == 3


@pytest.mark.asyncio
async def test_falls_back_and_never_logs_key(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _patch(monkeypatch, lambda request: httpx.Response(403, json={"error": "denied"}))
    caplog.set_level(logging.DEBUG)
    model = GeminiIntentModel(_settings())
    got, model_id = await read_brief("car-free streets", model)
    assert model_id == "rules:brief-reader-v1" and got.car_access == "none"
    assert FAKE_KEY not in caplog.text


def test_missing_key_is_refused() -> None:
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiIntentModel(IntentModelSettings(llm_provider="gemini", gemini_api_key=None))


def test_merge_keeps_model_values_and_fills_gaps_from_rules() -> None:
    model = BriefSignals(style_keywords=["medieval"], car_access="full", modern_twist=True)
    rules = read_brief_rules(
        "A medieval European city with a modern twist that supports car traffic"
    )
    merged = merge_signals(model, rules)
    assert merged.car_access == "full" and merged.style_keywords == ["medieval"]
    assert merged.through_traffic is True  # filled from the rule reader
