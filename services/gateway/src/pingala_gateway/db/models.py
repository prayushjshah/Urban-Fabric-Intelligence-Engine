"""Gateway tables (T024). Every tenant-owned row carries ``org_id`` for row-level security."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pingala_schema import new_id
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

ROLES = ("owner", "editor", "viewer")
#: Organisation-level capabilities for the validation window (feature 002). Independent of the
#: project role: a designer may also be a validator.
CAPABILITIES = ("validator", "senior_validator", "data_admin")
RESOURCE_KINDS = ("site", "intent", "variant", "job", "export", "fingerprint")
#: Journey steps a project can be resumed at (web journey machine, T043).
JOURNEY_STEPS = ("describe", "review", "generate", "refine", "export")
SHARE_PERMISSIONS = ("view", "view_comment", "view_export")

#: Tables protected by the org_id row-level security policy (migration 0003).
TENANT_TABLES = ("projects", "briefs", "share_links", "project_resources", "versions")


def utcnow() -> datetime:
    return datetime.now(UTC)


def _id() -> Mapped[str]:
    return mapped_column(String(26), primary_key=True, default=new_id)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


class Organisation(Base):
    __tablename__ = "organisations"

    id: Mapped[str] = _id()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    sso_config: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    training_opt_in: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = _created()


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = _id()
    #: Stable identity from the token: ``<issuer>|<sub>``.
    subject: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), index=True, nullable=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    preferences: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = _created()


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", name="uq_memberships_org_user"),
        CheckConstraint("role IN ('owner', 'editor', 'viewer')", name="role"),
    )

    id: Mapped[str] = _id()
    org_id: Mapped[str] = mapped_column(
        ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = _created()


class OrgCapability(Base):
    """A capability granted to a member of an organisation (validator, senior_validator,
    data_admin). One row per (org, user, capability)."""

    __tablename__ = "org_capabilities"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", "capability", name="uq_org_capabilities_grant"),
        CheckConstraint(
            "capability IN ('validator', 'senior_validator', 'data_admin')", name="capability"
        ),
    )

    id: Mapped[str] = _id()
    org_id: Mapped[str] = mapped_column(
        ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    capability: Mapped[str] = mapped_column(String(32), nullable=False)
    #: Who granted it (``None`` for development sign-in grants).
    granted_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = _created()


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("units IN ('metric', 'imperial')", name="units"),
        CheckConstraint("confidentiality IN ('standard', 'restricted')", name="confidentiality"),
        CheckConstraint(
            "current_step IS NULL OR current_step IN "
            "('describe', 'review', 'generate', 'refine', 'export')",
            name="current_step",
        ),
    )

    id: Mapped[str] = _id()
    org_id: Mapped[str] = mapped_column(
        ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    units: Mapped[str] = mapped_column(String(16), default="metric", nullable=False)
    jurisdiction: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: RFC-0003: ``restricted`` when the client agreement limits retention. New briefs of the
    #: project inherit it; changing it re-marks the project's briefs (migration 0005).
    confidentiality: Mapped[str] = mapped_column(
        String(16), default="standard", server_default="standard", nullable=False
    )
    #: Where the designer left the journey (T043, migration 0006): the step and the working
    #: design (intent + variant ids of ``project_resources``). ``None`` until first recorded.
    current_step: Mapped[str | None] = mapped_column(String(16), nullable=True)
    current_intent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    current_variant_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    state_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = _created()


class Brief(Base):
    """A designer's brief (UPS ``Brief``, RFC-0003). Deleted with its project (FK cascade), and
    its stored ``reading`` with it: readings are kept nowhere else in the gateway."""

    __tablename__ = "briefs"
    __table_args__ = (
        CheckConstraint("confidentiality IN ('standard', 'restricted')", name="confidentiality"),
    )

    id: Mapped[str] = _id()
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    reference_sample_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    user_limits: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    confidentiality: Mapped[str] = mapped_column(
        String(16), default="standard", server_default="standard", nullable=False
    )
    #: Latest UPS ``BriefReading`` of the text (restricted: without free-text fields).
    reading: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = _created()


class ShareLink(Base):
    __tablename__ = "share_links"
    __table_args__ = (
        CheckConstraint("permission IN ('view', 'view_comment', 'view_export')", name="permission"),
    )

    id: Mapped[str] = _id()
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    permission: Mapped[str] = mapped_column(String(16), default="view", nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = _created()


class ProjectResource(Base):
    """Ownership index for objects held by modules (sites, intents, variants, jobs, exports).

    The gateway authorises every ``/sites/{id}``, ``/intents/{id}`` ... call through this table,
    so a module id is only reachable by members of the owning organisation.
    """

    __tablename__ = "project_resources"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('site', 'intent', 'variant', 'job', 'export', 'fingerprint')", name="kind"
        ),
        Index("ix_project_resources_project_kind", "project_id", "kind"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    #: Module that holds the object (``site``, ``generator`` ... or ``gateway``).
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = _created()


class Version(Base):
    __tablename__ = "versions"

    id: Mapped[str] = _id()
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    org_id: Mapped[str] = mapped_column(ForeignKey("organisations.id"), index=True, nullable=False)
    label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = _created()
