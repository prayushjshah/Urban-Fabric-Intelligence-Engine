"""A small, dependency-free PDF 1.4 writer with just enough layout for the guideline book.

Text uses the base-14 Helvetica fonts with WinAnsi encoding (characters outside cp1252 become
``?``), wrapped with the AFM widths in :mod:`.metrics`. Supports headings, wrapped paragraphs with
an optional tinted box, tables with wrapped cells and a repeated header row, vector drawings
(polygons and lines) and automatic page breaks with a page footer. Streams are Flate-compressed
and there are no dates; the document id is a hash of the content, so output is byte-identical.

Why not a PDF library: the book needs only text, tables and flat vector shapes, and this writer
keeps it dependency-free and byte-stable (ReportLab was tried; it works, but adds a dependency
for little gain; WeasyPrint needs GTK, which is not installable on the Windows dev machines).
"""

from __future__ import annotations

import hashlib
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from pingala_gateway.book.metrics import HELVETICA, HELVETICA_BOLD

PAGE_W, PAGE_H = 595.28, 841.89  # A4 in points
MM = 72 / 25.4
RGB = tuple[float, float, float]
BLACK: RGB = (0.0, 0.0, 0.0)


def _encode(text: str) -> bytes:
    return text.encode("cp1252", errors="replace")


def text_width(text: str, size: float, bold: bool = False) -> float:
    table = HELVETICA_BOLD if bold else HELVETICA
    return sum(table[b] for b in _encode(text)) * size / 1000


def wrap(text: str, width: float, size: float, bold: bool = False) -> list[str]:
    """Greedy word wrap; words longer than the width are broken by character."""
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        line = ""
        for word in paragraph.split(" "):
            candidate = f"{line} {word}" if line else word
            if text_width(candidate, size, bold) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            line = ""
            for ch in word:
                if text_width(line + ch, size, bold) > width and line:
                    lines.append(line)
                    line = ch
                else:
                    line += ch
        lines.append(line)
    return lines


def _to_unicode_cmap() -> bytes:
    """ToUnicode CMap for WinAnsi codes, so readers extract symbols such as m2 and (c) exactly."""
    pairs = []
    for code in range(32, 256):
        try:
            char = bytes([code]).decode("cp1252")
        except UnicodeDecodeError:
            continue
        pairs.append(f"<{code:02X}> <{ord(char):04X}>")
    blocks = []
    for start in range(0, len(pairs), 100):
        chunk = pairs[start : start + 100]
        blocks.append("\n".join([f"{len(chunk)} beginbfchar", *chunk, "endbfchar"]))
    head = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Pingala-WinAnsi-UCS def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        "<00> <FF>",
        "endcodespacerange",
    ]
    tail = ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
    return "\n".join([*head, *blocks, *tail]).encode("ascii")


def _escape(data: bytes) -> bytes:
    return data.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _num(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


@dataclass
class Page:
    ops: list[str] = field(default_factory=list)


class PdfDocument:
    def __init__(
        self,
        title: str,
        footer: str,
        margin: float = 18 * MM,
        subject: str = "",
    ) -> None:
        self.title = title
        self.subject = subject
        self.footer = footer
        self.margin = margin
        self.width = PAGE_W - 2 * margin
        self.pages: list[Page] = []
        self.y = 0.0
        self.new_page()

    # -- primitives -------------------------------------------------------------------------
    @property
    def page(self) -> Page:
        return self.pages[-1]

    def new_page(self) -> None:
        self.pages.append(Page())
        self.y = PAGE_H - self.margin

    def ensure(self, height: float) -> None:
        if self.y - height < self.margin + 14:
            self.new_page()

    def text(
        self, x: float, y: float, text: str, size: float, bold: bool = False, colour: RGB = BLACK
    ) -> None:
        font = "F2" if bold else "F1"
        r, g, b = colour
        self.page.ops.append(
            f"BT {_num(r)} {_num(g)} {_num(b)} rg /{font} {_num(size)} Tf "
            f"{_num(x)} {_num(y)} Td (" + _escape(_encode(text)).decode("latin-1") + ") Tj ET"
        )

    def rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        fill: RGB | None = None,
        stroke: RGB | None = None,
        line_width: float = 0.5,
    ) -> None:
        self.polygon([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], fill, stroke, line_width)

    def polygon(
        self,
        points: Sequence[tuple[float, float]],
        fill: RGB | None = None,
        stroke: RGB | None = None,
        line_width: float = 0.5,
    ) -> None:
        if len(points) < 2 or (fill is None and stroke is None):
            return
        path = " ".join(
            f"{_num(x)} {_num(y)} {'m' if i == 0 else 'l'}" for i, (x, y) in enumerate(points)
        )
        ops = []
        if fill is not None:
            ops.append(f"{_num(fill[0])} {_num(fill[1])} {_num(fill[2])} rg")
        if stroke is not None:
            ops.append(f"{_num(stroke[0])} {_num(stroke[1])} {_num(stroke[2])} RG")
        paint = "b" if fill is not None and stroke is not None else ("f" if fill else "S")
        self.page.ops.append(
            f"q {' '.join(ops)} {_num(line_width)} w {path} h {paint} Q".replace("  ", " ")
        )

    def line(self, x1: float, y1: float, x2: float, y2: float, colour: RGB, width: float) -> None:
        self.page.ops.append(
            f"q {_num(colour[0])} {_num(colour[1])} {_num(colour[2])} RG {_num(width)} w "
            f"{_num(x1)} {_num(y1)} m {_num(x2)} {_num(y2)} l S Q"
        )

    def raw(self, ops: str) -> None:
        """Append ready-made content-stream operators (a self-contained ``q ... Q`` group), e.g.
        a brand mark from :func:`pingala_gateway.book.brand.mark_ops`."""
        self.page.ops.append(ops)

    # -- flow -------------------------------------------------------------------------------
    def space(self, height: float) -> None:
        self.y -= height

    def heading(self, text: str, size: float = 15) -> None:
        self.ensure(size * 3)
        self.y -= size * 1.2
        self.text(self.margin, self.y, text, size, bold=True)
        self.y -= size * 0.6

    def paragraph(
        self,
        text: str,
        size: float = 9.5,
        bold: bool = False,
        colour: RGB = BLACK,
        background: RGB | None = None,
    ) -> None:
        pad = 5.0 if background else 0.0
        leading = size * 1.35
        lines = wrap(text, self.width - 2 * pad, size, bold)
        height = len(lines) * leading + 2 * pad
        self.ensure(min(height, 3 * leading + 2 * pad))
        if background and height < self.y - self.margin:
            self.rect(self.margin, self.y - height, self.width, height, fill=background)
        self.y -= pad
        for line in lines:
            self.ensure(leading)
            self.y -= leading
            self.text(self.margin + pad, self.y + size * 0.3, line, size, bold, colour)
        self.y -= pad + size * 0.4

    def table(
        self,
        header: Sequence[str],
        rows: Sequence[Sequence[object]],
        widths_mm: Sequence[float],
        size: float = 7.5,
    ) -> None:
        widths = [w * MM for w in widths_mm]
        scale = min(1.0, self.width / sum(widths))
        widths = [w * scale for w in widths]
        leading = size * 1.25
        pad = 2.0
        grid: RGB = (0.78, 0.776, 0.75)

        def cells(row: Sequence[object], bold: bool) -> list[list[str]]:
            return [
                wrap("" if v is None else str(v), w - 2 * pad, size, bold)
                for v, w in zip(row, widths, strict=False)
            ]

        def draw(row: Sequence[object], bold: bool, fill: RGB | None, is_header: bool) -> None:
            wrapped = cells(row, bold)
            height = max(len(c) for c in wrapped) * leading + 2 * pad
            if self.y - height < self.margin + 14:
                self.new_page()
                if not is_header:
                    draw(header, True, (0.925, 0.92, 0.9), True)
            x = self.margin
            for lines, w in zip(wrapped, widths, strict=False):
                self.rect(x, self.y - height, w, height, fill=fill, stroke=grid, line_width=0.25)
                ty = self.y - pad
                for line in lines:
                    ty -= leading
                    self.text(x + pad, ty + size * 0.3, line, size, bold)
                x += w
            self.y -= height

        if self.y - 3 * leading - 4 * pad < self.margin + 14:
            self.new_page()
        draw(header, True, (0.925, 0.92, 0.9), True)
        for row in rows:
            draw(row, False, None, False)
        self.y -= 6

    def drawing(self, height: float, paint: Callable[[PdfDocument, float, float], None]) -> None:
        """Reserve ``height`` points and let ``paint(doc, x0, y0)`` draw with its origin at the
        box's bottom-left corner."""
        self.ensure(height)
        self.y -= height
        paint(self, self.margin, self.y)
        self.y -= 4

    # -- output -----------------------------------------------------------------------------
    def build(self) -> bytes:
        objects: list[bytes] = []

        def add(body: bytes) -> int:
            objects.append(body)
            return len(objects)

        catalog = add(b"")
        pages_id = add(b"")
        cmap = _to_unicode_cmap()
        to_unicode = add(f"<< /Length {len(cmap)} >>\nstream\n".encode() + cmap + b"\nendstream")
        f1, f2 = (
            add(
                f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding "
                f"/ToUnicode {to_unicode} 0 R >>".encode()
            )
            for name in ("Helvetica", "Helvetica-Bold")
        )
        kids = []
        total = len(self.pages)
        for number, page in enumerate(self.pages, start=1):
            footer = f"{self.footer} - page {number} of {total}"
            ops = [
                *page.ops,
                f"BT 0.4 0.4 0.4 rg /F1 7 Tf {_num(self.margin)} {_num(self.margin / 2)} Td ("
                + _escape(_encode(footer)).decode("latin-1")
                + ") Tj ET",
            ]
            stream = zlib.compress("\n".join(ops).encode("latin-1"), 6)
            content = add(
                f"<< /Length {len(stream)} /Filter /FlateDecode >>\nstream\n".encode()
                + stream
                + b"\nendstream"
            )
            kids.append(
                add(
                    f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {_num(PAGE_W)} "
                    f"{_num(PAGE_H)}] /Resources << /Font << /F1 {f1} 0 R /F2 {f2} 0 R >> >> "
                    f"/Contents {content} 0 R >>".encode()
                )
            )
        objects[catalog - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode()
        objects[pages_id - 1] = (
            f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(f'{k} 0 R' for k in kids)}] >>"
        ).encode()

        def pdf_string(text: str) -> bytes:
            return b"(" + _escape(_encode(text)) + b")"

        info = add(
            b"<< /Title "
            + pdf_string(self.title)
            + b" /Author (Pingala) /Creator (Pingala) /Producer (Pingala guideline book)"
            + (b" /Subject " + pdf_string(self.subject) if self.subject else b"")
            + b" >>"
        )

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for number, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
        for offset in offsets:
            out += f"{offset:010d} 00000 n \n".encode()
        doc_id = hashlib.md5(bytes(out), usedforsecurity=False).hexdigest()
        out += (
            f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R /Info {info} 0 R "
            f"/ID [<{doc_id}> <{doc_id}>] >>\nstartxref\n{xref}\n%%EOF\n"
        ).encode()
        return bytes(out)
