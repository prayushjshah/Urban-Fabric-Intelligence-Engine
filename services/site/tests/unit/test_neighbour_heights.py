"""Every neighbouring building handed to the kernel has a height (RFC-0013 follow-up)."""

from __future__ import annotations

from pingala_site.localdata import neighbours_from_buildings
from shapely.geometry import box


def _feature(ref: str, lon: float, **props: object) -> dict[str, object]:
    ring = [[lon, 19.1], [lon + 0.0001, 19.1], [lon + 0.0001, 19.1001], [lon, 19.1001], [lon, 19.1]]
    return {
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates": [ring]},
        "properties": {"external_ref": ref, **props},
    }


def test_missing_heights_are_estimated_from_floors_or_a_default() -> None:
    from pingala_site import georef

    x, y = georef.point_transformer("EPSG:4326", "EPSG:32643")(72.8301, 19.1)
    site = box(x - 60, y - 60, x - 20, y - 20)
    found = neighbours_from_buildings(
        [
            _feature("a", 72.8300, height_m=12.0, height_estimated=False),
            _feature("b", 72.8303, floors=5),
            _feature("c", 72.8306),
        ],
        site,
        "EPSG:32643",
    )
    heights = sorted((n["height_m"], n["height_estimated"]) for n in found)
    assert heights == [(9.6, True), (12.0, False), (16.0, True)]
