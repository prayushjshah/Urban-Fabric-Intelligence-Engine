"""Google Gemini client for brief and chat-edit reading (constitution 2.1.1, VIII).

Only the brief (or edit) text is sent: never ids, limits, site data or any other ``Brief`` field.
A chat edit also sends the editable-parameter catalogue (design parameter names, current values,
ranges and flags; ``edits.py``) and gets back an ``EditReading``.
Output is constrained to the UPS ``BriefSignals`` schema (derived from the generated binding,
RFC-0003) with Gemini's structured-output mode, then validated again with Pydantic; fields the
model did not fill are omitted, never stored as ``null``. Any failure (no key, network,
quota, invalid JSON) returns ``None`` so the caller falls back to the deterministic rule reader,
and ``last_fallback_reason`` says why (``quota`` | ``unavailable``) so the designer can be told.
Limits and geometry are never decided here.

Quota: a ``429`` whose ``QuotaFailure`` names a per-day quota (``quotaId`` containing ``PerDay``)
stops calls until the quota resets (midnight Pacific time, when Google resets daily quotas;
reason ``quota``); other ``429``s are retried when the ``RetryInfo.retryDelay`` is short, else stop
calls for that delay (reason ``unavailable``: reading again later may help). While stopped, briefs
are read by the rule reader without calling the API.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from typing import Any, Literal

import httpx
from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from pingala_intent.edits import EDIT_SYSTEM_PROMPT, EditPrompt, EditReading
from pingala_intent.local_llm import SYSTEM_PROMPT
from pingala_intent.signals import BriefSignals, normalise_signals

log = logging.getLogger(__name__)

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
RETRY_STATUSES = {429, 500, 503}
RETRIES = 2
BACKOFF_S = 1.5
#: a 429 asking to wait longer than this is not retried within the request
MAX_INLINE_RETRY_S = 5.0
#: back-off after a 429 that gives no retry delay
DEFAULT_QUOTA_BACKOFF_S = 60.0

#: why a reading fell back to the rule reader (gateway header ``X-Pingala-Reading-Fallback``)
FallbackReason = Literal["quota", "unavailable", "not_configured"]


def _pacific() -> tzinfo:
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("America/Los_Angeles")
    except Exception:  # no tz database (e.g. Windows without tzdata): standard time, conservative
        return timezone(timedelta(hours=-8))


def next_daily_reset(now: datetime) -> datetime:
    """Next midnight Pacific time (when Gemini per-day quotas reset), in UTC."""
    local = now.astimezone(_pacific())
    midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone(UTC)


def _seconds(delay: Any) -> float | None:
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)s\s*", str(delay or ""))
    return float(match.group(1)) if match else None


def quota_backoff(response: httpx.Response, now: datetime) -> tuple[datetime, bool]:
    """When calls may resume after a 429, and whether the exhausted quota is a per-day one.

    Reads the Google RPC error details: ``QuotaFailure.violations[].quotaId`` (e.g.
    ``GenerateRequestsPerDayPerProjectPerModel-FreeTier``) and ``RetryInfo.retryDelay``
    (e.g. ``"41s"``). Unreadable bodies back off for :data:`DEFAULT_QUOTA_BACKOFF_S`.
    """
    try:
        details = response.json().get("error", {}).get("details", []) or []
    except (ValueError, AttributeError):
        details = []
    daily, delay = False, None
    for item in details if isinstance(details, list) else []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("@type", ""))
        if kind.endswith("QuotaFailure"):
            for violation in item.get("violations", []) or []:
                if "perday" in str(violation.get("quotaId", "")).lower():
                    daily = True
        elif kind.endswith("RetryInfo"):
            delay = _seconds(item.get("retryDelay"))
    if daily:
        return next_daily_reset(now), True
    return now + timedelta(seconds=delay if delay is not None else DEFAULT_QUOTA_BACKOFF_S), False


class IntentModelSettings(BaseSettings):
    """Brief-reader provider settings (read from the environment / `.env`; key never logged)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    llm_provider: Literal["gemini", "claude_code", "distilled", "local", "rules"] = "rules"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-flash-latest"
    gemini_timeout_s: float = 30.0
    #: Claude Code CLI (local/internal use only, constitution 2.1.0 VIII; ``claude_code_llm.py``).
    #: Path to ``claude``/``claude.exe``; empty = ``claude`` on PATH, else the desktop app's copy.
    claude_code_path: str | None = None
    #: ``--model`` for the CLI (e.g. ``sonnet``); empty = let the CLI choose.
    claude_code_model: str | None = None
    claude_code_timeout_s: float = 60.0
    #: Cached readings (gitignored; restricted briefs are never cached).
    claude_code_cache_dir: str = "data/cache/claude-code-readings"
    #: The distilled brief reader (``LLM_PROVIDER=distilled``, ``distilled_llm.py``): the student
    #: trained by ``pingala rnd distil train-reader``. In process, no token cost, no network call.
    distilled_reader_path: str | None = None
    #: When the student cannot answer (a missing or unreadable model file), read the brief with this
    #: provider before the rule reader: the order is cache -> student -> hosted -> rules. ``None``
    #: goes straight to the rule reader.
    distilled_fallback: Literal["gemini", "claude_code", "local"] | None = None
    #: Cached student readings (gitignored; restricted briefs are never cached).
    distilled_cache_dir: str = "data/cache/distilled-readings"
    #: Take the numbers a brief *states* (FSI, height, storeys, open space) from the deterministic
    #: rule reader rather than from the student: a stated number is a measurement of the brief's own
    #: words, and on the held-out split the rule reader reads all four exactly while the teacher
    #: does not. Off only to measure the student on its own.
    distilled_numbers_from_rules: bool = True


def to_gemini_schema(schema: dict[str, Any], defs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Convert a Pydantic JSON Schema into the OpenAPI subset accepted by ``responseSchema``.

    ``Optional[X]`` becomes ``X``: every property is optional, and "not said" is written by leaving
    the property out (UPS ``BriefSignals``), not as ``null``.
    """
    defs = defs if defs is not None else schema.get("$defs", {})
    if "$ref" in schema:
        return to_gemini_schema(defs[schema["$ref"].rsplit("/", 1)[-1]], defs)
    if "anyOf" in schema:
        options = [s for s in schema["anyOf"] if s.get("type") != "null"]
        return to_gemini_schema(options[0], defs) if options else {"type": "STRING"}
    kind = schema.get("type")
    if "enum" in schema:
        return {"type": "STRING", "enum": [str(v) for v in schema["enum"]]}
    if "const" in schema:
        return {"type": "STRING", "enum": [str(schema["const"])]}
    if kind == "object":
        props = {k: to_gemini_schema(v, defs) for k, v in schema.get("properties", {}).items()}
        return {"type": "OBJECT", "properties": props, "propertyOrdering": list(props)}
    if kind == "array":
        return {
            "type": "ARRAY",
            "items": to_gemini_schema(schema.get("items", {"type": "string"}), defs),
        }
    return {
        "type": {
            "string": "STRING",
            "integer": "INTEGER",
            "number": "NUMBER",
            "boolean": "BOOLEAN",
        }.get(kind or "string", "STRING")
    }


def response_schema() -> dict[str, Any]:
    """Gemini ``responseSchema`` derived from the generated UPS ``BriefSignals`` binding."""
    return to_gemini_schema(BriefSignals.model_json_schema())


def request_body(brief: str, schema: dict[str, Any]) -> dict[str, Any]:
    """The whole request body: the system prompt, the brief text and output settings. Nothing
    else is ever added (constitution VIII; contract-tested)."""
    return {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": brief}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": schema,
        },
    }


def edit_response_schema() -> dict[str, Any]:
    """Gemini ``responseSchema`` of an ``EditReading`` (``value`` travels as a string)."""
    return to_gemini_schema(EditReading.model_json_schema())


def edit_request_body(prompt: EditPrompt, schema: dict[str, Any]) -> dict[str, Any]:
    """The whole request body of a chat edit: the edit prompt, the catalogue and the edit text,
    output settings. Nothing else is ever added (constitution VIII, 2.1.1; contract-tested)."""
    return {
        "systemInstruction": {"parts": [{"text": EDIT_SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": prompt.user_text()}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": schema,
        },
    }


class GeminiIntentModel:
    def __init__(
        self,
        settings: IntentModelSettings,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if settings.gemini_api_key is None or not settings.gemini_api_key.get_secret_value():
            raise ValueError("GEMINI_API_KEY is not set")
        self.settings = settings
        self._schema = response_schema()
        self._edit_schema = edit_response_schema()
        self._clock = clock
        #: no calls before this time (quota exhausted); ``None`` = call freely
        self.blocked_until: datetime | None = None
        self._blocked_reason: FallbackReason = "quota"
        #: why the last ``read_brief`` returned ``None`` (``None`` after a successful reading)
        self.last_fallback_reason: FallbackReason | None = None

    @property
    def model_id(self) -> str:
        return f"gemini:{self.settings.gemini_model}"

    def _fail(self, reason: FallbackReason) -> BriefSignals | None:
        """Record why the model could not read the brief; the caller uses the rule reader."""
        self.last_fallback_reason = reason
        return None

    async def read_brief(self, brief: str) -> BriefSignals | None:
        text = await self._generate(request_body(brief, self._schema), "brief")
        if text is None:
            return None
        try:
            signals = normalise_signals(BriefSignals.model_validate(json.loads(text)))
        except (json.JSONDecodeError, ValidationError) as exc:
            log.warning(
                "Gemini brief reading failed (%s); using the rule reader", type(exc).__name__
            )
            return self._fail("unavailable")
        self.last_fallback_reason = None
        return signals

    async def read_edit(self, prompt: EditPrompt, *, cache: bool = True) -> EditReading | None:
        """Read a chat edit (constitution 2.1.1: the edit prompt, the ``EditReading`` schema, the
        editable-parameter catalogue and the edit text; nothing else). ``cache`` is accepted for
        the common reader interface; Gemini readings are not cached."""
        del cache
        body = edit_request_body(prompt, self._edit_schema)
        text = await self._generate(body, "edit")
        if text is None:
            return None
        try:
            reading = EditReading.model_validate(json.loads(text))
        except (json.JSONDecodeError, ValidationError) as exc:
            log.warning(
                "Gemini edit reading failed (%s); using the rule reader", type(exc).__name__
            )
            self.last_fallback_reason = "unavailable"
            return None
        self.last_fallback_reason = None
        return reading

    async def _generate(self, body: dict[str, Any], what: str) -> str | None:
        """One ``generateContent`` call with quota handling: the answer text, or ``None`` with
        ``last_fallback_reason``."""
        now = self._clock()
        if self.blocked_until is not None:
            if now < self.blocked_until:
                self.last_fallback_reason = self._blocked_reason  # still exhausted: no call
                return None
            self.blocked_until = None
        key = (
            self.settings.gemini_api_key.get_secret_value() if self.settings.gemini_api_key else ""
        )
        url = f"{API_ROOT}/models/{self.settings.gemini_model}:generateContent"
        try:
            async with httpx.AsyncClient(timeout=self.settings.gemini_timeout_s) as client:
                for attempt in range(RETRIES + 1):
                    response = await client.post(
                        url,
                        json=body,
                        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                    )
                    if response.status_code == 429:
                        until, daily = quota_backoff(response, self._clock())
                        wait = (until - self._clock()).total_seconds()
                        if daily or wait > MAX_INLINE_RETRY_S or attempt == RETRIES:
                            self.blocked_until = until
                            # today's limit: nothing helps before the reset; a short-term limit
                            # clears soon, so reading again later may work
                            self._blocked_reason = "quota" if daily else "unavailable"
                            # Never include request headers (the key) in logs.
                            log.warning(
                                "Gemini quota exhausted (%s); rule reader until %s",
                                "per day" if daily else "short term",
                                until.isoformat(),
                            )
                            self.last_fallback_reason = self._blocked_reason
                            return None
                        await asyncio.sleep(max(wait, BACKOFF_S * (2**attempt)))
                        continue
                    if response.status_code not in RETRY_STATUSES or attempt == RETRIES:
                        break
                    await asyncio.sleep(BACKOFF_S * (2**attempt))
            if response.status_code >= 400:
                # Never include request headers (the key) in logs.
                log.warning("Gemini returned HTTP %s; using the rule reader", response.status_code)
                self.last_fallback_reason = "unavailable"
                return None
            text = response.json()["candidates"][0]["content"]["parts"][0]["text"]
        except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as exc:
            log.warning(
                "Gemini %s reading failed (%s); using the rule reader", what, type(exc).__name__
            )
            self.last_fallback_reason = "unavailable"
            return None
        return str(text)
