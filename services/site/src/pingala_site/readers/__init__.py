"""Boundary file readers (T061, T062). Every reader returns a :class:`RawBoundary` or raises a
plain-language ``BOUNDARY_UNREADABLE`` Problem — never an unhandled exception."""

from __future__ import annotations

from pathlib import PurePath

from pingala_common.errors import PingalaError

from pingala_site.problems import SUPPORTED_FORMATS_TEXT, unreadable
from pingala_site.readers.base import RawBoundary, RawPart
from pingala_site.readers.dwg import read_dwg
from pingala_site.readers.dxf import read_dxf
from pingala_site.readers.geojson import read_geojson, read_geojson_object
from pingala_site.readers.kml import read_kml
from pingala_site.readers.rhino import read_3dm

__all__ = ["RawBoundary", "RawPart", "read_geojson_object", "read_upload", "sniff"]

EXTENSIONS: dict[str, str] = {
    ".dxf": "dxf",
    ".dwg": "dwg",
    ".3dm": "3dm",
    ".kml": "kml",
    ".kmz": "kml",
    ".geojson": "geojson",
    ".json": "geojson",
}


def sniff(data: bytes) -> str | None:
    """Guess a format from the first bytes (for files without a useful extension)."""
    head = data[:512].lstrip(b"\xef\xbb\xbf \t\r\n")
    if head.startswith(b"AC10"):
        return "dwg"
    if head.startswith(b"3D Geometry File Format"):
        return "3dm"
    if head.startswith(b"{"):
        return "geojson"
    if head.startswith(b"<") and b"kml" in data[:2048].lower():
        return "kml"
    if head.startswith(b"PK"):
        return "kml"
    if head.startswith(b"0") and b"SECTION" in head[:64]:
        return "dxf"
    if head.startswith(b"AutoCAD Binary DXF"):
        return "dxf"
    return None


def read_upload(filename: str, data: bytes) -> RawBoundary:
    suffix = PurePath(filename).suffix.lower()
    if not data.strip():
        raise unreadable("empty file", "The file is empty. Export the boundary again.")
    kind = EXTENSIONS.get(suffix) or (sniff(data) if suffix in ("", ".txt", ".bin") else None)
    if kind is None:
        raise unreadable(
            f"unsupported extension {suffix!r}",
            f"We can't read '{suffix or filename}' files. Upload {SUPPORTED_FORMATS_TEXT}.",
        )
    readers = {
        "dxf": read_dxf,
        "dwg": read_dwg,
        "3dm": read_3dm,
        "kml": read_kml,
        "geojson": read_geojson,
    }
    try:
        return readers[kind](data)
    except PingalaError:
        raise
    except Exception as exc:
        raise unreadable(f"{kind} reader failed: {type(exc).__name__}: {exc}") from exc
