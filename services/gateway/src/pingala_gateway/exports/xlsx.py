"""Parameter / area sheet (T089, openpyxl, MIT).

Sheets: ``Summary`` (site, FSI, built-up area, open-space ratio, parking, scores, compliance),
``Areas by use``, ``Plots`` (per-plot area, building footprint, floors, height, use, BUA, coverage),
``Buildings`` (with ``Structure``: a parking podium under a tower, RFC-0007, whose floor area is
FSI-exempt and totalled in ``Summary``), ``Streets``, ``Open space``, ``Constraints`` (hard limits
with source clause, the code-check's unchecked limits and every violation, grouped by clause and
marked "not yet verified by a planner" where the code rule is unreviewed, RFC-0006) and ``About``
(layers, units, CRS and local
origin, attribution, provisional-data notice). When the design used provisional local data the
notice is also the first row of ``Summary``. Above the Summary table sits a branded title row
(BRAND.md): "Pingala: parameters and areas", then "by UrbanLM · Model: Pingala 1"; ``About`` repeats
the product and the model.

openpyxl stamps save times and ZIP entry dates, so the workbook is re-packed with fixed document
dates and entry timestamps: repeat exports are byte-identical.
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.worksheet.worksheet import Worksheet

from pingala_gateway.book.brand import AMALFI_TILE, BY_LINE, MODEL, MODEL_LINE, MUTED, PRODUCT
from pingala_gateway.exports.model import LAYERS, ExportModel
from pingala_gateway.exports.obj import stable_zip
from pingala_gateway.exports.report import ExportReport

FIXED_DATE = datetime(2000, 1, 1)
SHEET_TITLE = "parameters and areas"
_W3CDTF = re.compile(rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*(</dcterms:)")


def _table(ws: Worksheet, header: list[str], rows: list[list[Any]]) -> None:
    ws.append(header)
    header_row = ws.max_row
    for cell in ws[header_row]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append(row)
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    for col, name in enumerate(header, start=1):
        width = max([len(str(name))] + [len(str(r[col - 1])) for r in rows if len(r) >= col])
        ws.column_dimensions[ws.cell(row=1, column=col).column_letter].width = min(width + 2, 60)


def write_xlsx(model: ExportModel, report: ExportReport) -> bytes:
    wb = Workbook()
    wb.properties.creator = "Pingala"
    wb.properties.title = f"Pingala variant {model.variant_id}: parameters and areas"
    wb.properties.created = FIXED_DATE
    wb.properties.modified = FIXED_DATE

    summary = wb.active
    assert summary is not None
    summary.title = "Summary"
    if model.notice:
        summary.append([f"NOTICE: {model.notice}"])
        summary["A1"].font = Font(bold=True)
    # Branded title row (BRAND.md): the product in Amalfi Tile, the company and model quietly.
    summary.append([f"{PRODUCT}: {SHEET_TITLE}", f"{BY_LINE} · {MODEL_LINE}"])
    title_row = summary.max_row
    summary.cell(row=title_row, column=1).font = Font(
        bold=True, size=13, color=AMALFI_TILE.lstrip("#")
    )
    summary.cell(row=title_row, column=2).font = Font(size=9, color=MUTED.lstrip("#"))
    _table(summary, ["Item", "Value", "Unit"], report.summary_rows())
    summary.column_dimensions["A"].width = max(summary.column_dimensions["A"].width or 0, 36)

    _table(wb.create_sheet("Areas by use"), ["Use", "Built-up area", "Unit"], report.use_rows())
    _table(
        wb.create_sheet("Plots"),
        [
            "Plot id",
            "Block id",
            "Plot area (m²)",
            "Building id",
            "Use",
            "Floors",
            "Height (m)",
            "Footprint (m²)",
            "BUA (m²)",
            "Plot coverage",
            "Plot FSI",
        ],
        report.plot_rows(),
    )
    _table(
        wb.create_sheet("Buildings"),
        [
            "Building id",
            "Plot id",
            "Use",
            "Floors",
            "Height (m)",
            "Footprint (m²)",
            "BUA (m²)",
            "Structure",
            "Stands on podium (m)",
            "Counts in FSI",
        ],
        [
            [
                i.id,
                i.attributes["parcel_id"],
                i.attributes["use"],
                i.attributes["floors"],
                i.attributes["height_m"],
                i.attributes["footprint_m2"],
                i.attributes["bua_m2"],
                i.attributes.get("structure", "building"),
                i.attributes.get("base_m", 0.0),
                "no (FSI-exempt parking)" if i.attributes.get("fsi_exempt") else "yes",
            ]
            for i in model.layers["Buildings"]
        ],
    )
    _table(
        wb.create_sheet("Streets"),
        ["Street id", "Class", "Right of way (m)", "Carriageway (m)", "Footpath (m)", "Length (m)"],
        [
            [
                i.id,
                i.attributes["class"],
                i.attributes["row_width_m"],
                i.attributes.get("carriageway_m"),
                i.attributes.get("footpath_m"),
                round(i.line.length, 1) if i.line is not None else None,
            ]
            for i in model.layers["Streets"]
        ],
    )
    _table(
        wb.create_sheet("Open space"),
        ["Open space id", "Kind", "Area (m²)"],
        [[i.id, i.attributes["kind"], i.attributes["area_m2"]] for i in model.layers["Open space"]],
    )
    _table(
        wb.create_sheet("Constraints"),
        ["Status", "Rule", "Limit", "Unit", "Achieved / detail", "Source"],
        report.constraint_rows(),
    )
    about = wb.create_sheet("About")
    _table(
        about,
        ["Topic", "Detail"],
        [
            ["Made with", f"{PRODUCT} {BY_LINE}"],
            ["Model", MODEL],
            ["Variant", model.variant_id],
            ["Units", "metres, square metres"],
            ["Coordinate system", model.crs],
            ["Georeference", model.georef_text()],
            ["Layers", ", ".join(f"{layer} ({n})" for layer, n in model.counts().items())],
            ["Attribution", model.attribution],
            *[["Simplification", s] for s in report.simplifications],
            *([["Data notice", model.notice]] if model.notice else []),
        ],
    )
    assert tuple(model.counts()) == LAYERS

    buffer = io.BytesIO()
    wb.save(buffer)
    return _stabilise(buffer.getvalue())


def _stabilise(data: bytes) -> bytes:
    """Re-pack an OOXML ZIP with fixed entry dates and fixed core-property dates."""
    entries: list[tuple[str, bytes]] = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():
            content = archive.read(info.filename)
            if info.filename == "docProps/core.xml":
                content = _W3CDTF.sub(rb"\g<1>2000-01-01T00:00:00Z\g<2>", content)
            entries.append((info.filename, content))
    return stable_zip(entries)
