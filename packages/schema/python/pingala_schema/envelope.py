"""Envelope construction and schema-version negotiation."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pingala_schema.ids import new_id, new_trace_id
from pingala_schema.validate import validate

UPS_VERSION = "1.12.0"  # RFC-0021 (evidence weighting in provenance); 1.11.0: RFC-0020 (stated height in metres, chamfered corners, superblocks); 1.10.0: RFC-0019 (massing previews, park context, height context); 1.9.0: RFC-0018 (density basis, design mode, baseline report); 1.8.0: RFC-0016 (uses, catchment, water); 1.7.0: RFC-0015 (unchecked rules, zone basis); 1.6.0: RFC-0014; 1.5.0: RFC-0013; 1.4.0: RFC-0011 + RFC-0012
SUPPORTED_MAJOR = 1


class UnsupportedSchemaVersion(ValueError):
    code = "UNSUPPORTED_SCHEMA_VERSION"


def negotiate_version(version: str) -> str:
    """Accept any MINOR/PATCH within the supported MAJOR; reject other MAJORs."""
    try:
        major = int(version.split(".", 1)[0])
    except ValueError as exc:
        raise UnsupportedSchemaVersion(f"Malformed schema version: {version!r}") from exc
    if major != SUPPORTED_MAJOR:
        raise UnsupportedSchemaVersion(
            f"Schema version {version} is not supported; this service speaks {SUPPORTED_MAJOR}.x"
        )
    return version


def make_envelope(object_type: str, payload: dict[str, Any], trace_id: str | None = None) -> dict[str, Any]:
    validate(object_type, payload)
    envelope = {
        "schema_version": UPS_VERSION,
        "object_type": object_type,
        "id": payload.get("id") or new_id(),
        "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "trace_id": trace_id or new_trace_id(),
        "payload": payload,
    }
    validate("Envelope", envelope)
    return envelope


def open_envelope(envelope: dict[str, Any], expected_type: str) -> dict[str, Any]:
    validate("Envelope", envelope)
    negotiate_version(envelope["schema_version"])
    if envelope["object_type"] != expected_type:
        raise ValueError(f"Expected {expected_type}, got {envelope['object_type']}")
    validate(expected_type, envelope["payload"])
    payload: dict[str, Any] = envelope["payload"]
    return payload
