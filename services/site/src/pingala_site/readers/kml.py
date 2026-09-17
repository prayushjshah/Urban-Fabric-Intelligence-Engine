"""KML / KMZ reader using the standard-library XML parser (lon,lat[,alt] coordinates)."""

from __future__ import annotations

import io
import math
import xml.etree.ElementTree as ET
import zipfile

from pingala_site.problems import unreadable
from pingala_site.readers.base import BOUNDARY_NAME, RawBoundary, RawPart, Ring

MAX_KML_BYTES = 20 * 1024 * 1024


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    return [e for e in element.iter() if _local(e.tag) == name]


def _coordinates(element: ET.Element | None) -> Ring:
    if element is None:
        return []
    found = _children(element, "coordinates")
    if not found:
        return []
    ring: Ring = []
    for token in (found[0].text or "").split():
        parts = token.split(",")
        try:
            x, y = float(parts[0]), float(parts[1])
        except (IndexError, ValueError) as exc:
            raise unreadable(
                f"bad KML coordinate {token[:40]!r}",
                "The KML has broken coordinates. Export it again from Google Earth or your GIS.",
            ) from exc
        if not (math.isfinite(x) and math.isfinite(y)):
            raise unreadable("non-finite KML coordinate")
        ring.append((x, y))
    return ring


def _placemark_name(element: ET.Element) -> str | None:
    for child in element:
        if _local(child.tag) == "name":
            return (child.text or "").strip() or None
    return None


def _polygons(scope: ET.Element, name: str | None) -> list[RawPart]:
    parts: list[RawPart] = []
    for polygon in _children(scope, "Polygon"):
        outer = next((c for c in polygon if _local(c.tag) == "outerBoundaryIs"), None)
        exterior = _coordinates(outer)
        if len(exterior) < 3:
            continue
        holes = [
            ring
            for c in polygon
            if _local(c.tag) == "innerBoundaryIs"
            for ring in [_coordinates(c)]
            if len(ring) >= 3
        ]
        parts.append(RawPart(exterior, holes, layer=name))
    return parts


def _unzip(data: bytes) -> bytes:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [n for n in archive.namelist() if n.lower().endswith(".kml")]
            if not names:
                raise unreadable("KMZ contains no .kml file")
            info = archive.getinfo("doc.kml" if "doc.kml" in names else names[0])
            if info.file_size > MAX_KML_BYTES:
                raise unreadable(
                    "KMZ entry too large", "The KMZ is too large. Export only the site."
                )
            return archive.read(info)
    except zipfile.BadZipFile as exc:
        raise unreadable(f"bad KMZ archive: {exc}") from exc


def read_kml(data: bytes) -> RawBoundary:
    if data[:2] == b"PK":
        data = _unzip(data)
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise unreadable(
            f"invalid KML XML: {exc}",
            "The file isn't valid KML. Export the site outline again from Google Earth or your "
            "GIS.",
        ) from exc
    placemarks = _children(root, "Placemark") or [root]
    named: list[RawPart] = []
    other: list[RawPart] = []
    for placemark in placemarks:
        name = _placemark_name(placemark)
        found = _polygons(placemark, name)
        (named if BOUNDARY_NAME.search(name or "") else other).extend(found)
    parts = named or other
    notes = ["Used the placemarks named like a site boundary."] if named else []
    if not parts:
        # a drawn path around the site (LinearRing / LineString) counts as a nearly-closed ring
        for element in _children(root, "LinearRing") + _children(root, "LineString"):
            ring = _coordinates(element)
            if len(ring) >= 3:
                parts.append(RawPart(ring))
    if not parts:
        raise unreadable(
            "KML has no Polygon",
            "The KML has no closed area in it. In Google Earth, draw the site with 'Add Polygon' "
            "and export it again.",
        )
    return RawBoundary(format="kml", parts=parts, geographic=True, notes=notes)
