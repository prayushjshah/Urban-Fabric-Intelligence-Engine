"""RFC-0018: the project's design mode (Explore vs Comply) and how exports state it.

New projects start in Explore; the mode is changed in the project settings, reaches the intent
the brief is read into, and applies to designs made from then on. An Explore design beyond its
statutory baseline is never exported as compliant: the bundle, the book, the sheet and the
GeoJSON say the mode and the deltas.
"""

from __future__ import annotations

import copy
import io
import json
import re
from pathlib import Path
from typing import Any

import openpyxl
import pypdf
import pytest
from pingala_common.storage import LocalStorage
from pingala_gateway.exports import build_bundle, check_exportable, render_files
from pingala_gateway.exports.report import baseline_note
from pingala_gateway.testing import GatewayHarness, rect
from pingala_schema import factories as f
from pingala_schema import iter_errors
from sqlalchemy import create_engine

BASELINE = {
    "pack": "dcpr",
    "label": "DCPR 2034",
    "status": "exceeds",
    "fsi_permissible": 2.4,
    "items": [
        {
            "constraint_id": f.fid("hc:site:dcpr:dcpr.30.table12.permissible_fsi"),
            "message": (
                "FSI 3.1 · DCPR 2034 allows FSI 2.4 here (base Table 12 only: schemes (Reg. 33, "
                "fungible 31(3)) not yet evaluated) · +29%."
            ),
            "actual": 3.1,
            "limit": 2.4,
            "delta": 0.7,
            "delta_share": 0.292,
            "kind": "fsi_max",
            "outcome": "above_max",
            "unit": "ratio",
            "code_ref": {"pack": "dcpr", "clause": "Reg. 30(A), Table 12, column 7"},
            "review_status": "needs_expert_review",
        }
    ],
}


PROJECT_ROW = (
    "INSERT INTO projects (id, org_id, name, units, confidentiality, created_by, created_at)"
)
PROJECT_TAIL = "'metric', 'standard', 'u1', "


def _explore(status: str = "exceeds") -> dict[str, Any]:
    variant = f.design_variant("GS-01", 42)
    variant["mode"] = "explore"
    base = copy.deepcopy(BASELINE)
    if status == "within":
        base.update(status="within", items=[])
    variant["constraint_report"]["baseline"] = base
    assert list(iter_errors("DesignVariant", variant)) == []
    return variant


def _pdf_text(data: bytes) -> str:
    reader = pypdf.PdfReader(io.BytesIO(data))
    return re.sub(r"\s+", " ", " ".join(page.extract_text() for page in reader.pages))


# ------------------------------------------------------------------------------ the project


@pytest.mark.asyncio
async def test_new_projects_explore_and_the_mode_reaches_the_intent(
    gateway: GatewayHarness,
) -> None:
    client = gateway.client("rui@studio-a.test")
    project = await client.call("POST", "/v1/projects", expect=201, json={"name": "Modes"})
    assert project["mode"] == "explore"
    brief = await client.call(
        "POST", f"/v1/projects/{project['id']}/briefs", expect=201, json={"text": "FSI 3.5"}
    )
    site = await client.call(
        "POST",
        f"/v1/projects/{project['id']}/sites",
        expect=201,
        json={"geometry": rect(300, 300)},
    )
    await client.call("POST", f"/v1/sites/{site['id']}/confirm", expect=200)
    intent = await client.call(
        "POST",
        "/v1/intents",
        expect=201,
        ups="DesignIntent",
        json={"brief_id": brief["id"], "site_id": site["id"]},
    )
    assert intent["mode"] == "explore"
    switched = await client.call(
        "PATCH", f"/v1/projects/{project['id']}", expect=200, json={"mode": "comply"}
    )
    assert switched["mode"] == "comply" and switched["confidentiality"] == "standard"
    again = await client.call(
        "POST",
        "/v1/intents",
        expect=201,
        ups="DesignIntent",
        json={"brief_id": brief["id"], "site_id": site["id"]},
    )
    assert again["mode"] == "comply"
    # the intent made before the switch keeps its own mode (FR-003)
    first = await client.call("GET", f"/v1/intents/{intent['id']}", expect=200)
    assert first["mode"] == "explore"
    await client.problem(
        "PATCH",
        f"/v1/projects/{project['id']}",
        expect=422,
        code="VALIDATION_FAILED",
        json={"mode": "policy"},
    )


def test_existing_projects_are_migrated_to_comply(tmp_path: Path) -> None:
    from pingala_gateway.db.migrate import upgrade

    db = (tmp_path / "m.db").as_posix()
    url = f"sqlite+aiosqlite:///{db}"
    upgrade(url, "0007_edit_feedback")
    engine = create_engine(f"sqlite:///{db}")
    now = "2026-09-22 00:00:00"
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO organisations (id, name, training_opt_in, created_at) "
            f"VALUES ('o1', 'Studio', 1, '{now}')"
        )
        conn.exec_driver_sql(
            "INSERT INTO users (id, subject, preferences, created_at) "
            f"VALUES ('u1', 's', '{{}}', '{now}')"
        )
        conn.exec_driver_sql(f"{PROJECT_ROW} VALUES ('p1', 'o1', 'Old', {PROJECT_TAIL}'{now}')")
    upgrade(url)
    with engine.begin() as conn:
        assert conn.exec_driver_sql("SELECT mode FROM projects").scalar() == "comply"
        conn.exec_driver_sql(f"{PROJECT_ROW} VALUES ('p2', 'o1', 'New', {PROJECT_TAIL}'{now}')")
        assert (
            conn.exec_driver_sql("SELECT mode FROM projects WHERE id = 'p2'").scalar() == "explore"
        )
    engine.dispose()


# ------------------------------------------------------------------------------ exports


def test_explore_design_beyond_its_baseline_is_never_compliant(tmp_path: Path) -> None:
    variant = _explore()
    check_exportable(variant, allow_violations=False)  # safety and the designer's limits hold
    bundle, _ = build_bundle(
        LocalStorage(tmp_path), f.fid("export:x"), variant, ["geojson"], f.site_context("GS-01")
    )
    assert bundle["compliant"] is False and bundle["mode"] == "explore"
    assert "EXPLORE MODE, NOT COMPLIANT with DCPR 2034" in bundle["violation_label"]
    assert "not held to DCPR 2034" in bundle["baseline_note"]
    assert "+29%" in bundle["baseline_note"] and "not yet evaluated" in bundle["baseline_note"]
    assert list(iter_errors("ExportBundle", bundle)) == []


def test_every_file_states_the_mode_and_the_deltas() -> None:
    site = f.site_context("GS-01")
    variant = _explore()
    files, _ = render_files(variant, ["xlsx", "pdf_book", "geojson"], site, None)
    wb = openpyxl.load_workbook(io.BytesIO(files["xlsx"]))
    summary = {r[0]: r[1] for r in wb["Summary"].iter_rows(min_row=2, values_only=True)}
    assert summary["Design mode"].startswith("Explore: ")
    assert "not compliant with DCPR 2034" in summary["Hard constraints"]
    assert "all met" not in summary["Hard constraints"]
    assert summary["FSI against DCPR 2034"].endswith("+29%") or "allows 2.4" in str(
        summary["FSI against DCPR 2034"]
    )
    rows = list(wb["Constraints"].iter_rows(min_row=2, values_only=True))
    assert any(r[0] == "EXCEEDS BASELINE" and "+29%" in str(r[1]) for r in rows)
    text = _pdf_text(files["pdf_book"])
    assert "EXPLORE MODE: NOT HELD TO DCPR 2034" in text
    # The branded masthead sits above it; the mode and deltas stay on the cover page.
    cover = re.sub(
        r"\s+", " ", pypdf.PdfReader(io.BytesIO(files["pdf_book"])).pages[0].extract_text()
    )
    assert cover.index("by UrbanLM") < cover.index("EXPLORE MODE: NOT HELD TO DCPR 2034")
    assert "NOT COMPLIANT: this design breaks" not in text
    geo = json.loads(files["geojson"])
    assert geo["properties"]["mode"] == "explore"
    assert "not held to DCPR 2034" in geo["properties"]["baseline_note"]


def test_explore_within_and_comply_designs() -> None:
    within = _explore("within")
    assert "within it" in (baseline_note(within) or "")
    comply = f.design_variant("GS-01", 42)
    assert baseline_note(comply) is None
    files, _ = render_files(comply, ["xlsx"], f.site_context("GS-01"), None)
    wb = openpyxl.load_workbook(io.BytesIO(files["xlsx"]))
    summary = {r[0]: r[1] for r in wb["Summary"].iter_rows(min_row=2, values_only=True)}
    assert "Design mode" not in summary  # a design from before UPS 1.9.0 reads as before
