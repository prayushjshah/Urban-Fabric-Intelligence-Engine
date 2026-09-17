"""Boundary file readers (T061, T062)."""

from __future__ import annotations

import io
import json
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import ezdxf
import pytest
from pingala_common.errors import PingalaError
from pingala_site.readers import read_upload, sniff
from pingala_site.readers.base import ring_area
from pingala_site.readers.dwg import read_dwg
from pingala_site.settings import SiteSettings


def dxf_bytes(tmp_path: Path, build: Any, insunits: int | None = 6) -> bytes:
    doc = ezdxf.new()
    if insunits is not None:
        doc.header["$INSUNITS"] = insunits
    build(doc, doc.modelspace())
    path = tmp_path / "drawing.dxf"
    doc.saveas(path)
    return path.read_bytes()


def square(size: float, x0: float = 0.0, y0: float = 0.0) -> list[tuple[float, float]]:
    return [(x0, y0), (x0 + size, y0), (x0 + size, y0 + size), (x0, y0 + size)]


# --- DXF ------------------------------------------------------------------------------------


def test_dxf_prefers_boundary_layer_over_larger_outline(tmp_path: Path) -> None:
    def build(doc: Any, msp: Any) -> None:
        doc.layers.add("SITE BOUNDARY")
        msp.add_lwpolyline(square(500), close=True, dxfattribs={"layer": "ROADS"})
        msp.add_lwpolyline(square(200, 50, 50), close=True, dxfattribs={"layer": "SITE BOUNDARY"})

    raw = read_upload("site.dxf", dxf_bytes(tmp_path, build))
    assert raw.format == "dxf" and raw.units == "m"
    assert len(raw.parts) == 1 and ring_area(raw.parts[0].exterior) == pytest.approx(40_000)
    assert "SITE BOUNDARY" in raw.notes[0]


def test_dxf_picks_largest_closed_outline_without_boundary_layer(tmp_path: Path) -> None:
    def build(doc: Any, msp: Any) -> None:
        msp.add_lwpolyline(square(100), close=True, dxfattribs={"layer": "A"})
        msp.add_polyline2d(square(300, 1000), close=True, dxfattribs={"layer": "B"})

    raw = read_upload("site.dxf", dxf_bytes(tmp_path, build))
    assert ring_area(raw.parts[0].exterior) == pytest.approx(90_000)


def test_dxf_reads_hatch_boundary_and_units(tmp_path: Path) -> None:
    def build(doc: Any, msp: Any) -> None:
        hatch = msp.add_hatch(dxfattribs={"layer": "PLOT"})
        hatch.paths.add_polyline_path(square(250_000), is_closed=True)

    raw = read_upload("site.dxf", dxf_bytes(tmp_path, build, insunits=4))
    assert raw.units == "mm"
    assert ring_area(raw.parts[0].exterior) == pytest.approx(250_000**2)


def test_dxf_accepts_nearly_closed_polyline(tmp_path: Path) -> None:
    def build(doc: Any, msp: Any) -> None:
        msp.add_lwpolyline([*square(300), (0.0, 0.4)], close=False)

    raw = read_upload("site.dxf", dxf_bytes(tmp_path, build))
    assert len(raw.parts) == 1


def test_dxf_joins_loose_lines(tmp_path: Path) -> None:
    def build(doc: Any, msp: Any) -> None:
        pts = square(300)
        for a, b in zip(pts, [*pts[1:], pts[0]], strict=True):
            msp.add_line(a, b)

    raw = read_upload("site.dxf", dxf_bytes(tmp_path, build))
    assert ring_area(raw.parts[0].exterior) == pytest.approx(90_000)
    assert any("Joined separate lines" in n for n in raw.notes)


def test_dxf_without_closed_shape_is_unreadable(tmp_path: Path) -> None:
    def build(doc: Any, msp: Any) -> None:
        msp.add_line((0, 0), (100, 0))

    with pytest.raises(PingalaError) as err:
        read_upload("site.dxf", dxf_bytes(tmp_path, build))
    assert err.value.code == "BOUNDARY_UNREADABLE" and "closed polyline" in err.value.message


# --- GeoJSON --------------------------------------------------------------------------------


def test_geojson_feature_collection_prefers_named_boundary() -> None:
    other = {"type": "Polygon", "coordinates": [[[0, 0], [900, 0], [900, 900], [0, 0]]]}
    site = {"type": "Polygon", "coordinates": [[[0, 0], [300, 0], [300, 300], [0, 300]]]}
    data = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"name": "Neighbour"}, "geometry": other},
            {"type": "Feature", "properties": {"name": "Site boundary"}, "geometry": site},
            {"type": "Feature", "properties": {}, "geometry": None},
        ],
    }
    raw = read_upload("site.geojson", json.dumps(data).encode())
    assert len(raw.parts) == 1 and raw.units == "m" and not raw.geographic


def test_geojson_multipolygon_lonlat_and_legacy_crs() -> None:
    poly = [[[72.85, 19.12], [72.853, 19.12], [72.853, 19.122], [72.85, 19.12]]]
    raw = read_upload(
        "a.json", json.dumps({"type": "MultiPolygon", "coordinates": [poly]}).encode()
    )
    assert raw.geographic and raw.declared_crs is None
    legacy = {
        "type": "Feature",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::32643"}},
        "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [300, 0], [300, 300]]]},
    }
    raw = read_upload("a.geojson", json.dumps(legacy).encode())
    assert raw.declared_crs == "EPSG:32643" and not raw.geographic


# --- KML ------------------------------------------------------------------------------------

KML = """<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document>
<Placemark><name>Garden</name><Polygon><outerBoundaryIs><LinearRing><coordinates>
72.84,19.11 72.841,19.11 72.841,19.111 72.84,19.11
</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark>
<Placemark><name>Plot boundary</name><Polygon>
<outerBoundaryIs><LinearRing><coordinates>
72.850,19.120,0 72.853,19.120,0 72.853,19.122,0 72.850,19.122,0 72.850,19.120,0
</coordinates></LinearRing></outerBoundaryIs>
<innerBoundaryIs><LinearRing><coordinates>
72.851,19.1205 72.8515,19.1205 72.8515,19.121 72.851,19.1205
</coordinates></LinearRing></innerBoundaryIs>
</Polygon></Placemark>
</Document></kml>"""


def test_kml_polygon_with_hole_and_namespace() -> None:
    raw = read_upload("site.kml", KML.encode())
    assert raw.geographic and len(raw.parts) == 1
    part = raw.parts[0]
    assert part.layer == "Plot boundary" and len(part.holes) == 1
    assert part.exterior[0] == (72.85, 19.12)


def test_kmz_is_unzipped() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("doc.kml", KML)
    raw = read_upload("site.kmz", buffer.getvalue())
    assert raw.format == "kml" and len(raw.parts) == 1


@pytest.mark.parametrize(
    "text",
    ["<kml><Placemark>", "<kml></kml>", "<kml><coordinates>a,b 1,2</coordinates></kml>"],
)
def test_bad_kml_is_unreadable(text: str) -> None:
    with pytest.raises(PingalaError) as err:
        read_upload("site.kml", text.encode())
    assert err.value.code == "BOUNDARY_UNREADABLE"


# --- 3DM ------------------------------------------------------------------------------------


def test_3dm_closed_curve_on_boundary_layer_in_feet(tmp_path: Path) -> None:
    rhino3dm = pytest.importorskip("rhino3dm", reason="3DM needs rhino3dm")
    model = rhino3dm.File3dm()
    model.Settings.ModelUnitSystem = rhino3dm.UnitSystem.Feet
    other = rhino3dm.Layer()
    other.Name = "Context"
    model.Layers.Add(other)
    site = rhino3dm.Layer()
    site.Name = "Site boundary"
    site_index = model.Layers.Add(site)
    attrs = rhino3dm.ObjectAttributes()
    attrs.LayerIndex = site_index
    pts = [rhino3dm.Point3d(x, y, 0) for x, y in [*square(1000), (0, 0)]]
    model.Objects.AddPolyline(pts, attrs)
    model.Objects.AddCircle(rhino3dm.Circle(rhino3dm.Point3d(0, 0, 0), 5000))
    path = tmp_path / "site.3dm"
    assert model.Write(str(path), 7)
    raw = read_upload("site.3dm", path.read_bytes())
    assert raw.units == "ft" and len(raw.parts) == 1
    assert ring_area(raw.parts[0].exterior) == pytest.approx(1_000_000)


# --- DWG ------------------------------------------------------------------------------------


def test_dwg_without_converter_explains_oda() -> None:
    with pytest.raises(PingalaError) as err:
        read_dwg(b"AC1032" + b"\0" * 100, SiteSettings(oda_converter_path=None))
    assert err.value.code == "BOUNDARY_UNREADABLE"
    assert "ODA File Converter" in err.value.message and "DXF" in err.value.message


def test_dwg_converts_through_oda(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    converter = tmp_path / "ODAFileConverter.exe"
    converter.write_bytes(b"")
    dxf = dxf_bytes(tmp_path, lambda doc, msp: msp.add_lwpolyline(square(300), close=True))

    def fake_run(command: list[str], **_: Any) -> subprocess.CompletedProcess[bytes]:
        assert command[0] == str(converter) and command[4] == "DXF"
        Path(command[2], "upload.dxf").write_bytes(dxf)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    raw = read_dwg(b"AC1032" + b"\0" * 100, SiteSettings(oda_converter_path=converter))
    assert raw.format == "dwg" and ring_area(raw.parts[0].exterior) == pytest.approx(90_000)


# --- robustness -----------------------------------------------------------------------------

GARBAGE = [
    b"hello",
    b"\x00\xff" * 500,
    b"0\nSECTION\n2\nENTITIES\n",
    b"{}",
    b'{"type": "Polygon", "coordinates": [[["a", 1]]]}',
    b'{"type": "Polygon", "coordinates": [[[1e400, 0], [1, 1], [0, 1]]]}',
    b"[" * 5000,
    b"AC1032garbage",
    b"3D Geometry File Format garbage",
    b"PK\x03\x04notazip",
]


@pytest.mark.parametrize("suffix", [".dxf", ".dwg", ".3dm", ".kml", ".kmz", ".geojson", ".json"])
@pytest.mark.parametrize("data", GARBAGE)
def test_garbage_never_crashes(suffix: str, data: bytes) -> None:
    with pytest.raises(PingalaError) as err:
        read_upload(f"site{suffix}", data)
    assert err.value.code == "BOUNDARY_UNREADABLE"
    assert err.value.message.startswith("We couldn't read a site boundary")


def test_sniff_and_unsupported() -> None:
    assert sniff(b"AC1027...") == "dwg"
    assert sniff(b'  {"type": "Polygon"}') == "geojson"
    with pytest.raises(PingalaError) as err:
        read_upload("site.pdf", b"%PDF-1.7")
    assert "'.pdf'" in err.value.message and "DXF" in err.value.message
