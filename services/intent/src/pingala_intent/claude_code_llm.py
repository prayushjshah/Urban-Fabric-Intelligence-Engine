"""Claude Code CLI as the brief and edit reader on the owner's machine (constitution 2.1.1, VIII).

For **local/internal use only** (owner decision 2026-09-21, until Gemini billing is sorted): the
locally installed Claude Code CLI, signed in with the owner's own account, reads briefs headless.
Production/SaaS still needs an approved paid provider.

Data boundary (same rule as Gemini): the child process receives the fixed system prompt (in a file
it reads), the JSON Schema of the generated UPS ``BriefSignals`` and the brief text on stdin, and
nothing else: no ids, limits, site data, client documents or code decisions. The CLI runs with no
tools, no MCP servers, no skills or slash commands, no customisations (``--safe-mode``: no
CLAUDE.md, hooks or plugins), a replaced system prompt (so no working directory, environment or git
details are added), in an empty temporary working directory, with an allow-listed environment
(no ``GEMINI_API_KEY`` or other service secrets; only what the CLI needs to find its sign-in).

Any failure returns ``None`` so the rule reader fills in, with ``last_fallback_reason``:
``not_configured`` (CLI missing or not signed in), ``quota`` (usage or rate limit; calls stop for
:data:`QUOTA_BACKOFF`) or ``unavailable`` (timeout, invalid output, anything else). The brief,
the CLI's output and credentials are never logged.

Readings are cached on disk (``data/cache``, gitignored) by sha256 of brief text + model + schema
version, so repeated demo briefs don't re-spend the owner's plan usage. Restricted briefs are never
cached.

Chat edits (:meth:`ClaudeCodeIntentModel.read_edit`, ``edits.py``): the same CLI invocation with the
fixed edit prompt as the system prompt; stdin holds the output instructions, the ``EditReading``
schema, the editable-parameter catalogue (design parameter names, current values, ranges and flags:
no ids, geometry, site data, brief text or code clause text) and the edit text (plus the previous
question and request when the designer answers one). Edit readings are cached by sha256 of the
request text + catalogue digest + model + edit schema version; restricted projects are never cached.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pingala_schema import UPS_VERSION
from pydantic import ValidationError

from pingala_intent.edits import (
    EDIT_INSTRUCTIONS,
    EDIT_SYSTEM_PROMPT,
    EditPrompt,
    EditReading,
    edit_schema_json,
    edit_schema_version,
)
from pingala_intent.gemini_llm import FallbackReason, IntentModelSettings
from pingala_intent.local_llm import SYSTEM_PROMPT
from pingala_intent.signals import BriefSignals, normalise_signals

log = logging.getLogger(__name__)

#: calls stop for this long after a usage/rate-limit answer
QUOTA_BACKOFF = timedelta(minutes=10)

#: environment variables passed to the CLI (everything else, e.g. service secrets, is dropped):
#: what Windows and Node need to run, where the CLI keeps its sign-in, and network proxies.
ENV_ALLOW = frozenset(
    {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "WINDIR",
        "COMSPEC",
        "TEMP",
        "TMP",
        "TMPDIR",
        "HOME",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "USERNAME",
        "LANG",
        "LC_ALL",
        "XDG_CONFIG_HOME",
        "CLAUDE_CONFIG_DIR",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "NODE_EXTRA_CA_CERTS",
        "SSL_CERT_FILE",
    }
)
#: set in the child: no telemetry, auto-update or other non-essential traffic
ENV_SET = {"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1"}

_NOT_LOGGED_IN = re.compile(r"not logged in|/login|invalid api key|authenticat|oauth token", re.I)
_QUOTA = re.compile(
    r"usage limit|rate limit|rate_limit|limit reached|hit your limit|too many requests|\b429\b"
    r"|quota",
    re.I,
)

CLI_INSTRUCTIONS = (
    "Return ONLY one JSON object (no prose, no code fences) that validates against this JSON "
    "Schema. Leave out properties the brief does not state or clearly imply."
)


def _parse_version(name: str) -> tuple[int, ...] | None:
    try:
        return tuple(int(p) for p in name.split("."))
    except ValueError:
        return None


def bundled_cli(appdata: str | None = None) -> Path | None:
    """Newest ``%APPDATA%/Claude/claude-code/<version>/claude.exe`` (bundled by the desktop app)."""
    base = appdata or os.environ.get("APPDATA", "")
    root = Path(base) / "Claude" / "claude-code"
    if not base or not root.is_dir():
        return None
    found: list[tuple[tuple[int, ...], Path]] = []
    for d in root.iterdir():
        version = _parse_version(d.name)
        if version is not None and (d / "claude.exe").is_file():
            found.append((version, d / "claude.exe"))
    return max(found)[1] if found else None


def find_cli(configured: str | Path | None = None) -> Path | None:
    """Discovery order: ``CLAUDE_CODE_PATH`` (setting), ``claude`` on PATH, the desktop app's
    newest bundled ``claude.exe``."""
    if configured:
        path = Path(configured)
        return path if path.is_file() else None
    on_path = shutil.which("claude")
    if on_path:
        return Path(on_path)
    return bundled_cli()


def schema_json() -> str:
    """JSON Schema of the generated UPS ``BriefSignals`` binding (RFC-0003), compact."""
    return json.dumps(BriefSignals.model_json_schema(), sort_keys=True, separators=(",", ":"))


def schema_version() -> str:
    """UPS version plus a digest of the schema and prompt: a change re-reads cached briefs."""
    digest = hashlib.sha256(f"{schema_json()}\n{SYSTEM_PROMPT}\n{CLI_INSTRUCTIONS}".encode())
    return f"{UPS_VERSION}:{digest.hexdigest()[:12]}"


def prompt_text(brief: str, schema: str) -> str:
    """Everything written to the CLI's stdin: output instructions, the schema, the brief text.
    Nothing else is ever added (constitution VIII; contract-tested)."""
    return f"{CLI_INSTRUCTIONS}\n\nJSON Schema:\n{schema}\n\nBrief:\n{brief}"


def edit_prompt_text(prompt: EditPrompt, schema: str) -> str:
    """Everything written to the CLI's stdin for a chat edit: output instructions, the schema, the
    editable-parameter catalogue and the request. Nothing else (constitution VIII, 2.1.1;
    contract-tested)."""
    return f"{EDIT_INSTRUCTIONS}\n\nJSON Schema:\n{schema}\n\n{prompt.user_text()}"


def child_env(source: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in (source or dict(os.environ)).items() if k.upper() in ENV_ALLOW}
    env.update(ENV_SET)
    return env


def extract_json(text: str) -> Any:
    """The JSON object in the model's answer (code fences and surrounding prose stripped)."""
    body = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", body, re.S)
    if fence:
        body = fence.group(1).strip()
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in the answer")
    return json.loads(body[start : end + 1])


def classify_failure(message: str) -> FallbackReason:
    if _NOT_LOGGED_IN.search(message):
        return "not_configured"
    if _QUOTA.search(message):
        return "quota"
    return "unavailable"


class ClaudeCodeIntentModel:
    """Reads briefs with the local Claude Code CLI (headless, one turn, no tools)."""

    def __init__(
        self,
        settings: IntentModelSettings,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        exe = find_cli(settings.claude_code_path)
        if exe is None:
            raise ValueError("Claude Code CLI not found (set CLAUDE_CODE_PATH)")
        self.executable = exe
        self.settings = settings
        self._schema = schema_json()
        self._schema_version = schema_version()
        self._edit_schema = edit_schema_json()
        self._edit_schema_version = edit_schema_version()
        self._clock = clock
        self.cache_dir = Path(settings.claude_code_cache_dir)
        #: no calls before this time (usage limit); ``None`` = call freely
        self.blocked_until: datetime | None = None
        #: why the last ``read_brief`` returned ``None`` (``None`` after a successful reading)
        self.last_fallback_reason: FallbackReason | None = None

    @property
    def model_id(self) -> str:
        return f"claude-code:{self.settings.claude_code_model or 'default'}"

    # ------------------------------------------------------------------ command line

    def command(self) -> list[str]:
        """The CLI invocation: print mode, JSON envelope, one turn, no tools/MCP/skills/
        customisations, replaced system prompt (read from ``system-prompt.txt`` in the empty
        working directory), no session saved."""
        exe = str(self.executable)
        # a Python script (tests, or a local wrapper) runs with this interpreter
        prefix = [sys.executable, exe] if exe.lower().endswith(".py") else [exe]
        args = [
            *prefix,
            "-p",
            "--output-format",
            "json",
            "--max-turns",
            "1",
            "--tools",
            "",
            "--strict-mcp-config",
            "--mcp-config",
            "mcp.json",
            "--disable-slash-commands",
            "--safe-mode",
            "--no-session-persistence",
            "--permission-mode",
            "dontAsk",
            "--system-prompt-file",
            "system-prompt.txt",
        ]
        if self.settings.claude_code_model:
            args += ["--model", self.settings.claude_code_model]
        return args

    def _run(
        self, stdin: str, system_prompt: str = SYSTEM_PROMPT
    ) -> subprocess.CompletedProcess[bytes]:
        with tempfile.TemporaryDirectory(prefix="pingala-brief-") as cwd:
            Path(cwd, "mcp.json").write_text('{"mcpServers":{}}', encoding="utf-8")
            Path(cwd, "system-prompt.txt").write_text(system_prompt, encoding="utf-8")
            return subprocess.run(
                self.command(),
                input=stdin.encode("utf-8"),
                capture_output=True,
                cwd=cwd,
                env=child_env(),
                timeout=self.settings.claude_code_timeout_s,
                check=False,
            )

    # ------------------------------------------------------------------ cache

    def cache_key(self, brief: str) -> str:
        model = self.settings.claude_code_model or "default"
        return hashlib.sha256(f"{brief}\0{model}\0{self._schema_version}".encode()).hexdigest()

    def _cache_path(self, brief: str) -> Path:
        return self.cache_dir / f"{self.cache_key(brief)}.json"

    def _cached(self, brief: str) -> BriefSignals | None:
        path = self._cache_path(brief)
        try:
            return normalise_signals(BriefSignals.model_validate_json(path.read_text("utf-8")))
        except (OSError, ValidationError, ValueError):
            return None

    def _store(self, brief: str, signals: BriefSignals) -> None:
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self._cache_path(brief).write_text(
                signals.model_dump_json(exclude_none=True), encoding="utf-8"
            )
        except OSError:
            log.warning("Could not write the Claude Code reading cache")

    # ------------------------------------------------------------------ reading

    def _fail(self, reason: FallbackReason) -> BriefSignals | None:
        self.last_fallback_reason = reason
        return None

    async def _ask(self, stdin: str, system_prompt: str, what: str) -> str | None:
        """One CLI turn: the model's answer text, or ``None`` with ``last_fallback_reason``."""
        now = self._clock()
        if self.blocked_until is not None:
            if now < self.blocked_until:
                self.last_fallback_reason = "quota"
                return None
            self.blocked_until = None
        try:
            done = await asyncio.to_thread(self._run, stdin, system_prompt)
        except subprocess.TimeoutExpired:
            log.warning("Claude Code timed out; using the rule reader")
            self.last_fallback_reason = "unavailable"
            return None
        except OSError as exc:
            log.warning("Claude Code did not start (%s); using the rule reader", type(exc).__name__)
            self.last_fallback_reason = "not_configured"
            return None
        stdout = done.stdout.decode("utf-8", errors="replace")
        stderr = done.stderr.decode("utf-8", errors="replace")
        try:
            envelope = json.loads(stdout)
            if not isinstance(envelope, dict):
                raise ValueError("envelope is not an object")
        except ValueError:
            envelope = None
        if envelope is None or envelope.get("is_error") or done.returncode != 0:
            detail = " ".join(
                str(x)
                for x in (
                    (envelope or {}).get("result", ""),
                    (envelope or {}).get("terminal_reason", ""),
                    (envelope or {}).get("subtype", ""),
                    stdout if envelope is None else "",
                    stderr,
                )
            )
            reason = classify_failure(detail)
            if reason == "quota":
                self.blocked_until = self._clock() + QUOTA_BACKOFF
            # Never log the CLI's output: it may echo the brief or the edit.
            log.warning(
                "Claude Code could not read the %s (exit %s, %s); using the rule reader",
                what,
                done.returncode,
                reason,
            )
            self.last_fallback_reason = reason
            return None
        return str(envelope.get("result", ""))

    async def read_brief(self, brief: str, *, cache: bool = True) -> BriefSignals | None:
        """Read ``brief``; ``cache=False`` (restricted briefs) never reads or writes the cache."""
        if cache and (hit := self._cached(brief)) is not None:
            self.last_fallback_reason = None
            return hit
        answer = await self._ask(prompt_text(brief, self._schema), SYSTEM_PROMPT, "brief")
        if answer is None:
            return None
        try:
            signals = normalise_signals(BriefSignals.model_validate(extract_json(answer)))
        except (ValueError, ValidationError) as exc:
            log.warning(
                "Claude Code returned an invalid reading (%s); using the rule reader",
                type(exc).__name__,
            )
            return self._fail("unavailable")
        if cache:
            self._store(brief, signals)
        self.last_fallback_reason = None
        return signals

    # ------------------------------------------------------------------ chat edits

    def edit_cache_key(self, prompt: EditPrompt) -> str:
        model = self.settings.claude_code_model or "default"
        raw = f"{prompt.cache_text()}\0{model}\0{self._edit_schema_version}"
        return hashlib.sha256(raw.encode()).hexdigest()

    def _edit_cache_path(self, prompt: EditPrompt) -> Path:
        return self.cache_dir / "edits" / f"{self.edit_cache_key(prompt)}.json"

    async def read_edit(self, prompt: EditPrompt, *, cache: bool = True) -> EditReading | None:
        """Read a chat edit; ``cache=False`` (restricted projects) never reads or writes the
        cache."""
        path = self._edit_cache_path(prompt)
        if cache:
            try:
                hit: EditReading | None = EditReading.model_validate_json(path.read_text("utf-8"))
            except (OSError, ValidationError, ValueError):
                hit = None
            if hit is not None:
                self.last_fallback_reason = None
                return hit
        answer = await self._ask(
            edit_prompt_text(prompt, self._edit_schema), EDIT_SYSTEM_PROMPT, "edit"
        )
        if answer is None:
            return None
        try:
            reading = EditReading.model_validate(extract_json(answer))
        except (ValueError, ValidationError) as exc:
            log.warning(
                "Claude Code returned an invalid edit reading (%s); using the rule reader",
                type(exc).__name__,
            )
            self.last_fallback_reason = "unavailable"
            return None
        if cache:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(reading.model_dump_json(exclude_none=True), encoding="utf-8")
            except OSError:
                log.warning("Could not write the Claude Code edit cache")
        self.last_fallback_reason = None
        return reading
