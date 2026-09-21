"""Exports read the UPS 1.3.0 labels: violation clauses and review status (RFC-0006), towers on
parking podiums and FSI-exempt area (RFC-0007)."""

from __future__ import annotations

import copy
import io
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import openpyxl
import pypdf
import pytest
from pingala_common.errors import PingalaError
from pingala_gateway.exports import check_exportable, render_files, violation_message
from pingala_gateway.exports.model import build_model, item_mesh
from pingala_gateway.routes.variants import option_of
from pingala_schema import factories as f
from pingala_schema import iter_errors

CLAUSE = "Reg. 41(2)(i)(a), Table A, columns 3 and 5 (light & ventilation)"


def _broken(site: dict[str, Any]) -> dict[str, Any]:
    variant = f.design_variant("GS-01", 42)
    height = next(hc for hc in site["hard_constraints"] if hc["kind"] == "height_max")
    variant["constraint_report"] = {
        "passed": False,
        "violations": [
            {
                "constraint_id": f.fid("hc:site:udcpr:udcpr.41.side"),
                "message": "2 buildings stand too close to a side plot boundary.",
                "actual": 2.4,
                "limit": 3.6,
                "element_ids": ["bl-0-0-0", "bl-0-0-1"],
                "kind": "setback_side",
                "outcome": "below_min",
                "unit": "m",
                "source": "code",
                "code_ref": {"pack": "udcpr", "clause": CLAUSE, "rule_id": "udcpr.41.side"},
                "review_status": "needs_expert_review",
            },
            {
                "constraint_id": height["id"],
                "message": "The tallest building (60.0 m) is above the 45 m limit.",
                "actual": 60.0,
                "limit": 45.0,
                "kind": "height_max",
                "outcome": "above_max",
                "unit": "m",
                "source": "user",
            },
        ],
    }
    assert list(iter_errors("DesignVariant", variant)) == []
    return variant


def _pdf_text(data: bytes) -> str:
    reader = pypdf.PdfReader(io.BytesIO(data))
    return re.sub(r"\s+", " ", " ".join(page.extract_text() for page in reader.pages))


# ------------------------------------------------------------------------------ RFC-0006


def test_refusal_cites_clauses_and_review_status() -> None:
    site = f.site_context("GS-01")
    variant = _broken(site)
    text = violation_message(variant)
    assert text.startswith("This design breaks 2 hard constraint(s): ")
    assert f"UDCPR, {CLAUSE}: 2 buildings stand too close" in text
    assert "Designer's limit: The tallest building" in text
    assert "not yet verified by a planner" in text
    with pytest.raises(PingalaError) as refused:
        check_exportable(variant, allow_violations=False)
    assert refused.value.code == "CONSTRAINT_VIOLATION"


def test_old_violations_without_labels_still_read() -> None:
    variant = _broken(f.site_context("GS-01"))
    for v in variant["constraint_report"]["violations"]:
        for key in ("kind", "outcome", "unit", "source", "code_ref", "review_status"):
            v.pop(key, None)
    text = violation_message(variant)
    assert "2 buildings stand too close" in text and "planner" not in text


def test_xlsx_and_book_group_violations_by_clause() -> None:
    site = f.site_context("GS-01")
    variant = _broken(site)
    files, _ = render_files(variant, ["xlsx", "pdf_book"], site, None)
    wb = openpyxl.load_workbook(io.BytesIO(files["xlsx"]))
    rows = [r for r in wb["Constraints"].iter_rows(min_row=2, values_only=True)]
    code = next(r for r in rows if r[0] == "VIOLATION" and "side plot" in r[1])
    assert code[5] == f"UDCPR, {CLAUSE}; not yet verified by a planner"
    assert (code[2], code[3], code[4]) == (3.6, "m", 2.4)
    user = next(r for r in rows if r[0] == "VIOLATION" and "tallest" in r[1])
    assert user[5] == "Designer's limit"
    text = _pdf_text(files["pdf_book"])
    assert "Rules this design breaks" in text
    assert "Table A" in text and "not yet verified by a planner" in text


def test_unchecked_rules_are_not_broken_rules() -> None:
    """RFC-0015: rules a missing site input kept from running are listed as NOT CHECKED, next
    to a passing verdict, and never counted as broken."""
    site = f.site_context("GS-01")
    variant = f.design_variant("GS-01", 42)
    variant["constraint_report"] = {
        "passed": True,
        "violations": [],
        "unchecked": [
            {
                "constraint_id": f.fid("constraint:unchecked:zone"),
                "message": "5 DCPR rules could not be checked: the site's 'zone' is not set.",
                "needs": ["zone"],
                "rule_count": 5,
                "source": "code",
                "code_ref": {"pack": "dcpr", "clause": CLAUSE, "rule_id": "dcpr.41.side"},
                "review_status": "needs_expert_review",
            }
        ],
    }
    assert list(iter_errors("DesignVariant", variant)) == []
    check_exportable(variant, allow_violations=False)  # passes: nothing is broken
    files, _ = render_files(variant, ["xlsx", "pdf_book"], site, None)
    wb = openpyxl.load_workbook(io.BytesIO(files["xlsx"]))
    summary = {r[0]: r[1] for r in wb["Summary"].iter_rows(min_row=2, values_only=True)}
    assert "NOT COMPLIANT" not in str(summary["Hard constraints"])
    assert summary["Rules not checked"] == "5 rules not checked (needs the site's zone)"
    rows = list(wb["Constraints"].iter_rows(min_row=2, values_only=True))
    row = next(r for r in rows if r[0] == "NOT CHECKED" and "zone" in str(r[1]))
    assert row[4] == "needs: zone" and CLAUSE in row[5]
    assert not any(r[0] in ("VIOLATION", "BROKEN") for r in rows)
    text = _pdf_text(files["pdf_book"])
    assert "NOT CHECKED: 5 rules not checked" in text
    assert "NOT COMPLIANT" not in text and "Rules this design breaks" not in text


def test_generic_site_exports_say_no_statutory_check() -> None:
    """A site outside every available code pack (generic limits) never reads as code-checked."""
    site = copy.deepcopy(f.site_context("GS-01"))
    variant = f.design_variant("GS-01", 42)
    site["code_pack"] = {"id": "generic", "version": "1.0.0"}
    site["hard_constraints"] = [
        hc for hc in site["hard_constraints"] if hc["provenance"]["source"] != "code"
    ]
    files, _ = render_files(variant, ["xlsx", "pdf_book"], site, None)
    wb = openpyxl.load_workbook(io.BytesIO(files["xlsx"]))
    summary = {r[0]: r[1] for r in wb["Summary"].iter_rows(min_row=2, values_only=True)}
    assert summary["Code pack"] == "None: no statutory check"
    if variant["constraint_report"]["passed"]:
        assert summary["Hard constraints"] == "designer's limits met; no statutory check"
    text = _pdf_text(files["pdf_book"])
    assert "No statutory check" in text
    assert "Code pack None: no statutory check" in text
    assert "code check was unavailable" not in text

    site["code_pack"] = {"id": "dcpr", "version": "2034"}
    files, _ = render_files(variant, ["pdf_book"], site, None)
    assert "No statutory check" not in _pdf_text(files["pdf_book"])


def test_design_dependent_constraint_is_listed_once_as_per_building() -> None:
    site = copy.deepcopy(f.site_context("GS-01"))
    site["hard_constraints"].append(
        {
            "id": f.fid("hc:site:udcpr:udcpr.41.side"),
            "kind": "setback_side",
            "value": 3.6,
            "unit": "m",
            "applies_to": {"scope": "site"},
            "provenance": {
                "source": "code",
                "code_ref": {"pack": "udcpr", "clause": CLAUSE, "rule_id": "udcpr.41.side"},
            },
            "depends_on_design": True,
            "review_status": "needs_expert_review",
        }
    )
    code_check = {
        "pack": "udcpr",
        "unchecked_limits": [
            {
                "rule_id": "udcpr.41.side",
                "clause": CLAUSE,
                "kind": "setback_side",
                "needs": ["building_height_m"],
                "waiting_for": "design",
            }
        ],
    }
    files, _ = render_files(f.design_variant("GS-01", 42), ["xlsx"], site, code_check)
    wb = openpyxl.load_workbook(io.BytesIO(files["xlsx"]))
    rows = [r for r in wb["Constraints"].iter_rows(min_row=2, values_only=True)]
    side = [r for r in rows if r[1] and str(r[1]).startswith("Side setback")]
    assert len(side) == 1 and side[0][0] == "checked per building, met"
    assert side[0][5].endswith("not yet verified by a planner")
    assert not [r for r in rows if r[0] == "DESIGN-DEPENDENT"]


# ------------------------------------------------------------------------------ RFC-0007

IFC_READER = r"""
import json, sys
import ifcopenshell, ifcopenshell.validate
model = ifcopenshell.open(sys.argv[1])
logger = ifcopenshell.validate.json_logger()
ifcopenshell.validate.validate(model, logger, express_rules=True)
proxies = {p.Name: p.ObjectType for p in model.by_type("IfcBuildingElementProxy")}
layers = {l.Name: len(l.AssignedItems) for l in model.by_type("IfcPresentationLayerAssignment")}
storeys = {}
for b in model.by_type("IfcBuilding"):
    levels = [s for rel in b.IsDecomposedBy for s in rel.RelatedObjects]
    storeys[b.Name] = sorted(s.Elevation for s in levels)
print(json.dumps({"issues": [str(x) for x in logger.statements], "proxies": proxies,
                  "layers": layers, "storeys": storeys}))
"""


def test_tower_on_podium_in_xlsx_ifc_and_meshes(tmp_path: Path) -> None:
    variant = f.podium_variant("GS-01", 42)
    site = f.site_context("GS-01")
    tower = variant["buildings"][0]
    podium = variant["buildings"][-1]
    files, _ = render_files(variant, ["xlsx", "ifc"], site, None)

    wb = openpyxl.load_workbook(io.BytesIO(files["xlsx"]))
    summary = {r[0]: r[1] for r in wb["Summary"].iter_rows(min_row=2, values_only=True)}
    assert summary["FSI-exempt area (parking podiums)"] == 812.5
    assert summary["FSI permissible"] == 2.5
    header = next(wb["Buildings"].iter_rows(max_row=1, values_only=True))
    assert header[-3:] == ("Structure", "Stands on podium (m)", "Counts in FSI")
    rows = {r[0]: r for r in wb["Buildings"].iter_rows(min_row=2, values_only=True)}
    assert rows[tower["id"]][-3:] == ("building", 3.2, "yes")
    assert rows[podium["id"]][-3:] == ("podium", 0.0, "no (FSI-exempt parking)")
    plots = [r for r in wb["Plots"].iter_rows(min_row=2, values_only=True)]
    podium_row = next(r for r in plots if r[3] == podium["id"])
    assert podium_row[4] == "parking (podium)" and podium_row[10] == 0.0

    path = tmp_path / "model.ifc"
    path.write_bytes(files["ifc"])
    done = subprocess.run(
        [sys.executable, "-c", IFC_READER, str(path)],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    got = json.loads(done.stdout.strip().splitlines()[-1])
    assert got["issues"] == []
    assert got["proxies"][podium["id"]] == "Podium" and got["proxies"][tower["id"]] == "Massing"
    assert got["layers"]["Podiums"] == 1
    assert got["storeys"][tower["id"]][0] == pytest.approx(3.2)  # the tower starts on its podium

    model = build_model(variant, site, None, "test")
    item = next(i for i in model.layers["Buildings"] if i.id == tower["id"])
    zs = [v[2] for v in item_mesh(model, item).vertices]
    assert (min(zs), max(zs)) == (pytest.approx(3.2), pytest.approx(tower["height_m"]))


def test_promotion_reads_the_typed_option_first() -> None:
    variant = f.design_variant("GS-01", 42)
    variant["option"] = f.design_option()
    variant["metrics"]["block_metrics"]["option"] = {"label": "old", "params": {}}
    assert option_of(variant)["label"] == "Option 7"
    del variant["option"]
    assert option_of(variant)["label"] == "old"
