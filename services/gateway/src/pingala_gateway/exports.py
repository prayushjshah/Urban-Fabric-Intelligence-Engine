"""Export bundles (Gate 0).

GeoJSON is written for real. The other formats (3DM, IFC, DXF, glTF, OBJ, PDF book, XLSX) are
*placeholder* files until their writers land (research R12); every bundle lists that in
``simplifications`` so nobody mistakes a placeholder for a model.
Hard-constraint rule (Principle V / invariant 3): a variant that failed its constraint report is
only exported with ``allow_violations=true`` and is always labelled non-compliant.
Provisional-data rule (feature 002, RFC-0002, FR-022/SC-002): a variant whose
``version_stamp.data_versions`` includes provisional local data is exported with
``provisional_data: true`` and a ``data_notice``, and the notice is written inside every file
(GeoJSON top-level ``properties.data_notice``; the first line of text and placeholder files,
including the guideline book).
"""

from __future__ import annotations

import json
from typing import Any

from pingala_common.errors import PingalaError
from pingala_common.storage import ObjectStorage
from pingala_schema import iter_errors
from pingala_schema.invariants import (
    check_export_compliance,
    check_export_data_notice,
    has_provisional_data,
)

FILE_NAMES = {
    "3dm": ("model.3dm", "application/octet-stream"),
    "ifc": ("model.ifc", "application/x-step"),
    "dxf": ("model.dxf", "image/vnd.dxf"),
    "gltf": ("model.gltf", "model/gltf+json"),
    "obj": ("model.obj", "text/plain"),
    "geojson": ("model.geojson", "application/geo+json"),
    "pdf_book": ("guidelines.pdf", "application/pdf"),
    "xlsx": ("metrics.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
}
REAL_WRITERS = frozenset({"geojson"})
ATTRIBUTION = "© OpenStreetMap contributors"
DATA_NOTICE = (
    "Based on provisional local data: the streets, buildings and land use around this site come "
    "from open sources and have not yet been checked by a professional. Verify before relying on "
    "them."
)


def data_notice(variant: dict[str, Any]) -> str | None:
    """The plain notice every export of this variant must carry, or None for checked data."""
    return DATA_NOTICE if has_provisional_data(variant) else None


def _with_notice(bundle: dict[str, Any], notice: str | None) -> dict[str, Any]:
    if notice:
        bundle["provisional_data"] = True
        bundle["data_notice"] = notice
    return bundle


def violation_message(variant: dict[str, Any]) -> str:
    violations = variant["constraint_report"]["violations"]
    details = " ".join(v["message"] for v in violations[:3])
    return (
        f"This design breaks {len(violations)} hard constraint(s): {details} Adjust the design, "
        "or export it anyway with a clear 'not compliant' label."
    )


def check_exportable(variant: dict[str, Any], allow_violations: bool) -> None:
    if not variant["constraint_report"]["passed"] and not allow_violations:
        raise PingalaError("CONSTRAINT_VIOLATION", violation_message(variant))


def variant_geojson(variant: dict[str, Any]) -> dict[str, Any]:
    features: list[dict[str, Any]] = []
    for edge in variant["network"]["edges"]:
        props = {k: edge[k] for k in ("id", "class", "row_width_m") if k in edge}
        features.append(
            {
                "type": "Feature",
                "geometry": edge["geometry"],
                "properties": {"layer": "streets", **props},
            }
        )
    for block in variant["blocks"]:
        features.append(
            {
                "type": "Feature",
                "geometry": block["geometry"],
                "properties": {"layer": "blocks", "id": block["id"]},
            }
        )
    for building in variant["buildings"]:
        props = {k: building[k] for k in ("id", "height_m", "floors", "use")}
        features.append(
            {
                "type": "Feature",
                "geometry": building["footprint"],
                "properties": {"layer": "buildings", **props},
            }
        )
    for space in variant["open_spaces"]:
        features.append(
            {
                "type": "Feature",
                "geometry": space["geometry"],
                "properties": {"layer": "open_space", "id": space["id"]},
            }
        )
    properties: dict[str, Any] = {
        "attribution": ATTRIBUTION,
        "content_hash": variant["content_hash"],
    }
    notice = data_notice(variant)
    if notice:
        properties["data_notice"] = notice
        properties["data_versions"] = variant["version_stamp"]["data_versions"]
    return {
        "type": "FeatureCollection",
        "name": f"pingala-variant-{variant['id']}",
        "properties": properties,
        "features": features,
    }


def placeholder_text(fmt: str, variant: dict[str, Any]) -> bytes:
    notice = data_notice(variant)
    lines = [
        *([f"NOTICE: {notice}"] if notice else []),
        f"Pingala placeholder {fmt} export for variant {variant['id']}.",
        f"The {fmt} writer is not implemented yet; this file contains no geometry.",
        f"Attribution: {ATTRIBUTION}",
    ]
    return ("\n".join(lines) + "\n").encode()


def build_bundle(
    storage: ObjectStorage,
    export_id: str,
    variant: dict[str, Any],
    formats: list[str],
) -> tuple[dict[str, Any], dict[str, str]]:
    """Write files and return ``(ExportBundle, {format: storage key})``."""
    passed = variant["constraint_report"]["passed"]
    files, keys = [], {}
    for fmt in formats:
        name, content_type = FILE_NAMES[fmt]
        if fmt == "geojson":
            data = json.dumps(variant_geojson(variant), indent=2).encode()
        else:
            data = placeholder_text(fmt, variant)
        key = f"exports/{export_id}/{name}"
        stored = storage.put_bytes(key, data, content_type)
        keys[fmt] = key
        files.append(
            {
                "format": fmt,
                "uri": stored.uri,
                "size_bytes": stored.size_bytes,
                "checksum": stored.checksum,
            }
        )
    placeholders = sorted(set(formats) - REAL_WRITERS)
    bundle: dict[str, Any] = {
        "id": export_id,
        "variant_id": variant["id"],
        "formats": formats,
        "files": files,
        "attributions": [ATTRIBUTION],
        "simplifications": (
            [
                f"Placeholder files without geometry for: {', '.join(placeholders)}. "
                "Their writers are not implemented yet."
            ]
            if placeholders
            else []
        ),
        "compliant": passed,
        "status": "ready",
    }
    if not passed:
        count = len(variant["constraint_report"]["violations"])
        bundle["violation_label"] = f"NOT COMPLIANT: breaks {count} hard constraint(s)"
    _with_notice(bundle, data_notice(variant))
    errors = [e.message for e in iter_errors("ExportBundle", bundle)]
    if errors:
        raise PingalaError(
            "INTERNAL", "We couldn't package this export. Try again.", detail="; ".join(errors[:3])
        )
    check_export_compliance(variant, bundle)
    check_export_data_notice(variant, bundle)
    return bundle, keys


def pending_bundle(export_id: str, variant: dict[str, Any], formats: list[str]) -> dict[str, Any]:
    bundle: dict[str, Any] = {
        "id": export_id,
        "variant_id": variant["id"],
        "formats": formats,
        "files": [],
        "attributions": [ATTRIBUTION],
        "simplifications": [],
        "compliant": variant["constraint_report"]["passed"],
        "status": "queued",
    }
    if not bundle["compliant"]:
        count = len(variant["constraint_report"]["violations"])
        bundle["violation_label"] = f"NOT COMPLIANT: breaks {count} hard constraint(s)"
    return _with_notice(bundle, data_notice(variant))
