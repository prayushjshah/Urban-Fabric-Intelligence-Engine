"""Format-neutral export model: one list of named layers shared by every writer.

Layers (same names, same order, in every format): ``Site``, ``Blocks``, ``Plots``, ``Buildings``,
``Streets``, ``Open space``, ``Context``. Each item keeps its UPS id (object name in 3DM/glTF/OBJ,
XDATA in DXF, ``Name`` + ``Tag`` in IFC, ``id`` in GeoJSON/XLSX), so counts and ids can be checked
across files.

Units and origin: metres. GeoJSON keeps the site CRS coordinates (e.g. ``EPSG:32643``). The CAD/3D
formats (3DM, DXF, glTF, OBJ, IFC) use a **local origin** so big UTM numbers don't cost float
precision: ``local = crs - origin`` where ``origin`` is the south-west corner of the site boundary's
bounding box rounded down to whole metres. The origin and CRS are written into every file (3DM
document strings, DXF custom header properties, glTF ``asset.extras``, OBJ header comment, IFC
``IfcMapConversion`` + ``IfcProjectedCRS``, XLSX "About" sheet, PDF provenance page).

Geometry is the own-kernel output as-is; the only processing here is Shapely triangulation and
prism extrusion for the mesh formats (no Rhino.Compute, no network). Simplifications written into
the bundle: buildings are single prisms of ``height_m`` (stepbacks and arcades are attributes, not
geometry, matching how the kernel counts built-up area: footprint x floors); a tower on a parking
podium (RFC-0007) is a prism from its ``base_m`` up to ``height_m`` and the podium is its own
building with ``structure = podium`` (its floor area is FSI-exempt); streets are centre
lines in CAD/GIS formats and right-of-way ribbons (centre line buffered by ``row_width_m / 2``) in
mesh formats; flat layers sit a few millimetres apart so viewers don't flicker.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

import shapely
from shapely.geometry import LineString, MultiPolygon, Polygon, shape
from shapely.geometry.polygon import orient

LAYERS: tuple[str, ...] = (
    "Site",
    "Blocks",
    "Plots",
    "Buildings",
    "Streets",
    "Open space",
    "Context",
)
#: RGB per layer (0-255), shared by every format that has colours.
LAYER_COLOURS: dict[str, tuple[int, int, int]] = {
    "Site": (120, 120, 120),
    "Blocks": (190, 170, 140),
    "Plots": (215, 200, 170),
    "Buildings": (235, 225, 205),
    "Streets": (90, 90, 95),
    "Open space": (110, 170, 100),
    "Context": (175, 175, 180),
}
#: Height of each flat layer above ground in mesh formats (m), so surfaces don't z-fight.
FLAT_Z: dict[str, float] = {
    "Site": 0.0,
    "Blocks": 0.01,
    "Plots": 0.02,
    "Streets": 0.03,
    "Open space": 0.04,
}
#: Height used for a context building whose height is unknown (flagged ``height_estimated``).
DEFAULT_CONTEXT_HEIGHT_M = 3.0
#: Fixed timestamp written wherever a format insists on one (byte-stable repeat exports).
FIXED_TIMESTAMP = "2000-01-01T00:00:00"


@dataclass(frozen=True)
class Item:
    """One exported element. ``height`` > 0 means a prism (buildings, context buildings) from
    ``base`` (a tower's podium height, RFC-0007; 0 on the ground) up to ``height``."""

    id: str
    layer: str
    polygons: tuple[Polygon, ...] = ()
    line: LineString | None = None
    height: float = 0.0
    attributes: dict[str, Any] = field(default_factory=dict)
    base: float = 0.0

    @property
    def is_podium(self) -> bool:
        return self.attributes.get("structure") == "podium"


@dataclass
class ExportModel:
    variant_id: str
    crs: str
    origin: tuple[float, float]
    layers: dict[str, list[Item]]
    notice: str | None
    attribution: str

    def items(self) -> list[Item]:
        return [item for layer in LAYERS for item in self.layers[layer]]

    def counts(self) -> dict[str, int]:
        return {layer: len(self.layers[layer]) for layer in LAYERS}

    def local_polygon(self, poly: Polygon) -> Polygon:
        ox, oy = self.origin
        return shapely.transform(poly, lambda c: c - [ox, oy])

    def local_line(self, line: LineString) -> LineString:
        ox, oy = self.origin
        return shapely.transform(line, lambda c: c - [ox, oy])

    def georef_text(self) -> str:
        return (
            f"Units: metres. CRS: {self.crs}. Local origin (easting, northing) = "
            f"({self.origin[0]:.0f}, {self.origin[1]:.0f}); model x/y = CRS x/y minus the origin."
        )


def _polygons(geometry: dict[str, Any]) -> tuple[Polygon, ...]:
    geom = shape(geometry)
    parts = list(geom.geoms) if isinstance(geom, MultiPolygon) else [geom]
    return tuple(orient(p, 1.0) for p in parts if isinstance(p, Polygon) and not p.is_empty)


def _origin(site: dict[str, Any] | None, variant: dict[str, Any]) -> tuple[float, float]:
    if site and site.get("boundary"):
        minx, miny, _, _ = shape(site["boundary"]).bounds
    else:
        xs: list[float] = []
        ys: list[float] = []
        for b in variant["blocks"]:
            x0, y0, _, _ = shape(b["geometry"]).bounds
            xs.append(x0)
            ys.append(y0)
        for e in variant["network"]["edges"]:
            x0, y0, _, _ = shape(e["geometry"]).bounds
            xs.append(x0)
            ys.append(y0)
        minx, miny = (min(xs), min(ys)) if xs else (0.0, 0.0)
    return (float(math.floor(minx)), float(math.floor(miny)))


def building_bua(building: dict[str, Any]) -> float:
    """Built-up area as the kernel counts it: footprint area x floors."""
    return round(float(shape(building["footprint"]).area) * int(building["floors"]), 1)


def build_model(
    variant: dict[str, Any],
    site: dict[str, Any] | None,
    notice: str | None,
    attribution: str,
) -> ExportModel:
    layers: dict[str, list[Item]] = {layer: [] for layer in LAYERS}
    if site and site.get("boundary"):
        layers["Site"].append(
            Item(
                id=site["id"],
                layer="Site",
                polygons=_polygons(site["boundary"]),
                attributes={"area_ha": site.get("area_ha"), "crs": site.get("crs")},
            )
        )
    for block in variant["blocks"]:
        layers["Blocks"].append(
            Item(
                id=block["id"],
                layer="Blocks",
                polygons=_polygons(block["geometry"]),
                attributes={"courtyard": bool(block.get("courtyard", False))},
            )
        )
    for parcel in variant["parcels"]:
        polys = _polygons(parcel["geometry"])
        layers["Plots"].append(
            Item(
                id=parcel["id"],
                layer="Plots",
                polygons=polys,
                attributes={
                    "block_id": parcel["block_id"],
                    "area_m2": round(sum(p.area for p in polys), 1),
                    "frontage_m": parcel.get("frontage_m"),
                    "depth_m": parcel.get("depth_m"),
                },
            )
        )
    for building in variant["buildings"]:
        polys = _polygons(building["footprint"])
        attributes: dict[str, Any] = {
            "parcel_id": building["parcel_id"],
            "use": building["use"],
            "height_m": building["height_m"],
            "floors": building["floors"],
            "footprint_m2": round(sum(p.area for p in polys), 1),
            "bua_m2": building_bua(building),
        }
        # RFC-0007, written only when set so podium-free designs export as before
        base = float(building.get("base_m") or 0.0)
        if base > 0:
            attributes["base_m"] = base
        if building.get("structure", "building") != "building":
            attributes["structure"] = building["structure"]
            attributes["fsi_exempt"] = True
        layers["Buildings"].append(
            Item(
                id=building["id"],
                layer="Buildings",
                polygons=polys,
                height=float(building["height_m"]),
                attributes=attributes,
                base=min(base, float(building["height_m"])),
            )
        )
    for edge in variant["network"]["edges"]:
        layers["Streets"].append(
            Item(
                id=edge["id"],
                layer="Streets",
                line=LineString(edge["geometry"]["coordinates"]),
                attributes={
                    "class": edge["class"],
                    "row_width_m": edge["row_width_m"],
                    "carriageway_m": edge.get("carriageway_m"),
                    "footpath_m": edge.get("footpath_m"),
                },
            )
        )
    for space in variant["open_spaces"]:
        polys = _polygons(space["geometry"])
        layers["Open space"].append(
            Item(
                id=space["id"],
                layer="Open space",
                polygons=polys,
                attributes={"kind": space["kind"], "area_m2": round(sum(p.area for p in polys), 1)},
            )
        )
    context = (site or {}).get("context") or {}
    for i, road in enumerate(context.get("adjacent_roads", [])):
        layers["Context"].append(
            Item(
                id=f"ctx-road-{i + 1}",
                layer="Context",
                line=LineString(road["geometry"]["coordinates"]),
                attributes={
                    "kind": "adjacent_road",
                    "class": road["class"],
                    "row_width_m": road["width_m"],
                    "width_estimated": bool(road.get("width_estimated", False)),
                    "name": road.get("name", ""),
                },
            )
        )
    for i, nb in enumerate(context.get("neighbours", [])):
        estimated = nb.get("height_m") is None or bool(nb.get("height_estimated", False))
        height = float(nb.get("height_m") or DEFAULT_CONTEXT_HEIGHT_M)
        layers["Context"].append(
            Item(
                id=f"ctx-building-{i + 1}",
                layer="Context",
                polygons=_polygons(nb["footprint"]),
                height=max(height, 0.1),
                attributes={
                    "kind": "neighbour",
                    "height_m": height,
                    "height_estimated": estimated,
                },
            )
        )
    return ExportModel(
        variant_id=variant["id"],
        crs=(site or {}).get("crs") or "unknown (site CRS)",
        origin=_origin(site, variant),
        layers=layers,
        notice=notice,
        attribution=attribution,
    )


# ---------------------------------------------------------------------------------------------
# Meshes (own code; Shapely triangulation)


@dataclass
class Mesh:
    vertices: list[tuple[float, float, float]]
    faces: list[tuple[int, int, int]]


def _ccw(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> bool:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) > 0


def triangles(poly: Polygon) -> list[tuple[tuple[float, float], ...]]:
    """Counter-clockwise triangles covering ``poly`` (holes respected), in a stable order."""
    out: list[tuple[tuple[float, float], ...]] = []
    for tri in shapely.constrained_delaunay_triangles(poly).geoms:
        a, b, c = (tuple(map(float, xy)) for xy in list(tri.exterior.coords)[:3])
        if abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) < 1e-9:
            continue
        out.append((a, b, c) if _ccw(a, b, c) else (a, c, b))  # type: ignore[arg-type]
    return sorted(out)


class _Builder:
    def __init__(self) -> None:
        self.vertices: list[tuple[float, float, float]] = []
        self.faces: list[tuple[int, int, int]] = []
        self._index: dict[tuple[float, float, float], int] = {}

    def v(self, x: float, y: float, z: float) -> int:
        key = (round(x, 4), round(y, 4), round(z, 4))
        if key not in self._index:
            self._index[key] = len(self.vertices)
            self.vertices.append(key)
        return self._index[key]

    def mesh(self) -> Mesh:
        return Mesh(self.vertices, self.faces)


def prism(polys: tuple[Polygon, ...], z0: float, z1: float) -> Mesh:
    """Closed prism(s): bottom, top and walls, outward-facing (right-hand rule)."""
    m = _Builder()
    for poly in polys:
        for a, b, c in triangles(poly):
            m.faces.append((m.v(*a, z1), m.v(*b, z1), m.v(*c, z1)))
            m.faces.append((m.v(*a, z0), m.v(*c, z0), m.v(*b, z0)))
        rings = [orient(poly, 1.0).exterior, *orient(poly, 1.0).interiors]
        for ring in rings:
            coords = list(ring.coords)
            for (x1, y1), (x2, y2) in pairwise(coords):
                p1, p2 = m.v(x1, y1, z0), m.v(x2, y2, z0)
                q1, q2 = m.v(x1, y1, z1), m.v(x2, y2, z1)
                m.faces.append((p1, p2, q2))
                m.faces.append((p1, q2, q1))
    return m.mesh()


def flat(polys: tuple[Polygon, ...], z: float) -> Mesh:
    m = _Builder()
    for poly in polys:
        for a, b, c in triangles(poly):
            m.faces.append((m.v(*a, z), m.v(*b, z), m.v(*c, z)))
    return m.mesh()


def ribbon(line: LineString, width: float) -> tuple[Polygon, ...]:
    geom = line.buffer(max(width, 0.1) / 2, cap_style="flat", join_style="mitre")
    parts = list(geom.geoms) if isinstance(geom, MultiPolygon) else [geom]
    return tuple(orient(p, 1.0) for p in parts if isinstance(p, Polygon) and not p.is_empty)


def item_mesh(model: ExportModel, item: Item) -> Mesh:
    """The local-coordinate mesh of an item for glTF/OBJ."""
    if item.line is not None:
        polys = ribbon(model.local_line(item.line), float(item.attributes.get("row_width_m") or 1))
        return flat(polys, FLAT_Z["Streets"])
    polys = tuple(model.local_polygon(p) for p in item.polygons)
    if item.height > 0:
        return prism(polys, item.base, item.height)
    return flat(polys, FLAT_Z.get(item.layer, 0.0))
