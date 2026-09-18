"""DXF writer (ezdxf, MIT; AutoCAD 2018 / R2018 format).

One DXF layer per export layer (true colours). Polygons are closed LWPOLYLINEs (one per ring);
buildings and context buildings carry ``thickness`` = height so AutoCAD shows 2.5D massing.
Streets and adjacent roads are open LWPOLYLINE centre lines. Every entity carries XDATA under the
``PINGALA`` application id: its UPS id followed by ``key=value`` attribute strings. Units are
metres (``$INSUNITS`` = 6); CRS and local origin are custom drawing properties.

Header dates and GUIDs are fixed, so repeat exports are byte-identical.
"""

from __future__ import annotations

import io
import threading
from typing import Any

import ezdxf as _ezdxf

from pingala_gateway.exports.model import LAYER_COLOURS, LAYERS, ExportModel, Item

ezdxf: Any = _ezdxf  # ezdxf does not re-export ``new`` / ``options`` for type checkers
APPID = "PINGALA"
_FIXED_META_LOCK = threading.Lock()


def _xdata(item: Item) -> list[tuple[int, str]]:
    tags: list[tuple[int, str]] = [(1000, item.id)]
    for key, value in sorted(item.attributes.items()):
        if value is not None:
            tags.append((1000, f"{key}={value}"[:255]))
    return tags


def _drawing(model: ExportModel) -> Any:
    doc = ezdxf.new("R2018", setup=False)
    doc.units = 6  # metres
    doc.header["$MEASUREMENT"] = 1
    doc.appids.add(APPID)
    props = doc.header.custom_vars
    props.append("pingala.variant_id", model.variant_id)
    props.append("pingala.crs", model.crs)
    props.append("pingala.origin_easting", f"{model.origin[0]:.0f}")
    props.append("pingala.origin_northing", f"{model.origin[1]:.0f}")
    props.append("pingala.georeference", model.georef_text())
    props.append("pingala.attribution", model.attribution)
    if model.notice:
        props.append("pingala.data_notice", model.notice)

    for name in LAYERS:
        layer = doc.layers.add(name)
        layer.rgb = LAYER_COLOURS[name]

    msp = doc.modelspace()
    for item in model.items():
        attribs = {"layer": item.layer}
        if item.line is not None:
            coords = list(model.local_line(item.line).coords)
            entity = msp.add_lwpolyline([(x, y) for x, y, *_ in coords], dxfattribs=attribs)
            entity.set_xdata(APPID, _xdata(item))
            continue
        for poly in (model.local_polygon(p) for p in item.polygons):
            for ring in [poly.exterior, *poly.interiors]:
                points = [(x, y) for x, y, *_ in list(ring.coords)[:-1]]
                entity = msp.add_lwpolyline(points, close=True, dxfattribs=attribs)
                if item.height > 0:
                    if item.base > 0:  # a tower on its podium (RFC-0007)
                        entity.dxf.elevation = item.base
                    entity.dxf.thickness = item.height - item.base
                entity.set_xdata(APPID, _xdata(item))
    return doc


def write_dxf(model: ExportModel) -> bytes:
    stream = io.StringIO()
    with _FIXED_META_LOCK:
        previous = ezdxf.options.write_fixed_meta_data_for_testing
        ezdxf.options.write_fixed_meta_data_for_testing = True
        try:
            _drawing(model).write(stream)
        finally:
            ezdxf.options.write_fixed_meta_data_for_testing = previous
    return stream.getvalue().encode("utf-8")
