"""Append-only audit trail (T011, FR-042).

This module is the only writer of ``AuditEntry`` rows and deliberately offers no update or delete
path. Entries carry a gap-free sequence number so a missing or reordered row is detectable, the
ORM refuses to modify or delete them (``models.DataHubSession``), and on Postgres migration 0001
adds a trigger that rejects UPDATE/DELETE at the database level.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pingala_datahub.models import AUDIT_ACTIONS, AuditEntry, utcnow

SYSTEM_ACTOR = "system:datahub"


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [_jsonable(v) for v in value]
    return str(value)


def record(
    session: Session,
    *,
    actor_id: str,
    action: str,
    entity: str,
    entity_id: str,
    before: Any = None,
    after: Any = None,
    reason: str | None = None,
    org_id: str | None = None,
    at: datetime | None = None,
) -> AuditEntry:
    """Append one audit entry in the caller's transaction (commits with the recorded change)."""
    if action not in AUDIT_ACTIONS:
        raise ValueError(f"Unknown audit action {action!r}")
    if not actor_id or not entity or not entity_id:
        raise ValueError("Audit entries need an actor, an entity and an entity id")
    last = session.execute(select(func.max(AuditEntry.seq))).scalar_one_or_none() or 0
    entry = AuditEntry(
        seq=int(last) + 1,
        at=at or utcnow(),
        actor_id=actor_id,
        org_id=org_id,
        action=action,
        entity=entity,
        entity_id=str(entity_id),
        before=_jsonable(before),
        after=_jsonable(after),
        reason=reason,
    )
    session.add(entry)
    session.flush([entry])
    return entry


def history(
    session: Session,
    *,
    entity: str | None = None,
    entity_ids: Sequence[str] | None = None,
    org_id: str | None = None,
    limit: int = 500,
) -> list[AuditEntry]:
    """Entries in the order they were written (oldest first)."""
    query = select(AuditEntry).order_by(AuditEntry.seq)
    if entity is not None:
        query = query.where(AuditEntry.entity == entity)
    if entity_ids is not None:
        query = query.where(AuditEntry.entity_id.in_(list(entity_ids)))
    if org_id is not None:
        query = query.where(AuditEntry.org_id == org_id)
    return list(session.execute(query.limit(limit)).scalars())


def to_api(entry: AuditEntry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "seq": entry.seq,
        "at": entry.at.isoformat() if entry.at else None,
        "actor_id": entry.actor_id,
        "action": entry.action,
        "entity": entry.entity,
        "entity_id": entry.entity_id,
        "before": entry.before,
        "after": entry.after,
        "reason": entry.reason,
    }


def verify_sequence(session: Session) -> bool:
    """True when sequence numbers are 1..n without gaps (tamper evidence)."""
    seqs = list(session.execute(select(AuditEntry.seq).order_by(AuditEntry.seq)).scalars())
    return seqs == list(range(1, len(seqs) + 1))
