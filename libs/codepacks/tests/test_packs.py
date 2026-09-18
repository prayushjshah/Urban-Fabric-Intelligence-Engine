"""Code pack integrity: schema validity, citations found in the source, evaluator behaviour."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
import yaml
from pingala_codepacks import evaluate, load_pack, pack_inputs, packs
from pingala_codepacks.evaluator import base_case_value, manifest
from pingala_schema import is_valid
from pingala_schema.factories import fid

REPO = Path(__file__).resolve().parents[3]


def _number_forms(value: float) -> set[str]:
    forms = {f"{value:g}", f"{value:.1f}", f"{value:.2f}"}
    if float(value).is_integer():
        forms.add(str(int(value)))
    return forms


def _source_lines(pack: str) -> list[str]:
    info = manifest(pack)
    return (REPO / info["source"]["document"]).read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("pack", packs())
def test_source_document_matches_manifest_checksum(pack: str) -> None:
    info = manifest(pack)
    digest = hashlib.sha256((REPO / info["source"]["document"]).read_bytes()).hexdigest()
    assert digest == info["source"]["sha256"], "source document changed: re-verify every citation"


@pytest.mark.parametrize("pack", packs())
def test_pack_loads_and_rule_ids_are_namespaced(pack: str) -> None:
    docs = [d for d in load_pack(pack) if "rules" in d]
    assert docs
    for doc in docs:
        for rule in doc["rules"]:
            assert rule["id"].startswith(f"{pack}.{doc['regulation'].split('(')[0]}"), rule["id"]


@pytest.mark.parametrize("pack", packs())
def test_every_cited_value_appears_on_its_cited_lines(pack: str) -> None:
    """Anti-hallucination guard: a case citing source lines must quote a number found there."""
    lines = _source_lines(pack)
    problems: list[str] = []
    for doc in (d for d in load_pack(pack) if "rules" in d):
        lo, hi = doc["source"]["lines"]
        assert 1 <= lo <= hi <= len(lines), f"{doc['_file']}: source.lines out of range"
        for rule in doc["rules"]:
            for i, case in enumerate(rule["cases"]):
                if "lines" not in case or "value" not in case:
                    continue
                a, b = case["lines"]
                text = " ".join(lines[a - 1 : b])
                numbers = set(re.findall(r"\d+(?:\.\d+)?", text))
                if not _number_forms(case["value"]) & numbers:
                    problems.append(f"{rule['id']} case {i}: {case['value']} not on lines {a}-{b}")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("pack", packs())
def test_quotes_are_found_in_source_region(pack: str) -> None:
    lines = _source_lines(pack)

    def norm(s: str) -> str:
        return re.sub(r"[^a-z0-9]", "", s.lower())

    for doc in (d for d in load_pack(pack) if "rules" in d):
        lo, hi = doc["source"]["lines"]
        region = norm(" ".join(lines[lo - 1 : hi]))
        for rule in doc["rules"]:
            for fragment in rule["quote"].split("..."):
                if len(norm(fragment)) >= 8:
                    assert norm(fragment) in region, (
                        f"{rule['id']}: quote not found in {doc['_file']} region"
                    )


def test_dcpr_table12_examples() -> None:
    def fsi(**inputs: object) -> float:
        (hc,) = [
            h for h in evaluate("dcpr", dict(inputs)).hard_constraints if h["kind"] == "fsi_max"
        ]
        return float(hc["value"])

    assert fsi(area_type="island_city", zone="residential", road_width_m=6) == 1.33
    assert fsi(area_type="island_city", zone="commercial", road_width_m=9) == 2.0
    assert fsi(area_type="island_city", zone="residential", road_width_m=26.9) == 2.7
    assert fsi(area_type="suburbs", zone="residential", road_width_m=12) == 2.2
    assert fsi(area_type="suburbs", zone="commercial", road_width_m=40) == 2.5
    assert fsi(area_type="suburbs", zone="industrial", road_width_m=40) == 1.0


def test_hard_constraints_are_ups_valid_with_code_provenance() -> None:
    result = evaluate(
        "dcpr",
        {
            "area_type": "suburbs",
            "zone": "residential",
            "road_width_m": 18,
            "plot_area_m2": 12000,
            "building_height_m": 45,
            "building_type": "high_rise",
            "use": "residential",
        },
    )
    assert result.hard_constraints
    for hc in result.hard_constraints:
        assert is_valid("HardConstraint", hc), hc
        assert hc["provenance"]["code_ref"]["pack"] == "dcpr"
        assert hc["provenance"]["code_ref"]["clause"]


def test_missing_inputs_are_reported_not_guessed() -> None:
    result = evaluate("dcpr", {"zone": "residential"})
    assert not any(h["kind"] == "fsi_max" for h in result.hard_constraints)
    assert "area_type" in {m.name for m in result.missing_inputs}
    assert not result.complete


def test_unmatched_zone_is_reported() -> None:
    result = evaluate("dcpr", {"area_type": "suburbs", "zone": "ndz", "road_width_m": 12})
    assert "dcpr.30.table12.permissible_fsi" in result.unmatched


def test_unreviewed_rules_are_flagged() -> None:
    result = evaluate("dcpr", {"area_type": "suburbs", "zone": "residential", "road_width_m": 18})
    assert "dcpr.30.table12.permissible_fsi" in result.needs_review


def test_evaluation_is_deterministic() -> None:
    inputs = {"area_type": "island_city", "zone": "commercial", "road_width_m": 15}
    assert evaluate("dcpr", inputs) == evaluate("dcpr", dict(reversed(list(inputs.items()))))


def test_manifest_declares_every_used_input() -> None:
    declared = manifest("dcpr")["inputs"]
    for name in pack_inputs("dcpr"):
        assert name in declared, f"input {name} used by rules but not declared in pack.yaml"


def test_rule_files_are_plain_yaml() -> None:
    for path in (REPO / "libs/codepacks/rules").rglob("*.yaml"):
        assert yaml.safe_load(path.read_text(encoding="utf-8"))


def test_hard_limits_skipped_for_missing_inputs_are_listed() -> None:
    result = evaluate("dcpr", {"area_type": "suburbs", "road_width_m": 18, "plot_area_m2": 12000})
    unchecked = {u.rule_id: u for u in result.unchecked_limits}
    fsi = unchecked["dcpr.30.table12.permissible_fsi"]
    assert fsi.kind == "fsi_max" and fsi.needs == ("zone",)
    assert all(u.kind != "advisory" for u in result.unchecked_limits)


def test_rules_ruled_out_by_known_inputs_are_not_reported_as_gaps() -> None:
    result = evaluate(
        "dcpr",
        {
            "area_type": "suburbs",
            "zone": "residential",
            "road_width_m": 18,
            "plot_area_m2": 12000,
            "plot_width_m": 90,
            "plot_depth_m": 120,
        },
    )
    ids = {u.rule_id for u in result.unchecked_limits}
    assert not any("industrial" in i for i in ids)  # zone is residential
    kinds = {u.waiting_for for u in result.unchecked_limits}
    assert kinds <= {"design"}  # only design-dependent limits remain (heights, use)


def test_every_input_declares_scope() -> None:
    for name, spec in manifest("dcpr")["inputs"].items():
        assert spec.get("scope") in {"site", "design"}, name


def test_dcpr_podium_rules_apply_only_to_a_podium() -> None:
    site = {"area_type": "suburbs", "zone": "residential", "road_width_m": 18, "plot_area_m2": 900}
    building = evaluate("dcpr", {**site, "structure": "building"}, kinds={"height_max"})
    assert building.hard_constraints == [] and building.unchecked_limits == []
    podium = evaluate("dcpr", {**site, "structure": "podium"})
    (height,) = [h for h in podium.hard_constraints if h["kind"] == "height_max"]
    assert height["value"] == 32 and height["provenance"]["code_ref"]["clause"] == "Reg. 37(31)"
    area = {a.rule_id: a for a in podium.advisories}["dcpr.37.31.podium_min_plot_area"]
    assert (area.kind, area.value) == ("plot_area_min", 1000)
    assert "dcpr.37.31.podium_max_height" in podium.needs_review
    # Without a design the podium height limit is honestly listed as design-dependent, not checked.
    unchecked = {u.rule_id: u for u in evaluate("dcpr", site).unchecked_limits}
    assert unchecked["dcpr.37.31.podium_max_height"].waiting_for == "design"


def test_code_constraints_carry_rule_id_and_review_status() -> None:
    result = evaluate("dcpr", {"area_type": "suburbs", "zone": "residential", "road_width_m": 18})
    fsi = next(h for h in result.hard_constraints if h["kind"] == "fsi_max")
    assert fsi["provenance"]["code_ref"]["rule_id"] == "dcpr.30.table12.permissible_fsi"
    assert fsi["review_status"] == "needs_expert_review"
    assert is_valid("HardConstraint", fsi)


def test_design_dependent_limits_become_real_hard_constraints() -> None:
    """RFC-0006 decision 2: a limit waiting only for the design is listed with a real id and its
    least demanding value, so the kernel's violation of it resolves to a HardConstraint."""
    site = {
        "area_type": "suburbs",
        "zone": "residential",
        "road_width_m": 18,
        "plot_area_m2": 12000,
        "plot_width_m": 90,
        "plot_depth_m": 120,
    }
    result = evaluate("dcpr", site, subject_id="S1")
    design = {h["provenance"]["code_ref"]["rule_id"]: h for h in result.design_constraints}
    waiting = {u.rule_id for u in result.unchecked_limits if u.waiting_for == "design"}
    assert design and set(design) <= waiting
    side = design["dcpr.41.2.table_a.side_open_space"]
    assert side["id"] == fid("hc:S1:dcpr:dcpr.41.2.table_a.side_open_space")
    assert (side["value"], side["depends_on_design"], side["review_status"]) == (
        3.6,
        True,
        "needs_expert_review",
    )
    assert design["dcpr.37.31.podium_max_height"]["value"] == 32
    for h in result.design_constraints:
        assert is_valid("HardConstraint", h), h
        assert h["applies_to"]["scope"] != "building"
    # never duplicated among the site-wide constraints
    assert not {h["id"] for h in result.hard_constraints} & {h["id"] for h in design.values()}


def test_base_case_value_reads_each_case_at_its_lowest_design_value() -> None:
    rule = {
        "kind": "setback_side",
        "cases": [
            {"when": {"h": {"lte": 32}}, "formula": {"input": "h", "factor": 0.2, "min_value": 3}},
            {"when": {"h": {"gt": 32}}, "formula": {"input": "h", "factor": 0.25}},
        ],
    }
    assert base_case_value(rule, {}) == 3  # min(max(3, 0 x 0.2), 32 x 0.25)
    assert base_case_value({**rule, "kind": "height_max"}, {}) == 8  # a maximum: the largest
    assert base_case_value(rule, {"h": 50}) == 12.5  # a known input gives the rule's own value
    gone = {"kind": "setback_side", "cases": [{"when": {}, "not_applicable": True}]}
    assert base_case_value(gone, {}) is None
