"""Wavefront OBJ + MTL writer (plain text, no dependency), delivered as one ZIP.

``model_obj.zip`` holds ``model.obj`` and ``model.mtl``. Each element is an ``o <UPS id>`` inside
a ``g <layer>`` group, with ``usemtl <layer>``. OBJ group and material names cannot contain spaces,
so spaces become underscores (``Open space`` → ``Open_space``); the header comment maps them back.
Units: metres, Z-up local coordinates (see the header for the CRS and local origin). OBJ has no
attribute slots, so element attributes are written as ``# attr`` comments after each ``o`` line.
The ZIP uses fixed entry timestamps, so repeat exports are byte-identical.
"""

from __future__ import annotations

import io
import zipfile

from pingala_gateway.exports.model import LAYER_COLOURS, LAYERS, ExportModel, item_mesh

ZIP_DATE = (2000, 1, 1, 0, 0, 0)


def obj_name(layer: str) -> str:
    return layer.replace(" ", "_")


def stable_zip(entries: list[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    return buffer.getvalue()


def _fmt(value: float) -> str:
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def write_obj(model: ExportModel) -> tuple[str, str]:
    header = [
        *([f"# NOTICE: {model.notice}"] if model.notice else []),
        f"# Pingala export of variant {model.variant_id}",
        f"# {model.georef_text()} Z is up.",
        "# Layers (group names): " + "; ".join(f"{obj_name(layer)} = {layer}" for layer in LAYERS),
        f"# Attribution: {model.attribution}",
    ]
    lines = [*header, "mtllib model.mtl"]
    offset = 1
    for layer in LAYERS:
        items = model.layers[layer]
        if not items:
            continue
        lines += [f"g {obj_name(layer)}", f"usemtl {obj_name(layer)}"]
        for item in items:
            mesh = item_mesh(model, item)
            lines.append(f"o {item.id}")
            for key, value in sorted(item.attributes.items()):
                if value is not None:
                    lines.append(f"# attr {key}={value}")
            lines += [f"v {_fmt(x)} {_fmt(y)} {_fmt(z)}" for x, y, z in mesh.vertices]
            lines += [f"f {a + offset} {b + offset} {c + offset}" for a, b, c in mesh.faces]
            offset += len(mesh.vertices)
    mtl = [f"# Pingala materials, one per layer. Attribution: {model.attribution}"]
    for layer in LAYERS:
        red, green, blue = (c / 255 for c in LAYER_COLOURS[layer])
        mtl += [
            f"newmtl {obj_name(layer)}",
            f"Kd {red:.4f} {green:.4f} {blue:.4f}",
            "Ka 0 0 0",
            "d 1",
            "illum 1",
        ]
    return "\n".join(lines) + "\n", "\n".join(mtl) + "\n"


def write_obj_zip(model: ExportModel) -> bytes:
    obj, mtl = write_obj(model)
    return stable_zip([("model.obj", obj.encode()), ("model.mtl", mtl.encode())])
