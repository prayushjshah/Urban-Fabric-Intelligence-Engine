"""Access to any UPS definition by name, including ``$defs`` not exported as top-level objects.

``pingala_schema.validate`` covers the registered objects (``OBJECT_SCHEMAS``). The public API also
references value objects such as ``ups:Polygon``; :func:`ups_schema_ref` resolves those names to a
``$ref`` against the same JSON Schema files.
"""

from __future__ import annotations

import json
from functools import cache
from typing import Any

from jsonschema import Draft202012Validator
from pingala_schema import OBJECT_SCHEMAS, schema_dir
from referencing import Registry, Resource

from pingala_common.errors import PingalaError

BASE_URI = "https://schema.pingala.dev/ups/v1/"


@cache
def _files() -> dict[str, dict[str, Any]]:
    return {
        path.name: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(schema_dir().glob("*.schema.json"))
    }


@cache
def registry() -> Registry:
    return Registry().with_resources(
        (BASE_URI + name, Resource.from_contents(contents)) for name, contents in _files().items()
    )


def ups_schema_ref(name: str) -> dict[str, str]:
    """``{"$ref": ...}`` for a UPS object (``DesignIntent``) or a ``$defs`` name (``Polygon``)."""
    if name in OBJECT_SCHEMAS:
        file, pointer = OBJECT_SCHEMAS[name]
        return {"$ref": BASE_URI + file + (f"#{pointer}" if pointer else "")}
    for file, contents in _files().items():
        if name in contents.get("$defs", {}):
            return {"$ref": f"{BASE_URI}{file}#/$defs/{name}"}
    raise KeyError(f"No UPS definition named {name!r}")


def has_ups_schema(name: str) -> bool:
    try:
        ups_schema_ref(name)
    except KeyError:
        return False
    return True


def schema_validator(schema: dict[str, Any]) -> Draft202012Validator:
    """Validator for an inline schema that may ``$ref`` UPS files by absolute URI."""
    return Draft202012Validator(
        schema, registry=registry(), format_checker=Draft202012Validator.FORMAT_CHECKER
    )


@cache
def _validator_for_ref(ref: str) -> Draft202012Validator:
    return schema_validator({"$ref": ref})


def ups_errors(name: str, payload: Any) -> list[str]:
    validator = _validator_for_ref(ups_schema_ref(name)["$ref"])
    return [
        f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}"
        for e in validator.iter_errors(payload)
    ]


def require_ups(name: str, payload: Any, what: str) -> None:
    """Raise a plain-language ``VALIDATION_FAILED`` if ``payload`` is not a valid ``name``."""
    errors = ups_errors(name, payload)
    if errors:
        raise PingalaError(
            "VALIDATION_FAILED",
            f"The {what} doesn't look right. Check it and try again.",
            detail="; ".join(errors[:5]),
        )
