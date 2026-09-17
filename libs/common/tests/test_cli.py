from __future__ import annotations

from pathlib import Path

import pytest
from pingala_common import cli
from pingala_common.config import reset_settings
from typer.testing import CliRunner

runner = CliRunner()


@pytest.fixture(autouse=True)
def _fresh_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)  # no stray .env
    reset_settings()


def test_db_migrate_on_sqlite(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{(tmp_path / 'cli.db').as_posix()}"
    result = runner.invoke(cli.app, ["db", "migrate", "--database-url", url])
    assert result.exit_code == 0, result.output
    assert "revision 'head'" in result.output
    assert (tmp_path / "cli.db").exists()


def test_db_migrate_unreachable_is_friendly() -> None:
    url = "postgresql+psycopg://pingala:secret@127.0.0.1:1/pingala"
    result = runner.invoke(cli.app, ["db", "migrate", "--database-url", url])
    assert result.exit_code == 1
    assert "Can't reach the database" in result.output and "secret" not in result.output
    assert "Traceback" not in result.output


def test_placeholders_are_honest() -> None:
    for args in (["seed"], ["analyses"], ["bench", "run", "briefs-300"]):
        result = runner.invoke(cli.app, args)
        assert result.exit_code == cli.NOT_IMPLEMENTED_EXIT
        assert "not implemented yet" in result.output


def test_golden_run_without_benchmarks_explains() -> None:
    result = runner.invoke(cli.app, ["golden", "run"])
    assert result.exit_code == cli.NOT_IMPLEMENTED_EXIT
    assert "golden" in result.output


def test_dev_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEV_AUTH", "true")
    reset_settings()
    ok = runner.invoke(cli.app, ["auth", "dev-token", "--email", "a@b.test"])
    assert ok.exit_code == 0 and ok.output.count(".") == 2
    monkeypatch.setenv("PINGALA_ENV", "production")
    reset_settings()
    refused = runner.invoke(cli.app, ["auth", "dev-token", "--email", "a@b.test"])
    assert refused.exit_code == 1 and "turned off" in refused.output


def test_preview_sets_safe_defaults_migrates_and_serves(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import uvicorn

    for key in (*cli.PREVIEW_DEFAULTS, "LOCAL_LLM_URL"):
        monkeypatch.setenv(key, "")  # recorded, so the test leaves the environment as it was
    monkeypatch.setenv("SITE_URL", "http://site.internal:9000")  # an explicit value wins
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(uvicorn, "run", lambda target, **kw: calls.append({"target": target, **kw}))

    result = runner.invoke(cli.app, ["preview"])

    assert result.exit_code == 0, result.output
    assert calls and calls[0]["target"] == "pingala_gateway.app:create_app"
    assert calls[0]["host"] == "127.0.0.1" and calls[0]["port"] == 8000
    assert (tmp_path / "data" / "cache" / "preview.db").exists(), "migrations ran"
    settings = cli.get_settings()
    assert settings.dev_auth_enabled and settings.intent_url == "inprocess"
    assert settings.datahub_url == "inprocess"
    assert settings.site_url == "http://site.internal:9000"
    assert "http://localhost:5391" in settings.cors_origins
    assert "Real engines" in result.output and "Sample data" in result.output
    assert "rule-based" in result.output
    reset_settings()


def test_preview_refuses_production(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in cli.PREVIEW_DEFAULTS:
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("PINGALA_ENV", "production")
    result = runner.invoke(cli.app, ["preview"])
    assert result.exit_code != 0
    reset_settings()
