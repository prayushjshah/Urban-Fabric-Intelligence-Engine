"""Repair (T063), unit detection and georeferencing (T064)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from pingala_common.errors import PingalaError
from pingala_site import georef
from pingala_site.georef import MapPin
from pingala_site.pipeline import prepare
from pingala_site.readers.base import RawBoundary, RawPart
from pingala_site.repair import repair_parts
from pingala_site.units import guess_unit
from shapely.geometry import MultiPolygon, Polygon


def kinds(repairs: list[dict[str, str]]) -> list[str]:
    return [r["type"] for r in repairs]


def box(w: float, h: float, x0: float = 0.0, y0: float = 0.0) -> list[tuple[float, float]]:
    return [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)]


def cad(parts: list[RawPart], units: str | None = None, fmt: Any = "dxf") -> RawBoundary:
    return RawBoundary(format=fmt, parts=parts, units=units)


# --- repair ---------------------------------------------------------------------------------


def test_open_ring_is_closed_with_gap_reported() -> None:
    ring = [*box(300, 200), (0.0, 0.6)]
    geom, repairs = repair_parts([RawPart(ring)])
    assert isinstance(geom, Polygon) and geom.is_valid
    closed = next(r for r in repairs if r["type"] == "closed_ring")
    assert "0.60 m gap" in closed["description"]


def test_bowtie_is_made_valid() -> None:
    geom, repairs = repair_parts([RawPart([(0, 0), (400, 400), (400, 0), (0, 400)])])
    assert "made_valid" in kinds(repairs) and geom.is_valid
    assert geom.area == pytest.approx(80_000)


def test_duplicate_points_are_snapped() -> None:
    ring = [(0, 0), (0.01, 0.0), (300, 0), (300, 0), (300, 200), (0, 200), (0.02, 0.01)]
    geom, repairs = repair_parts([RawPart(ring)])
    assert kinds(repairs) == ["snapped_vertices"]
    assert len(geom.exterior.coords) == 5
    assert "3 duplicate points" in repairs[0]["description"]


def test_touching_parts_are_merged_and_slivers_dropped() -> None:
    parts = [
        RawPart(box(200, 200)),
        RawPart(box(200, 200, 200.02, 0)),  # 2 cm gap: same site
        RawPart(box(0.5, 0.5, 1000, 1000)),  # 0.25 m² fleck
    ]
    geom, repairs = repair_parts(parts)
    assert isinstance(geom, Polygon) and geom.area == pytest.approx(80_000, rel=1e-3)
    assert "merged_parts" in kinds(repairs)
    assert any("sliver" in r["description"] for r in repairs)


def test_separate_parts_stay_multipart() -> None:
    geom, _ = repair_parts([RawPart(box(200, 200)), RawPart(box(200, 200, 500, 0))])
    assert isinstance(geom, MultiPolygon) and len(geom.geoms) == 2


def test_degenerate_outline_is_unreadable() -> None:
    with pytest.raises(PingalaError) as err:
        repair_parts([RawPart([(0, 0), (10, 0), (0, 0)])])
    assert err.value.code == "BOUNDARY_UNREADABLE"


# --- units ----------------------------------------------------------------------------------


def test_guess_unit() -> None:
    assert guess_unit(300 * 200) == "m"
    assert guess_unit(600.0 * 600.0) == "m"  # fits as metres (36 ha), so metres win over feet
    assert guess_unit(2000.0 * 1500.0) == "ft"  # 300 ha as metres; 27.9 ha as feet
    assert guess_unit(300_000.0 * 200_000.0) == "mm"
    assert guess_unit(10.0) is None


@pytest.mark.parametrize(
    ("units", "w", "h", "expected_ha"),
    [("ft", 1000, 800, 7.432), ("mm", 300_000, 200_000, 6.0), ("cm", 30_000, 20_000, 6.0)],
)
def test_declared_units_are_converted(units: str, w: float, h: float, expected_ha: float) -> None:
    prepared = prepare(cad([RawPart(box(w, h))], units=units))
    assert prepared.area_ha == pytest.approx(expected_ha, rel=1e-3)
    assert kinds(prepared.repairs)[0] == "unit_converted"


def test_unitless_drawing_is_guessed_and_user_can_override() -> None:
    raw = cad([RawPart(box(2000, 1500))])  # unitless; feet fits
    guessed = prepare(raw)
    assert guessed.units == "ft" and "no units" in guessed.repairs[0]["description"]
    assert guessed.area_ha == pytest.approx(27.87, rel=1e-3)
    with pytest.raises(PingalaError) as err:
        prepare(raw, units="m")  # 300 ha when read as metres
    assert err.value.code == "SITE_OUT_OF_RANGE"


def test_json_geometry_is_never_unit_guessed() -> None:
    raw = RawBoundary(format="map_pick", parts=[RawPart(box(1000, 1000))], units="m")
    with pytest.raises(PingalaError) as err:
        prepare(raw)
    assert err.value.code == "SITE_OUT_OF_RANGE"
    assert "0.5 and 50 ha" in err.value.message and "sub-area" in err.value.message


def test_too_small_site_explains_range() -> None:
    with pytest.raises(PingalaError) as err:
        prepare(cad([RawPart(box(50, 50))], units="m"))
    assert err.value.code == "SITE_OUT_OF_RANGE" and "larger boundary" in err.value.message


# --- georeferencing -------------------------------------------------------------------------


def test_utm_zone() -> None:
    assert georef.utm_epsg(72.85, 19.12) == "EPSG:32643"
    assert georef.utm_epsg(-0.1, 51.5) == "EPSG:32630"
    assert georef.utm_epsg(151.2, -33.9) == "EPSG:32756"


def test_mumbai_lonlat_projects_to_utm43n_with_accurate_area(
    make_rect: Callable[..., dict[str, Any]], lonlat: Callable[..., dict[str, Any]]
) -> None:
    geometry = lonlat(make_rect(300, 200, 274_000.0, 2_116_000.0))
    raw = RawBoundary(
        format="kml",
        parts=[RawPart([tuple(p) for p in geometry["coordinates"][0]])],
        geographic=True,
    )
    prepared = prepare(raw)
    assert prepared.crs == "EPSG:32643" and prepared.basis == "geographic"
    assert prepared.area_ha == pytest.approx(6.0, rel=0.01)
    assert "reprojected" in kinds(prepared.repairs)
    lon, lat = prepared.lonlat or (0, 0)
    assert 72.8 < lon < 72.9 and 19.1 < lat < 19.2


def test_declared_projected_crs_is_moved_to_utm() -> None:
    # EPSG:7755 (WGS 84 / India NSF LCC), a national grid some Indian CAD files use.
    from pyproj import Transformer

    t = Transformer.from_crs("EPSG:4326", "EPSG:7755", always_xy=True)
    x0, y0 = t.transform(72.85, 19.12)
    raw = RawBoundary(format="dxf", parts=[RawPart(box(300, 200, x0, y0))], units="m")
    prepared = prepare(raw, crs="EPSG:7755")
    assert prepared.crs == "EPSG:32643" and prepared.basis == "declared_crs"
    # grid distances differ between the LCC grid and UTM by a few percent (scale factor)
    assert prepared.area_ha == pytest.approx(6.0, rel=0.05)
    assert "reprojected" in kinds(prepared.repairs)


def test_unknown_crs_is_a_plain_validation_error() -> None:
    with pytest.raises(PingalaError) as err:
        prepare(cad([RawPart(box(300, 200))], units="m"), crs="EPSG:999999")
    assert err.value.code == "VALIDATION_FAILED" and "EPSG:32643" in err.value.message


def test_local_cad_coordinates_need_a_pin_and_pin_places_them() -> None:
    raw = cad([RawPart(box(300, 200))], units="m")
    local = prepare(raw)
    assert local.basis == "unknown" and local.lonlat is None
    pinned = prepare(raw, pin=MapPin(lon=72.85, lat=19.12, rotation_deg=90))
    assert pinned.basis == "user_pin" and pinned.crs == "EPSG:32643"
    assert pinned.area_ha == pytest.approx(6.0, abs=0.001)
    lon, lat = pinned.lonlat or (0, 0)
    assert lon == pytest.approx(72.85, abs=1e-4) and lat == pytest.approx(19.12, abs=1e-4)
    minx, _, maxx, _ = pinned.geometry.bounds
    assert maxx - minx == pytest.approx(200, abs=0.01)  # rotated a quarter turn
    assert kinds(pinned.repairs)[-1] == "georeferenced_by_user"


def test_utm_like_coordinates_are_assumed() -> None:
    prepared = prepare(cad([RawPart(box(300, 200, 373_000, 2_046_000))], units="m"))
    assert prepared.basis == "assumed" and prepared.crs == "EPSG:32643"


def test_prepare_is_deterministic() -> None:
    raw = cad([RawPart([(0, 0), (400, 400), (400, 0), (0, 400)])], units="m")
    assert prepare(raw).boundary == prepare(raw).boundary
