"""W2a (RFC-0015): the code's zone from the mapped land use, else the brief, else nothing."""

from __future__ import annotations

from pingala_site import zoning
from shapely.geometry import box, mapping

DCPR = ["residential", "commercial", "industrial", "sdz", "poz", "pwfdz", "natural_area", "green"]
CRS = "EPSG:32643"


def _feature(kind: str, lon: float, lat: float, d: float = 0.001) -> tuple[dict, str | None]:
    return (
        {
            "type": "Feature",
            "geometry": mapping(box(lon, lat, lon + d, lat + d)),
            "properties": {
                "kind": kind,
                "source_id": "osm_overpass",
                "external_ref": f"{kind}{lon}",
            },
        },
        "01J0000000000000000000000V",
    )


def test_land_use_shares_decide_the_zone() -> None:
    from pingala_site import georef

    lon, lat = 72.83, 19.13  # Andheri West
    x, y = georef.point_transformer("EPSG:4326", CRS)(lon, lat)
    site = box(x, y, x + 100, y + 100)
    features = [
        _feature("residential", lon, lat),
        _feature("residential", lon + 0.0012, lat),
        _feature("commercial", lon, lat + 0.0012),
        _feature("recreation_ground", lon + 0.0012, lat + 0.0012),  # no zoning evidence
    ]
    evidence = zoning.land_use(features, site, CRS, 300.0)
    assert set(evidence.areas) == {"residential", "commercial"}
    got = zoning.suggest_zone(DCPR, evidence)
    assert got is not None and got.zone == "residential"
    assert got.basis["source"] == "data" and got.basis["shares"]["residential"] > 0.6
    assert "osm_overpass" in got.basis["datasets"]
    assert "Development Plan" in got.reason()


def test_the_brief_sets_the_zone_only_without_land_use_data() -> None:
    got = zoning.suggest_zone(DCPR, None, ["commercial"])
    assert got is not None and got.zone == "commercial" and got.basis["source"] == "brief"
    mixed = zoning.suggest_zone(DCPR, zoning.LandUse({}, ()), ["residential", "commercial"])
    assert mixed is not None and mixed.zone == "residential"
    tiny = zoning.LandUse({"industrial": 150.0}, ("osm_overpass",))  # too little mapped land
    assert zoning.suggest_zone(DCPR, tiny, ["residential"]).zone == "residential"  # type: ignore[union-attr]
    assert zoning.suggest_zone(DCPR, None, []) is None  # nothing known: not guessed
    assert zoning.suggest_zone(["x"], None, ["residential"]) is None  # a pack without that zone
