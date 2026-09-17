"""DXF reader (ezdxf).

Candidates are closed LWPOLYLINE / POLYLINE outlines, HATCH boundary paths, and open polylines whose
ends are within 1 m of each other (repair closes and reports the gap). Block references are
exploded one level deep. Arcs and bulges are flattened to straight segments.

Choice of boundary:

1. If closed outlines sit on a layer named like a boundary (``boundary``, ``site``, ``plot``,
   ``parcel``, ``property``, ``limit``), all outermost ones on those layers are used (multi-part
   sites are allowed).
2. Otherwise the single largest closed outline in the drawing is used.
3. If there are none, separate LINE / polyline segments are joined into closed areas and the
   largest is used.

``$INSUNITS`` gives the drawing unit; unitless drawings get a size-based guess (see ``units``).
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from ezdxf import path as dxfpath
from ezdxf import recover
from ezdxf.lldxf.const import DXFError
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

from pingala_site.problems import unreadable
from pingala_site.readers.base import (
    BOUNDARY_NAME,
    UNIT_FACTORS,
    RawBoundary,
    RawPart,
    Ring,
    SourceFormat,
    ring_area,
    ring_gap,
)
from pingala_site.units import guess_unit

#: DXF ``$INSUNITS`` codes → unit keys.
INSUNITS: dict[int, str] = {
    1: "in",
    2: "ft",
    4: "mm",
    5: "cm",
    6: "m",
    7: "km",
    10: "yd",
    14: "dm",
    21: "us_ft",
}

MAX_CLOSE_GAP_M = 1.0
MAX_ENTITIES = 200_000


def _flatten(path: Any) -> Ring:
    vertices = list(path.control_vertices())
    if not vertices:
        return []
    xs = [v.x for v in vertices]
    ys = [v.y for v in vertices]
    size = max(max(xs) - min(xs), max(ys) - min(ys), 1e-9)
    points = [(float(v.x), float(v.y)) for v in path.flattening(size / 500)]
    deduped: Ring = []
    for point in points:
        if not deduped or point != deduped[-1]:
            deduped.append(point)
    return deduped


def _entities(msp: Any) -> Iterator[tuple[Any, str]]:
    count = 0
    for entity in msp:
        count += 1
        if count > MAX_ENTITIES:
            return
        kind = entity.dxftype()
        layer = str(entity.dxf.get("layer", "0"))
        if kind == "INSERT":
            try:
                for child in entity.virtual_entities():
                    child_layer = str(child.dxf.get("layer", "0"))
                    yield child, layer if child_layer == "0" else child_layer
            except Exception:
                continue
        else:
            yield entity, layer


def _outline(entity: Any) -> tuple[Ring, bool] | None:
    """``(ring, closed_by_source)`` for polyline-like entities."""
    kind = entity.dxftype()
    if kind == "LWPOLYLINE":
        closed = bool(entity.closed)
    elif kind == "POLYLINE":
        if entity.is_poly_face_mesh or entity.is_polygon_mesh:
            return None
        closed = bool(entity.is_closed)
    elif kind in ("CIRCLE", "ELLIPSE", "SPLINE"):
        closed = kind != "SPLINE" or bool(entity.closed)
    else:
        return None
    ring = _flatten(dxfpath.make_path(entity))
    return (ring, closed) if len(ring) >= 3 else None


def _hatch_rings(entity: Any) -> Iterable[Ring]:
    for path in dxfpath.from_hatch(entity):
        ring = _flatten(path)
        if len(ring) >= 3:
            yield ring


def _outermost(parts: list[RawPart]) -> list[RawPart]:
    polygons = []
    for part in parts:
        poly = Polygon(part.exterior)
        polygons.append(poly if poly.is_valid else poly.buffer(0))
    keep = []
    for i, part in enumerate(parts):
        inside = any(
            j != i
            and polygons[j].area > polygons[i].area
            and polygons[j].buffer(1e-6 * max(polygons[j].length, 1)).contains(polygons[i])
            for j in range(len(parts))
        )
        if not inside:
            keep.append(part)
    return keep


def _read_doc(data: bytes) -> Any:
    with tempfile.TemporaryDirectory(prefix="pingala-dxf-") as tmp:
        path = Path(tmp) / "upload.dxf"
        path.write_bytes(data)
        try:
            doc, _auditor = recover.readfile(str(path))
        except (OSError, DXFError) as exc:
            raise unreadable(
                f"DXF parse failed: {exc}",
                "The DXF file is damaged or isn't a DXF. Open it in your CAD tool, save it again "
                "as DXF (2013 or later) and upload that.",
            ) from exc
        except Exception as exc:
            raise unreadable(
                f"DXF parse failed: {type(exc).__name__}: {exc}",
                "The DXF file is damaged or isn't a DXF. Save it again as DXF and upload that.",
            ) from exc
    return doc


def read_dxf(data: bytes, *, fmt: SourceFormat = "dxf") -> RawBoundary:
    if not data.strip():
        raise unreadable("empty DXF", "The file is empty. Export the boundary again.")
    doc = _read_doc(data)
    code = doc.header.get("$INSUNITS", 0)
    units = INSUNITS.get(int(code)) if isinstance(code, int | float) else None

    closed: list[RawPart] = []
    open_: list[RawPart] = []
    loose: list[LineString] = []
    for entity, layer in _entities(doc.modelspace()):
        try:
            if entity.dxftype() == "HATCH":
                closed.extend(RawPart(r, layer=layer) for r in _hatch_rings(entity))
                continue
            if entity.dxftype() == "LINE":
                start, end = entity.dxf.start, entity.dxf.end
                if (start.x, start.y) != (end.x, end.y):
                    loose.append(LineString([(start.x, start.y), (end.x, end.y)]))
                continue
            outline = _outline(entity)
        except Exception:
            continue
        if outline is None:
            continue
        ring, is_closed = outline
        if is_closed or ring_gap(ring) == 0:
            closed.append(RawPart(ring, layer=layer))
        else:
            open_.append(RawPart(ring, layer=layer))
            loose.append(LineString(ring))

    factor = UNIT_FACTORS[units] if units else None
    if factor is None:
        largest = max((ring_area(p.exterior) for p in closed + open_), default=0.0)
        guessed = guess_unit(largest)
        factor = UNIT_FACTORS[guessed] if guessed else 1.0
    tolerance = MAX_CLOSE_GAP_M / factor
    candidates = closed + [p for p in open_ if ring_gap(p.exterior) <= tolerance]
    candidates = [p for p in candidates if ring_area(p.exterior) > 0]
    notes: list[str] = []

    if not candidates and loose:
        merged = unary_union(loose)
        faces = sorted(polygonize(merged), key=lambda p: p.area, reverse=True)
        if faces:
            candidates = [RawPart([(x, y) for x, y in faces[0].exterior.coords])]
            notes.append("Joined separate lines in the drawing into one closed boundary.")

    if not candidates:
        raise unreadable(
            "no closed outline in DXF",
            "We didn't find a closed outline in the drawing. Draw the site as one closed polyline "
            "(for example on a layer called SITE BOUNDARY) and upload the DXF again.",
        )

    preferred = [p for p in candidates if BOUNDARY_NAME.search(p.layer or "")]
    if preferred:
        parts = _outermost(preferred)
        layers = sorted({p.layer or "0" for p in parts})
        notes.append(f"Used the outline on layer {', '.join(repr(n) for n in layers)}.")
    else:
        parts = [max(candidates, key=lambda p: ring_area(p.exterior))]
        notes.append(
            f"Used the largest closed outline in the drawing (layer {parts[0].layer or '0'!r})."
        )
    return RawBoundary(format=fmt, parts=parts, units=units, notes=notes)
