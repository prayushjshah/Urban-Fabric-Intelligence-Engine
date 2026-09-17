"""Source register and policy guards (T013, Constitution VIII, research D10).

- A source can only be enabled (and a stage can only run) when it has a complete licence register
  entry in ``services/datahub/sources.yaml`` (the machine-readable mirror of docs/data-sources.md).
- Paused sources are skipped with a plain, logged reason; the pause is audited.
- An organisation can pause a registered source for itself (``OrgDataSettings.source_switches``);
  it can never enable a source the register pauses or lacks.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pingala_common.errors import PingalaError
from sqlalchemy.orm import Session

from pingala_datahub import audit
from pingala_datahub.models import OrgDataSettings

log = logging.getLogger("pingala.datahub.registry")

REGISTER_PATH = Path(__file__).resolve().parents[2] / "sources.yaml"
REQUIRED_FIELDS = ("licence", "terms_url", "attribution", "access_mode", "layers")


@dataclass(frozen=True)
class SourceEntry:
    id: str
    name: str
    layers: tuple[str, ...]
    access_mode: str
    licence: str
    terms_url: str
    attribution: str
    status: str = "enabled"
    pause_reason: str | None = None
    derived_only: bool = False
    verify: bool = False
    rate_limit_setting: str = "rate_default_per_min"
    extra: dict[str, Any] = field(default_factory=dict)

    def to_api(self, org_status: str | None = None) -> dict[str, Any]:
        status = "paused" if "paused" in (self.status, org_status) else "enabled"
        out = {
            "id": self.id,
            "name": self.name,
            "layers": list(self.layers),
            "access_mode": self.access_mode,
            "licence": self.licence,
            "terms_url": self.terms_url,
            "attribution": self.attribution,
            "derived_only": self.derived_only,
            "needs_legal_review": self.verify,
            "status": status,
        }
        if status == "paused":
            out["reason"] = self.pause_reason or "Paused by a data administrator."
        return out


class SourceRegister:
    def __init__(self, entries: dict[str, SourceEntry]) -> None:
        self.entries = entries

    @classmethod
    def load(cls, path: Path = REGISTER_PATH) -> SourceRegister:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        entries: dict[str, SourceEntry] = {}
        for source_id, row in (data.get("sources") or {}).items():
            missing = [f for f in REQUIRED_FIELDS if not row.get(f)]
            if missing:
                # Incomplete rows are kept out of the register, so the source can't be enabled.
                log.warning("Source %s ignored: register entry lacks %s", source_id, missing)
                continue
            entries[source_id] = SourceEntry(
                id=source_id,
                name=str(row.get("name") or source_id),
                layers=tuple(row["layers"]),
                access_mode=str(row["access_mode"]),
                licence=str(row["licence"]),
                terms_url=str(row["terms_url"]),
                attribution=str(row["attribution"]),
                status=str(row.get("status", "enabled")),
                pause_reason=row.get("pause_reason"),
                derived_only=bool(row.get("derived_only", False)),
                verify=bool(row.get("verify", False)),
                rate_limit_setting=str(row.get("rate_limit_setting", "rate_default_per_min")),
            )
        return cls(entries)

    def get(self, source_id: str) -> SourceEntry | None:
        return self.entries.get(source_id)

    def require(self, source_id: str) -> SourceEntry:
        entry = self.get(source_id)
        if entry is None:
            raise PingalaError(
                "CONFLICT",
                "This data source has no licence register entry, so it can't be used. Add it to "
                "the data sources register after licence review first.",
                detail=f"source {source_id!r} not in {REGISTER_PATH.name}",
            )
        return entry


@lru_cache(maxsize=1)
def default_register() -> SourceRegister:
    return SourceRegister.load()


@dataclass(frozen=True)
class SourceDecision:
    allowed: bool
    reason: str = ""


def check_stage_allowed(
    register: SourceRegister,
    source_id: str,
    *,
    licence: str | None = None,
    org_switches: dict[str, Any] | None = None,
) -> SourceDecision:
    """May a stage for ``source_id`` run now? Never raises; the reason is plain language."""
    entry = register.get(source_id)
    if entry is None:
        return SourceDecision(False, "Skipped: this source has no licence register entry.")
    if licence is not None and licence != entry.licence:
        return SourceDecision(
            False,
            f"Skipped: the source's licence ({licence}) doesn't match the register "
            f"({entry.licence}). It needs a licence review before use.",
        )
    if entry.status == "paused":
        return SourceDecision(False, f"Skipped: source paused. {entry.pause_reason or ''}".strip())
    switch = (org_switches or {}).get(source_id)
    if switch == "paused":
        return SourceDecision(False, "Skipped: a data administrator paused this source.")
    return SourceDecision(True)


def org_settings(session: Session, org_id: str, defaults: dict[str, Any]) -> OrgDataSettings:
    row = session.get(OrgDataSettings, org_id)
    if row is None:
        row = OrgDataSettings(org_id=org_id, source_switches={}, **defaults)
        session.add(row)
        session.flush([row])
    return row


def set_source_status(
    session: Session,
    register: SourceRegister,
    *,
    org_id: str,
    source_id: str,
    status: str,
    actor_id: str,
    reason: str | None,
    defaults: dict[str, Any],
) -> dict[str, Any]:
    """Pause or enable a source for an organisation (audited). Enabling needs a register entry."""
    if status not in ("enabled", "paused"):
        raise PingalaError("VALIDATION_FAILED", "Choose 'enabled' or 'paused' for the source.")
    entry = register.require(source_id)
    if status == "enabled" and entry.status == "paused":
        raise PingalaError(
            "CONFLICT",
            "This source is paused in the licence register, so it can't be enabled here. "
            "Complete its licence review first.",
            detail=f"register status paused: {entry.pause_reason}",
        )
    if status == "paused" and not (reason or "").strip():
        raise PingalaError("VALIDATION_FAILED", "Say why the source is being paused.")
    settings = org_settings(session, org_id, defaults)
    switches = dict(settings.source_switches or {})
    before = switches.get(source_id, "enabled")
    switches[source_id] = status
    settings.source_switches = switches
    audit.record(
        session,
        actor_id=actor_id,
        org_id=org_id,
        action="source_pause" if status == "paused" else "source_enable",
        entity="source",
        entity_id=source_id,
        before={"status": before},
        after={"status": status},
        reason=reason,
    )
    return entry.to_api(status)
