"""T060: export validity. Every format is re-opened with an independent reader and checked for the
shared layer names, per-layer element ids/counts, building attributes, units/georeference, the
non-compliant label, the provisional-data notice and deterministic output."""

from __future__ import annotations

import copy
import io
import json
import re
import subprocess
import sys
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

import ezdxf
import openpyxl
import pygltflib
import pypdf
import pytest
import rhino3dm
import trimesh
from pingala_common.storage import LocalStorage
from pingala_gateway.exports import (
    DATA_NOTICE,
    FILE_NAMES,
    build_bundle,
    load_bundle,
    render_files,
)
from pingala_gateway.exports.model import LAYERS, build_model
from pingala_gateway.testing import GatewayHarness, run_journey, wait_job
from pingala_schema import factories as f
from pingala_schema import iter_errors

ALL_FORMATS = list(FILE_NAMES)
UNCHECKED_CLAUSE = "Reg. 17(1) Table 12"


def _site() -> dict[str, Any]:
    site = f.site_context("GS-01")
    x0, y0 = f.ORIGIN
    ring = [[x0 - 40, y0 + 20], [x0 - 15, y0 + 20], [x0 - 15, y0 + 50], [x0 - 40, y0 + 50]]
    site["context"]["neighbours"] = [
        {"footprint": {"type": "Polygon", "coordinates": [[*ring, ring[0]]]}, "height_m": 12.0},
        {
            "footprint": {
                "type": "Polygon",
                "coordinates": [[[x + 60, y] for x, y in [*ring, ring[0]]]],
            },
            "height_estimated": True,
        },
    ]
    return site


CODE_CHECK = {
    "pack": "dcpr",
    "advisories": [
        {"rule_id": "dcpr-adv-1", "clause": "Reg. 37", "kind": "note", "message": "Keep trees."}
    ],
    "unchecked_limits": [
        {
            "rule_id": "dcpr-parking-1",
            "clause": UNCHECKED_CLAUSE,
            "kind": "parking_min",
            "needs": ["flat_sizes"],
            "waiting_for": "site",
        }
    ],
}


def _non_compliant(variant: dict[str, Any], site: dict[str, Any]) -> dict[str, Any]:
    bad = copy.deepcopy(variant)
    height = next(hc for hc in site["hard_constraints"] if hc["kind"] == "height_max")
    bad["constraint_report"] = {
        "passed": False,
        "violations": [
            {
                "constraint_id": height["id"],
                "message": "Building bl-0-0-0 is taller than the height limit.",
                "actual": 60.0,
                "limit": height["value"],
                "element_ids": ["bl-0-0-0"],
            }
        ],
    }
    return bad


@pytest.fixture(scope="module")
def world() -> dict[str, Any]:
    variant = f.design_variant("GS-01", 42)
    site = _site()
    files, simplifications = render_files(variant, ALL_FORMATS, site, CODE_CHECK)
    model = build_model(variant, site, None, "© OpenStreetMap contributors")
    expected = {layer: sorted({i.id for i in model.layers[layer]}) for layer in LAYERS}
    return {
        "variant": variant,
        "site": site,
        "files": files,
        "model": model,
        "expected": expected,
        "simplifications": simplifications,
    }


def _pdf_text(data: bytes) -> str:
    reader = pypdf.PdfReader(io.BytesIO(data))
    return re.sub(r"\s+", " ", " ".join(page.extract_text() for page in reader.pages))


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text)


# ---------------------------------------------------------------------------------------------
# Readers


def read_3dm(data: bytes) -> dict[str, Any]:
    """Plain Python facts from a 3DM file.

    rhino3dm object wrappers point into their document without keeping it alive, so nothing
    native escapes this function (a wrapper outliving its document corrupts memory)."""
    doc = rhino3dm.File3dm.FromByteArray(data)
    assert doc is not None, "rhino3dm could not read the file"
    layers = [layer.Name for layer in doc.Layers]
    names: dict[str, set[str]] = {layer: set() for layer in layers}
    objects = []
    for obj in doc.Objects:
        attrs = obj.Attributes
        geometry = obj.Geometry
        layer = layers[attrs.LayerIndex]
        names[layer].add(attrs.Name)
        box = geometry.GetBoundingBox()
        objects.append(
            {
                "layer": layer,
                "name": attrs.Name,
                "id": str(attrs.Id),
                "user": dict(attrs.GetUserStrings()),
                "bbox": tuple(
                    round(v, 4)
                    for v in (box.Min.X, box.Min.Y, box.Min.Z, box.Max.X, box.Max.Y, box.Max.Z)
                ),
                "extrusion": isinstance(geometry, rhino3dm.Extrusion),
                "solid": bool(getattr(geometry, "IsSolid", False)),
            }
        )
        del box, geometry, attrs, obj
    strings = {
        key: doc.Strings[key]
        for key in ("pingala.crs", "pingala.origin_easting", "pingala.data_notice")
    }
    units = doc.Settings.ModelUnitSystem
    del doc
    objects.sort(key=lambda o: (o["layer"], o["name"], o["id"]))
    return {
        "layers": layers,
        "names": names,
        "objects": objects,
        "strings": strings,
        "units": units,
    }


def test_3dm(world: dict[str, Any]) -> None:
    got = read_3dm(world["files"]["3dm"])
    assert got["layers"] == list(LAYERS)
    assert {k: sorted(v) for k, v in got["names"].items()} == world["expected"]
    assert got["units"] == rhino3dm.UnitSystem.Meters
    assert got["strings"]["pingala.crs"] == world["site"]["crs"]
    assert got["strings"]["pingala.origin_easting"] == "373000"
    assert got["strings"]["pingala.data_notice"] == ""  # checked data: no notice

    building = world["variant"]["buildings"][0]
    obj = next(o for o in got["objects"] if o["name"] == building["id"])
    assert obj["extrusion"] and obj["solid"]
    assert pytest.approx(building["height_m"]) == obj["bbox"][5]
    assert obj["user"]["floors"] == str(building["floors"])
    assert obj["user"]["use"] == building["use"]
    assert float(obj["user"]["height_m"]) == building["height_m"]
    assert float(obj["user"]["bua_m2"]) > 0
    # local origin: the site's south-west corner sits at 0,0
    site_obj = next(o for o in got["objects"] if o["layer"] == "Site")
    assert pytest.approx(0) == site_obj["bbox"][0]


def test_dxf(world: dict[str, Any]) -> None:
    doc = ezdxf.read(io.StringIO(world["files"]["dxf"].decode("utf-8")))
    auditor = doc.audit()
    assert not auditor.has_errors, [str(e) for e in auditor.errors]
    assert doc.units == 6  # metres
    assert [layer.dxf.name for layer in doc.layers if layer.dxf.name in LAYERS] == list(LAYERS)
    ids: dict[str, set[str]] = {layer: set() for layer in LAYERS}
    heights: dict[str, float] = {}
    for entity in doc.modelspace():
        tags = entity.get_xdata("PINGALA")
        ids[entity.dxf.layer].add(tags[0].value)
        if entity.dxf.layer == "Buildings":
            heights[tags[0].value] = entity.dxf.thickness
    assert {k: sorted(v) for k, v in ids.items()} == world["expected"]
    for building in world["variant"]["buildings"]:
        assert heights[building["id"]] == pytest.approx(building["height_m"])
    assert doc.header.custom_vars.get("pingala.crs") == world["site"]["crs"]


def test_gltf(world: dict[str, Any]) -> None:
    data = world["files"]["gltf"]
    gltf = pygltflib.GLTF2.load_from_bytes(data)
    root = gltf.nodes[gltf.scenes[gltf.scene].nodes[0]]
    layer_nodes = [gltf.nodes[i] for i in root.children]
    assert [n.name for n in layer_nodes] == list(LAYERS)
    for node in layer_nodes:
        children = sorted(gltf.nodes[i].name for i in node.children or [])
        assert children == world["expected"][node.name], node.name
    assert gltf.asset.extras["crs"] == world["site"]["crs"]

    building = world["variant"]["buildings"][0]
    node = next(n for n in gltf.nodes if n.name == building["id"])
    assert node.extras["floors"] == building["floors"] and node.extras["use"] == building["use"]

    scene = trimesh.load(io.BytesIO(data), file_type="glb")
    assert len(scene.geometry) == sum(len(v) for v in world["expected"].values())
    mesh = scene.geometry[building["id"]]
    area = world["model"].layers["Buildings"][0].attributes["footprint_m2"]
    assert mesh.is_watertight and mesh.is_winding_consistent
    assert mesh.volume == pytest.approx(area * building["height_m"], rel=1e-3)
    # Y-up: building heights on +Y
    assert scene.bounds[1][1] == pytest.approx(
        max(b["height_m"] for b in world["variant"]["buildings"]), rel=1e-3
    )


def test_obj(world: dict[str, Any]) -> None:
    archive = zipfile.ZipFile(io.BytesIO(world["files"]["obj"]))
    assert archive.namelist() == ["model.obj", "model.mtl"]
    text = archive.read("model.obj").decode("utf-8")
    groups: dict[str, set[str]] = {}
    current = ""
    for line in text.splitlines():
        if line.startswith("g "):
            current = line[2:].replace("_", " ")
            groups[current] = set()
        elif line.startswith("o "):
            groups[current].add(line[2:])
    expected = {k: v for k, v in world["expected"].items() if v}
    assert {k: sorted(v) for k, v in groups.items()} == expected
    mtl = archive.read("model.mtl").decode("utf-8")
    assert [ln[7:] for ln in mtl.splitlines() if ln.startswith("newmtl ")] == [
        layer.replace(" ", "_") for layer in LAYERS
    ]
    mesh = trimesh.load(io.BytesIO(text.encode()), file_type="obj", force="mesh")
    assert len(mesh.faces) == sum(1 for ln in text.splitlines() if ln.startswith("f "))
    assert "EPSG:32643" in text.splitlines()[1]


#: IfcOpenShell (dev dependency) reads and validates the file in a child process, keeping its large
#: native wrapper out of the test process.
IFC_READER = r"""
import json, sys
import ifcopenshell, ifcopenshell.util.element, ifcopenshell.validate
model = ifcopenshell.open(sys.argv[1])
logger = ifcopenshell.validate.json_logger()
ifcopenshell.validate.validate(model, logger, express_rules=True)
layers = {}
for layer in model.by_type("IfcPresentationLayerAssignment"):
    layers[layer.Name] = sorted({
        p.Name
        for rep in layer.AssignedItems
        for shape in rep.OfProductRepresentation
        for p in shape.ShapeOfProduct
    })
buildings = {}
for b in model.by_type("IfcBuilding"):
    buildings[b.Name] = {
        "storeys": len([s for rel in b.IsDecomposedBy for s in rel.RelatedObjects]),
        "pset": ifcopenshell.util.element.get_psets(b)["Pingala_Element"],
    }
conversion = model.by_type("IfcMapConversion")[0]
unit = next(u for u in model.by_type("IfcSIUnit") if u.UnitType == "LENGTHUNIT")
roots = model.by_type("IfcRoot")
print(json.dumps({
    "schema": model.schema,
    "issues": [str(x) for x in logger.statements],
    "layer_order": [l.Name for l in model.by_type("IfcPresentationLayerAssignment")],
    "layers": layers,
    "buildings": buildings,
    "site": model.by_type("IfcSite")[0].Name,
    "project_description": model.by_type("IfcProject")[0].Description,
    "project_long_name": model.by_type("IfcProject")[0].LongName,
    "eastings": conversion.Eastings,
    "northings": conversion.Northings,
    "crs": conversion.TargetCRS.Name,
    "length_unit": [unit.Name, unit.Prefix],
    "unique_guids": len({e.GlobalId for e in roots}) == len(roots),
}))
"""


def read_ifc(data: bytes, tmp_path: Path) -> dict[str, Any]:
    """Open and validate an IFC file with IfcOpenShell in a separate Python process."""
    path = tmp_path / "model.ifc"
    path.write_bytes(data)
    done = subprocess.run(
        [sys.executable, "-c", IFC_READER, str(path)],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    facts: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    return facts


def test_ifc(world: dict[str, Any], tmp_path: Path) -> None:
    got = read_ifc(world["files"]["ifc"], tmp_path)
    assert got["schema"] == "IFC4"
    assert got["issues"] == []
    assert got["layer_order"] == [k for k, v in world["expected"].items() if v]
    for layer, names in got["layers"].items():
        assert names == world["expected"][layer], layer
    assert sorted(got["buildings"]) == world["expected"]["Buildings"]
    first = world["variant"]["buildings"][0]
    building = got["buildings"][first["id"]]
    assert building["storeys"] == first["floors"]
    pset = building["pset"]
    assert pset["height_m"] == first["height_m"] and pset["floors"] == first["floors"]
    assert pset["use"] == first["use"] and pset["bua_m2"] > 0
    assert (got["eastings"], got["northings"]) == (373000.0, 2046000.0)
    assert got["crs"] == world["site"]["crs"]
    assert got["length_unit"] == ["METRE", None]
    assert got["unique_guids"]
    assert got["project_long_name"] == "© OpenStreetMap contributors"


def test_xlsx(world: dict[str, Any]) -> None:
    wb = openpyxl.load_workbook(io.BytesIO(world["files"]["xlsx"]))
    assert wb.sheetnames == [
        "Summary",
        "Areas by use",
        "Plots",
        "Buildings",
        "Streets",
        "Open space",
        "Constraints",
        "About",
    ]
    plots = list(wb["Plots"].iter_rows(min_row=2, values_only=True))
    assert sorted({r[0] for r in plots}) == world["expected"]["Plots"]
    buildings = {r[0]: r for r in wb["Buildings"].iter_rows(min_row=2, values_only=True)}
    first = world["variant"]["buildings"][0]
    assert buildings[first["id"]][2:5] == (first["use"], first["floors"], first["height_m"])
    total_bua = sum(r[6] for r in buildings.values())
    assert total_bua == pytest.approx(world["variant"]["metrics"]["built_area_m2"], rel=0.01)
    constraints = list(wb["Constraints"].iter_rows(min_row=2, values_only=True))
    assert any(r[0] == "NOT CHECKED" and UNCHECKED_CLAUSE in r[5] for r in constraints)
    assert any(r[0] == "checked, met" for r in constraints)
    about = {r[0]: r[1] for r in wb["About"].iter_rows(min_row=2, values_only=True)}
    assert about["Coordinate system"] == world["site"]["crs"]
    # No notice row for checked data: the branded title row comes first, then the table.
    assert wb["Summary"]["A1"].value == "Pingala: parameters and areas"
    assert wb["Summary"]["B1"].value == "by UrbanLM · Model: Pingala 1"
    assert wb["Summary"]["A1"].font.color.rgb == "002E5AA7"  # Amalfi Tile
    assert wb["Summary"]["A2"].value == "Item"
    assert about["Made with"] == "Pingala by UrbanLM" and about["Model"] == "Pingala 1"


def test_pdf_book(world: dict[str, Any]) -> None:
    text = _pdf_text(world["files"]["pdf_book"])
    for heading in (
        "Summary",
        "Site plan",
        "Code checks",
        "Design guidelines",
        "Per-plot areas",
        "Provenance and attributions",
    ):
        assert heading in text
    assert "NOT CHECKED" in text and UNCHECKED_CLAUSE in text
    assert "© OpenStreetMap contributors" in text
    assert world["variant"]["parcels"][0]["id"] in text
    assert world["variant"]["rules"][0]["statement"][:30] in text
    assert "NOT COMPLIANT" not in text and "NOTICE" not in text


def test_pdf_cover_is_branded(world: dict[str, Any]) -> None:
    """BRAND.md: the cover names the product (Pingala), the company quietly (by UrbanLM) and the
    model in the version stamp; the ULM monogram is a vector fill in ink, the product in Amalfi."""
    reader = pypdf.PdfReader(io.BytesIO(world["files"]["pdf_book"]))
    cover = _squash(reader.pages[0].extract_text())
    assert cover.index("Pingala") < cover.index("by UrbanLM") < cover.index("Design guideline book")
    assert "Model: Pingala 1" in cover
    stamp = world["variant"]["version_stamp"]
    assert f"kernel {stamp['kernel']}" in cover
    ops = reader.pages[0].get_contents().get_data().decode("latin-1")  # type: ignore[union-attr]
    assert "0.1059 0.1373 0.1882 rg" in ops and " f* Q" in ops  # ink monogram, even-odd holes
    assert "0.18 0.35 0.65 rg /F2 18 Tf" in ops  # "Pingala" in Amalfi Tile #2E5AA7
    # The model stamp is repeated in the provenance section.
    assert "Model: Pingala 1" in _squash(reader.pages[-1].extract_text())


def test_geojson(world: dict[str, Any]) -> None:
    collection = json.loads(world["files"]["geojson"])
    ids: dict[str, set[str]] = {layer: set() for layer in LAYERS}
    for feature in collection["features"]:
        ids[feature["properties"]["layer"]].add(feature["properties"]["id"])
    assert {k: sorted(v) for k, v in ids.items()} == world["expected"]
    assert collection["properties"]["crs"] == world["site"]["crs"]


def test_same_variant_same_files(world: dict[str, Any]) -> None:
    again, _ = render_files(world["variant"], ALL_FORMATS, world["site"], CODE_CHECK)
    for fmt in ALL_FORMATS:
        if fmt == "3dm":  # rhino3dm stamps the save time: content-stable only
            assert read_3dm(again[fmt])["objects"] == read_3dm(world["files"][fmt])["objects"]
        else:
            assert again[fmt] == world["files"][fmt], fmt


def test_non_compliant_files_are_labelled(world: dict[str, Any], tmp_path: Path) -> None:
    bad = _non_compliant(world["variant"], world["site"])
    bundle, keys = build_bundle(
        LocalStorage(tmp_path),
        f.fid("export:bad"),
        bad,
        ["pdf_book", "xlsx"],
        world["site"],
        CODE_CHECK,
    )
    assert bundle["compliant"] is False
    assert bundle["violation_label"] == "NOT COMPLIANT: breaks 1 hard constraint(s)"
    storage = LocalStorage(tmp_path)
    text = _pdf_text(storage.get_bytes(keys["pdf_book"]))
    assert "NOT COMPLIANT" in text and "VIOLATION" in text and "BROKEN" in text
    wb = openpyxl.load_workbook(io.BytesIO(storage.get_bytes(keys["xlsx"])))
    statuses = Counter(r[0] for r in wb["Constraints"].iter_rows(min_row=2, values_only=True))
    assert statuses["VIOLATION"] == 1 and statuses["BROKEN"] == 1


def test_provisional_notice_inside_readable_files(world: dict[str, Any], tmp_path: Path) -> None:
    variant = copy.deepcopy(world["variant"])
    variant["version_stamp"]["data_versions"] = f.local_data("provisional")["cells"]
    files, _ = render_files(variant, ALL_FORMATS, world["site"], CODE_CHECK)
    assert read_3dm(files["3dm"])["strings"]["pingala.data_notice"] == DATA_NOTICE
    dxf = ezdxf.read(io.StringIO(files["dxf"].decode("utf-8")))
    assert dxf.header.custom_vars.get("pingala.data_notice") == DATA_NOTICE
    assert pygltflib.GLTF2.load_from_bytes(files["gltf"]).asset.extras["data_notice"] == DATA_NOTICE
    obj = zipfile.ZipFile(io.BytesIO(files["obj"])).read("model.obj").decode("utf-8")
    assert obj.splitlines()[0] == f"# NOTICE: {DATA_NOTICE}"
    assert read_ifc(files["ifc"], tmp_path)["project_description"] == DATA_NOTICE
    wb = openpyxl.load_workbook(io.BytesIO(files["xlsx"]))
    assert wb["Summary"]["A1"].value == f"NOTICE: {DATA_NOTICE}"  # the notice stays first
    assert wb["Summary"]["A2"].value == "Pingala: parameters and areas"
    assert _squash(f"NOTICE: {DATA_NOTICE}") in _pdf_text(files["pdf_book"])
    assert json.loads(files["geojson"])["properties"]["data_notice"] == DATA_NOTICE


def test_without_site_the_export_still_works(world: dict[str, Any]) -> None:
    files, simplifications = render_files(world["variant"], ALL_FORMATS)
    assert any("unavailable" in s for s in simplifications)
    got = read_3dm(files["3dm"])
    assert got["layers"] == list(LAYERS) and not got["names"]["Site"]
    assert "NOT CHECKED" in _pdf_text(files["pdf_book"])


# ---------------------------------------------------------------------------------------------
# Through the gateway


@pytest.mark.asyncio
async def test_gateway_exports_every_format(gateway: GatewayHarness, tmp_path: Path) -> None:
    client = gateway.client("ana@studio-a.test")
    world = await run_journey(client)
    variant = world["variant"]
    job = await client.call(
        "POST", f"/v1/variants/{variant['id']}/exports", expect=202, json={"formats": ALL_FORMATS}
    )
    done = await wait_job(client, job["id"])
    assert done["status"] == "succeeded", done
    export_id = done["result_ids"][0]
    bundle = await client.call("GET", f"/v1/exports/{export_id}", expect=200, ups="ExportBundle")
    assert not list(iter_errors("ExportBundle", bundle))
    assert {file["format"] for file in bundle["files"]} == set(ALL_FORMATS)
    assert not any("Placeholder" in s for s in bundle["simplifications"])

    downloads: dict[str, bytes] = {}
    for fmt in ALL_FORMATS:
        response = await client.request("GET", f"/v1/exports/{export_id}/files/{fmt}")
        assert response.status_code == 200, fmt
        assert FILE_NAMES[fmt][0] in response.headers["content-disposition"]
        downloads[fmt] = response.content
    expected_buildings = sorted(b["id"] for b in variant["buildings"])
    assert sorted(read_3dm(downloads["3dm"])["names"]["Buildings"]) == expected_buildings
    ifc = read_ifc(downloads["ifc"], tmp_path)
    assert sorted(ifc["buildings"]) == expected_buildings
    assert ifc["site"] == world["site"]["id"]  # the site was fetched for the export
    assert not ezdxf.read(io.StringIO(downloads["dxf"].decode("utf-8"))).audit().has_errors
    assert len(trimesh.load(io.BytesIO(downloads["gltf"]), file_type="glb").geometry) > 0
    assert "Code checks" in _pdf_text(downloads["pdf_book"])

    # Files and the bundle live in storage: a restarted gateway still serves them.
    state = gateway.app.state.gateway
    state.exports.clear()
    state.export_keys.clear()
    assert load_bundle(state.storage, export_id) == bundle
    again = await client.call("GET", f"/v1/exports/{export_id}", expect=200, ups="ExportBundle")
    assert again == bundle
    response = await client.request("GET", f"/v1/exports/{export_id}/files/xlsx")
    assert response.status_code == 200 and response.content == downloads["xlsx"]


@pytest.mark.asyncio
async def test_gateway_violation_rule_is_kept(gateway: GatewayHarness) -> None:
    client = gateway.client("ana@studio-a.test")
    world = await run_journey(client, height_limit_m=8)
    variant = world["variant"]
    assert variant["constraint_report"]["passed"] is False
    await client.problem(
        "POST",
        f"/v1/variants/{variant['id']}/exports",
        expect=409,
        code="CONSTRAINT_VIOLATION",
        json={"formats": ["ifc", "pdf_book"]},
    )
    job = await client.call(
        "POST",
        f"/v1/variants/{variant['id']}/exports",
        expect=202,
        json={"formats": ["ifc", "pdf_book"], "allow_violations": True},
    )
    done = await wait_job(client, job["id"])
    export_id = done["result_ids"][0]
    bundle = await client.call("GET", f"/v1/exports/{export_id}", expect=200, ups="ExportBundle")
    assert bundle["compliant"] is False and bundle["violation_label"].startswith("NOT COMPLIANT")
    pdf = await client.request("GET", f"/v1/exports/{export_id}/files/pdf_book")
    assert "NOT COMPLIANT" in _pdf_text(pdf.content)
