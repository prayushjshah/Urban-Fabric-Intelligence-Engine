"""Semantic invariants of UPS v1 that JSON Schema cannot express (contract §Invariants)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from shapely.geometry import shape
from shapely.validation import explain_validity

from pingala_schema.factories import content_hash

WEIGHT_TOLERANCE = 1e-3
GEOMETRY_TOLERANCE_M = 0.01


class InvariantViolation(AssertionError):
    pass


def _walk(obj: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(obj, dict):
        yield path, obj
        for k, v in obj.items():
            yield from _walk(v, f"{path}/{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk(v, f"{path}/{i}")


def check_provenance_weights(obj: dict[str, Any]) -> None:
    """Invariant 1: precedent weights in every Provenance sum to 1 ± 0.001."""
    for path, node in _walk(obj):
        if node.get("source") == "precedent" and "precedent_refs" in node:
            total = sum(ref["weight"] for ref in node["precedent_refs"])
            if abs(total - 1.0) > WEIGHT_TOLERANCE:
                raise InvariantViolation(f"{path}: precedent weights sum to {total:.4f}, expected 1")


def locked_values(intent: dict[str, Any]) -> dict[str, Any]:
    return {path: node["value"] for path, node in _walk(intent) if node.get("locked") is True and "value" in node}


def check_locks_preserved(before: dict[str, Any], after: dict[str, Any]) -> None:
    """Invariant 2: values locked in ``before`` are unchanged in ``after``."""
    after_nodes = dict(_walk(after))
    for path, value in locked_values(before).items():
        node = after_nodes.get(path)
        if node is None or node.get("value") != value:
            raise InvariantViolation(f"{path}: locked value changed from {value!r}")


def check_export_compliance(variant: dict[str, Any], bundle: dict[str, Any]) -> None:
    """Invariant 3: a variant that failed hard constraints can never be exported as compliant."""
    if bundle["variant_id"] != variant["id"]:
        raise InvariantViolation("Export bundle does not belong to this variant")
    if bundle["compliant"] and not variant["constraint_report"]["passed"]:
        raise InvariantViolation("Non-compliant variant exported as compliant")


def has_provisional_data(obj: dict[str, Any]) -> bool:
    """True when a variant (or anything with a ``version_stamp``) used provisional local data."""
    versions = (obj.get("version_stamp") or {}).get("data_versions") or []
    return any(str(v.get("version_id", "")).startswith("provisional:") for v in versions)


def check_export_data_notice(variant: dict[str, Any], bundle: dict[str, Any]) -> None:
    """RFC-0002: an export of a design made on provisional local data carries the notice."""
    if has_provisional_data(variant) and not (
        bundle.get("provisional_data") is True and bundle.get("data_notice")
    ):
        raise InvariantViolation("Export of a design on provisional local data has no data notice")


def check_content_hash(variant: dict[str, Any]) -> None:
    """Invariant 4 (per object): stored content_hash matches geometry."""
    if variant["content_hash"] != content_hash(variant):
        raise InvariantViolation("content_hash does not match variant geometry")


def check_variant_geometry(variant: dict[str, Any], site: dict[str, Any]) -> None:
    """Invariant 5: valid geometry; blocks, parcels, buildings, open spaces inside the site boundary."""
    boundary = shape(site["boundary"]).buffer(GEOMETRY_TOLERANCE_M)
    groups = {
        "blocks": "geometry", "parcels": "geometry", "buildings": "footprint", "open_spaces": "geometry",
    }
    for group, key in groups.items():
        for item in variant[group]:
            geom = shape(item[key])
            if not geom.is_valid:
                raise InvariantViolation(f"{group}/{item['id']}: {explain_validity(geom)}")
            if not boundary.contains(geom):
                raise InvariantViolation(f"{group}/{item['id']}: outside site boundary")
    for edge in variant["network"]["edges"]:
        geom = shape(edge["geometry"])
        if not geom.is_valid or geom.length <= 0:
            raise InvariantViolation(f"network/{edge['id']}: invalid or zero-length")


def check_all(variant: dict[str, Any], site: dict[str, Any], intent: dict[str, Any]) -> None:
    check_provenance_weights(intent)
    check_provenance_weights(variant)
    check_content_hash(variant)
    check_variant_geometry(variant, site)
