"""Regenerate canonical UPS fixtures: >=3 valid and >=5 invalid per object type.

Usage: uv run python packages/schema/scripts/make_fixtures.py
"""

from __future__ import annotations

import copy
import itertools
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

# ------------------------------------------------------------------------------ UPS 1.3.0 (RFC-0003..0008)

_OPTION_PARAMS = {"/blocks/size_max": 3600.0, "/massing/height_mean": 18.5}
_USER_FSI = {**f.violation("fsi_max", "user"), "message": "FSI 2.7 is above your limit of 2.5.",
             "actual": 2.7, "limit": 2.5, "unit": "ratio", "outcome": "above_max", "element_ids": []}
_NO_CASE = {**f.violation("road_width_min"), "outcome": "no_matching_case", "actual": 34.0, "limit": 32.0,
            "message": "Reg. 19 Table 6 has no case for buildings above 32 m on this road."}
_LOCAL_PATH = "file:///C:/Users/someone/ULM_P1/data/raw/osm/siena/streets.json"

VALID["CitySample"] += [("with-layers-and-source-versions", f.city_sample_with_layers("pune-kasba"))]
VALID["FormVector"] += [("analysed-with-analysis-versions", f.analysed_form_vector())]
VALID["FeelVector"] += [("synthetic-seed-origin", f.synthetic_feel_vector())]
VALID["SiteContext"] += [("design-dependent-rules", f.site_with_design_rules("GS-05"))]
# UPS 1.4.0 (RFC-0012): surrounding context streets and features
_USER_STREET = {**f.context_streets()[2], "source": "user", "width_estimated": False}
VALID["SiteContext"] += [
    ("with-context-streets", f.site_with_context_streets("GS-06", "confirmed")),
    ("with-context-streets-and-features", f.site_with_context_streets("GS-07", features=True)),
    ("user-drawn-context-street", {**f.site_context("GS-08", "confirmed"),
                                   "context": {**f.site_context("GS-08")["context"], "streets": [_USER_STREET]}}),
]
VALID["DesignIntent"] += [("with-brief-reading-gemini", f.intent_with_brief_reading("GS-01")),
                          ("with-brief-reading-rules-only", f.intent_with_brief_reading("GS-02", f.RULES_READER)),
                          ("typology-off-and-code-conflict", f.intent_with_rfc_1_3_fields()),
                          # RFC-0014: data provenance
                          ("with-data-provenance", f.intent_with_data_provenance()),
                          ("data-provenance-global-only", f.intent_with_data_provenance("GS-01", level="global")),
                          ("code-cap-keeps-data-ref", f.intent_with_data_provenance("GS-02", capped_only=True))]
VALID["DesignVariant"] += [
    ("code-violation", f.failed_variant([f.violation()])),
    ("user-limit-violation", f.failed_variant([_USER_FSI])),
    ("no-matching-case", f.failed_variant([_NO_CASE])),
    ("tower-on-podium", f.podium_variant()),
    ("option-7", {**f.design_variant("GS-01", 7), "option": f.design_option(params=_OPTION_PARAMS),
                  "scores": {**f.design_variant("GS-01", 7)["scores"], "open_space": 0.62}}),
    ("option-as-briefed", {**f.design_variant("GS-01", 42), "option": {**f.design_option("As briefed", 0), "front": 2}}),
]
VALID["Brief"] = [
    ("with-reading", f.brief("GS-01")),
    ("minimal", {k: v for k, v in f.brief("GS-02", with_reading=False).items()
                 if k in ("id", "project_id", "text", "language")}),
    ("restricted", f.brief("GS-03", "restricted")),
    ("reserved-reference-image", {**f.brief("GS-04", with_reading=False), "reference_images": [
        {"uri": "s3://pingala/uploads/GS-04/reference-1.jpg", "caption": "Street in Siena", "licence": "client-supplied"}]}),
]
VALID["BriefReading"] = [("gemini-and-rules", f.brief_reading()), ("rules-only", f.brief_reading("GS-02", f.RULES_READER)),
                         ("restricted", f.brief_reading("GS-03", confidentiality="restricted")),
                         # RFC-0011: local Claude Code CLI reader (constitution 2.1.0 VIII)
                         ("claude-code-and-rules", f.brief_reading("GS-04", f.CLAUDE_CODE_READER))]
VALID["PrecedentMatch"] = [
    ("text-only", f.precedent_match()),
    ("all-modalities-with-metrics", f.precedent_match("pune-kasba", ("text", "feel", "form"), 0.77, True)),
    ("analysed-feel", f.precedent_match("kyoto-machiya", ("form",), 0.58, feel_origin="analysed")),
]
VALID["PrecedentSearchResult"] = [
    ("text", f.precedent_search_result()),
    ("all-modalities-with-metrics", f.precedent_search_result(("text", "feel", "form"), True)),
    ("no-matches", {**f.precedent_search_result(("feel",)), "matches": []}),
]
VALID["BlendResult"] = [
    ("two-samples", f.blend_result()),
    ("three-samples", f.blend_result({"sample:siena": 0.5, "sample:pune-kasba": 0.3, "sample:kyoto-machiya": 0.2})),
    ("analysed-only", {**f.blend_result({"sample:pune-kasba": 1.0}),
                       "vector_origins": {"form": ["analysed"], "feel": ["analysed"]}}),
]

# UPS 1.5.0 (RFC-0013): block typologies, buildable area, spacing floor
VALID["DesignIntent"] += [
    ("with-block-typology", f.intent_with_typology("GS-03")),
    ("with-typology-mix", f.intent_with_typology("GS-04", "auto", mix=True)),
    ("typology-off", f.intent_with_typology("GS-05", "off")),
]
VALID["DesignVariant"] += [
    ("with-typologies-and-buildable-metrics", f.typology_variant()),
    ("spacing-floor-warning", {**f.typology_variant("GS-02", 7), "constraint_report": {
        "passed": False, "violations": [f.spacing_violation()]}}),
]

# UPS 1.7.0 (RFC-0015): unchecked rules are not violations; where the zone came from
_UNCHECKED = {"constraint_id": f.fid("constraint:unchecked:zone"), "rule_count": 5, "needs": ["zone"],
              "message": "5 DCPR rules could not be checked because the site's 'zone' is not set.",
              "kind": "setback_side", "source": "code",
              "code_ref": {"pack": "dcpr", "clause": "Reg. 41(2)(i)(a), Table A", "rule_id": "dcpr.41.2.table_a.side_open_space"},
              "review_status": "needs_expert_review"}
_ZONE_DATA = {"source": "data", "note": "Residential: 71% of the mapped land use within 300 m (OpenStreetMap).",
              "shares": {"residential": 0.71, "commercial": 0.29}, "datasets": ["osm_overpass"]}
VALID["DesignVariant"] += [
    ("passed-with-unchecked-rules", {**f.design_variant("GS-01", 1), "constraint_report": {
        "passed": True, "violations": [], "unchecked": [_UNCHECKED]}}),
    ("with-plots-merged", {**f.typology_variant("GS-03", 1), "metrics": {**f.typology_variant("GS-03", 1)["metrics"],
        "buildable": {**f.buildable_metrics(), "plots_merged": 4}}}),
]
_GS09 = f.site_context("GS-09")
VALID["SiteContext"] += [
    ("zone-from-land-use-data", {**_GS09, "code_pack": {**_GS09["code_pack"], "zone": "residential", "zone_basis": _ZONE_DATA}}),
    ("zone-from-brief", {**_GS09, "code_pack": {**_GS09["code_pack"], "zone": "commercial", "zone_basis": {
        "source": "brief", "note": "No land-use data here: the brief's uses (commercial) set the zone."}}}),
]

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


INVALID["CitySample"] += [
    ("local-storage-path", _set("/datasets/0/storage_uri", _LOCAL_PATH)),
    ("source-version-too-long", _set("/datasets/0/source_version", "osm@" + "x" * 200)),
    ("layers-without-checksum", _set("/layers", {k: v for k, v in f.layer_manifest().items() if k != "checksum"})),
    ("layers-bad-format", _set("/layers", {**f.layer_manifest(), "format": "geojson"})),
    ("layers-local-path", _set("/layers", {**f.layer_manifest(), "uri": "C:/Users/someone/layers.json"})),
]
INVALID["FormVector"] += [
    ("unknown-origin", _set("/origin", "perceived")),
    ("analysis-version-not-semver", _set("/version_stamp/analysis_versions", {"form.block.mean_area": "latest"})),
    ("analysis-versions-bad-id", _set("/version_stamp/analysis_versions", {"BlockArea": "0.1.0"})),
]
INVALID["FeelVector"] += [("unknown-origin", _set("/origin", "measured"))]
INVALID["SiteContext"] += [
    ("unknown-review-status", _set("/hard_constraints/0/review_status", "approved")),
    ("depends-on-design-not-boolean", _set("/hard_constraints/0/depends_on_design", "yes")),
    # RFC-0012
    ("context-street-without-source",
     _set("/context/streets", [{k: v for k, v in f.context_streets()[0].items() if k != "source"}])),
    ("context-street-unknown-class", _set("/context/streets", [{**f.context_streets()[0], "class": "motorway"}])),
    ("context-street-zero-width", _set("/context/streets", [{**f.context_streets()[0], "width_m": 0}])),
    ("context-street-polygon",
     _set("/context/streets", [{**f.context_streets()[0], "geometry": f.context_features()[0]["geometry"]}])),
    ("context-feature-unknown-kind", _set("/context/features", [{**f.context_features()[0], "kind": "canal"}])),
    ("context-street-bad-source", _set("/context/streets", [{**f.context_streets()[0], "source": "OSM Overpass!"}])),
]
INVALID["DesignIntent"] += [
    ("plot-amalgamation-always", _set("/massing/plot_amalgamation", f.pe("always"))),
    ("conflict-unknown-rule-kind", _set("/conflicts/0/rule_kind", "setback")),
    ("conflict-code-ref-without-clause", _set("/conflicts/0/code_ref", {"pack": "dcpr"})),
    ("brief-reading-bad-reader", _set("/brief_reading", {**f.brief_reading(), "reader": "gpt-4"})),
    ("kernel-options-unknown", _set("/version_stamp/kernel_options", {"towers": True})),
    # RFC-0014
    ("data-without-data-ref", _set("/massing/height_mean/provenance", {"source": "data", "note": "measured"})),
    ("data-ref-unknown-level", _set("/massing/height_mean/provenance",
                                    {**f.prov_data(), "data_ref": {**f.prov_data()["data_ref"], "level": "city"}})),
    ("data-ref-no-datasets", _set("/massing/height_mean/provenance",
                                  {**f.prov_data(), "data_ref": {**f.prov_data()["data_ref"], "datasets": []}})),
    ("data-ref-negative-n", _set("/massing/height_mean/provenance",
                                 {**f.prov_data(), "data_ref": {**f.prov_data()["data_ref"], "n": -1}})),
    ("data-ref-unknown-dataset-kind", _set("/massing/height_mean/provenance", {**f.prov_data(), "data_ref": {
        **f.prov_data()["data_ref"], "datasets": [{"kind": "survey", "id": "x"}]}})),
    ("data-ref-bad-dataset-id", _set("/massing/height_mean/provenance", {**f.prov_data(), "data_ref": {
        **f.prov_data()["data_ref"], "datasets": [{"kind": "library", "id": "D:/pingala-data/x"}]}})),
]


def _violations(**changes: Any) -> Callable[[dict[str, Any]], None]:
    return _set("/constraint_report", {"passed": False, "violations": [{**f.violation(), **changes}]})


INVALID["DesignVariant"] += [
    ("unknown-violation-kind", _violations(kind="setback")),
    ("unknown-outcome", _violations(outcome="unmatched")),
    ("code-ref-without-clause", _violations(code_ref={"pack": "udcpr", "rule_id": "udcpr.41.table_a.side"})),
    ("code-ref-bad-rule-id", _violations(code_ref={"pack": "udcpr", "clause": "Reg. 41", "rule_id": "Table A"})),
    ("unknown-review-status", _violations(review_status="approved")),
    ("negative-base-m", _set("/buildings/0/base_m", -1)),
    ("structure-tower", _set("/buildings/0/structure", "tower")),
    ("podium-not-parking", _set("/buildings/0/structure", "podium")),
    ("negative-fsi-exempt-area", _set("/metrics/fsi_exempt_area_m2", -5)),
    ("negative-fsi-permissible", _set("/metrics/fsi_permissible", -0.1)),
    ("open-space-score-over-1", _set("/scores/open_space", 1.2)),
    ("option-genome-over-1", _set("/option", {**f.design_option(params=_OPTION_PARAMS), "genome": {"block": 1.4}})),
    ("option-params-outside-group", _set("/option", {**f.design_option(params=_OPTION_PARAMS), "params": {"/seed/value": 3.0}})),
    ("option-negative-index", _set("/option", {**f.design_option(), "index": -1})),
    ("option-front-null", _set("/option", {**f.design_option(), "front": None})),
    # RFC-0013
    ("unknown-block-typology", _set("/buildings/0/typology", "skyscraper")),
    ("buildable-without-breathability",
     _set("/metrics/buildable", {k: v for k, v in f.buildable_metrics().items() if k != "breathability"})),
    ("breathability-over-1", _set("/scores/breathability", 1.3)),
    ("negative-spacing-violations", _set("/metrics/buildable", {**f.buildable_metrics(), "spacing_violations": -1})),
    ("unknown-violation-source", _violations(source="pingala")),
]
INVALID["DesignIntent"] += [
    ("unknown-typology-preference", _set("/blocks/typology", f.pe("skyscrapers"))),
    ("typology-mix-weight-over-1", _set("/blocks/typology_mix", {
        "weights": [{"typology": "slab", "weight": 1.5}], "provenance": f.prov_default()})),
    ("typology-mix-empty", _set("/blocks/typology_mix", {"weights": [], "provenance": f.prov_default()})),
    ("typology-mix-unknown-typology", _set("/blocks/typology_mix", {
        "weights": [{"typology": "pagoda", "weight": 0.5}], "provenance": f.prov_default()})),
]
INVALID["Brief"] = [
    ("empty-text", _set("/text", "")),
    ("bad-language", _set("/language", "English")),
    ("unknown-confidentiality", _set("/confidentiality", "secret")),
    ("reference-image-local-path", _set("/reference_images", [{"uri": _LOCAL_PATH}])),
    ("null-signal-value", _set("/reading/signals/density", None)),
    ("restricted-reading-with-notes", _set("/reading/confidentiality", "restricted")),
]
INVALID["BriefReading"] = [
    ("bad-reader", _set("/reader", "gpt-4+rules")),
    ("storeys-zero", _set("/signals/storeys_max", 0)),
    ("unknown-car-access", _set("/signals/car_access", "some")),
    ("null-signal-value", _set("/signals/height", None)),
    ("restricted-with-notes", _set("/confidentiality", "restricted")),
    ("missing-signals", _del("/signals")),
]
INVALID["PrecedentMatch"] = [
    ("similarity-over-1", _set("/similarity", 1.2)),
    ("missing-headline", _del("/headline")),
    ("headline-over-4-metrics", _set("/headline/metrics", [f.headline_metric(f"form.m{i}", "m", 1, "m") for i in range(5)])),
    ("headline-without-analysis-versions", _del("/headline/analysis_versions")),
    ("unknown-vector-origin", _set("/vector_origins/feel", "perceived")),
    ("unknown-component", _set("/components/image", 0.4)),
]
INVALID["PrecedentSearchResult"] = [
    ("no-modalities", _set("/modalities", [])),
    ("unknown-modality", _set("/modalities", ["image"])),
    ("invalid-match", _set("/matches/0/similarity", 2)),
    ("unknown-include", _set("/include", ["geometry"])),
    ("carries-brief-text", _set("/query", f.BRIEF_TEXT)),
]
INVALID["BlendResult"] = [
    ("feel-missing-key", _del("/feel/scores/safety")),
    ("no-provenance", _del("/provenance")),
    ("unknown-origin", _set("/vector_origins/feel", ["perceived"])),
    ("empty-features", _set("/form/features", [])),
    ("invented-subject-id", _set("/form/subject_id", f.fid("blend"))),
]


INVALID["DesignVariant"] += [
    # RFC-0015
    ("unchecked-without-needs", _set("/constraint_report/unchecked", [{k: v for k, v in _UNCHECKED.items() if k != "needs"}])),
    ("unchecked-empty-message", _set("/constraint_report/unchecked", [{**_UNCHECKED, "message": ""}])),
    ("negative-plots-merged", _set("/metrics/buildable", {**f.buildable_metrics(), "plots_merged": -1})),
]
INVALID["SiteContext"] += [
    ("zone-basis-unknown-source", _set("/code_pack/zone_basis", {**_ZONE_DATA, "source": "guess"})),
    ("zone-basis-without-note", _set("/code_pack/zone_basis", {"source": "data"})),
]

# UPS 1.8.0 (RFC-0016): uses per building, park catchment, water open space
def _use_share(value: float, n: int = 1096) -> dict[str, Any]:
    return {"value": value, "unit": "share", "locked": False, "provenance": {
        "source": "data", "note": "Active ground floors: share in the precedents (mapped shops and building uses).",
        "data_ref": {"level": "global", "statistic": "share", "n": n, "median": value, "q25": value, "q75": value,
                     "datasets": [{"kind": "use_stats", "id": "use_stats:global"}]}}}


_USES = {"shares": {"residential": _use_share(0.67, 3), "commercial": _use_share(0.05, 3), "civic": _use_share(0.28, 3)},
         "active_frontage": {"collector": _use_share(0.52, 73), "pedestrian": _use_share(0.61, 846)},
         "corner_active": _use_share(0.58)}
_CATCHMENT = {"value": 300, "unit": "m", "locked": False, "provenance": {
    "source": "data", "note": "Park catchment: median of the methods dataset's set-cover radii.",
    "data_ref": {"level": "global", "statistic": "median", "n": 2, "median": 300, "q25": 250, "q75": 325,
                 "datasets": [{"kind": "methods", "id": "methods:os.grid-setcover"}]}}}
_GS10 = f.design_intent("GS-10")
VALID["DesignIntent"] += [
    ("with-uses-and-catchment", {**_GS10, "uses": _USES, "open_space": {**_GS10["open_space"], "catchment_m": _CATCHMENT}}),
    ("uses-shares-only", {**_GS10, "uses": {"shares": {"residential": _use_share(1.0, 2)}}}),
]
_WATER_VARIANT = f.design_variant("GS-01", 1)
VALID["DesignVariant"] += [
    ("with-water-open-space", {**_WATER_VARIANT, "open_spaces": [*_WATER_VARIANT["open_spaces"], {
        "id": "os-water-000", "kind": "water", "geometry": _WATER_VARIANT["open_spaces"][0]["geometry"]}]}),
]
INVALID["DesignIntent"] += [
    ("uses-without-residential", _set("/uses", {"shares": {"commercial": _use_share(0.1)}})),
    ("uses-share-over-1", _set("/uses", {"shares": {"residential": _use_share(1.2)}})),
    ("uses-unknown-class", _set("/uses", {"shares": {"residential": _use_share(0.9)}, "active_frontage": {"highway": _use_share(0.5)}})),
    ("catchment-too-small", _set("/open_space/catchment_m", {**_CATCHMENT, "value": 10})),
    ("data-ref-unknown-kind-2", _set("/open_space/catchment_m", {**_CATCHMENT, "provenance": {**_CATCHMENT["provenance"], "data_ref": {
        **_CATCHMENT["provenance"]["data_ref"], "datasets": [{"kind": "survey", "id": "x"}]}}})),
]
INVALID["DesignVariant"] += [
    ("unknown-open-space-kind", _set("/open_spaces/0/kind", "lake")),
]


# UPS 1.10.0 (RFC-0019): massing previews of the same built-up area; park context features
def _scaled(ring: list[list[float]], k: float) -> list[list[float]]:
    cx = sum(x for x, _ in ring[:-1]) / (len(ring) - 1)
    cy = sum(y for _, y in ring[:-1]) / (len(ring) - 1)
    return [[round(cx + (x - cx) * k, 3), round(cy + (y - cy) * k, 3)] for x, y in ring]


def _area(ring: list[list[float]]) -> float:
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in itertools.pairwise(ring))) / 2


def _preview(v: dict, mode: str) -> dict:
    out, built, cover, heights, floors = [], 0.0, 0.0, [], []
    for b in v["buildings"]:
        ring = b["footprint"]["coordinates"][0]
        n = b["floors"] * 2 if mode == "max_height" else max(1, b["floors"] - 1)
        k = (b["floors"] / n) ** 0.5
        new = _scaled(ring, k)
        a = _area(new)
        built += a * n
        cover += a
        heights.append(round(n * 3.2, 3))
        floors.append(n)
        out.append({"id": b["id"], "parcel_id": b["parcel_id"], "footprint": {"type": "Polygon", "coordinates": [new]},
                    "height_m": round(n * 3.2, 3), "floors": n})
    site = f.SITE_W * f.SITE_H
    return {"metrics": _metrics(built, cover, heights, floors, site, len(out)), "buildings": out}


def _metrics(built: float, cover: float, heights: list, floors: list, site: float, n: int) -> dict:
    heights, floors = sorted(heights), sorted(floors)
    return {"fsi": round(built / site, 3), "built_area_m2": round(built, 1), "goal_built_area_m2": round(built, 1),
            "shortfall_m2": 0.0, "buildings": n, "coverage": round(cover / site, 3), "spacing_violations": 0,
            "height_min_m": heights[0], "height_max_m": heights[-1], "height_median_m": heights[len(heights) // 2],
            "floors_min": floors[0], "floors_max": floors[-1]}


_PREVIEW_VARIANT = f.design_variant("GS-01", 1)
_PB = [(_area(b["footprint"]["coordinates"][0]), b) for b in _PREVIEW_VARIANT["buildings"]]
_PREVIEW_VARIANT = {**_PREVIEW_VARIANT, "previews": {
    "as_designed": _metrics(sum(a * b["floors"] for a, b in _PB), sum(a for a, _ in _PB),
                            [b["height_m"] for _, b in _PB], [b["floors"] for _, b in _PB], f.SITE_W * f.SITE_H, len(_PB)),
    "max_height": _preview(_PREVIEW_VARIANT, "max_height"),
    "max_footprint": _preview(_PREVIEW_VARIANT, "max_footprint"),
}}
VALID["DesignVariant"] += [("with-massing-previews", _PREVIEW_VARIANT)]
INVALID["DesignVariant"] += [
    ("previews-missing-max-height", _set("/previews", {"as_designed": _PREVIEW_VARIANT["previews"]["as_designed"],
                                                       "max_footprint": _PREVIEW_VARIANT["previews"]["max_footprint"]})),
    ("preview-building-without-floors", _set("/previews", {**_PREVIEW_VARIANT["previews"], "max_height": {
        "metrics": _PREVIEW_VARIANT["previews"]["max_height"]["metrics"],
        "buildings": [{k: v for k, v in _PREVIEW_VARIANT["previews"]["max_height"]["buildings"][0].items() if k != "floors"}]}})),
]


def main() -> None:
    for obj_type, valids in VALID.items():
        base = OUT / obj_type
        (base / "valid").mkdir(parents=True, exist_ok=True)
        (base / "invalid").mkdir(parents=True, exist_ok=True)
        for name, payload in valids:
            (base / "valid" / f"{name}.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                                                         encoding="utf-8", newline="\n")
        seed = valids[0][1]
        for name, mutate in INVALID[obj_type]:
            broken = copy.deepcopy(seed)
            mutate(broken)
            (base / "invalid" / f"{name}.json").write_text(json.dumps(broken, indent=2, ensure_ascii=False) + "\n",
                                                           encoding="utf-8", newline="\n")
    print(f"fixtures written to {OUT}")


if __name__ == "__main__":
    main()
