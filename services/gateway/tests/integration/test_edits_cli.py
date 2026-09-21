"""``pingala edits export|stats`` on a migrated SQLite database with pooled records of two
organisations (one restricted record): anonymised JSONL + README, and the summary."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from pingala_common.cli import app
from pingala_gateway.db.migrate import upgrade
from sqlalchemy import create_engine
from typer.testing import CliRunner


def _seed(db: str) -> None:
    engine = create_engine(f"sqlite:///{db}")
    rows = [
        ("f1", "org-a", "p1", False, "make it less dense", True, "c", "kept", None),
        ("f2", "org-b", "p2", True, None, True, "a", "undone", "down"),
        ("f3", "org-b", "p3", False, "fewer cars", False, None, "kept", "up"),
    ]
    with engine.begin() as conn:
        for fid, org, proj, restricted, text, shown, chosen, outcome, rating in rows:
            conn.exec_driver_sql(
                "INSERT INTO edit_feedback (id, created_at, org_ref, project_ref, user_ref, "
                "restricted, text, text_ref, ambiguity_class, reader, interpreted, options_shown, "
                "options, chosen_option_id, outcome, rating) VALUES "
                "(?, ?, ?, ?, 'u', ?, ?, 't', ?, 'claude-code:test', 1, ?, ?, ?, ?, ?)",
                (
                    fid,
                    datetime(2026, 9, 21, tzinfo=UTC).isoformat(" "),
                    org,
                    proj,
                    restricted,
                    text,
                    "density" if shown else "cars",
                    shown,
                    json.dumps([{"id": "a", "label": "A", "changes": []}]) if shown else None,
                    chosen,
                    outcome,
                    rating,
                ),
            )
    engine.dispose()


def test_export_and_stats(tmp_path: Path) -> None:
    db = (tmp_path / "pool.db").as_posix()
    url = f"sqlite+aiosqlite:///{db}"
    upgrade(url)
    _seed(db)
    runner = CliRunner()
    out = tmp_path / "export"
    result = runner.invoke(app, ["edits", "export", "--out", str(out), "--database-url", url])
    assert result.exit_code == 0, result.output
    assert "Wrote 3 record(s)" in result.output
    records = [json.loads(line) for line in (out / "edits.jsonl").read_text("utf-8").splitlines()]
    assert len(records) == 3 and len({r["org_ref"] for r in records}) == 2
    restricted = next(r for r in records if r["restricted"])
    assert restricted["text"] is None and restricted["custom_answer"] is None
    assert (out / "README.md").exists()

    later = runner.invoke(
        app, ["edits", "export", "--out", str(out), "--since", "2027-01-01", "--database-url", url]
    )
    assert "Wrote 0 record(s)" in later.output

    stats = runner.invoke(app, ["edits", "stats", "--json", "--database-url", url])
    assert stats.exit_code == 0, stats.output
    data = json.loads(stats.output)
    assert data["records"] == 3 and data["organisations"] == 2 and data["restricted"] == 1
    assert data["classes"]["density"]["pick_rate"] == 1.0
    reader = data["readers"]["claude-code:test"]
    assert reader["undone"] == 1 and reader["kept"] == 2 and reader["undo_rate"] == 0.333

    text = runner.invoke(app, ["edits", "stats", "--database-url", url])
    assert "Edit feedback pool: 3 record(s)" in text.output
