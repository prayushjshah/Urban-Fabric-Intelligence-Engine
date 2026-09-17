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
    for args in (["seed"], ["ingest"], ["analyses"], ["bench", "run", "briefs-300"]):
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
