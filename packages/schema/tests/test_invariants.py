"""UPS v1 contract tests: fixtures + semantic invariants (contract §Invariants 1-8)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from pingala_schema import OBJECT_SCHEMAS, iter_errors
from pingala_schema import factories as f
from pingala_schema import invariants as inv

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FIXTURE_TYPES = sorted(p.name for p in FIXTURES.iterdir() if p.is_dir())


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _cases(kind: str) -> list[tuple[str, Path]]:
    return [(t, p) for t in FIXTURE_TYPES for p in sorted((FIXTURES / t / kind).glob("*.json"))]


@pytest.mark.contract
@pytest.mark.parametrize(("obj_type", "path"), _cases("valid"), ids=lambda v: getattr(v, "stem", v))
def test_valid_fixtures_validate(obj_type: str, path: Path) -> None:
    errors = [e.message for e in iter_errors(obj_type, _load(path))]
    assert errors == []


@pytest.mark.contract
@pytest.mark.parametrize(("obj_type", "path"), _cases("invalid"), ids=lambda v: getattr(v, "stem", v))
def test_invalid_fixtures_rejected(obj_type: str, path: Path) -> None:
    assert list(iter_errors(obj_type, _load(path))), f"{obj_type}/{path.stem} should be rejected"


def test_invariant_8_fixture_counts() -> None:
    for obj_type in FIXTURE_TYPES:
        assert obj_type in OBJECT_SCHEMAS
        assert len(list((FIXTURES / obj_type / "valid").glob("*.json"))) >= 3, obj_type
        assert len(list((FIXTURES / obj_type / "invalid").glob("*.json"))) >= 5, obj_type
    required = {"CitySample", "FormVector", "FeelVector", "SiteContext", "DesignIntent", "DesignVariant", "ExportBundle"}
    assert required <= set(FIXTURE_TYPES)


def test_invariant_1_precedent_weights_sum_to_one() -> None:
    intent = f.design_intent()
    inv.check_provenance_weights(intent)
    intent["massing"]["fsi_target"]["provenance"]["precedent_refs"][0]["weight"] = 0.5
    with pytest.raises(inv.InvariantViolation, match="sum to"):
        inv.check_provenance_weights(intent)


def test_invariant_2_locked_values_survive_edits() -> None:
    before = f.design_intent()
    before["network"]["row_width_by_level"]["arterial"]["locked"] = True
    after = copy.deepcopy(before)
    after["massing"]["height_max"]["value"] = 21  # unlocked change is fine
    inv.check_locks_preserved(before, after)
    after["network"]["row_width_by_level"]["arterial"]["value"] = 30
    with pytest.raises(inv.InvariantViolation, match="locked"):
        inv.check_locks_preserved(before, after)


def test_invariant_3_non_compliant_variant_never_exported_as_compliant() -> None:
    variant = f.design_variant("GS-01", 42)
    bundle = f.export_bundle("GS-01")
    inv.check_export_compliance(variant, bundle)
    variant["constraint_report"] = {"passed": False, "violations": [
        {"constraint_id": f.fid("hc"), "message": "FSI 2.7 exceeds 2.5", "actual": 2.7, "limit": 2.5}]}
    with pytest.raises(inv.InvariantViolation, match="Non-compliant"):
        inv.check_export_compliance(variant, bundle)


def test_rfc0018_explore_design_beyond_its_baseline_is_never_compliant() -> None:
    variant = f.design_variant("GS-01", 42)
    bundle = f.export_bundle("GS-01")
    variant["mode"] = "explore"
    variant["constraint_report"]["baseline"] = {"pack": "dcpr", "status": "within", "items": []}
    inv.check_export_compliance(variant, bundle)  # within the code on the rules checked
    variant["constraint_report"]["baseline"] = {
        "pack": "dcpr",
        "status": "exceeds",
        "items": [
            {"constraint_id": f.fid("hc"), "message": "FSI 3.1", "actual": 3.1, "limit": 2.4, "delta": 0.7}
        ],
    }
    assert not list(iter_errors("DesignVariant", {**variant, "content_hash": variant["content_hash"]}))
    with pytest.raises(inv.InvariantViolation, match="baseline"):
        inv.check_export_compliance(variant, bundle)
    variant["mode"] = "comply"  # a Comply design is judged on its own report only
    inv.check_export_compliance(variant, bundle)


def test_rfc0002_provisional_data_needs_export_notice() -> None:
    variant = f.design_variant("GS-01", 42)
    bundle = f.export_bundle("GS-01")
    inv.check_export_data_notice(variant, bundle)  # no local data used: nothing to say
    variant["version_stamp"]["data_versions"] = f.local_data()["cells"]
    assert not list(iter_errors("DesignVariant", variant))
    with pytest.raises(inv.InvariantViolation, match="no data notice"):
        inv.check_export_data_notice(variant, bundle)
    bundle.update(provisional_data=True, data_notice=f.PROVISIONAL_NOTICE)
    assert not list(iter_errors("ExportBundle", bundle))
    inv.check_export_data_notice(variant, bundle)
    del bundle["data_notice"]
    assert list(iter_errors("ExportBundle", bundle)), "schema requires the notice"


def test_rfc0002_local_data_notice_required_unless_verified() -> None:
    site = f.site_context("GS-03", "confirmed")
    site["local_data"] = f.local_data("verified")
    assert not list(iter_errors("SiteContext", site))
    site["local_data"] = {k: v for k, v in f.local_data("unavailable").items() if k != "notice"}
    assert list(iter_errors("SiteContext", site))
    site["local_data"]["notice"] = "We couldn't get local data for this place."
    assert not list(iter_errors("SiteContext", site))
    site["local_data"]["cells"][0]["version_id"] = "provisional:not-a-ulid"
    assert list(iter_errors("SiteContext", site))


def test_invariant_4_same_seed_same_hash_different_seed_different_hash() -> None:
    a, b, c = f.design_variant("GS-01", 42), f.design_variant("GS-01", 42), f.design_variant("GS-01", 43)
    assert a["content_hash"] == b["content_hash"]
    assert a["content_hash"] != c["content_hash"]
    inv.check_content_hash(a)
    a["buildings"][0]["height_m"] += 1
    with pytest.raises(inv.InvariantViolation):
        inv.check_content_hash(a)


def test_invariant_5_geometry_valid_and_inside_site() -> None:
    site, variant = f.site_context(), f.design_variant()
    inv.check_variant_geometry(variant, site)
    ring = variant["buildings"][0]["footprint"]["coordinates"][0]
    for pt in ring:
        pt[0] -= 1000
    with pytest.raises(inv.InvariantViolation, match="outside"):
        inv.check_variant_geometry(variant, site)


def test_invariants_6_and_7_enforced_by_schema() -> None:
    variant = f.design_variant()
    variant["scores"]["walkability"] = 1.01
    assert list(iter_errors("DesignVariant", variant))
    sample = f.city_sample()
    del sample["datasets"][0]["acquired_at"]
    assert list(iter_errors("CitySample", sample))


def test_full_fixture_chain_passes_all_invariants() -> None:
    inv.check_all(f.design_variant(), f.site_context(), f.design_intent())


# --------------------------------------------------------------------------------- UPS 1.3.0


def test_rfc0003_intent_reading_matches_brief_and_model() -> None:
    intent = f.intent_with_brief_reading()
    assert not list(iter_errors("DesignIntent", intent))
    inv.check_intent_brief_reading(intent)
    inv.check_intent_brief_reading(f.design_intent())  # no reading: nothing to check
    other = copy.deepcopy(intent)
    other["version_stamp"]["intent_model"] = f.RULES_READER
    with pytest.raises(inv.InvariantViolation, match="differs from intent_model"):
        inv.check_intent_brief_reading(other)
    other = copy.deepcopy(intent)
    other["brief_reading"]["brief_id"] = f.fid("brief:elsewhere")
    with pytest.raises(inv.InvariantViolation, match="another brief"):
        inv.check_intent_brief_reading(other)


def test_rfc0003_restricted_brief_keeps_no_free_text() -> None:
    restricted = f.brief("GS-03", "restricted")
    assert "notes" not in restricted["reading"]["signals"]
    inv.check_brief(restricted)
    inv.check_brief(f.brief())
    leaked = copy.deepcopy(restricted)
    leaked["reading"]["signals"]["notes"] = ["The client wants to keep the old mill."]
    assert list(iter_errors("Brief", leaked)), "schema rejects notes on a restricted reading"
    with pytest.raises(inv.InvariantViolation, match="free-text"):
        inv.check_brief(leaked)
    mismatch = copy.deepcopy(restricted)
    mismatch["reading"]["confidentiality"] = "standard"
    with pytest.raises(inv.InvariantViolation, match="restricted but its reading"):
        inv.check_brief(mismatch)


def test_rfc0003_brief_signals_use_omission_not_null() -> None:
    signals = f.brief_signals()
    assert not list(iter_errors("BriefSignals", signals))
    assert not list(iter_errors("BriefSignals", {}))  # the brief said nothing
    assert list(iter_errors("BriefSignals", {**signals, "car_access": None}))
    assert not list(iter_errors("BriefSignals", {**signals, "style_keywords": ["brutalist-ish"]})), "free text"


def test_rfc0004_search_result_rules() -> None:
    result = f.precedent_search_result(("text", "feel"))
    inv.check_search_result(result)
    stray = copy.deepcopy(result)
    stray["matches"][0]["components"]["form"] = 0.5
    with pytest.raises(inv.InvariantViolation, match="not queried"):
        inv.check_search_result(stray)
    unasked = copy.deepcopy(result)
    unasked["matches"][0]["metrics"] = [f.metric_value()]
    with pytest.raises(inv.InvariantViolation, match="include"):
        inv.check_search_result(unasked)
    inv.check_search_result(f.precedent_search_result(("text",), include_metrics=True))
    orphan = f.precedent_match()
    orphan["headline"]["analysis_versions"].pop("form.height.mean")
    with pytest.raises(inv.InvariantViolation, match="analysis version"):
        inv.check_precedent_headline(orphan)


def test_rfc0004_blend_weights_and_source() -> None:
    blend = f.blend_result()
    inv.check_blend(blend)
    heavy = f.blend_result({"sample:siena": 0.7, "sample:pune-kasba": 0.7})
    assert not list(iter_errors("BlendResult", heavy)), "JSON Schema cannot sum weights"
    with pytest.raises(inv.InvariantViolation, match="sum to"):
        inv.check_blend(heavy)
    blend["provenance"] = f.prov_default()
    with pytest.raises(inv.InvariantViolation, match="precedent"):
        inv.check_blend(blend)


def test_rfc0004_search_and_blend_results_can_be_enveloped() -> None:
    from pingala_schema import make_envelope
    from pingala_schema.envelope import open_envelope

    for obj_type, payload in (("PrecedentSearchResult", f.precedent_search_result()),
                              ("BlendResult", f.blend_result()), ("Brief", f.brief())):
        env = make_envelope(obj_type, payload)
        assert env["schema_version"] == "1.12.0"
        assert open_envelope(env, obj_type) == payload


def test_rfc0005_layer_manifest_cites_known_datasets() -> None:
    sample = f.city_sample_with_layers()
    inv.check_layer_datasets(sample)
    inv.check_layer_datasets(f.city_sample())
    sample["layers"]["dataset_ids"].append(f.fid("dataset:elsewhere"))
    assert not list(iter_errors("CitySample", sample))
    with pytest.raises(inv.InvariantViolation, match="not in datasets"):
        inv.check_layer_datasets(sample)


@pytest.mark.parametrize("uri", [
    "file:///C:/Users/someone/ULM_P1/data/raw/osm/x.json", "C:/Users/someone/x.json", "/home/someone/x.json",
    "store:///C:/Users/someone/x.json", "store://C:/Users/someone/x.json", "https://example.org/x.json", "",
])
def test_rfc0005_storage_uri_rejects_local_paths(uri: str) -> None:
    record = f.dataset_record("siena")
    record["storage_uri"] = uri
    assert list(iter_errors("DatasetRecord", record))


@pytest.mark.parametrize("uri", [
    "s3://pingala/raw/siena/streets.parquet", "store://raw/osm/siena/streets.json", "seed://library/siena/osm/streets",
])
def test_rfc0005_storage_uri_accepts_object_store(uri: str) -> None:
    record = f.dataset_record("siena")
    record["storage_uri"] = uri
    assert not list(iter_errors("DatasetRecord", record))


def test_rfc0005_synthetic_feel_confidence_is_not_a_schema_rule() -> None:
    """Owner decision: the 0.3 cap is enforced by the knowledge service, not by UPS."""
    feel = f.synthetic_feel_vector()
    feel["confidence"] = 0.9
    assert not list(iter_errors("FeelVector", feel))


def test_rfc0006_code_violation_cites_clause_from_site_pack() -> None:
    site = f.site_with_design_rules()
    variant = f.failed_variant([f.violation()])
    ids = {hc["id"] for hc in site["hard_constraints"]}
    assert variant["constraint_report"]["violations"][0]["constraint_id"] in ids, "a real HardConstraint id"
    inv.check_violation_sources(variant, site)
    no_ref = copy.deepcopy(variant)
    del no_ref["constraint_report"]["violations"][0]["code_ref"]
    assert not list(iter_errors("DesignVariant", no_ref))
    with pytest.raises(inv.InvariantViolation, match="without code_ref"):
        inv.check_violation_sources(no_ref)
    other_pack = copy.deepcopy(variant)
    other_pack["constraint_report"]["violations"][0]["code_ref"]["pack"] = "dcpr"
    with pytest.raises(inv.InvariantViolation, match="not the site's"):
        inv.check_violation_sources(other_pack, site)
    inv.check_violation_sources(f.failed_variant([{**f.violation("fsi_max", "user")}]), site)


def test_rfc0007_podium_pair_is_valid_geometry() -> None:
    variant = f.podium_variant()
    assert not list(iter_errors("DesignVariant", variant))
    inv.check_content_hash(variant)
    inv.check_variant_geometry(variant, f.site_context())
    tower, podium = variant["buildings"][0], variant["buildings"][-1]
    assert podium["structure"] == "podium" and podium["use"] == "parking"
    assert tower["height_m"] == pytest.approx(tower["floors"] * 3.2 + tower["base_m"])


def test_factory_variant_compliance_is_honest() -> None:
    """Regression: the fixture variant once reported passed=True above the site's FSI limit."""
    site = f.site_context()
    limit = next(hc["value"] for hc in site["hard_constraints"] if hc["kind"] == "fsi_max")
    for seed in (1, 7, 42):
        v = f.design_variant("GS-01", seed)
        assert v["constraint_report"]["passed"] == (v["metrics"]["fsi_achieved"] <= limit)
