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
    # RFC-0018: an Explore-mode design beyond its statutory baseline is never compliant
    baseline = variant["constraint_report"].get("baseline") or {}
    if bundle["compliant"] and variant.get("mode") == "explore" and baseline.get("status") == "exceeds":
        raise InvariantViolation("Explore-mode variant beyond its statutory baseline exported as compliant")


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


# --------------------------------------------------------------------------------- UPS 1.3.0


def check_intent_brief_reading(intent: dict[str, Any]) -> None:
    """RFC-0003: the reading snapshot on an intent belongs to its brief and to its intent_model."""
    reading = intent.get("brief_reading")
    if reading is None:
        return
    if reading["brief_id"] != intent["brief_id"]:
        raise InvariantViolation("brief_reading belongs to another brief")
    model = (intent.get("version_stamp") or {}).get("intent_model")
    if model is not None and reading["reader"] != model:
        raise InvariantViolation(f"brief_reading.reader {reading['reader']!r} differs from intent_model {model!r}")


def check_brief(brief: dict[str, Any]) -> None:
    """RFC-0003: a brief's reading is its own and follows the brief's confidentiality."""
    reading = brief.get("reading")
    if reading is None:
        return
    if reading["brief_id"] != brief["id"]:
        raise InvariantViolation("Brief.reading belongs to another brief")
    level = brief.get("confidentiality", "standard")
    if reading.get("confidentiality", "standard") != level:
        raise InvariantViolation(f"Brief is {level} but its reading is not")
    if level == "restricted" and reading["signals"].get("notes"):
        raise InvariantViolation("A restricted reading must not store free-text notes")


def check_precedent_headline(match: dict[str, Any]) -> None:
    """RFC-0004: every headline value names the analysis version it came from."""
    headline = match["headline"]
    missing = [m["analysis_id"] for m in headline["metrics"] if m["analysis_id"] not in headline["analysis_versions"]]
    if missing:
        raise InvariantViolation(f"headline metrics without an analysis version: {missing}")


def check_search_result(result: dict[str, Any]) -> None:
    """RFC-0004: components only for queried modalities; full metrics only when asked for."""
    queried = set(result["modalities"])
    wants_metrics = "metrics" in result.get("include", [])
    for match in result["matches"]:
        extra = set(match.get("components", {})) - queried
        if extra:
            raise InvariantViolation(f"{match['sample_id']}: components for modalities not queried: {sorted(extra)}")
        if "metrics" in match and not wants_metrics:
            raise InvariantViolation(f"{match['sample_id']}: full metrics sent without include: ['metrics']")
        check_precedent_headline(match)


def check_blend(blend: dict[str, Any]) -> None:
    """RFC-0004: a blend is made of precedents and its weights sum to 1."""
    if blend["provenance"]["source"] != "precedent":
        raise InvariantViolation("BlendResult provenance must be 'precedent'")
    check_provenance_weights(blend)


def check_layer_datasets(sample: dict[str, Any]) -> None:
    """RFC-0005: the layer manifest only cites datasets recorded on the sample."""
    layers = sample.get("layers")
    if layers is None:
        return
    known = {d["id"] for d in sample["datasets"]}
    unknown = [i for i in layers.get("dataset_ids", []) if i not in known]
    if unknown:
        raise InvariantViolation(f"layers.dataset_ids not in datasets: {unknown}")


def check_violation_sources(variant: dict[str, Any], site: dict[str, Any] | None = None) -> None:
    """RFC-0006: a code violation cites its clause, from the site's own code pack."""
    pack = ((site or {}).get("code_pack") or {}).get("id")
    for i, v in enumerate(variant["constraint_report"]["violations"]):
        if v.get("source") == "code" and "code_ref" not in v:
            raise InvariantViolation(f"violations/{i}: source 'code' without code_ref")
        if pack is not None and "code_ref" in v and v["code_ref"]["pack"] != pack:
            raise InvariantViolation(f"violations/{i}: code_ref pack {v['code_ref']['pack']!r} is not the site's {pack!r}")


def check_all(variant: dict[str, Any], site: dict[str, Any], intent: dict[str, Any]) -> None:
    check_provenance_weights(intent)
    check_provenance_weights(variant)
    check_content_hash(variant)
    check_variant_geometry(variant, site)
    check_violation_sources(variant, site)
    check_intent_brief_reading(intent)
