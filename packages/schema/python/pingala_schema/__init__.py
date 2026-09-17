"""Urban Parameter Schema (UPS) v1.

JSON Schema files are the source of truth (ADR-0002). This package loads them, validates payloads,
negotiates schema versions and builds envelopes. Pydantic models live in ``pingala_schema.models``
(generated — do not edit).
"""

from pingala_schema.envelope import SUPPORTED_MAJOR, UPS_VERSION, make_envelope, negotiate_version
from pingala_schema.ids import new_id, new_trace_id
from pingala_schema.validate import (
    OBJECT_SCHEMAS,
    SchemaValidationError,
    is_valid,
    iter_errors,
    schema_dir,
    validate,
)

__all__ = [
    "OBJECT_SCHEMAS",
    "SUPPORTED_MAJOR",
    "UPS_VERSION",
    "SchemaValidationError",
    "is_valid",
    "iter_errors",
    "make_envelope",
    "negotiate_version",
    "new_id",
    "new_trace_id",
    "schema_dir",
    "validate",
]
