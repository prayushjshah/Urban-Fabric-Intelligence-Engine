"""Data Hub tables (T010, data-model.md). SQLAlchemy 2, portable between SQLite (dev) and Postgres.

Geometry is stored as GeoJSON (WGS84) in JSON columns so SQLite works without SpatiaLite; production
adds PostGIS columns in a later migration without changing these names.

Immutability rules (enforced in code and by ORM guards below):
- ``SourceDataset``, ``Item``, ``LibraryVersion`` and ``AuditEntry`` rows are never updated or
  deleted; re-collection creates new rows, rollback moves ``Cell.current_version_id``.
- Validator edits are ``ValidationAction`` overlays; raw items keep their collected values.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, ClassVar

from pingala_schema import new_id
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

MAX_REVIEWERS = 5
MIN_REQUIRED_REVIEWS = 2

CELL_STATUSES = ("none", "collecting", "provisional", "in_review", "verified", "returned_to_review")
LANES = ("on_demand", "background")
REQUEST_STATUSES = ("queued", "running", "partial", "complete", "failed")
STAGE_STATUSES = ("queued", "running", "done", "skipped", "failed")
LAYERS = (
    "streets", "buildings", "land_use", "open_space", "trees", "pois", "transit", "heights",
    "terrain", "greenery", "climate", "population", "imagery_measurements", "land_rates",
    "plan_zones",
)
FLAG_KINDS = ("estimated", "missing", "conflict", "outlier", "sparse", "uncertain_jurisdiction")
SEVERITIES = ("info", "warn", "high")
AREA_VERSION_STATUSES = ("open", "awaiting_reviews", "merged", "returned", "superseded")
ACTIONS = ("accept", "correct", "reject", "flag_problem")
REVIEW_OUTCOMES = ("approved", "flagged")
TRAINING_TASKS = ("height", "street_width", "street_class", "footprint", "land_use")
AUDIT_ACTIONS = (
    "collect", "flag", "accept", "correct", "reject", "approve", "review", "merge", "rollback",
    "setting_change", "source_pause", "source_enable", "claim", "release", "complete_layer",
    "flag_problem",
)
NOTICE_KINDS = (
    "now_provisional", "verified", "verified_with_changes", "returned_to_review", "rolled_back",
    "layer_missing",
)
#: Reviewable layers of an area version (spec FR-032).
REVIEW_LAYERS = ("streets", "buildings", "land_use", "code")  # code = code pack + area type


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(value: datetime | None) -> str | None:
    """ISO 8601 with a UTC offset (SQLite hands back naive datetimes that were stored as UTC)."""
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat()


def _enum_check(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    quoted = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({quoted})", name=name)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)
    type_annotation_map: ClassVar[dict[Any, Any]] = {dict[str, Any]: JSON, list[Any]: JSON}


def _id() -> str:
    return str(new_id())


class Cell(Base):
    __tablename__ = "cells"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    bbox: Mapped[list[Any]] = mapped_column(JSON)  # [min_lon, min_lat, max_lon, max_lat]
    utm_epsg: Mapped[int] = mapped_column(Integer)
    #: Pointer to the current LibraryVersion (no FK: the two tables reference each other).
    current_version_id: Mapped[str | None] = mapped_column(String(26), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="none")
    last_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    layers_available: Mapped[list[Any]] = mapped_column(JSON, default=list)

    __table_args__ = (_enum_check("status", CELL_STATUSES, "status"),)


class Area(Base):
    __tablename__ = "areas"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=_id)
    org_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(200))
    cells: Mapped[list[Any]] = mapped_column(JSON)
    origin: Mapped[str] = mapped_column(String(16))
    requested_by: Mapped[str | None] = mapped_column(String(64))
    project_ids: Mapped[list[Any]] = mapped_column(JSON, default=list)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    #: Extra info for the queue: region, tags, bbox, context band.
    meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    __table_args__ = (_enum_check("origin", LANES, "origin"),)


class CollectionRequest(Base):
    __tablename__ = "collection_requests"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=_id)
    area_id: Mapped[str] = mapped_column(String(26), ForeignKey("areas.id"), index=True)
    lane: Mapped[str] = mapped_column(String(16))
    priority: Mapped[int] = mapped_column(Integer, default=0)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    #: [{layer, source_id, label, status, started_at, finished_at, message, cells_done[],
    #:   idempotency_key, source_version}]
    stages: Mapped[list[Any]] = mapped_column(JSON, default=list)
    requested_by: Mapped[str | None] = mapped_column(String(64))
    project_id: Mapped[str | None] = mapped_column(String(26))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Last progress write by the worker running it (a stale heartbeat is resumed after a restart).
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Background requests deferred by a busy source wait until this time (backoff, T051).
    not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)

    __table_args__ = (
        _enum_check("lane", LANES, "lane"),
        _enum_check("status", REQUEST_STATUSES, "status"),
        Index("ix_collection_requests_pick", "status", "lane", "priority"),
    )


class SourceDataset(Base):
    """Raw layer from one source for one cell. Immutable (FR-002, D5)."""

    __tablename__ = "source_datasets"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=_id)
    cell_key: Mapped[str] = mapped_column(String(40), ForeignKey("cells.key"), index=True)
    layer: Mapped[str] = mapped_column(String(32))
    source_id: Mapped[str] = mapped_column(String(64))
    source_version: Mapped[str] = mapped_column(String(200))
    access_mode: Mapped[str] = mapped_column(String(16))
    licence: Mapped[str] = mapped_column(String(120))
    terms_url: Mapped[str] = mapped_column(String(500))
    attribution: Mapped[str] = mapped_column(String(500))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    checksum: Mapped[str] = mapped_column(String(80))
    storage_uri: Mapped[str] = mapped_column(Text)
    derived_only: Mapped[bool] = mapped_column(Boolean, default=False)
    missing: Mapped[bool] = mapped_column(Boolean, default=False)
    message: Mapped[str] = mapped_column(Text, default="")
    collection_id: Mapped[str | None] = mapped_column(String(26))
    #: Extra provenance (e.g. OSM base timestamp, Overture theme, duplicates removed).
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    __table_args__ = (
        _enum_check("layer", LAYERS, "layer"),
        CheckConstraint("licence <> ''", name="licence_recorded"),
        CheckConstraint("terms_url <> ''", name="terms_recorded"),
        Index("ix_source_datasets_lookup", "cell_key", "layer", "source_id", "source_version"),
    )


class Item(Base):
    """A reviewable feature of a raw layer. Immutable; corrections are ValidationActions."""

    __tablename__ = "items"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=_id)
    source_dataset_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("source_datasets.id"), index=True
    )
    cell_key: Mapped[str] = mapped_column(String(40), index=True)
    layer: Mapped[str] = mapped_column(String(32))
    external_ref: Mapped[str] = mapped_column(String(200))
    geometry: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    estimation: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (Index("ix_items_cell_layer", "cell_key", "layer"),)


class QualityFlag(Base):
    __tablename__ = "quality_flags"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=_id)
    item_id: Mapped[str | None] = mapped_column(String(26), ForeignKey("items.id"), index=True)
    cell_key: Mapped[str] = mapped_column(String(40), index=True)
    layer: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(8))
    message: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    source_dataset_id: Mapped[str | None] = mapped_column(String(26))
    resolved_by_action_id: Mapped[str | None] = mapped_column(String(26))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (
        _enum_check("kind", FLAG_KINDS, "kind"),
        _enum_check("severity", SEVERITIES, "severity"),
        CheckConstraint("message <> ''", name="message_present"),
    )


class AreaVersion(Base):
    __tablename__ = "area_versions"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=_id)
    area_id: Mapped[str] = mapped_column(String(26), ForeignKey("areas.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="open")
    required_reviews: Mapped[int] = mapped_column(Integer, default=MIN_REQUIRED_REVIEWS)
    max_reviewers: Mapped[int] = mapped_column(Integer, default=MAX_REVIEWERS)
    #: [{layer, review_state: not_started|in_progress|reviewed, lease_holder, lease_expires_at}]
    layers: Mapped[list[Any]] = mapped_column(JSON, default=list)
    collection_id: Mapped[str | None] = mapped_column(String(26))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (
        UniqueConstraint("area_id", "number", name="uq_area_versions_area_number"),
        _enum_check("status", AREA_VERSION_STATUSES, "status"),
        CheckConstraint(
            "required_reviews >= 2 AND required_reviews <= 5", name="required_reviews_range"
        ),
        CheckConstraint("max_reviewers = 5", name="max_reviewers_five"),
        CheckConstraint("required_reviews <= max_reviewers", name="required_within_max"),
    )


class ValidationAction(Base):
    __tablename__ = "validation_actions"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=_id)
    area_version_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("area_versions.id"), index=True
    )
    actor_id: Mapped[str] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    layer: Mapped[str] = mapped_column(String(32))
    item_ids: Mapped[list[Any]] = mapped_column(JSON, default=list)
    action: Mapped[str] = mapped_column(String(16))
    before: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text)
    training_example_id: Mapped[str | None] = mapped_column(String(26))

    __table_args__ = (
        _enum_check("action", ACTIONS, "action"),
        CheckConstraint("action <> 'correct' OR after IS NOT NULL", name="correct_has_after"),
    )


class Review(Base):
    __tablename__ = "reviews"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=_id)
    area_version_id: Mapped[str] = mapped_column(
        String(26), ForeignKey("area_versions.id"), index=True
    )
    reviewer_id: Mapped[str] = mapped_column(String(64))
    ordinal: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(String(16))
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("area_version_id", "reviewer_id", name="uq_reviews_area_version_reviewer"),
        UniqueConstraint("area_version_id", "ordinal", name="uq_reviews_area_version_ordinal"),
        CheckConstraint("ordinal >= 1 AND ordinal <= 5", name="ordinal_range"),
        CheckConstraint(
            "outcome IS NULL OR outcome IN ('approved', 'flagged')", name="outcome"
        ),
    )


class LibraryVersion(Base):
    """Immutable per-cell snapshot of approved data. ``Cell.current_version_id`` points at one."""

    __tablename__ = "library_versions"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=_id)
    cell_key: Mapped[str] = mapped_column(String(40), ForeignKey("cells.key"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by_merge_of: Mapped[str | None] = mapped_column(
        String(26), ForeignKey("area_versions.id")
    )
    resolved_layers: Mapped[str] = mapped_column(Text)  # URI of the resolved snapshot JSON
    checksum: Mapped[str] = mapped_column(String(80))
    provenance: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    rolled_back_from: Mapped[str | None] = mapped_column(String(26))

    __table_args__ = (
        UniqueConstraint("cell_key", "number", name="uq_library_versions_cell_number"),
    )


class TrainingExample(Base):
    __tablename__ = "training_examples"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=_id)
    task: Mapped[str] = mapped_column(String(20))
    item_id: Mapped[str] = mapped_column(String(26), ForeignKey("items.id"), index=True)
    features: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    label: Mapped[dict[str, Any]] = mapped_column(JSON)
    previous_estimate: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    validator_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (_enum_check("task", TRAINING_TASKS, "task"),)


class AuditEntry(Base):
    """Append-only (FR-042). Written only through :mod:`pingala_datahub.audit`."""

    __tablename__ = "audit_entries"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=_id)
    seq: Mapped[int] = mapped_column(Integer, index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    actor_id: Mapped[str] = mapped_column(String(64))
    org_id: Mapped[str | None] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(24))
    entity: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(64), index=True)
    before: Mapped[Any] = mapped_column(JSON, nullable=True)
    after: Mapped[Any] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        _enum_check("action", AUDIT_ACTIONS, "action"),
        UniqueConstraint("seq", name="uq_audit_entries_seq"),
    )


class DataNotice(Base):
    __tablename__ = "data_notices"

    id: Mapped[str] = mapped_column(String(26), primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(String(26), index=True)
    user_id: Mapped[str | None] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(32))
    summary: Mapped[str] = mapped_column(Text)
    changes: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    site_id: Mapped[str | None] = mapped_column(String(64))
    area_id: Mapped[str | None] = mapped_column(String(26))
    #: One notice per (project, event): e.g. ``merge:<area_version_id>`` or ``rollback:<audit id>``.
    event_key: Mapped[str | None] = mapped_column(String(120))

    __table_args__ = (
        _enum_check("kind", NOTICE_KINDS, "kind"),
        UniqueConstraint("project_id", "event_key", name="uq_data_notices_project_event"),
    )


class OrgDataSettings(Base):
    __tablename__ = "org_data_settings"

    org_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    required_reviews: Mapped[int] = mapped_column(Integer, default=MIN_REQUIRED_REVIEWS)
    context_band_m: Mapped[float] = mapped_column(Float, default=300.0)
    source_switches: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    __table_args__ = (
        CheckConstraint(
            "required_reviews >= 2 AND required_reviews <= 5", name="required_reviews_range"
        ),
        CheckConstraint("context_band_m >= 0 AND context_band_m <= 1000", name="band_range"),
    )


class HubState(Base):
    """Small key/value rows: lane pause switches (T051) and project data usage (T047)."""

    __tablename__ = "hub_state"

    key: Mapped[str] = mapped_column(String(160), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------------------------------------
# Immutability guards (defence in depth; the schema cannot express "never update")

IMMUTABLE = (SourceDataset, Item, LibraryVersion, AuditEntry)


class ImmutableRowError(RuntimeError):
    pass


class DataHubSession(Session):
    """Session class for the Data Hub database (carries the immutability guard)."""


@event.listens_for(DataHubSession, "before_flush")
def _refuse_immutable_changes(session: Session, _ctx: Any, _instances: Any) -> None:
    for obj in session.dirty:
        if isinstance(obj, IMMUTABLE) and session.is_modified(obj, include_collections=False):
            raise ImmutableRowError(f"{type(obj).__name__} rows are immutable")
    for obj in session.deleted:
        if isinstance(obj, IMMUTABLE):
            raise ImmutableRowError(f"{type(obj).__name__} rows are never deleted")
