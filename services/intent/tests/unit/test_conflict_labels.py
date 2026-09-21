"""RFC-0006 on brief-vs-limit conflicts: rule kind and clause; design-dependent rules skipped."""

from __future__ import annotations

from typing import Any

from pingala_codepacks import evaluate
from pingala_intent import app
from pingala_intent.app import retrieve
from pingala_intent.builder import Builder
from pingala_intent.conflicts import apply_limits, collect_limits
from pingala_intent.signals import read_brief_rules
from pingala_schema import iter_errors
from pingala_schema.factories import fid

SITE_INPUTS = {
    "area_type": "suburbs",
    "zone": "residential",
    "road_width_m": 9,
    "plot_area_m2": 12000,
    "plot_width_m": 90,
    "plot_depth_m": 120,
}


def _intent(brief: str, site: dict[str, Any]) -> dict[str, Any]:
    signals = read_brief_rules(brief)
    intent = Builder(retrieve(app.knowledge_store(), brief, signals), signals, None).build(
        project_id=fid("p"), brief_id=fid("b"), site_context_id=fid("s"), model_id="rules:test"
    )
    apply_limits(intent, collect_limits(site, None, fid("u")))
    assert [e.message for e in iter_errors("DesignIntent", intent)] == []
    return intent


def _site() -> dict[str, Any]:
    ev = evaluate("dcpr", SITE_INPUTS, subject_id="S1")
    return {"hard_constraints": [*ev.hard_constraints, *ev.design_constraints]}


def test_code_conflict_names_rule_kind_and_clause() -> None:
    intent = _intent("a very dense tall district with FSI 4", _site())
    conflict = next(c for c in intent["conflicts"] if "/massing/fsi_target" in c["affected_params"])
    assert conflict["kind"] == "brief_vs_code" and conflict["rule_kind"] == "fsi_max"
    assert conflict["code_ref"] == {
        "pack": "dcpr",
        "clause": "Reg. 30(A), Table 12, column 7",
        "rule_id": "dcpr.30.table12.permissible_fsi",
    }


def test_design_dependent_rules_do_not_become_site_wide_limits() -> None:
    """The 32 m podium height and Table A open spaces apply per building, not to the brief."""
    site = _site()
    assert any(h.get("depends_on_design") for h in site["hard_constraints"])
    kinds = {lim.kind for lim in collect_limits(site, None, fid("u"))}
    assert "height_max" not in kinds and "setback_side" not in kinds
    intent = _intent("tall towers of 40 storeys", site)
    assert intent["massing"]["height_max"]["value"] > 32
    assert not [c for c in intent["conflicts"] if c.get("rule_kind") == "height_max"]


def test_envelope_height_cap_is_a_site_conflict() -> None:
    cap = {
        "id": fid("hc:S1:height_max:envelope"),
        "kind": "height_max",
        "value": 20.0,
        "unit": "m",
        "applies_to": {"scope": "site"},
        "provenance": {"source": "default", "note": "Height cap of the buildable envelope"},
    }
    intent = _intent("tall towers of 40 storeys", {"hard_constraints": [cap]})
    conflict = next(c for c in intent["conflicts"] if c.get("rule_kind") == "height_max")
    assert conflict["kind"] == "brief_vs_site" and "code_ref" not in conflict
    assert "the site's height cap" in conflict["message"]
    assert conflict["constraint_ref"] == cap["id"]
