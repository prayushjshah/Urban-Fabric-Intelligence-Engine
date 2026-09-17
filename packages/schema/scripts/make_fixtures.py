"""Regenerate canonical UPS fixtures: >=3 valid and >=5 invalid per object type.

Usage: uv run python packages/schema/scripts/make_fixtures.py
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pingala_schema import factories as f

OUT = Path(__file__).resolve().parents[1] / "fixtures"

Mutation = tuple[str, Callable[[dict[str, Any]], None]]


def _set(path: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def apply(obj: dict[str, Any]) -> None:
        *parents, last = path.strip("/").split("/")
        node: Any = obj
        for p in parents:
            node = node[int(p)] if isinstance(node, list) else node[p]
        if isinstance(node, list):
            node[int(last)] = value
        else:
            node[last] = value
    return apply


def _del(path: str) -> Callable[[dict[str, Any]], None]:
    def apply(obj: dict[str, Any]) -> None:
        *parents, last = path.strip("/").split("/")
        node: Any = obj
        for p in parents:
            node = node[int(p)] if isinstance(node, list) else node[p]
        del node[last]
    return apply


VALID: dict[str, list[tuple[str, dict[str, Any]]]] = {
    "CitySample": [(k, f.city_sample(k)) for k in ("siena", "pune-kasba", "marrakech-medina")],
    "Analysis": [("block-area", f.analysis()), ("street-width", f.analysis("form.street.median_width", "m")),
                 ("solar", {**f.analysis("env.solar.annual_radiation", "kWh/m2"), "category": "environment", "cost_class": "gpu"})],
    "MetricValue": [("scalar", f.metric_value()), ("estimated", {**f.metric_value("sample:pune-kasba", 12.0), "estimated": True}),
                    ("distribution", {k: v for k, v in {**f.metric_value(), "distribution": {"bin_edges": [0, 5, 10], "counts": [3, 7]}}.items() if k != "scalar"})],
    "FormVector": [(k, f.form_vector(f"sample:{k}")) for k in ("siena", "kyoto-machiya", "ahmedabad-pol")],
    "FeelVector": [(k, f.feel_vector(f"sample:{k}")) for k in ("siena", "kyoto-machiya", "ahmedabad-pol")],
    "FabricFingerprint": [(k, f.fabric_fingerprint(k)) for k in ("siena", "pune-kasba", "kyoto-machiya")],
    "SiteContext": [("constrained", f.site_context("GS-01")), ("awaiting-confirmation", f.site_context("GS-02", "awaiting_confirmation")),
                    ("confirmed", f.site_context("GS-03", "confirmed")),
                    ("with-provisional-local-data", {**f.site_context("GS-04", "confirmed"), "local_data": f.local_data("provisional", "GS-04")})],
    "DesignIntent": [("awaiting-review", f.design_intent("GS-01")), ("confirmed", f.design_intent("GS-02", "confirmed")),
                     ("draft", f.design_intent("GS-03", "draft"))],
    "DesignVariant": [(f"seed-{s}", f.design_variant("GS-01", s)) for s in (1, 42, 7)],
    "ExportBundle": [("rhino", f.export_bundle("GS-01")),
                     ("violations", {**f.export_bundle("GS-02"), "compliant": False, "violation_label": "Exceeds FSI by 0.2"}),
                     ("gis", {**f.export_bundle("GS-03"), "formats": ["geojson", "xlsx"], "files": [], "status": "building"}),
                     ("provisional-data", {**f.export_bundle("GS-04"), "provisional_data": True, "data_notice": f.PROVISIONAL_NOTICE})],
    "Problem": [("boundary", f.problem()), ("timeout", {**f.problem("TIMEOUT"), "retryable": True}),
                ("version", {**f.problem("UNSUPPORTED_SCHEMA_VERSION"), "message": "Please update the client."})],
}

INVALID: dict[str, list[Mutation]] = {
    "CitySample": [("missing-datasets", _del("/datasets")), ("bad-country", _set("/country", "Italy")),
                   ("height-pct-over-1", _set("/coverage/height_pct", 1.4)), ("bad-status", _set("/status", "done")),
                   ("dataset-without-licence", _set("/datasets/0/licence", ""))],
    "Analysis": [("bad-id", _set("/id", "BlockArea")), ("no-inputs", _set("/inputs", [])),
                 ("bad-kind", _set("/output_kind", "table")), ("bad-version", _set("/version", "v1")),
                 ("extra-field", _set("/owner", "someone"))],
    "MetricValue": [("no-value", _del("/scalar")), ("missing-estimated", _del("/estimated")),
                    ("confidence-over-1", _set("/confidence", 2)), ("bad-subject", _set("/subject_id", "abc")),
                    ("bad-version", _set("/analysis_version", "latest"))],
    "FormVector": [("empty", _set("/features", [])), ("feature-out-of-range", _set("/features/0", 1.5)),
                   ("missing-stamp", _del("/version_stamp")), ("bad-index-version", _set("/feature_index_version", "1")),
                   ("string-feature", _set("/features/1", "high"))],
    "FeelVector": [("missing-score", _del("/scores/safety")), ("score-negative", _set("/scores/enclosure", -0.1)),
                   ("empty-description", _set("/description", "")), ("bad-rhythm", _set("/facade/rhythm", "jazzy")),
                   ("missing-confidence", _del("/confidence"))],
    "FabricFingerprint": [("too-few-headlines", _set("/headline_metrics", [])), ("bad-group", _set("/groups/vibes", [])),
                          ("missing-form", _del("/form")), ("headline-missing-estimated", _del("/headline_metrics/0/estimated")),
                          ("bad-subject", _set("/subject_id", "x"))],
    "SiteContext": [("too-small", _set("/area_ha", 0.2)), ("too-large", _set("/area_ha", 80)),
                    ("bad-crs", _set("/crs", "WGS84")), ("unclosed-ring-short", _set("/boundary/coordinates/0", [[0, 0], [1, 0], [0, 0]])),
                    ("code-constraint-without-clause", _del("/hard_constraints/0/provenance/code_ref")),
                    ("provisional-local-data-without-notice", _set("/local_data", {k: v for k, v in f.local_data().items() if k != "notice"}))],
    "DesignIntent": [("fsi-out-of-range", _set("/massing/fsi_target/value", 12)), ("wrong-unit", _set("/massing/height_max/unit", "floors")),
                     ("missing-provenance", _del("/network/organicness/provenance")), ("bad-status", _set("/status", "approved")),
                     ("precedent-without-refs", _set("/blocks/grain/provenance", {"source": "precedent"}))],
    "DesignVariant": [("passed-with-violations", _set("/constraint_report/violations", [{"constraint_id": f.fid("x"), "message": "m", "actual": 3, "limit": 2}])),
                      ("failed-without-violations", _set("/constraint_report/passed", False)),
                      ("score-over-1", _set("/scores/overall", 1.2)), ("zero-floors", _set("/buildings/0/floors", 0)),
                      ("bad-hash", _set("/content_hash", "md5:abc"))],
    "ExportBundle": [("non-compliant-without-label", _set("/compliant", False)), ("no-formats", _set("/formats", [])),
                     ("unknown-format", _set("/formats/0", "skp")), ("negative-size", _set("/files/0/size_bytes", -1)),
                     ("bad-status", _set("/status", "done")), ("provisional-data-without-notice", _set("/provisional_data", True))],
    "Problem": [("unknown-code", _set("/code", "OOPS")), ("empty-message", _set("/message", "")),
                ("missing-retryable", _del("/retryable")), ("extra", _set("/stack", "trace")),
                ("numeric-code", _set("/code", 500))],
}


def main() -> None:
    for obj_type, valids in VALID.items():
        base = OUT / obj_type
        (base / "valid").mkdir(parents=True, exist_ok=True)
        (base / "invalid").mkdir(parents=True, exist_ok=True)
        for name, payload in valids:
            (base / "valid" / f"{name}.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        seed = valids[0][1]
        for name, mutate in INVALID[obj_type]:
            broken = copy.deepcopy(seed)
            mutate(broken)
            (base / "invalid" / f"{name}.json").write_text(json.dumps(broken, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"fixtures written to {OUT}")


if __name__ == "__main__":
    main()
