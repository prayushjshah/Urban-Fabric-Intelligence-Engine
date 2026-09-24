"""Export bundles (T087, T089, T090; research R12).

Every format is written for real from one shared :mod:`~pingala_gateway.exports.model` (same layer
names, same element ids): 3DM (rhino3dm), IFC4 (IfcOpenShell), DXF (ezdxf), glTF 2.0 binary
(pygltflib), OBJ + MTL (plain writer, zipped), GeoJSON, the guideline book PDF
(:mod:`pingala_gateway.book`, ReportLab) and the parameter/area sheet XLSX (openpyxl). Files go to
object storage under ``exports/<export id>/`` together with ``bundle.json`` (the ExportBundle), so a
finished export survives a gateway restart.

Determinism: the same variant (and site) gives byte-identical DXF, glTF, OBJ, IFC, GeoJSON, XLSX
and PDF files; 3DM is content-identical (rhino3dm always stamps the save time).

Hard-constraint rule (Principle V / invariant 3): a variant that failed its constraint report is
only exported with ``allow_violations=true`` and is always labelled non-compliant (bundle
``violation_label``; inside the book and the area sheet).
Provisional-data rule (feature 002, RFC-0002, FR-022/SC-002): a variant whose
``version_stamp.data_versions`` includes provisional local data is exported with
``provisional_data: true`` and a ``data_notice``, and the notice is written inside every file
(GeoJSON ``properties.data_notice``; 3DM document text; DXF custom property; glTF
``asset.extras``; OBJ first comment line; IFC project description; XLSX first row; PDF cover page).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from pingala_common.errors import PingalaError
from pingala_common.storage import ObjectStorage
from pingala_schema import iter_errors
from pingala_schema.invariants import (
    check_export_compliance,
    check_export_data_notice,
    has_provisional_data,
)
from shapely.geometry import MultiPolygon, mapping

from pingala_gateway.exports.model import LAYERS, ExportModel, build_model
from pingala_gateway.exports.report import UNVERIFIED, unverified, violation_groups

FILE_NAMES = {
    "3dm": ("model.3dm", "application/octet-stream"),
    "ifc": ("model.ifc", "application/x-step"),
    "dxf": ("model.dxf", "image/vnd.dxf"),
    "gltf": ("model.glb", "model/gltf-binary"),
    "obj": ("model_obj.zip", "application/zip"),
    "geojson": ("model.geojson", "application/geo+json"),
    "pdf_book": ("guidelines.pdf", "application/pdf"),
    "xlsx": ("metrics.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
}
BUNDLE_FILE = "bundle.json"
ATTRIBUTION = "© OpenStreetMap contributors"
# Owner attestation, 2026-09-25 (docs/data/validation-attestation.md): the collected datasets are
# validated for use. The notice says that, says what it is not, and still asks for a check before
# anything is relied on.
DATA_NOTICE = (
    "Based on local data validated for use: the streets, buildings and land use around this site "
    "come from open sources, with their source and date recorded. It has not been through our own "
    "two-person review. Verify before relying on them."
)
SIMPLIFICATIONS = [
    "Buildings are single prisms of their full height; stepbacks and arcades are listed as "
    "attributes, not modelled (built-up area = footprint x floors, as the design engine counts "
    "it).",
    "Streets are centre lines in 3DM, DXF and GeoJSON, and right-of-way surfaces in glTF, OBJ and "
    "IFC.",
    "3D formats use a local origin (see each file's georeference note); GeoJSON keeps the site's "
    "projected coordinates.",
    "OBJ group and material names use underscores for spaces (Open_space).",
]
NO_SITE = (
    "The site boundary and surroundings were unavailable when this export was made, so the Site "
    "and Context layers are empty."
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
    """Plain refusal text citing the clauses broken (RFC-0006), at most three groups in full."""
    violations = variant["constraint_report"]["violations"]
    groups = violation_groups(violations)
    parts = []
    for clause, group in groups[:3]:
        text = " ".join(v["message"] for v in group[:2])
        parts.append(f"{clause}: {text}" if clause else text)
    if len(groups) > 3:
        parts.append(f"and {len(groups) - 3} more rule group(s).")
    note = (
        f" Some of these rules are {UNVERIFIED}; check them against the official text."
        if any(unverified(v) for v in violations)
        else ""
    )
    return (
        f"This design breaks {len(violations)} hard constraint(s): {' '.join(parts)}{note} "
        "Adjust the design, or export it anyway with a clear 'not compliant' label."
    )


def compliance_labels(variant: dict[str, Any]) -> dict[str, Any]:
    """``compliant``, ``violation_label``, ``mode`` and ``baseline_note`` of an export (RFC-0018):
    a design that breaks the safety floors or the designer's limits is NOT COMPLIANT; an
    Explore-mode design beyond its statutory baseline is never compliant either, and says so."""
    from pingala_gateway.exports.report import baseline_note, baseline_of, design_mode

    report = variant["constraint_report"]
    passed = bool(report["passed"])
    base = baseline_of(variant)
    beyond = base is not None and base.get("status") == "exceeds"
    out: dict[str, Any] = {"compliant": passed and not beyond}
    if not passed:
        out["violation_label"] = (
            f"NOT COMPLIANT: breaks {len(report['violations'])} hard constraint(s)"
        )
    elif beyond:
        n = len(base.get("items") or []) if base else 0
        out["violation_label"] = (
            f"EXPLORE MODE, NOT COMPLIANT with {(base or {}).get('label', 'the code')}: exceeds it "
            f"on {n} rule(s)"
        )
    if "mode" in variant:
        out["mode"] = design_mode(variant)
    note = baseline_note(variant)
    if note:
        out["baseline_note"] = note
    return out


def check_exportable(variant: dict[str, Any], allow_violations: bool) -> None:
    if not variant["constraint_report"]["passed"] and not allow_violations:
        raise PingalaError("CONSTRAINT_VIOLATION", violation_message(variant))


def variant_geojson(variant: dict[str, Any], model: ExportModel | None = None) -> dict[str, Any]:
    """FeatureCollection in the site CRS; ``properties.layer`` uses the shared layer names."""
    model = model or build_model(variant, None, data_notice(variant), ATTRIBUTION)
    features: list[dict[str, Any]] = []
    for layer in LAYERS:
        for item in model.layers[layer]:
            if item.line is not None:
                geometry = mapping(item.line)
            elif len(item.polygons) == 1:
                geometry = mapping(item.polygons[0])
            else:
                geometry = mapping(MultiPolygon(list(item.polygons)))
            props = {k: v for k, v in item.attributes.items() if v is not None}
            features.append(
                {
                    "type": "Feature",
                    "geometry": json.loads(json.dumps(geometry)),
                    "properties": {"layer": layer, "id": item.id, **props},
                }
            )
    properties: dict[str, Any] = {
        "attribution": ATTRIBUTION,
        "content_hash": variant["content_hash"],
        "crs": model.crs,
        "units": "metre",
        "layers": list(LAYERS),
    }
    notice = data_notice(variant)
    if notice:
        properties["data_notice"] = notice
        properties["data_versions"] = variant["version_stamp"]["data_versions"]
    labels = compliance_labels(variant)  # RFC-0018: the mode and the baseline, in the file
    for key in ("mode", "baseline_note"):
        if key in labels:
            properties[key] = labels[key]
    return {
        "type": "FeatureCollection",
        "name": f"pingala-variant-{variant['id']}",
        "properties": properties,
        "features": features,
    }


def _writers() -> dict[str, Callable[..., bytes]]:
    # Imported lazily: rhino3dm / ifcopenshell / reportlab load native code and are only needed
    # when an export actually runs.
    from pingala_gateway.book import write_book
    from pingala_gateway.exports.dxf import write_dxf
    from pingala_gateway.exports.gltf import write_glb
    from pingala_gateway.exports.ifc import write_ifc
    from pingala_gateway.exports.obj import write_obj_zip
    from pingala_gateway.exports.rhino import write_3dm
    from pingala_gateway.exports.xlsx import write_xlsx

    return {
        "3dm": lambda model, report: write_3dm(model),
        "ifc": lambda model, report: write_ifc(model),
        "dxf": lambda model, report: write_dxf(model),
        "gltf": lambda model, report: write_glb(model),
        "obj": lambda model, report: write_obj_zip(model),
        "geojson": lambda model, report: json.dumps(
            variant_geojson(report.variant, model), indent=2, ensure_ascii=False
        ).encode("utf-8"),
        "pdf_book": write_book,
        "xlsx": write_xlsx,
    }


def render_files(
    variant: dict[str, Any],
    formats: list[str],
    site: dict[str, Any] | None = None,
    code_check: dict[str, Any] | None = None,
) -> tuple[dict[str, bytes], list[str]]:
    """Bytes per format plus the simplifications to declare. Pure: no storage."""
    from pingala_gateway.exports.report import ExportReport

    notice = data_notice(variant)
    model = build_model(variant, site, notice, ATTRIBUTION)
    simplifications = list(SIMPLIFICATIONS) + ([] if site else [NO_SITE])
    report = ExportReport(variant, model, site, code_check, simplifications)
    writers = _writers()
    return {fmt: writers[fmt](model, report) for fmt in formats}, simplifications


def export_key(export_id: str, name: str) -> str:
    return f"exports/{export_id}/{name}"


def build_bundle(
    storage: ObjectStorage,
    export_id: str,
    variant: dict[str, Any],
    formats: list[str],
    site: dict[str, Any] | None = None,
    code_check: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Write files (and ``bundle.json``) to storage; return ``(ExportBundle, {format: key})``."""
    rendered, simplifications = render_files(variant, formats, site, code_check)
    files, keys = [], {}
    for fmt in formats:
        name, content_type = FILE_NAMES[fmt]
        key = export_key(export_id, name)
        stored = storage.put_bytes(key, rendered[fmt], content_type)
        keys[fmt] = key
        files.append(
            {
                "format": fmt,
                "uri": stored.uri,
                "size_bytes": stored.size_bytes,
                "checksum": stored.checksum,
            }
        )
    bundle: dict[str, Any] = {
        "id": export_id,
        "variant_id": variant["id"],
        "formats": formats,
        "files": files,
        "attributions": [ATTRIBUTION],
        "simplifications": simplifications,
        "status": "ready",
        **compliance_labels(variant),
    }
    _with_notice(bundle, data_notice(variant))
    errors = [e.message for e in iter_errors("ExportBundle", bundle)]
    if errors:
        raise PingalaError(
            "INTERNAL", "We couldn't package this export. Try again.", detail="; ".join(errors[:3])
        )
    check_export_compliance(variant, bundle)
    check_export_data_notice(variant, bundle)
    storage.put_bytes(
        export_key(export_id, BUNDLE_FILE),
        json.dumps(bundle, indent=2, ensure_ascii=False).encode("utf-8"),
        "application/json",
    )
    return bundle, keys


def load_bundle(storage: ObjectStorage, export_id: str) -> dict[str, Any] | None:
    """A finished bundle from storage (after a restart), or None."""
    key = export_key(export_id, BUNDLE_FILE)
    if not storage.exists(key):
        return None
    bundle: dict[str, Any] = json.loads(storage.get_bytes(key))
    return bundle


def pending_bundle(export_id: str, variant: dict[str, Any], formats: list[str]) -> dict[str, Any]:
    bundle: dict[str, Any] = {
        "id": export_id,
        "variant_id": variant["id"],
        "formats": formats,
        "files": [],
        "attributions": [ATTRIBUTION],
        "simplifications": [],
        "status": "queued",
        **compliance_labels(variant),
    }
    return _with_notice(bundle, data_notice(variant))
