"""Response shapes of the Data Hub API (contracts/datahub-api.md) as JSON Schema.

Shared by the contract suite, the stand-in (mock) and callers (site service, gateway).
"""

from __future__ import annotations

from typing import Any

CELL_KEY = {"type": "string", "pattern": "^g5:-?[0-9]+:-?[0-9]+$"}
ULID = {"type": "string", "pattern": "^[0-9A-HJKMNP-TV-Z]{26}$"}
VERSION_ID = {
    "type": "string",
    "pattern": "^([0-9A-HJKMNP-TV-Z]{26}|provisional:[0-9A-HJKMNP-TV-Z]{26})$",
}
CELL_STATUS = {
    "enum": ["none", "collecting", "provisional", "in_review", "verified", "returned_to_review"]
}
DESIGNER_STATUS = {"enum": ["none", "collecting", "provisional", "verified", "returned_to_review"]}
STAGE_STATUS = {"enum": ["queued", "running", "done", "skipped", "failed"]}
REQUEST_STATUS = {"enum": ["queued", "running", "partial", "complete", "failed"]}

COVERAGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["status", "cells", "missing_layers"],
    "properties": {
        "status": CELL_STATUS,
        "designer_status": DESIGNER_STATUS,
        "label": {"type": "string", "minLength": 1},
        "core_ready": {"type": "boolean"},
        "cells": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["key", "status", "layers_available"],
                "properties": {
                    "key": CELL_KEY,
                    "status": CELL_STATUS,
                    "current_version_id": ULID,
                    "layers_available": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "missing_layers": {"type": "array", "items": {"type": "string"}},
    },
}

STAGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["layer", "source_id", "label", "status", "message"],
    "properties": {
        "layer": {"type": "string", "minLength": 1},
        "source_id": {"type": "string", "minLength": 1},
        "label": {"type": "string", "minLength": 1},
        "status": STAGE_STATUS,
        "status_label": {"type": "string"},
        "started_at": {"type": ["string", "null"]},
        "finished_at": {"type": ["string", "null"]},
        "message": {"type": "string"},
    },
}

COLLECTION_ACCEPTED_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["collection_id", "area_id", "lane", "stages"],
    "properties": {
        "collection_id": ULID,
        "area_id": ULID,
        "lane": {"enum": ["on_demand", "background"]},
        "cells": {"type": "array", "items": CELL_KEY},
        "stages": {"type": "array", "minItems": 1, "items": STAGE_SCHEMA},
    },
}

COLLECTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["id", "area_id", "lane", "priority", "status", "label", "requested_at", "stages"],
    "properties": {
        "id": ULID,
        "area_id": ULID,
        "lane": {"enum": ["on_demand", "background"]},
        "priority": {"type": "integer"},
        "status": REQUEST_STATUS,
        "label": {"type": "string", "minLength": 1},
        "requested_at": {"type": "string"},
        "finished_at": {"type": ["string", "null"]},
        "cells": {"type": "array", "items": CELL_KEY},
        "progress": {
            "type": "object",
            "required": ["done", "of"],
            "properties": {"done": {"type": "integer"}, "of": {"type": "integer"}},
        },
        "stages": {"type": "array", "items": STAGE_SCHEMA},
        "missing_layers": {"type": "array", "items": {"type": "string"}},
    },
}

FEATURE_COLLECTION = {
    "type": "object",
    "required": ["type", "features"],
    "properties": {"type": {"const": "FeatureCollection"}, "features": {"type": "array"}},
}

RESOLVED_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["cell_key", "status", "version_id", "layers", "sources", "missing_layers"],
    "properties": {
        "cell_key": CELL_KEY,
        "status": {"enum": [*DESIGNER_STATUS["enum"], "superseded"]},
        "version_id": {"anyOf": [VERSION_ID, {"type": "null"}]},
        "layers": {"type": "object", "additionalProperties": FEATURE_COLLECTION},
        "sources": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["layer", "source_id", "licence", "terms_url", "attribution"],
                "properties": {
                    "licence": {"type": "string", "minLength": 1},
                    "terms_url": {"type": "string", "minLength": 1},
                    "attribution": {"type": "string", "minLength": 1},
                },
            },
        },
        "missing_layers": {"type": "array", "items": {"type": "string"}},
    },
}

SOURCE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["id", "name", "layers", "access_mode", "licence", "terms_url", "status"],
    "properties": {
        "status": {"enum": ["enabled", "paused"]},
        "licence": {"type": "string", "minLength": 1},
        "terms_url": {"type": "string", "minLength": 1},
    },
}
