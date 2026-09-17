"""Google Gemini client for brief reading (constitution 2.0.0, VIII).

Only the brief (or edit) text is sent. Output is constrained to the ``BriefSignals`` schema with
Gemini's structured-output mode, then validated again with Pydantic. Any failure (no key, network,
quota, invalid JSON) returns ``None`` so the caller falls back to the deterministic rule reader.
Limits and geometry are never decided here.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Literal

import httpx
from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from pingala_intent.local_llm import SYSTEM_PROMPT
from pingala_intent.signals import BriefSignals

log = logging.getLogger(__name__)

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
RETRY_STATUSES = {429, 500, 503}
RETRIES = 2
BACKOFF_S = 1.5


class IntentModelSettings(BaseSettings):
    """Brief-reader provider settings (read from the environment / `.env`; key never logged)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    llm_provider: Literal["gemini", "local", "rules"] = "rules"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-flash-latest"
    gemini_timeout_s: float = 30.0


def to_gemini_schema(schema: dict[str, Any], defs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Convert a Pydantic JSON Schema into the OpenAPI subset accepted by ``responseSchema``."""
    defs = defs if defs is not None else schema.get("$defs", {})
    if "$ref" in schema:
        return to_gemini_schema(defs[schema["$ref"].rsplit("/", 1)[-1]], defs)
    if "anyOf" in schema:  # Optional[X] -> X with nullable
        options = [s for s in schema["anyOf"] if s.get("type") != "null"]
        out = to_gemini_schema(options[0], defs) if options else {"type": "STRING"}
        if len(options) < len(schema["anyOf"]):
            out["nullable"] = True
        return out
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


class GeminiIntentModel:
    def __init__(self, settings: IntentModelSettings) -> None:
        if settings.gemini_api_key is None or not settings.gemini_api_key.get_secret_value():
            raise ValueError("GEMINI_API_KEY is not set")
        self.settings = settings
        self._schema = to_gemini_schema(BriefSignals.model_json_schema())

    @property
    def model_id(self) -> str:
        return f"gemini:{self.settings.gemini_model}"

    async def read_brief(self, brief: str) -> BriefSignals | None:
        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": brief}]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseSchema": self._schema,
            },
        }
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
                    if response.status_code not in RETRY_STATUSES or attempt == RETRIES:
                        break
                    await asyncio.sleep(BACKOFF_S * (2**attempt))
            if response.status_code >= 400:
                # Never include request headers (the key) in logs.
                log.warning("Gemini returned HTTP %s; using the rule reader", response.status_code)
                return None
            text = response.json()["candidates"][0]["content"]["parts"][0]["text"]
            return BriefSignals.model_validate(json.loads(text))
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            json.JSONDecodeError,
            ValidationError,
        ) as exc:
            log.warning(
                "Gemini brief reading failed (%s); using the rule reader", type(exc).__name__
            )
            return None
