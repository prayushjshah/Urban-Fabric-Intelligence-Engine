"""glTF 2.0 binary (GLB) writer (pygltflib, MIT).

Scene tree: one root node ``Pingala variant`` → one node per export layer (named exactly like the
layer) → one node + mesh per element (named with its UPS id, attributes in ``extras``). One
unlit-looking PBR material per layer. glTF is Y-up: local model (x, y, z) → glTF (x, z, -y), in
metres. ``asset.extras`` holds the CRS, the local origin, the attribution and (when present) the
provisional-data notice. Output is byte-identical for the same variant.
"""

from __future__ import annotations

import struct
from typing import Any

import pygltflib as g

from pingala_gateway.exports.model import LAYER_COLOURS, LAYERS, ExportModel, Mesh, item_mesh

ROOT_NAME = "Pingala variant"


def _to_gltf(vertex: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = vertex
    return (x, z, -y)


def write_glb(model: ExportModel) -> bytes:
    blob = bytearray()
    accessors: list[g.Accessor] = []
    views: list[g.BufferView] = []
    meshes: list[g.Mesh] = []
    nodes: list[g.Node] = [g.Node(name=ROOT_NAME, children=[])]
    materials = []
    for name in LAYERS:
        red, green, blue = (c / 255 for c in LAYER_COLOURS[name])
        materials.append(
            g.Material(
                name=name,
                pbrMetallicRoughness=g.PbrMetallicRoughness(
                    baseColorFactor=[red, green, blue, 1.0], metallicFactor=0.0, roughnessFactor=0.9
                ),
                doubleSided=True,
            )
        )

    def add_view(data: bytes, target: int) -> int:
        while len(blob) % 4:
            blob.append(0)
        views.append(
            g.BufferView(buffer=0, byteOffset=len(blob), byteLength=len(data), target=target)
        )
        blob.extend(data)
        return len(views) - 1

    def add_mesh(mesh: Mesh, name: str, material: int) -> int | None:
        if not mesh.faces:
            return None
        verts = [_to_gltf(v) for v in mesh.vertices]
        pos = add_view(b"".join(struct.pack("<3f", *v) for v in verts), g.ARRAY_BUFFER)
        mins = [min(v[i] for v in verts) for i in range(3)]
        maxs = [max(v[i] for v in verts) for i in range(3)]
        accessors.append(
            g.Accessor(
                bufferView=pos,
                componentType=g.FLOAT,
                count=len(verts),
                type=g.VEC3,
                min=[float(struct.unpack("<f", struct.pack("<f", m))[0]) for m in mins],
                max=[float(struct.unpack("<f", struct.pack("<f", m))[0]) for m in maxs],
            )
        )
        pos_acc = len(accessors) - 1
        idx = add_view(b"".join(struct.pack("<3I", *f) for f in mesh.faces), g.ELEMENT_ARRAY_BUFFER)
        accessors.append(
            g.Accessor(
                bufferView=idx,
                componentType=g.UNSIGNED_INT,
                count=len(mesh.faces) * 3,
                type=g.SCALAR,
            )
        )
        meshes.append(
            g.Mesh(
                name=name,
                primitives=[
                    g.Primitive(
                        attributes=g.Attributes(POSITION=pos_acc),
                        indices=len(accessors) - 1,
                        material=material,
                    )
                ],
            )
        )
        return len(meshes) - 1

    for layer_no, layer in enumerate(LAYERS):
        layer_node = g.Node(name=layer, children=[], extras={"layer": layer})
        nodes.append(layer_node)
        nodes[0].children.append(len(nodes) - 1)
        for item in model.layers[layer]:
            mesh_index = add_mesh(item_mesh(model, item), item.id, layer_no)
            extras: dict[str, Any] = {"pingala_id": item.id, "layer": layer}
            extras.update({k: v for k, v in sorted(item.attributes.items()) if v is not None})
            node = g.Node(name=item.id, extras=extras)
            if mesh_index is not None:
                node.mesh = mesh_index
            nodes.append(node)
            layer_node.children.append(len(nodes) - 1)

    for node in nodes:
        if not node.children:
            node.children = None  # glTF: children needs >= 1 item
    asset_extras: dict[str, Any] = {
        "variant_id": model.variant_id,
        "crs": model.crs,
        "origin": [model.origin[0], model.origin[1]],
        "up_axis": "Y (glTF); model north = -Z",
        "georeference": model.georef_text(),
        "attribution": model.attribution,
    }
    if model.notice:
        asset_extras["data_notice"] = model.notice
    while len(blob) % 4:
        blob.append(0)
    gltf = g.GLTF2(
        asset=g.Asset(generator="Pingala", version="2.0", copyright=model.attribution),
        scene=0,
        scenes=[g.Scene(name=ROOT_NAME, nodes=[0])],
        nodes=nodes,
        meshes=meshes,
        materials=materials,
        accessors=accessors,
        bufferViews=views,
        buffers=[g.Buffer(byteLength=len(blob))],
    )
    gltf.asset.extras = asset_extras
    gltf.set_binary_blob(bytes(blob))
    return b"".join(gltf.save_to_bytes())
