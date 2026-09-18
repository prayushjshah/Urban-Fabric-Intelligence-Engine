"""Gemini quota handling and the fallback reason (the designer is told when the brief was read by
the rule reader alone): per-day quota backs off until the daily reset, short-term limits are retried
or wait their retry delay, and the reason reaches the intent response header."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pingala_intent import app as app_module
from pingala_intent import gemini_llm
from pingala_intent.app import read_brief
from pingala_intent.gemini_llm import (
    GeminiIntentModel,
    IntentModelSettings,
    next_daily_reset,
    quota_backoff,
)
from pingala_intent.mock import READING_FALLBACK_HEADER
from pingala_intent.signals import BriefSignals, SignalView
from pingala_schema.factories import fid
from pydantic import SecretStr

_RealAsyncClient = httpx.AsyncClient
NOW = datetime(2026, 9, 18, 15, 30, tzinfo=UTC)  # 08:30 in California (PDT)


def _settings() -> IntentModelSettings:
    return IntentModelSettings(
        llm_provider="gemini", gemini_api_key=SecretStr("k"), gemini_model="gemini-test"
    )


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _patch(monkeypatch: pytest.MonkeyPatch, handler: Any) -> dict[str, int]:
    calls = {"n": 0}
    real = httpx.AsyncClient

    def counted(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        response: httpx.Response = handler(request)
        return response

    def factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(counted)
        return real(*args, **kwargs)

    monkeypatch.setattr(gemini_llm.httpx, "AsyncClient", factory)
    monkeypatch.setattr(gemini_llm, "BACKOFF_S", 0.0)
    return calls


def _quota(quota_id: str, delay: str | None = None) -> httpx.Response:
    details: list[dict[str, Any]] = [
        {
            "@type": "type.googleapis.com/google.rpc.QuotaFailure",
            "violations": [
                {
                    "quotaMetric": "generativelanguage.googleapis.com/generate_content_requests",
                    "quotaId": quota_id,
                    "quotaValue": "20",
                }
            ],
        }
    ]
    if delay is not None:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay})
    return httpx.Response(
        429,
        json={"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": details}},
    )


def _ok() -> httpx.Response:
    text = BriefSignals(density="high").model_dump_json()
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})


def test_daily_reset_is_next_midnight_pacific() -> None:
    reset = next_daily_reset(NOW)
    assert reset == datetime(2026, 9, 19, 7, 0, tzinfo=UTC)  # midnight PDT
    winter = next_daily_reset(datetime(2026, 1, 10, 9, 0, tzinfo=UTC))  # 01:00 PST
    assert winter == datetime(2026, 1, 11, 8, 0, tzinfo=UTC)


def test_quota_backoff_reads_quota_id_and_retry_delay() -> None:
    until, daily = quota_backoff(
        _quota("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "41s"), NOW
    )
    assert daily and until == next_daily_reset(NOW)
    until, daily = quota_backoff(_quota("GenerateRequestsPerMinutePerProject", "41s"), NOW)
    assert not daily and until == NOW + timedelta(seconds=41)
    until, daily = quota_backoff(httpx.Response(429, text="busy"), NOW)
    assert not daily and until == NOW + timedelta(seconds=gemini_llm.DEFAULT_QUOTA_BACKOFF_S)


@pytest.mark.asyncio
async def test_per_day_quota_stops_calls_until_the_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    daily = "GenerateRequestsPerDayPerProjectPerModel-FreeTier"
    responses = [_quota(daily, "41s"), _ok()]
    calls = _patch(monkeypatch, lambda request: responses.pop(0))
    clock = Clock(NOW)
    model = GeminiIntentModel(_settings(), clock=clock)

    first = await read_brief("a dense bazaar", model)
    assert first.reader == "rules:brief-reader-v1" and first.fallback_reason == "quota"
    assert calls["n"] == 1  # a per-day 429 is not retried within the request
    assert model.blocked_until == next_daily_reset(NOW)

    clock.now = NOW + timedelta(hours=3)  # still the same day: no call at all
    second = await read_brief("a dense bazaar", model)
    assert second.fallback_reason == "quota" and calls["n"] == 1

    clock.now = next_daily_reset(NOW) + timedelta(seconds=1)  # quota reset: call again
    third = await read_brief("a dense bazaar", model)
    assert third.fallback_reason is None and calls["n"] == 2
    assert third.reader == "gemini:gemini-test+rules:brief-reader-v1"
    assert SignalView(third.signals).density == "high"


@pytest.mark.asyncio
async def test_short_limit_is_retried_inline(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = [_quota("GenerateRequestsPerMinutePerProject", "0s"), _ok()]
    calls = _patch(monkeypatch, lambda request: responses.pop(0))
    read = await read_brief("a dense bazaar", GeminiIntentModel(_settings(), clock=Clock(NOW)))
    assert read.fallback_reason is None and calls["n"] == 2


@pytest.mark.asyncio
async def test_long_short_term_limit_waits_and_says_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _patch(
        monkeypatch, lambda request: _quota("GenerateRequestsPerMinutePerProject", "41s")
    )
    clock = Clock(NOW)
    model = GeminiIntentModel(_settings(), clock=clock)
    read = await read_brief("a dense bazaar", model)
    assert read.fallback_reason == "unavailable" and calls["n"] == 1
    assert model.blocked_until == NOW + timedelta(seconds=41)
    clock.now = NOW + timedelta(seconds=10)
    assert (await read_brief("x", model)).fallback_reason == "unavailable" and calls["n"] == 1


@pytest.mark.asyncio
async def test_server_errors_say_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _patch(monkeypatch, lambda request: httpx.Response(503))
    read = await read_brief("a dense bazaar", GeminiIntentModel(_settings(), clock=Clock(NOW)))
    assert read.fallback_reason == "unavailable"
    assert calls["n"] == gemini_llm.RETRIES + 1


@pytest.mark.asyncio
async def test_no_model_says_not_configured_and_empty_brief_says_nothing() -> None:
    assert (await read_brief("a dense bazaar", None)).fallback_reason == "not_configured"
    assert (await read_brief("  ", None)).fallback_reason is None


async def _post_intent(app: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with _RealAsyncClient(transport=transport, base_url="http://intent.test") as client:
        created = await client.post(
            "/intents",
            json={
                "brief_id": fid("brief:quota"),
                "site_context_id": fid("site:quota"),
                "project_id": fid("project:quota"),
                "brief_text": "A dense bazaar district",
            },
        )
        again = await client.get(f"/intents/{created.json()['id']}")
    assert again.headers.get(READING_FALLBACK_HEADER) == created.headers.get(
        READING_FALLBACK_HEADER
    )
    return created


@pytest.mark.asyncio
async def test_fallback_reason_travels_in_the_response_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    daily = "GenerateRequestsPerDayPerProjectPerModel-FreeTier"
    _patch(monkeypatch, lambda request: _quota(daily))
    model = GeminiIntentModel(_settings(), clock=Clock(NOW))
    monkeypatch.setattr(app_module, "select_model", lambda *args: model)
    response = await _post_intent(app_module.create_app())
    assert response.status_code == 201, response.text
    assert response.headers[READING_FALLBACK_HEADER] == "quota"
    assert response.json()["version_stamp"]["intent_model"] == "rules:brief-reader-v1"

    monkeypatch.setattr(app_module, "select_model", lambda *args: None)
    response = await _post_intent(app_module.create_app())
    assert response.headers[READING_FALLBACK_HEADER] == "not_configured"


@pytest.mark.asyncio
async def test_no_header_when_the_model_read_the_brief(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, lambda request: _ok())
    model = GeminiIntentModel(_settings(), clock=Clock(NOW))
    monkeypatch.setattr(app_module, "select_model", lambda *args: model)
    response = await _post_intent(app_module.create_app())
    assert response.status_code == 201 and READING_FALLBACK_HEADER not in response.headers
