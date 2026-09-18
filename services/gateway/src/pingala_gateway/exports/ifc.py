"""IFC4 writer: a small own STEP (ISO 10303-21) serializer, no native dependency.

Spatial tree: ``IfcProject`` → ``IfcSite`` (named with the site id) → one ``IfcBuilding`` per
generated building (named with its UPS id) → ``IfcBuildingStorey`` stubs, one per floor at
``floor x height_m / floors`` → an ``IfcBuildingElementProxy`` massing solid (``ObjectType``
``Massing``) in the ground storey. A tower on a parking podium (RFC-0007) starts at its ``base_m``
(storeys and solid above the podium); the podium is its own building whose solid has ``ObjectType``
``Podium`` and sits on the extra presentation layer ``Podiums`` (present only when the design has
podiums; its floor area is FSI-exempt, ``fsi_exempt`` in the property set). Blocks, plots and open
space are ``IfcGeographicElement`` slabs
(5 cm, ``ObjectType`` = layer), streets and adjacent roads ``IfcCivilElement`` right-of-way slabs,
context buildings ``IfcBuildingElementProxy`` (``ObjectType`` ``Context building``); all contained
in the site. Geometry is ``IfcExtrudedAreaSolid`` from the footprint (holes as voids).

Every element has ``Name`` = UPS id and a ``Pingala_Element`` property set (``pingala_id``,
``layer`` and its attributes: ``height_m``, ``floors``, ``use``, ``bua_m2`` ...). Layers are
``IfcPresentationLayerAssignment`` with the shared layer names. Units: metre / m² / m³.
Georeference: ``IfcMapConversion`` (eastings/northings = local origin) to ``IfcProjectedCRS``
named with the site CRS. Header timestamp and every ``GlobalId`` are fixed per variant, so repeat
exports are byte-identical.

Why an own writer instead of IfcOpenShell: the output is a plain STEP text file, so a small
serializer keeps the gateway free of a large native, LGPL-licensed runtime dependency and gives
full control over entity order and ids (byte-stable output). IfcOpenShell remains the independent
reader and schema/EXPRESS-rule validator in the tests (a dev dependency, run in a child process).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from shapely.geometry import Polygon

from pingala_gateway.exports.model import (
    FIXED_TIMESTAMP,
    FLAT_Z,
    LAYERS,
    ExportModel,
    Item,
    ribbon,
)

NAMESPACE = uuid.UUID("0b8e3f1a-7c0d-4e53-9f0e-69666370696e")
SLAB_M = 0.05
#: extra presentation layer for parking podiums (RFC-0007), only written when a design has one
PODIUM_LAYER = "Podiums"
ELEMENT_CLASS = {
    "Blocks": "IFCGEOGRAPHICELEMENT",
    "Plots": "IFCGEOGRAPHICELEMENT",
    "Open space": "IFCGEOGRAPHICELEMENT",
    "Streets": "IFCCIVILELEMENT",
}
_B64 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"
_ROOT = ("GlobalId", "OwnerHistory", "Name", "Description")
_PRODUCT = (*_ROOT, "ObjectType", "ObjectPlacement", "Representation")
_SPATIAL = (*_PRODUCT, "LongName", "CompositionType")
#: Attribute order of every entity written (IFC4 ADD2 TC1). ``*`` marks derived attributes.
ATTRS: dict[str, tuple[str, ...]] = {
    "IFCPROJECT": (
        *_ROOT,
        "ObjectType",
        "LongName",
        "Phase",
        "RepresentationContexts",
        "UnitsInContext",
    ),
    "IFCSIUNIT": ("*Dimensions", "UnitType", "Prefix", "Name"),
    "IFCUNITASSIGNMENT": ("Units",),
    "IFCGEOMETRICREPRESENTATIONCONTEXT": (
        "ContextIdentifier",
        "ContextType",
        "CoordinateSpaceDimension",
        "Precision",
        "WorldCoordinateSystem",
        "TrueNorth",
    ),
    "IFCGEOMETRICREPRESENTATIONSUBCONTEXT": (
        "ContextIdentifier",
        "ContextType",
        "*CoordinateSpaceDimension",
        "*Precision",
        "*WorldCoordinateSystem",
        "*TrueNorth",
        "ParentContext",
        "TargetScale",
        "TargetView",
        "UserDefinedTargetView",
    ),
    "IFCPROJECTEDCRS": (
        "Name",
        "Description",
        "GeodeticDatum",
        "VerticalDatum",
        "MapProjection",
        "MapZone",
        "MapUnit",
    ),
    "IFCMAPCONVERSION": (
        "SourceCRS",
        "TargetCRS",
        "Eastings",
        "Northings",
        "OrthogonalHeight",
        "XAxisAbscissa",
        "XAxisOrdinate",
        "Scale",
    ),
    "IFCSITE": (
        *_SPATIAL,
        "RefLatitude",
        "RefLongitude",
        "RefElevation",
        "LandTitleNumber",
        "SiteAddress",
    ),
    "IFCBUILDING": (*_SPATIAL, "ElevationOfRefHeight", "ElevationOfTerrain", "BuildingAddress"),
    "IFCBUILDINGSTOREY": (*_SPATIAL, "Elevation"),
    "IFCBUILDINGELEMENTPROXY": (*_PRODUCT, "Tag", "PredefinedType"),
    "IFCGEOGRAPHICELEMENT": (*_PRODUCT, "Tag", "PredefinedType"),
    "IFCCIVILELEMENT": (*_PRODUCT, "Tag"),
    "IFCLOCALPLACEMENT": ("PlacementRelTo", "RelativePlacement"),
    "IFCAXIS2PLACEMENT3D": ("Location", "Axis", "RefDirection"),
    "IFCCARTESIANPOINT": ("Coordinates",),
    "IFCDIRECTION": ("DirectionRatios",),
    "IFCPOLYLINE": ("Points",),
    "IFCARBITRARYCLOSEDPROFILEDEF": ("ProfileType", "ProfileName", "OuterCurve"),
    "IFCARBITRARYPROFILEDEFWITHVOIDS": ("ProfileType", "ProfileName", "OuterCurve", "InnerCurves"),
    "IFCEXTRUDEDAREASOLID": ("SweptArea", "Position", "ExtrudedDirection", "Depth"),
    "IFCSHAPEREPRESENTATION": (
        "ContextOfItems",
        "RepresentationIdentifier",
        "RepresentationType",
        "Items",
    ),
    "IFCPRODUCTDEFINITIONSHAPE": ("Name", "Description", "Representations"),
    "IFCRELAGGREGATES": (*_ROOT, "RelatingObject", "RelatedObjects"),
    "IFCRELCONTAINEDINSPATIALSTRUCTURE": (*_ROOT, "RelatedElements", "RelatingStructure"),
    "IFCPROPERTYSINGLEVALUE": ("Name", "Description", "NominalValue", "Unit"),
    "IFCPROPERTYSET": (*_ROOT, "HasProperties"),
    "IFCRELDEFINESBYPROPERTIES": (*_ROOT, "RelatedObjects", "RelatingPropertyDefinition"),
    "IFCPRESENTATIONLAYERASSIGNMENT": ("Name", "Description", "AssignedItems", "Identifier"),
}


def compress_guid(value: uuid.UUID) -> str:
    """The 22-character IFC GlobalId form of a UUID (buildingSMART base-64 alphabet)."""
    data = value.bytes

    def b64(number: int, length: int) -> str:
        return "".join(_B64[(number // 64**i) % 64] for i in range(length))[::-1]

    parts = [b64(data[0], 2)]
    parts += [b64((data[i] << 16) + (data[i + 1] << 8) + data[i + 2], 4) for i in range(1, 16, 3)]
    return "".join(parts)


@dataclass(frozen=True)
class Enum:
    value: str


@dataclass(frozen=True)
class Typed:
    """A typed select value such as ``IFCLABEL('x')``."""

    type: str
    value: Any


class Entity:
    def __init__(self, number: int, type_name: str, values: dict[str, Any]) -> None:
        unknown = set(values) - {a.lstrip("*") for a in ATTRS[type_name]}
        if unknown:
            raise ValueError(f"{type_name} has no attribute(s) {sorted(unknown)}")
        self.number = number
        self.type = type_name
        self.values = values

    def __setitem__(self, name: str, value: Any) -> None:
        self.values[name] = value


def _string(text: str) -> str:
    out = []
    for ch in text:
        code = ord(ch)
        if ch == "'":
            out.append("''")
        elif ch == "\\":
            out.append("\\\\")
        elif 32 <= code < 127:
            out.append(ch)
        elif code > 0xFFFF:
            out.append(f"\\X4\\{code:08X}\\X0\\")
        else:
            out.append(f"\\X2\\{code:04X}\\X0\\")
    return "'" + "".join(out) + "'"


def _real(value: float) -> str:
    text = repr(float(value))
    if "e" in text:
        mantissa, exponent = text.split("e")
        return f"{mantissa if '.' in mantissa else mantissa + '.'}E{exponent}"
    return text


def _encode(value: Any) -> str:
    if value is None:
        return "$"
    if isinstance(value, Entity):
        return f"#{value.number}"
    if isinstance(value, Enum):
        return f".{value.value}."
    if isinstance(value, Typed):
        return f"{value.type}({_encode(value.value)})"
    if isinstance(value, bool):
        return ".T." if value else ".F."
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _real(value)
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, list | tuple):
        return "(" + ",".join(_encode(v) for v in value) + ")"
    raise TypeError(f"cannot write {value!r} to IFC")


class StepFile:
    def __init__(self) -> None:
        self.entities: list[Entity] = []

    def add(self, type_name: str, **values: Any) -> Entity:
        entity = Entity(len(self.entities) + 1, type_name, values)
        self.entities.append(entity)
        return entity

    def serialize(self, name: str, description: str) -> str:
        lines = [
            "ISO-10303-21;",
            "HEADER;",
            f"FILE_DESCRIPTION(({_string(description)}),'2;1');",
            f"FILE_NAME({_string(name)},{_string(FIXED_TIMESTAMP)},('Pingala'),('Pingala'),"
            "'Pingala export','Pingala urban fabric engine','');",
            "FILE_SCHEMA(('IFC4'));",
            "ENDSEC;",
            "DATA;",
        ]
        for entity in self.entities:
            args = [
                "*" if attr.startswith("*") else _encode(entity.values.get(attr))
                for attr in ATTRS[entity.type]
            ]
            lines.append(f"#{entity.number}={entity.type}({','.join(args)});")
        lines += ["ENDSEC;", "END-ISO-10303-21;"]
        return "\n".join(lines) + "\n"


def _property_value(value: Any) -> Typed:
    if isinstance(value, bool):
        return Typed("IFCBOOLEAN", value)
    if isinstance(value, int):
        return Typed("IFCINTEGER", value)
    if isinstance(value, float):
        return Typed("IFCREAL", value)
    return Typed("IFCLABEL", str(value))


class _Writer:
    def __init__(self, model: ExportModel) -> None:
        self.model = model
        self.f = StepFile()
        self.layer_items: dict[str, list[Entity]] = {layer: [] for layer in (*LAYERS, PODIUM_LAYER)}
        self.body: Entity | None = None

    # -- geometry -------------------------------------------------------------------------
    def point3(self, x: float, y: float, z: float) -> Entity:
        return self.f.add("IFCCARTESIANPOINT", Coordinates=(float(x), float(y), float(z)))

    def axis(self, z: float = 0.0) -> Entity:
        return self.f.add("IFCAXIS2PLACEMENT3D", Location=self.point3(0, 0, z))

    def placement(self, z: float = 0.0) -> Entity:
        return self.f.add("IFCLOCALPLACEMENT", RelativePlacement=self.axis(z))

    def curve(self, ring: Any) -> Entity:
        points = [
            self.f.add("IFCCARTESIANPOINT", Coordinates=(round(c[0], 4), round(c[1], 4)))
            for c in ring.coords
        ]
        return self.f.add("IFCPOLYLINE", Points=points)

    def solid(self, poly: Polygon, z0: float, depth: float) -> Entity:
        outer = self.curve(poly.exterior)
        if poly.interiors:
            profile = self.f.add(
                "IFCARBITRARYPROFILEDEFWITHVOIDS",
                ProfileType=Enum("AREA"),
                OuterCurve=outer,
                InnerCurves=[self.curve(r) for r in poly.interiors],
            )
        else:
            profile = self.f.add(
                "IFCARBITRARYCLOSEDPROFILEDEF", ProfileType=Enum("AREA"), OuterCurve=outer
            )
        return self.f.add(
            "IFCEXTRUDEDAREASOLID",
            SweptArea=profile,
            Position=self.axis(z0),
            ExtrudedDirection=self.f.add("IFCDIRECTION", DirectionRatios=(0.0, 0.0, 1.0)),
            Depth=float(depth),
        )

    def shape(self, layer: str, polys: tuple[Polygon, ...], z0: float, depth: float) -> Entity:
        rep = self.f.add(
            "IFCSHAPEREPRESENTATION",
            ContextOfItems=self.body,
            RepresentationIdentifier="Body",
            RepresentationType="SweptSolid",
            Items=[self.solid(p, z0, depth) for p in polys],
        )
        self.layer_items[layer].append(rep)
        return self.f.add("IFCPRODUCTDEFINITIONSHAPE", Representations=[rep])

    # -- semantics ------------------------------------------------------------------------
    def root(self, type_name: str, name: str | None, **values: Any) -> Entity:
        # GlobalIds are filled deterministically at the end of ``write``.
        return self.f.add(type_name, GlobalId="", Name=name, **values)

    def aggregate(self, parent: Entity, children: list[Entity]) -> None:
        self.root("IFCRELAGGREGATES", None, RelatingObject=parent, RelatedObjects=children)

    def contain(self, structure: Entity, products: list[Entity]) -> None:
        self.root(
            "IFCRELCONTAINEDINSPATIALSTRUCTURE",
            None,
            RelatedElements=products,
            RelatingStructure=structure,
        )

    def pset(self, product: Entity, item: Item) -> None:
        props: dict[str, Any] = {"pingala_id": item.id, "layer": item.layer}
        for key, value in sorted(item.attributes.items()):
            if isinstance(value, bool | int | float | str) and value != "":
                props[key] = value
        values = [
            self.f.add("IFCPROPERTYSINGLEVALUE", Name=key, NominalValue=_property_value(value))
            for key, value in props.items()
        ]
        pset = self.root("IFCPROPERTYSET", "Pingala_Element", HasProperties=values)
        self.root(
            "IFCRELDEFINESBYPROPERTIES",
            None,
            RelatedObjects=[product],
            RelatingPropertyDefinition=pset,
        )

    def element(
        self, type_name: str, item: Item, object_type: str, representation: Entity
    ) -> Entity:
        product = self.root(
            type_name,
            item.id,
            ObjectType=object_type,
            ObjectPlacement=self.placement(),
            Representation=representation,
            Tag=item.id,
        )
        if type_name in ("IFCBUILDINGELEMENTPROXY", "IFCGEOGRAPHICELEMENT"):
            product["PredefinedType"] = Enum("USERDEFINED")
        self.pset(product, item)
        return product

    def write(self) -> bytes:
        f, model = self.f, self.model
        project = self.root(
            "IFCPROJECT",
            f"Pingala variant {model.variant_id}",
            Description=model.notice or "Pingala design export",
            LongName=model.attribution,
        )
        units = [
            f.add("IFCSIUNIT", UnitType=Enum(unit), Name=Enum(name))
            for unit, name in (
                ("LENGTHUNIT", "METRE"),
                ("AREAUNIT", "SQUARE_METRE"),
                ("VOLUMEUNIT", "CUBIC_METRE"),
                ("PLANEANGLEUNIT", "RADIAN"),
            )
        ]
        project["UnitsInContext"] = f.add("IFCUNITASSIGNMENT", Units=units)
        context = f.add(
            "IFCGEOMETRICREPRESENTATIONCONTEXT",
            ContextType="Model",
            CoordinateSpaceDimension=3,
            Precision=1.0e-5,
            WorldCoordinateSystem=self.axis(),
            TrueNorth=f.add("IFCDIRECTION", DirectionRatios=(0.0, 1.0)),
        )
        project["RepresentationContexts"] = [context]
        self.body = f.add(
            "IFCGEOMETRICREPRESENTATIONSUBCONTEXT",
            ContextIdentifier="Body",
            ContextType="Model",
            ParentContext=context,
            TargetView=Enum("MODEL_VIEW"),
        )
        crs = f.add("IFCPROJECTEDCRS", Name=model.crs, Description=model.georef_text())
        f.add(
            "IFCMAPCONVERSION",
            SourceCRS=context,
            TargetCRS=crs,
            Eastings=model.origin[0],
            Northings=model.origin[1],
            OrthogonalHeight=0.0,
            XAxisAbscissa=1.0,
            XAxisOrdinate=0.0,
            Scale=1.0,
        )

        site_item = model.layers["Site"][0] if model.layers["Site"] else None
        site = self.root(
            "IFCSITE",
            site_item.id if site_item else "Site",
            Description=model.georef_text(),
            ObjectPlacement=self.placement(),
            CompositionType=Enum("ELEMENT"),
        )
        if site_item:
            polys = tuple(model.local_polygon(p) for p in site_item.polygons)
            site["Representation"] = self.shape("Site", polys, FLAT_Z["Site"] - SLAB_M, SLAB_M)
            self.pset(site, site_item)
        self.aggregate(project, [site])

        in_site: list[Entity] = []
        buildings: list[Entity] = []
        for layer in LAYERS:
            if layer == "Site":
                continue
            for item in model.layers[layer]:
                if layer == "Buildings":
                    buildings.append(self.building(item))
                    continue
                if item.line is not None:
                    width = float(item.attributes.get("row_width_m") or 1)
                    polys = ribbon(model.local_line(item.line), width)
                    rep = self.shape(layer, polys, FLAT_Z["Streets"], SLAB_M)
                    in_site.append(self.element("IFCCIVILELEMENT", item, layer, rep))
                elif item.height > 0:
                    polys = tuple(model.local_polygon(p) for p in item.polygons)
                    rep = self.shape(layer, polys, 0.0, item.height)
                    in_site.append(
                        self.element("IFCBUILDINGELEMENTPROXY", item, "Context building", rep)
                    )
                else:
                    polys = tuple(model.local_polygon(p) for p in item.polygons)
                    rep = self.shape(layer, polys, FLAT_Z.get(layer, 0.0), SLAB_M)
                    in_site.append(self.element(ELEMENT_CLASS[layer], item, layer, rep))
        if buildings:
            self.aggregate(site, buildings)
        if in_site:
            self.contain(site, in_site)
        for layer in (*LAYERS, PODIUM_LAYER):
            if self.layer_items[layer]:
                f.add(
                    "IFCPRESENTATIONLAYERASSIGNMENT",
                    Name=layer,
                    AssignedItems=self.layer_items[layer],
                )

        for entity in f.entities:
            if "GlobalId" in entity.values:
                key = uuid.uuid5(NAMESPACE, f"{model.variant_id}/{entity.number}")
                entity["GlobalId"] = compress_guid(key)
        return f.serialize("model.ifc", "ViewDefinition [ReferenceView]").encode("ascii")

    def building(self, item: Item) -> Entity:
        model = self.model
        podium = item.is_podium
        building = self.root(
            "IFCBUILDING",
            item.id,
            Description="parking podium" if podium else f"{item.attributes.get('use')} building",
            ObjectPlacement=self.placement(),
            CompositionType=Enum("ELEMENT"),
        )
        floors = int(item.attributes.get("floors") or 1)
        storey_h = (item.height - item.base) / floors
        storeys = [
            self.root(
                "IFCBUILDINGSTOREY",
                f"{item.id} L{level}",
                ObjectPlacement=self.placement(round(item.base + level * storey_h, 3)),
                CompositionType=Enum("ELEMENT"),
                Elevation=float(round(item.base + level * storey_h, 3)),
            )
            for level in range(floors)
        ]
        self.aggregate(building, storeys)
        polys = tuple(model.local_polygon(p) for p in item.polygons)
        layer = PODIUM_LAYER if podium else "Buildings"
        rep = self.shape(layer, polys, item.base, item.height - item.base)
        mass = self.element("IFCBUILDINGELEMENTPROXY", item, "Podium" if podium else "Massing", rep)
        self.contain(storeys[0], [mass])
        self.pset(building, item)
        return building


def write_ifc(model: ExportModel) -> bytes:
    return _Writer(model).write()
