"""Guideline book PDF (T088).

Research R12 planned HTML + SVG through WeasyPrint; WeasyPrint needs the GTK/Pango native stack,
which is not installable on the Windows dev machines, so the book is laid out with the small
built-in writer in :mod:`pingala_gateway.book.pdf` (vector drawings, base-14 fonts, no
dependencies, byte-stable output).

Sections: cover (masthead: the ULM monogram, "Pingala" and a quiet "by UrbanLM", see
:mod:`.brand`; variant; version stamp with "Model: Pingala 1"; then the provisional-data notice,
the mode and baseline statement and the compliance label, unchanged), summary, site plan diagram
with the shared layer legend, code checks (checked limits with their clause, violations, limits not
checked yet, advisories), design guidelines (statement, rationale, source), per-plot areas, and
provenance (attribution, data versions, model versions, georeference, simplifications). No dates
are written, so repeat exports are byte-identical. A 12 ha site renders in well under a second.
"""

from __future__ import annotations

from itertools import pairwise
from typing import Any

from pingala_gateway.book.brand import (
    AMALFI_RGB,
    BY_LINE,
    INK_RGB,
    MODEL_LINE,
    MUTED_RGB,
    PRODUCT,
    mark_ops,
)
from pingala_gateway.book.pdf import MM, RGB, PdfDocument, text_width
from pingala_gateway.exports.model import LAYER_COLOURS, LAYERS, ExportModel
from pingala_gateway.exports.report import (
    NO_STATUTORY_NOTICE,
    UNVERIFIED,
    ExportReport,
    baseline_note,
    source_label,
    unchecked_summary,
    unverified,
    violation_groups,
)

BOOK_TITLE = "Design guideline book"
GROUP_TITLES = {
    "network": "Street network",
    "mobility": "Mobility",
    "blocks": "Blocks and plots",
    "massing": "Massing",
    "attractors": "Places and attractors",
    "street_edge": "Street edge",
    "facade": "Facades",
    "open_space": "Open space",
}
NOTICE_TEXT: RGB = (0.42, 0.24, 0.0)
NOTICE_BG: RGB = (1.0, 0.953, 0.839)
ALERT_TEXT: RGB = (0.54, 0.063, 0.063)
ALERT_BG: RGB = (0.992, 0.91, 0.91)


def _rgb(layer: str) -> RGB:
    red, green, blue = LAYER_COLOURS[layer]
    return (red / 255, green / 255, blue / 255)


def site_plan(doc: PdfDocument, model: ExportModel, height: float = 120 * MM) -> None:
    """A vector plan of every layer, scaled to fit the text width, north up."""
    xs: list[float] = []
    ys: list[float] = []
    for item in model.items():
        for geom in [item.line] if item.line is not None else list(item.polygons):
            if geom is None:
                continue
            x0, y0, x1, y1 = geom.bounds
            xs += [x0, x1]
            ys += [y0, y1]
    if not xs:
        doc.paragraph("No geometry to draw.")
        return
    minx, miny, maxx, maxy = min(xs), min(ys), max(xs), max(ys)
    width = doc.width
    scale = min((width - 8) / max(maxx - minx, 1), (height - 8) / max(maxy - miny, 1))

    def paint(d: PdfDocument, ox: float, oy: float) -> None:
        def pt(x: float, y: float) -> tuple[float, float]:
            return (ox + 4 + (x - minx) * scale, oy + 4 + (y - miny) * scale)

        for layer in ("Site", "Context", "Blocks", "Plots", "Open space", "Streets", "Buildings"):
            colour = _rgb(layer)
            for item in model.layers[layer]:
                if item.line is not None:
                    coords = [pt(c[0], c[1]) for c in item.line.coords]
                    stroke = max(float(item.attributes.get("row_width_m") or 1) * scale, 0.5)
                    for (ax, ay), (bx, by) in pairwise(coords):
                        d.line(ax, ay, bx, by, colour, stroke)
                    continue
                for poly in item.polygons:
                    points = [pt(c[0], c[1]) for c in list(poly.exterior.coords)[:-1]]
                    if layer == "Site":
                        d.polygon(points, stroke=(0.0, 0.0, 0.0), line_width=0.8)
                    elif layer == "Buildings":
                        d.polygon(points, fill=colour, stroke=(0.0, 0.0, 0.0), line_width=0.2)
                    else:
                        d.polygon(points, fill=colour)

    doc.drawing(height, paint)


def legend(doc: PdfDocument, model: ExportModel) -> None:
    counts = model.counts()
    row_h = 11.0
    doc.ensure(row_h * len(LAYERS))
    for layer in LAYERS:
        doc.y -= row_h
        doc.rect(doc.margin, doc.y, 10, 7, fill=_rgb(layer), stroke=(0.3, 0.3, 0.3), line_width=0.2)
        doc.text(doc.margin + 16, doc.y + 0.5, f"{layer} ({counts[layer]})", 8)
    doc.space(6)


def masthead(doc: PdfDocument) -> None:
    """Cover masthead (BRAND.md): the ULM monogram in ink, "Pingala" in Amalfi Tile, a quiet
    "by UrbanLM" on the right, over an Amalfi rule. The monogram keeps 0.5x its height clear."""
    mark_h = 16.0
    base = doc.y - mark_h
    ops, mark_w = mark_ops("monogram", doc.margin, base, mark_h, INK_RGB)
    doc.raw(ops)
    doc.text(doc.margin + mark_w + mark_h / 2, base + 1.5, PRODUCT, 18, True, AMALFI_RGB)
    by_w = text_width(BY_LINE, 8.5)
    doc.text(doc.margin + doc.width - by_w, base + 2.5, BY_LINE, 8.5, colour=MUTED_RGB)
    doc.y = base - mark_h / 2
    doc.line(doc.margin, doc.y, doc.margin + doc.width, doc.y, AMALFI_RGB, 0.8)
    doc.space(4)


def stamp_line(variant: dict[str, Any]) -> str:
    """The cover's version stamp: the model name, then the kernel and code pack versions."""
    stamp = variant.get("version_stamp") or {}
    parts = [MODEL_LINE]
    if stamp.get("kernel"):
        parts.append(f"kernel {stamp['kernel']}")
    if stamp.get("codepack"):
        parts.append(f"code pack {stamp['codepack']}")
    return " · ".join(parts)


def write_book(model: ExportModel, report: ExportReport) -> bytes:
    variant = report.variant
    doc = PdfDocument(
        title=f"{BOOK_TITLE}: variant {variant['id']}",
        footer=f"Pingala {BOOK_TITLE.lower()}, variant {variant['id']}",
        subject=model.notice or "Pingala design export",
    )
    masthead(doc)
    doc.heading(BOOK_TITLE, 22)
    doc.paragraph(f"Design variant {variant['id']} (seed {variant['seed']})")
    doc.paragraph(stamp_line(variant), 8, colour=MUTED_RGB)
    doc.space(10)
    if model.notice:
        doc.paragraph(f"NOTICE: {model.notice}", 10, colour=NOTICE_TEXT, background=NOTICE_BG)
        doc.space(6)
    if report.site is not None and not report.statutory_check:
        doc.paragraph(NO_STATUTORY_NOTICE, 10, colour=NOTICE_TEXT, background=NOTICE_BG)
        doc.space(6)
    explore = baseline_note(variant)
    if explore:  # RFC-0018: the mode and the deltas against the code, on the first page
        doc.paragraph(
            explore.upper() if not report.compliant and report.passed else explore,
            10,
            bold=not report.compliant,
            colour=NOTICE_TEXT,
            background=NOTICE_BG,
        )
        doc.space(6)
    if not report.passed:
        count = len(variant["constraint_report"]["violations"])
        doc.paragraph(
            f"NOT COMPLIANT: this design breaks {count} hard constraint(s). It was exported on "
            "request with this label; see Code checks.",
            11,
            bold=True,
            colour=ALERT_TEXT,
            background=ALERT_BG,
        )
        doc.space(6)
    not_checked = unchecked_summary(variant)
    if not_checked:  # RFC-0015: not broken and not met; said plainly, never as a violation
        doc.paragraph(
            f"NOT CHECKED: {not_checked}. These rules were neither met nor broken; set the "
            "missing site details and generate again before relying on this design.",
            10,
            colour=NOTICE_TEXT,
            background=NOTICE_BG,
        )
        doc.space(6)

    doc.heading("Summary")
    doc.table(["Item", "Value", "Unit"], report.summary_rows(), [60, 80, 30])
    doc.heading("Built-up area by use", 12)
    doc.table(["Use", "Built-up area", "Unit"], report.use_rows(), [60, 80, 30])

    doc.new_page()
    doc.heading("Site plan")
    site_plan(doc, model)
    legend(doc, model)
    doc.paragraph(model.georef_text(), 8)

    doc.new_page()
    doc.heading("Code checks")
    doc.paragraph(
        "Every hard limit applied to this site, whether the design meets it, and any limit that "
        "could not be checked yet. Limits marked NOT CHECKED need more site details and must be "
        "confirmed before relying on this design."
    )
    doc.table(
        ["Status", "Rule", "Limit", "Unit", "Achieved / detail", "Source"],
        report.constraint_rows(),
        [26, 45, 15, 15, 36, 33],
    )
    violations = variant["constraint_report"]["violations"]
    if violations:  # RFC-0006: the broken rules, grouped by the clause they come from
        doc.heading("Rules this design breaks", 12)
        for clause, broken in violation_groups(violations):
            doc.paragraph(clause or "Other rules", bold=True)
            for v in broken:
                doc.paragraph(v["message"])
            if any(unverified(v) for v in broken):
                doc.paragraph(
                    f"This rule is {UNVERIFIED}: machine-read from the code text; check it "
                    "against the official notification.",
                    8,
                )
    advisories = report.advisories()
    if advisories:
        doc.heading("Advisories", 12)
        for a in advisories:
            doc.paragraph(f"{a.get('clause', '')}: {a.get('message', '')}")

    doc.new_page()
    doc.heading("Design guidelines")
    rules: list[dict[str, Any]] = variant.get("rules", [])
    if not rules:
        doc.paragraph("This variant carries no written guidelines.")
    for group, title in GROUP_TITLES.items():
        in_group = [r for r in rules if r["group"] == group]
        if not in_group:
            continue
        doc.heading(title, 12)
        for rule in in_group:
            doc.paragraph(f"{rule['id']}: {rule['statement']}")
            doc.paragraph(
                f"Why: {rule['rationale']}  Source: {source_label(rule.get('provenance'))}", 8
            )

    doc.new_page()
    doc.heading("Per-plot areas")
    doc.table(
        [
            "Plot",
            "Block",
            "Area m²",
            "Building",
            "Use",
            "Floors",
            "Height m",
            "Footprint m²",
            "BUA m²",
            "Coverage",
            "FSI",
        ],
        report.plot_rows(),
        [22, 16, 15, 22, 19, 11, 13, 16, 16, 14, 12],
        size=6.5,
    )

    doc.new_page()
    doc.heading("Provenance and attributions")
    doc.paragraph(f"Map data: {model.attribution}")
    doc.paragraph(model.georef_text())
    doc.paragraph("Layers: " + ", ".join(f"{k} ({v})" for k, v in model.counts().items()))
    stamp = variant.get("version_stamp") or {}
    doc.paragraph(MODEL_LINE, 8)
    for key in ("schema", "kernel", "analysis_catalogue", "codepack", "intent_model"):
        if stamp.get(key):
            doc.paragraph(f"{key.replace('_', ' ').capitalize()}: {stamp[key]}", 8)
    options = stamp.get("kernel_options")
    if options:  # RFC-0007: the massing switches this design was made with
        on = {True: "on", False: "off"}
        doc.paragraph(
            f"Kernel options: plot amalgamation {on[bool(options.get('amalgamate', True))]}, "
            f"tower on podium {on[bool(options.get('podium', True))]}",
            8,
        )
    for dv in stamp.get("data_versions") or []:
        doc.paragraph(f"Local data version: {dv.get('version_id', dv)}", 8)
    doc.paragraph(f"Content hash: {variant['content_hash']}", 8)
    if report.simplifications:
        doc.heading("Simplifications", 12)
        for text in report.simplifications:
            doc.paragraph(text, 8)
    if model.notice:
        doc.space(6)
        doc.paragraph(f"NOTICE: {model.notice}", 10, colour=NOTICE_TEXT, background=NOTICE_BG)
    return doc.build()
