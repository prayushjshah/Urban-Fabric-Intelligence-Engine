"""Client for the self-hosted Gemma 4 intent model (no external APIs — constitution VIII).

Talks to a local OpenAI-compatible server (llama.cpp ``llama-server`` or vLLM) that serves our
fine-tuned Gemma 4 12B. Output is constrained to the ``BriefSignals`` JSON schema. Any failure —
server down, timeout, invalid JSON — returns ``None`` and the caller falls back to the rule reader,
so the product keeps working without a GPU.

Only loopback and private-network endpoints are accepted; a public URL is refused.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx
from pydantic import ValidationError

from pingala_intent.edits import EDIT_SYSTEM_PROMPT, EditPrompt, EditReading
from pingala_intent.signals import BriefSignals, normalise_signals

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are Pingala, an urban design assistant. Read the design brief and return ONLY a JSON
object matching the given schema. Set a field only when the brief states it or uses a direct synonym;
leave fields out when unsure and explain ambiguities in "notes" in plain language. Never infer
style flags (such as modern_twist) or uses from other features: write such inferences in "notes"
only. Do not invent numbers. Style keywords should be short fabric words taken from the brief
(e.g. medieval, grid, courtyard, bazaar).
"quantities": only amounts the brief states (population, homes, dwellings or persons per hectare,
built-up area in m2, revenue with its ISO currency); never estimate one.
"feel": for qualitative words (cozy, luxurious, lively, calm, royal ...) say only WHICH measurable
dimensions each word implies and the direction (up or down), with the word itself, e.g. cozy ->
height down, grain down. Never give numbers for them: Pingala takes the numbers from measured
places. Leave a word out when it has no measurable form and say so in "notes"."""


class RemoteEndpointRefused(ValueError):
    """The configured model URL is not on this machine or a private network."""


def ensure_local(url: str) -> None:
    host = urlparse(url).hostname or ""
    if host in {"localhost", "host.docker.internal"}:
        return
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except socket.gaierror as exc:
        raise RemoteEndpointRefused(f"Cannot resolve model host {host!r}") from exc
    for addr in addresses:
        ip = ipaddress.ip_address(addr)
        if not (ip.is_loopback or ip.is_private):
            raise RemoteEndpointRefused(
                f"Model endpoint {host} is not local or private. Pingala does not send briefs to "
                "external AI services."
            )


@dataclass(frozen=True)
class LocalModelConfig:
    url: str  # e.g. http://127.0.0.1:8080/v1
    model: str = "gemma-4-12b-it-pingala"
    timeout_s: float = 60.0
    temperature: float = 0.0


class LocalIntentModel:
    def __init__(self, config: LocalModelConfig) -> None:
        ensure_local(config.url)
        self.config = config

    @property
    def model_id(self) -> str:
        return f"local:{self.config.model}"

    async def read_edit(self, prompt: EditPrompt, *, cache: bool = True) -> EditReading | None:
        """Read a chat edit on the local server (same data boundary as Gemini; not cached)."""
        del cache
        body = {
            "model": self.config.model,
            "temperature": self.config.temperature,
            "messages": [
                {"role": "system", "content": EDIT_SYSTEM_PROMPT},
                {"role": "user", "content": prompt.user_text()},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "EditReading",
                    "schema": EditReading.model_json_schema(),
                },
            },
        }
        try:
            async with httpx.AsyncClient(
                base_url=self.config.url, timeout=self.config.timeout_s
            ) as client:
                response = await client.post("/chat/completions", json=body)
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            return EditReading.model_validate(json.loads(content))
        except (httpx.HTTPError, KeyError, IndexError, ValueError, ValidationError) as exc:
            log.warning("Local model edit reading failed (%s); using rules", type(exc).__name__)
            return None

    async def read_brief(self, brief: str) -> BriefSignals | None:
        body = {
            "model": self.config.model,
            "temperature": self.config.temperature,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": brief},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "BriefSignals",
                    "strict": True,
                    "schema": BriefSignals.model_json_schema(),
                },
            },
        }
        try:
            async with httpx.AsyncClient(
                base_url=self.config.url, timeout=self.config.timeout_s
            ) as client:
                response = await client.post("/chat/completions", json=body)
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            return normalise_signals(BriefSignals.model_validate(json.loads(content)))
        except (
            httpx.HTTPError,
            KeyError,
            IndexError,
            json.JSONDecodeError,
            ValidationError,
        ) as exc:
            log.warning(
                "Local intent model unavailable or returned invalid output; using rules: %s", exc
            )
            return None
