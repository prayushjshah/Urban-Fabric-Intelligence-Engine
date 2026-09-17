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


def test_factory_variant_compliance_is_honest() -> None:
    """Regression: the fixture variant once reported passed=True above the site's FSI limit."""
    site = f.site_context()
    limit = next(hc["value"] for hc in site["hard_constraints"] if hc["kind"] == "fsi_max")
    for seed in (1, 7, 42):
        v = f.design_variant("GS-01", seed)
        assert v["constraint_report"]["passed"] == (v["metrics"]["fsi_achieved"] <= limit)
