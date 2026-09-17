"""Rhino 3DM reader (rhino3dm file library only — never Rhino.Compute, Constitution IV).

Closed planar curves are candidates; curves on a layer named like a boundary win, otherwise the
largest closed curve is used. Degree-1 curves keep their exact vertices; smooth curves are sampled.
The model unit system gives the drawing unit.
"""

from __future__ import annotations

from typing import Any

from pingala_site.problems import unreadable
from pingala_site.readers.base import BOUNDARY_NAME, RawBoundary, RawPart, Ring, ring_area

try:  # optional: wheels exist for CPython 3.12 on Windows/Linux/macOS, but keep the import soft
    import rhino3dm
except ImportError:  # pragma: no cover - exercised only where the wheel is missing
    rhino3dm = None

MAGIC = b"3D Geometry File Format"
SAMPLES = 256

UNIT_SYSTEMS: dict[str, str] = {
    "Millimeters": "mm",
    "Centimeters": "cm",
    "Decimeters": "dm",
    "Meters": "m",
    "Kilometers": "km",
    "Inches": "in",
    "Feet": "ft",
    "Yards": "yd",
    "UsFeet": "us_ft",
}


def _ring(curve: Any) -> Ring:
    nurbs = curve.ToNurbsCurve()
    if nurbs is not None and nurbs.Degree == 1:
        points = [
            (float(nurbs.Points[i].X), float(nurbs.Points[i].Y)) for i in range(len(nurbs.Points))
        ]
    else:
        t0, t1 = curve.Domain.T0, curve.Domain.T1
        points = []
        for i in range(SAMPLES):
            p = curve.PointAt(t0 + (t1 - t0) * i / SAMPLES)
            points.append((float(p.X), float(p.Y)))
    ring: Ring = []
    for point in points:
        if not ring or point != ring[-1]:
            ring.append(point)
    return ring


def read_3dm(data: bytes) -> RawBoundary:
    if rhino3dm is None:  # pragma: no cover
        raise unreadable(
            "rhino3dm is not installed",
            "3DM files need the rhino3dm library, which isn't available on this server. Export the "
            "boundary from Rhino as DXF and upload that.",
        )
    if not data.startswith(MAGIC):
        raise unreadable(
            "missing 3DM signature",
            "This file isn't a Rhino 3DM model. Save it again from Rhino, or export DXF.",
        )
    model = rhino3dm.File3dm.FromByteArray(data)
    if model is None:
        raise unreadable(
            "rhino3dm could not decode the file",
            "The 3DM file is damaged or from an unsupported Rhino version. Export the boundary as "
            "DXF and upload that.",
        )
    layers = {i: model.Layers[i].Name for i in range(len(model.Layers))}
    candidates: list[RawPart] = []
    for obj in model.Objects:
        geometry = obj.Geometry
        if not isinstance(geometry, rhino3dm.Curve):
            continue
        try:
            if not (geometry.IsClosed and geometry.IsPlanar()):
                continue
            ring = _ring(geometry)
        except Exception:
            continue
        if len(ring) >= 3 and ring_area(ring) > 0:
            candidates.append(RawPart(ring, layer=layers.get(obj.Attributes.LayerIndex)))
    if not candidates:
        raise unreadable(
            "no closed planar curve in 3DM",
            "We didn't find a closed flat curve in the model. Draw the site as one closed polyline "
            "in plan and save again.",
        )
    preferred = [p for p in candidates if BOUNDARY_NAME.search(p.layer or "")]
    if preferred:
        parts = preferred
        notes = [f"Used the curves on layer {', '.join(sorted({p.layer or '' for p in parts}))}."]
    else:
        parts = [max(candidates, key=lambda p: ring_area(p.exterior))]
        notes = ["Used the largest closed curve in the model."]
    unit_name = str(model.Settings.ModelUnitSystem).rsplit(".", 1)[-1]
    return RawBoundary(format="3dm", parts=parts, units=UNIT_SYSTEMS.get(unit_name), notes=notes)
