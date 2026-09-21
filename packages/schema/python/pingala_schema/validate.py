"""Schema loading and validation against UPS JSON Schemas (Draft 2020-12)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError
from referencing import Registry, Resource

BASE_URI = "https://schema.pingala.dev/ups/v1/"

# object name -> (file, JSON pointer inside file or "")
OBJECT_SCHEMAS: dict[str, tuple[str, str]] = {
    "Envelope": ("common.schema.json", "/$defs/Envelope"),
    "Provenance": ("common.schema.json", "/$defs/Provenance"),
    "DatasetRecord": ("common.schema.json", "/$defs/DatasetRecord"),
    "Problem": ("errors.schema.json", ""),
    "CitySample": ("city-sample.schema.json", ""),
    "Analysis": ("analysis.schema.json", "/$defs/Analysis"),
    "MetricValue": ("analysis.schema.json", "/$defs/MetricValue"),
    "FormVector": ("form-vector.schema.json", ""),
    "FeelVector": ("feel-vector.schema.json", ""),
    "FabricFingerprint": ("fabric-fingerprint.schema.json", ""),
    "SiteContext": ("site-context.schema.json", ""),
    "HardConstraint": ("site-context.schema.json", "/$defs/HardConstraint"),
    "UserLimits": ("site-context.schema.json", "/$defs/UserLimits"),
    "DesignIntent": ("design-intent.schema.json", ""),
    "Conflict": ("design-intent.schema.json", "/$defs/Conflict"),
    "Lock": ("design-intent.schema.json", "/$defs/Lock"),
    "DesignVariant": ("design-variant.schema.json", ""),
    "GuidelineRule": ("design-variant.schema.json", "/$defs/GuidelineRule"),
    "ExportBundle": ("export-bundle.schema.json", ""),
    # UPS 1.3.0 (RFC-0003..0008)
    "Brief": ("brief.schema.json", ""),
    "BriefSignals": ("brief.schema.json", "/$defs/BriefSignals"),
    "BriefReading": ("brief.schema.json", "/$defs/BriefReading"),
    "HeadlineMetric": ("precedent.schema.json", "/$defs/HeadlineMetric"),
    "PrecedentMatch": ("precedent.schema.json", "/$defs/PrecedentMatch"),
    "PrecedentSearchResult": ("precedent.schema.json", "/$defs/PrecedentSearchResult"),
    "BlendResult": ("precedent.schema.json", "/$defs/BlendResult"),
    "FeelScores": ("common.schema.json", "/$defs/FeelScores"),
    "CodeRef": ("common.schema.json", "/$defs/CodeRef"),
    "VersionStamp": ("common.schema.json", "/$defs/VersionStamp"),
    "LayerManifest": ("city-sample.schema.json", "/$defs/LayerManifest"),
    "DesignOption": ("design-variant.schema.json", "/$defs/DesignOption"),
    # UPS 1.4.0 (RFC-0012)
    "ContextStreet": ("site-context.schema.json", "/$defs/ContextStreet"),
    "ContextFeature": ("site-context.schema.json", "/$defs/ContextFeature"),
    # UPS 1.5.0 (RFC-0013)
    "BuildableMetrics": ("design-variant.schema.json", "/$defs/BuildableMetrics"),
    # UPS 1.6.0 (RFC-0014)
    "DataRef": ("common.schema.json", "/$defs/DataRef"),
}


class SchemaValidationError(ValueError):
    """Raised when a payload does not conform to its UPS schema."""

    def __init__(self, object_type: str, errors: list[ValidationError]) -> None:
        self.object_type = object_type
        self.errors = errors
        lines = [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in errors[:10]]
        super().__init__(f"{object_type} failed validation:\n  " + "\n  ".join(lines))


def schema_dir() -> Path:
    """Locate the JSON Schema directory (installed wheel or source checkout)."""
    here = Path(__file__).resolve().parent
    for candidate in (here / "_jsonschema", here.parent.parent / "jsonschema"):
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError("UPS jsonschema directory not found")


@cache
def _registry() -> Registry:
    resources = []
    for path in sorted(schema_dir().glob("*.schema.json")):
        contents = json.loads(path.read_text(encoding="utf-8"))
        resources.append((BASE_URI + path.name, Resource.from_contents(contents)))
    return Registry().with_resources(resources)


@cache
def _validator(object_type: str) -> Draft202012Validator:
    try:
        file, pointer = OBJECT_SCHEMAS[object_type]
    except KeyError as exc:
        raise KeyError(f"Unknown UPS object type: {object_type}") from exc
    ref = BASE_URI + file + (f"#{pointer}" if pointer else "")
    return Draft202012Validator(
        {"$ref": ref},
        registry=_registry(),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )


def iter_errors(object_type: str, payload: Any) -> Iterator[ValidationError]:
    yield from _validator(object_type).iter_errors(payload)


def is_valid(object_type: str, payload: Any) -> bool:
    return next(iter_errors(object_type, payload), None) is None


def validate(object_type: str, payload: Any) -> None:
    errors = sorted(iter_errors(object_type, payload), key=lambda e: list(e.absolute_path))
    if errors:
        raise SchemaValidationError(object_type, errors)
