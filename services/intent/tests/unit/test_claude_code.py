"""Claude Code CLI brief reader (constitution 2.1.0 VIII, local use only): no real CLI calls.

A fake ``claude`` (a small Python script pointed at by ``CLAUDE_CODE_PATH``) prints canned JSON
envelopes and records what it received: argv, stdin, the environment it was given and its working
directory. Covers success, not logged in, usage limit (back-off), malformed output, timeout, the
data boundary (only the schema and brief text reach stdin), caching, restricted briefs never cached,
discovery order and the recorded model id.
"""

from __future__ import annotations

import json
import logging
import textwrap
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from pingala_intent import app as app_module
from pingala_intent.app import read_brief, select_model
from pingala_intent.claude_code_llm import (
    QUOTA_BACKOFF,
    ClaudeCodeIntentModel,
    bundled_cli,
    extract_json,
    find_cli,
    prompt_text,
    schema_json,
)
from pingala_intent.gemini_llm import IntentModelSettings
from pingala_intent.local_llm import SYSTEM_PROMPT
from pingala_intent.mock import READING_FALLBACK_HEADER
from pingala_intent.signals import BriefSignals, SignalView
from pingala_schema.factories import fid

NOW = datetime(2026, 9, 21, 9, 0, tzinfo=UTC)
SECRET = "gemini-secret-should-never-reach-the-cli"

FAKE_CLI = textwrap.dedent(
    """
    import json, os, sys, time
    from pathlib import Path

    here = Path(__file__).parent
    mode = json.loads((here / "mode.json").read_text("utf-8"))
    stdin = sys.stdin.buffer.read().decode("utf-8")
    cwd = Path.cwd()
    record = {
        "argv": sys.argv[1:],
        "stdin": stdin,
        "env": sorted(os.environ),
        "env_values": list(os.environ.values()),
        "cwd": str(cwd),
        "cwd_files": sorted(p.name for p in cwd.iterdir()),
        "system_prompt": (cwd / "system-prompt.txt").read_text("utf-8"),
        "mcp": (cwd / "mcp.json").read_text("utf-8"),
    }
    calls = here / "calls.jsonl"
    with calls.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\\n")
    time.sleep(mode.get("sleep", 0))
    sys.stdout.write(mode.get("raw") if "raw" in mode else json.dumps(mode["envelope"]))
    sys.stderr.write(mode.get("stderr", ""))
    sys.exit(mode.get("exit", 0))
    """
)


def _envelope(result: str, *, is_error: bool = False, **extra: Any) -> dict[str, Any]:
    return {
        "type": "result",
        "subtype": "success",
        "is_error": is_error,
        "result": result,
        "terminal_reason": "completed",
        **extra,
    }


class Fake:
    """The fake CLI on disk; ``mode`` decides what it prints next."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "claude_fake.py"
        self.path.write_text(FAKE_CLI, encoding="utf-8")
        self.ok(BriefSignals(density="high"))

    def mode(self, **mode: Any) -> None:
        (self.root / "mode.json").write_text(json.dumps(mode), encoding="utf-8")

    def ok(self, signals: BriefSignals, fenced: bool = False) -> None:
        text = signals.model_dump_json(exclude_none=True)
        self.mode(envelope=_envelope(f"```json\n{text}\n```" if fenced else text))

    @property
    def calls(self) -> list[dict[str, Any]]:
        path = self.root / "calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fake:
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    return Fake(tmp_path / "cli")


def _model(fake: Fake, tmp_path: Path, clock: Clock | None = None, **kw: Any) -> Any:
    settings = IntentModelSettings(
        llm_provider="claude_code",
        claude_code_path=str(fake.path),
        claude_code_cache_dir=str(tmp_path / "cache"),
        **kw,
    )
    return ClaudeCodeIntentModel(settings, clock=clock or Clock(NOW))


# --------------------------------------------------------------------------- reading


@pytest.mark.asyncio
async def test_success_reads_the_brief_and_records_the_model_id(fake: Fake, tmp_path: Path) -> None:
    model = _model(fake, tmp_path)
    fake.ok(BriefSignals(style_keywords=["bazaar"], density="high"), fenced=True)
    read = await read_brief("A dense bazaar district that supports car traffic", model)
    assert read.reader == "claude-code:default+rules:brief-reader-v1"
    assert read.fallback_reason is None and model.last_fallback_reason is None
    view = SignalView(read.signals)
    assert view.density == "high" and view.style_keywords == ["bazaar"]
    assert "car_access" in read.filled_by_rules  # the rule reader fills what the model left out
    assert "--model" not in fake.calls[0]["argv"]  # default: the CLI chooses


@pytest.mark.asyncio
async def test_configured_model_is_passed_and_recorded(fake: Fake, tmp_path: Path) -> None:
    model = _model(fake, tmp_path, claude_code_model="sonnet")
    read = await read_brief("a dense bazaar", model)
    assert read.reader == "claude-code:sonnet+rules:brief-reader-v1"
    argv = fake.calls[0]["argv"]
    assert argv[argv.index("--model") + 1] == "sonnet"


@pytest.mark.asyncio
async def test_cli_runs_without_tools_mcp_or_customisations(fake: Fake, tmp_path: Path) -> None:
    await _model(fake, tmp_path).read_brief("a dense bazaar")
    call = fake.calls[0]
    argv = call["argv"]
    for flag in (
        "-p",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--safe-mode",
        "--no-session-persistence",
    ):
        assert flag in argv
    assert argv[argv.index("--output-format") + 1] == "json"
    assert argv[argv.index("--max-turns") + 1] == "1"
    assert argv[argv.index("--tools") + 1] == ""  # no tools at all
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert json.loads(call["mcp"]) == {"mcpServers": {}}
    # an empty temporary working directory holding only the two files the CLI reads
    assert call["cwd_files"] == ["mcp.json", "system-prompt.txt"]
    assert not Path(call["cwd"]).exists()  # removed afterwards
    # environment: allow-listed, no service secrets
    assert "GEMINI_API_KEY" not in call["env"] and SECRET not in call["env_values"]
    assert "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC" in call["env"]


@pytest.mark.asyncio
async def test_not_logged_in_is_not_configured(fake: Fake, tmp_path: Path) -> None:
    model = _model(fake, tmp_path)
    fake.mode(envelope=_envelope("Not logged in · Please run /login", is_error=True), exit=1)
    read = await read_brief("car-free streets", model)
    assert read.fallback_reason == "not_configured" and read.reader == "rules:brief-reader-v1"
    assert SignalView(read.signals).car_access == "none"


@pytest.mark.asyncio
async def test_usage_limit_is_quota_and_backs_off_for_ten_minutes(
    fake: Fake, tmp_path: Path
) -> None:
    clock = Clock(NOW)
    model = _model(fake, tmp_path, clock)
    fake.mode(envelope=_envelope("Claude AI usage limit reached|1790000000", is_error=True), exit=1)
    assert (await read_brief("a dense bazaar", model)).fallback_reason == "quota"
    assert model.blocked_until == NOW + QUOTA_BACKOFF == NOW + timedelta(minutes=10)
    fake.ok(BriefSignals(density="high"))
    clock.now = NOW + timedelta(minutes=9)
    assert (await read_brief("a quiet village", model)).fallback_reason == "quota"
    assert len(fake.calls) == 1  # no call while backing off
    clock.now = NOW + timedelta(minutes=11)
    assert (await read_brief("a quiet village", model)).fallback_reason is None
    assert len(fake.calls) == 2


@pytest.mark.asyncio
async def test_rate_limit_on_stderr_is_quota(fake: Fake, tmp_path: Path) -> None:
    model = _model(fake, tmp_path)
    fake.mode(raw="", stderr="API Error: 429 rate_limit_error", exit=1)
    assert (await read_brief("a dense bazaar", model)).fallback_reason == "quota"


@pytest.mark.parametrize(
    "mode",
    [
        {"raw": "this is not json"},
        {"envelope": _envelope("I cannot help with that.")},
        {"envelope": _envelope('{"density": "enormous"}')},  # fails BriefSignals validation
        {"envelope": _envelope("", is_error=True, terminal_reason="max_turns"), "exit": 1},
    ],
)
@pytest.mark.asyncio
async def test_malformed_output_is_unavailable(
    fake: Fake, tmp_path: Path, mode: dict[str, Any]
) -> None:
    model = _model(fake, tmp_path)
    fake.mode(**mode)
    read = await read_brief("a dense bazaar", model)
    assert read.fallback_reason == "unavailable" and read.reader == "rules:brief-reader-v1"


@pytest.mark.asyncio
async def test_timeout_is_unavailable(fake: Fake, tmp_path: Path) -> None:
    model = _model(fake, tmp_path, claude_code_timeout_s=1.0)
    fake.mode(envelope=_envelope("{}"), sleep=20)
    read = await read_brief("a dense bazaar", model)
    assert read.fallback_reason == "unavailable"


@pytest.mark.asyncio
async def test_brief_and_output_are_never_logged(
    fake: Fake, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    brief = "Confidential tower for client Zeta on plot 42"
    model = _model(fake, tmp_path)
    for mode in (
        {"envelope": _envelope(f"Not logged in; you said {brief}", is_error=True), "exit": 1},
        {"raw": f"garbage {brief}"},
        {"envelope": _envelope(f"no json here: {brief}")},
    ):
        fake.mode(**mode)
        await model.read_brief(brief)
    assert caplog.records and brief not in caplog.text and "Zeta" not in caplog.text


def test_extract_json_strips_fences_and_prose() -> None:
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Here you go: {"a": {"b": 2}} done') == {"a": {"b": 2}}
    with pytest.raises(ValueError):
        extract_json("nothing")


# --------------------------------------------------------------------------- data boundary (VIII)


@pytest.mark.asyncio
async def test_only_the_schema_and_brief_text_reach_the_cli(
    fake: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contract (constitution VIII): a whole intent request goes through the real service with
    ids, user limits and a site; the CLI's stdin holds the output instructions, the BriefSignals
    schema and the brief text, its system prompt file holds the fixed prompt, and nothing else."""
    model = _model(fake, tmp_path)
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
    async with httpx.AsyncClient(transport=transport, base_url="http://intent.test") as client:
        response = await client.post(
            "/intents",
            json={
                **ids,
                "brief_text": brief,
                "user_limits": {"height_max_m": 27.5},
                "site_context": site,
            },
        )
    assert response.status_code == 201, response.text
    assert response.json()["brief_reading"]["reader"] == "claude-code:default+rules:brief-reader-v1"
    assert READING_FALLBACK_HEADER not in response.headers

    [call] = fake.calls
    assert call["stdin"] == prompt_text(brief, schema_json())
    assert call["stdin"].endswith(f"Brief:\n{brief}")
    assert json.loads(call["stdin"].split("JSON Schema:\n")[1].split("\n\nBrief:")[0]) == (
        BriefSignals.model_json_schema()
    )
    assert call["system_prompt"] == SYSTEM_PROMPT
    sent = json.dumps([call["stdin"], call["argv"], call["system_prompt"]])
    for private in [*ids.values(), "27.5", "Client plot 7", SECRET]:
        assert private not in sent


@pytest.mark.asyncio
async def test_not_logged_in_reaches_the_response_header(
    fake: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = _model(fake, tmp_path)
    fake.mode(envelope=_envelope("Not logged in · Please run /login", is_error=True), exit=1)
    monkeypatch.setattr(app_module, "select_model", lambda *args: model)
    transport = httpx.ASGITransport(app=app_module.create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://intent.test") as client:
        response = await client.post(
            "/intents",
            json={
                "brief_id": fid("brief:login"),
                "site_context_id": fid("site:login"),
                "project_id": fid("project:login"),
                "brief_text": "A dense bazaar district",
            },
        )
    assert response.status_code == 201
    assert response.headers[READING_FALLBACK_HEADER] == "not_configured"


# --------------------------------------------------------------------------- cache


@pytest.mark.asyncio
async def test_repeated_briefs_are_read_from_the_cache(fake: Fake, tmp_path: Path) -> None:
    model = _model(fake, tmp_path)
    first = await read_brief("a dense bazaar", model)
    fake.mode(envelope=_envelope("Not logged in", is_error=True), exit=1)  # would fail if called
    again = await read_brief("a dense bazaar", model)
    assert len(fake.calls) == 1
    assert again.signals == first.signals and again.reader == first.reader
    assert again.fallback_reason is None
    files = list((tmp_path / "cache").iterdir())
    assert [f.name for f in files] == [f"{model.cache_key('a dense bazaar')}.json"]
    assert "a dense bazaar" not in files[0].read_text("utf-8")  # the brief itself is not stored
    # another brief, or the same brief for another model, is read afresh
    assert model.cache_key("a dense bazaar") != model.cache_key("a quiet village")
    other = _model(fake, tmp_path, claude_code_model="opus")
    assert other.cache_key("a dense bazaar") != model.cache_key("a dense bazaar")


@pytest.mark.asyncio
async def test_restricted_briefs_are_never_cached(fake: Fake, tmp_path: Path) -> None:
    model = _model(fake, tmp_path)
    for _ in range(2):
        read = await read_brief("a dense bazaar", model, "restricted")
        assert read.fallback_reason is None
    assert len(fake.calls) == 2
    assert not (tmp_path / "cache").exists() or not any((tmp_path / "cache").iterdir())
    # a cached standard reading of the same text is not used for a restricted brief either
    await read_brief("a dense bazaar", model)
    await read_brief("a dense bazaar", model, "restricted")
    assert len(fake.calls) == 4


# --------------------------------------------------------------------------- discovery / selection


def test_discovery_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    appdata = tmp_path / "appdata"
    for version in ("2.1.9", "2.1.275", "2.1.30", "not-a-version"):
        folder = appdata / "Claude" / "claude-code" / version
        folder.mkdir(parents=True)
        (folder / "claude.exe").write_bytes(b"")
    newest = appdata / "Claude" / "claude-code" / "2.1.275" / "claude.exe"
    assert bundled_cli(str(appdata)) == newest
    monkeypatch.setenv("APPDATA", str(appdata))

    monkeypatch.setattr("shutil.which", lambda name: None)
    assert find_cli() == newest  # 3. the desktop app's newest copy
    on_path = tmp_path / "claude.cmd"
    on_path.write_text("")
    monkeypatch.setattr("shutil.which", lambda name: str(on_path))
    assert find_cli() == on_path  # 2. claude on PATH
    configured = tmp_path / "my-claude.exe"
    configured.write_bytes(b"")
    assert find_cli(str(configured)) == configured  # 1. CLAUDE_CODE_PATH
    assert find_cli(str(tmp_path / "missing.exe")) is None  # a wrong path is not second-guessed


def test_select_model_uses_claude_code_when_configured(
    fake: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "claude_code")
    monkeypatch.setenv("CLAUDE_CODE_PATH", str(fake.path))
    model = select_model(None, "gemma", 1.0)
    assert isinstance(model, ClaudeCodeIntentModel) and model.model_id == "claude-code:default"
    monkeypatch.setenv("CLAUDE_CODE_PATH", str(tmp_path / "missing.exe"))
    assert select_model(None, "gemma", 1.0) is None  # rule reader, "not_configured"
