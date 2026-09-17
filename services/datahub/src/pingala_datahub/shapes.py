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


# ---------------------------------------------------------------------------------------------
# Validation window (apps/web/src/api/types.ts is the consumer; keep the two in step)

REVIEW_LAYER = {"enum": ["streets", "buildings", "land_use", "code"]}
AREA_REVIEW_STATUS = {"enum": ["awaiting_first_review", "awaiting_reviews", "returned", "merged"]}
PERSON = {
    "type": "object",
    "required": ["id", "name"],
    "properties": {"id": {"type": "string"}, "name": {"type": "string"}},
}
NULLABLE_PERSON = {"anyOf": [PERSON, {"type": "null"}]}
FLAG = {
    "type": "object",
    "required": ["kind", "severity", "message"],
    "properties": {
        "kind": {
            "enum": [
                "estimated", "missing", "conflict", "outlier", "sparse", "uncertain_jurisdiction",
            ]
        },
        "severity": {"enum": ["info", "warn", "high"]},
        "message": {"type": "string", "minLength": 1},
    },
}

REVIEW_QUEUE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["areas"],
    "properties": {
        "areas": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "area_version_id", "area_id", "name", "status", "flags_by_layer",
                    "flags_total", "projects_waiting", "reviews_done", "reviews_required",
                    "reviewers", "max_reviewers", "mine", "can_review", "created_at",
                ],
                "properties": {
                    "status": AREA_REVIEW_STATUS,
                    "flags_by_layer": {
                        "type": "object",
                        "required": ["streets", "buildings", "land_use", "code"],
                        "additionalProperties": {"type": "integer"},
                    },
                    "reviews_required": {"type": "integer", "minimum": 2, "maximum": 5},
                    "max_reviewers": {"const": 5},
                    "mine": {"type": "boolean"},
                    "can_review": {"type": "boolean"},
                },
            },
        }
    },
}

AREA_REVIEW = {
    "type": "object",
    "required": ["reviewer", "ordinal", "outcome", "started_at", "completed_at"],
    "properties": {
        "reviewer": PERSON,
        "ordinal": {"type": "integer", "minimum": 1, "maximum": 5},
        "outcome": {"enum": ["approved", "flagged", None]},
        "completed_at": {"type": ["string", "null"]},
    },
}

AREA_DETAIL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": [
        "area_version_id", "area_id", "number", "name", "status", "required_reviews",
        "max_reviewers", "reviews", "layers", "my_role", "bbox", "boundary", "projects_waiting",
    ],
    "properties": {
        "status": AREA_REVIEW_STATUS,
        "my_role": {
            "enum": ["first_review", "later_review", "already_reviewed", "panel_full", "merged"]
        },
        "reviews": {"type": "array", "items": AREA_REVIEW, "maxItems": 5},
        "layers": {
            "type": "array",
            "minItems": 4,
            "maxItems": 4,
            "items": {
                "type": "object",
                "required": [
                    "layer", "label", "review_state", "lease_holder", "lease_expires_at",
                    "flags", "items",
                ],
                "properties": {
                    "layer": REVIEW_LAYER,
                    "review_state": {"enum": ["not_started", "in_progress", "reviewed"]},
                    "lease_holder": NULLABLE_PERSON,
                },
            },
        },
        "bbox": {"type": "array", "minItems": 4, "maxItems": 4},
        "boundary": {"type": "object", "required": ["type", "coordinates"]},
    },
}

LEASE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["layer", "holder", "expires_at"],
    "properties": {"layer": REVIEW_LAYER, "holder": PERSON, "expires_at": {"type": "string"}},
}

ITEMS_PAGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["items", "next_cursor"],
    "properties": {
        "next_cursor": {"type": ["string", "null"]},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "id", "layer", "external_ref", "label", "geometry", "value", "flags",
                    "evidence", "resolution",
                ],
                "properties": {
                    "layer": REVIEW_LAYER,
                    "value": {
                        "type": "object",
                        "required": ["key", "label", "value", "unit", "estimated"],
                        "properties": {
                            "value": {"type": ["number", "string"]},
                            "unit": {"enum": ["m", "floors", None]},
                            "estimated": {"type": "boolean"},
                            "options": {"type": "array", "items": {"type": "string"}},
                        },
                    },
                    "flags": {"type": "array", "items": FLAG},
                    "evidence": {
                        "type": "object",
                        "required": ["sources", "photos"],
                        "properties": {
                            "sources": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "required": ["source", "value", "licence"],
                                },
                            },
                            "method": {"type": "string"},
                            "conflicting_values": {"type": "array"},
                            "photos": {"type": "array"},
                        },
                    },
                    "resolution": {
                        "anyOf": [
                            {"type": "null"},
                            {
                                "type": "object",
                                "required": ["action", "by", "at"],
                                "properties": {
                                    "action": {"enum": ["accept", "correct", "reject"]},
                                    "by": PERSON,
                                },
                            },
                        ]
                    },
                },
            },
        },
    },
}

REVIEW_OUTCOME_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["review", "status", "merged", "message"],
    "properties": {
        "review": AREA_REVIEW,
        "status": AREA_REVIEW_STATUS,
        "merged": {"type": "boolean"},
        "message": {"type": "string", "minLength": 1},
    },
}

HISTORY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["id", "at", "actor", "action", "entity"],
    "properties": {
        "actor": {"type": "string", "minLength": 1},
        "action": {"type": "string", "minLength": 1},
        "before": {"type": "string"},
        "after": {"type": "string"},
        "reason": {"type": "string"},
    },
}

SETTINGS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["required_reviews", "context_band_m"],
    "properties": {
        "required_reviews": {"type": "integer", "minimum": 2, "maximum": 5},
        "context_band_m": {"type": "number", "minimum": 0},
    },
}

ROLLBACK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": [
        "cell_key", "current_version_id", "previous_version_id", "status", "versions", "message",
    ],
    "properties": {
        "cell_key": CELL_KEY,
        "current_version_id": {"type": ["string", "null"]},
        "status": {"enum": ["verified", "provisional"]},
        "versions": {"type": "array"},
    },
}

QUEUE_LIST_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["items", "lanes", "regions"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "area_id", "name", "lane", "priority", "paused", "status", "progress",
                    "failures",
                ],
            },
        },
        "lanes": {"type": "object", "required": ["on_demand", "background"]},
        "regions": {"type": "array"},
    },
}

QUEUE_ACCEPTED_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["area_id", "collection_id", "created", "lane"],
    "properties": {"area_id": ULID, "collection_id": ULID, "lane": {"const": "background"}},
}

DATA_STATUS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["project_id", "status", "layers", "notices"],
    "properties": {
        "status": DESIGNER_STATUS,
        "layers": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["layer", "label", "status"],
                "properties": {
                    "status": {"enum": ["collecting", "provisional", "verified", "missing"]}
                },
            },
        },
        "notices": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "kind", "summary", "changes", "created_at"],
                "properties": {
                    "kind": {
                        "enum": [
                            "now_provisional", "verified", "verified_with_changes",
                            "returned_to_review", "rolled_back", "layer_missing",
                        ]
                    }
                },
            },
        },
        "collection": {
            "anyOf": [
                {"type": "null"},
                {"type": "object", "required": ["id", "progress", "label"]},
            ]
        },
    },
}
