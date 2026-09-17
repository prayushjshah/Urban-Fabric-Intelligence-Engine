"""T011: append-only audit writer."""

from __future__ import annotations

import inspect

import pytest
from pingala_datahub import audit
from pingala_datahub.db import Database
from pingala_datahub.models import AuditEntry, ImmutableRowError


def test_record_and_history_in_order(database: Database) -> None:
    with database.session() as s:
        audit.record(
            s,
            actor_id="user-a",
            org_id="org",
            action="correct",
            entity="item",
            entity_id="I1",
            before={"width_m": 9},
            after={"width_m": 12},
            reason="Measured on site",
        )
        audit.record(s, actor_id="user-b", action="approve", entity="area_version", entity_id="A1")
    with database.session() as s:
        entries = audit.history(s)
        assert [e.seq for e in entries] == [1, 2]
        first = audit.to_api(entries[0])
        assert first["before"] == {"width_m": 9} and first["after"] == {"width_m": 12}
        assert first["actor_id"] == "user-a" and first["reason"] == "Measured on site"
        assert first["at"]
        assert [e.entity_id for e in audit.history(s, entity="item")] == ["I1"]
        assert audit.verify_sequence(s)


def test_entries_cannot_be_updated_or_deleted(database: Database) -> None:
    with database.session() as s:
        audit.record(s, actor_id="u", action="collect", entity="source_dataset", entity_id="D1")
    with pytest.raises(ImmutableRowError), database.session() as s:
        entry = s.query(AuditEntry).one()
        entry.reason = "rewritten"
    with pytest.raises(ImmutableRowError), database.session() as s:
        s.delete(s.query(AuditEntry).one())
    with database.session() as s:
        assert s.query(AuditEntry).one().reason is None


def test_writer_has_no_update_or_delete_path() -> None:
    public = {name for name, _ in inspect.getmembers(audit, inspect.isfunction)}
    assert not any(word in name for name in public for word in ("update", "delete", "remove"))


def test_rejects_unknown_actions_and_missing_actor(database: Database) -> None:
    with database.session() as s:
        with pytest.raises(ValueError, match="Unknown audit action"):
            audit.record(s, actor_id="u", action="erase", entity="x", entity_id="1")
        with pytest.raises(ValueError, match="actor"):
            audit.record(s, actor_id="", action="collect", entity="x", entity_id="1")


def test_values_are_json_safe(database: Database) -> None:
    from datetime import UTC, datetime

    with database.session() as s:
        entry = audit.record(
            s,
            actor_id="u",
            action="setting_change",
            entity="org_settings",
            entity_id="org",
            before={"when": datetime(2026, 9, 17, tzinfo=UTC), "tags": {"a", "b"}},
            after=None,
        )
        assert entry.before["when"].startswith("2026-09-17")
        assert sorted(entry.before["tags"]) == ["a", "b"]
