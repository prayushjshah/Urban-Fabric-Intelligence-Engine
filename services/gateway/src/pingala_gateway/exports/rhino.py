"""3DM writer (rhino3dm, MIT; Rhino 8 file version).

One Rhino layer per export layer (fixed layer ids). Buildings and context buildings are capped
``Extrusion`` solids (holes as inner profiles); flat layers are closed polylines (one per ring);
streets and adjacent roads are centre-line polylines. Every object is named with its UPS id, has a
fixed object id (UUID5 of variant id + element id) and carries its attributes as user text
(``height_m``, ``floors``, ``use``, ``bua_m2`` ...). Document user text holds the CRS, the local
origin, the attribution and (when present) the provisional-data notice.

rhino3dm always stamps the file's created/last-edited times, so 3DM output is content-stable (same
layers, ids, names, geometry and user text) but not byte-stable.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from typing import Any

import rhino3dm

from pingala_gateway.exports.model import LAYER_COLOURS, LAYERS, ExportModel, Item

#: rhino3dm's bundled stubs mark writable properties read-only; use it untyped.
r3: Any = rhino3dm
NAMESPACE = uuid.UUID("6b1d0c52-5f6e-4d7a-9a55-70696e67616c")


def stable_uuid(*parts: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, "/".join(parts))


def _polyline(coords: list[Any], z: float = 0.0) -> Any:
    return r3.PolylineCurve([r3.Point3d(c[0], c[1], z) for c in coords])


def _attributes(model: ExportModel, item: Item, layer_index: int, part: int) -> Any:
    attrs = r3.ObjectAttributes()
    attrs.LayerIndex = layer_index
    attrs.Name = item.id
    attrs.Id = stable_uuid(model.variant_id, item.layer, item.id, str(part))
    attrs.SetUserString("pingala_id", item.id)
    attrs.SetUserString("layer", item.layer)
    for key, value in sorted(item.attributes.items()):
        if value is not None:
            attrs.SetUserString(key, str(value))
    return attrs


def write_3dm(model: ExportModel) -> bytes:
    doc = r3.File3dm()
    doc.ApplicationName = "Pingala"
    doc.ApplicationDetails = "Pingala urban fabric engine export"
    doc.Settings.ModelUnitSystem = r3.UnitSystem.Meters
    doc.Settings.ModelAbsoluteTolerance = 0.001
    doc.Strings["pingala.variant_id"] = model.variant_id
    doc.Strings["pingala.crs"] = model.crs
    doc.Strings["pingala.origin_easting"] = f"{model.origin[0]:.0f}"
    doc.Strings["pingala.origin_northing"] = f"{model.origin[1]:.0f}"
    doc.Strings["pingala.georeference"] = model.georef_text()
    doc.Strings["pingala.attribution"] = model.attribution
    if model.notice:
        doc.Strings["pingala.data_notice"] = model.notice

    indices: dict[str, int] = {}
    for name in LAYERS:
        layer = r3.Layer()
        layer.Name = name
        layer.Id = stable_uuid("layer", name)
        red, green, blue = LAYER_COLOURS[name]
        layer.Color = (red, green, blue, 255)
        indices[name] = doc.Layers.Add(layer)

    for item in model.items():
        index = indices[item.layer]
        if item.line is not None:
            line = model.local_line(item.line)
            doc.Objects.AddCurve(_polyline(list(line.coords)), _attributes(model, item, index, 0))
            continue
        for part, poly in enumerate(model.local_polygon(p) for p in item.polygons):
            if item.height > 0:
                ext = r3.Extrusion.Create(
                    _polyline(list(poly.exterior.coords), item.base),
                    item.height - item.base,
                    True,
                )
                for ring in poly.interiors:
                    ext.AddInnerProfile(_polyline(list(ring.coords), item.base))
                doc.Objects.AddExtrusion(ext, _attributes(model, item, index, part))
            else:
                for ring_no, ring in enumerate([poly.exterior, *poly.interiors]):
                    attrs = _attributes(model, item, index, part * 1000 + ring_no)
                    if ring_no:
                        attrs.SetUserString("ring", "hole")
                    doc.Objects.AddCurve(_polyline(list(ring.coords)), attrs)

    fd, path = tempfile.mkstemp(suffix=".3dm")
    os.close(fd)
    try:
        if not doc.Write(path, 8):
            raise RuntimeError("rhino3dm could not write the 3DM file")
        with open(path, "rb") as fh:
            return fh.read()
    finally:
        os.unlink(path)
