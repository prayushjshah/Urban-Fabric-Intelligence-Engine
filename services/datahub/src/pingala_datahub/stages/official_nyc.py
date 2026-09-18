"""New York City official open data (NYC Open Data, Socrata SODA API).

Two stages, one source family:

``nyc_building_footprints`` (layer ``heights``)
    Building footprints (dataset ``5zhs-2jue``, Office of Technology and Innovation) with the roof
    height above ground (``height_roof``, feet, photogrammetric), ground elevation (feet), year of
    construction, BIN and BBL. Heights are measured, so they are **not** flagged estimated.
    Skybridges (feature code 2110) are skipped; canopies, tanks and auxiliary structures keep
    their roof height as ``roof_height_m`` (not a building height).

``nyc_pluto`` (layer ``plan_zones``)
    Primary Land Use Tax Lot Output (dataset ``64uk-42ks``, Department of City Planning): one point
    per tax lot with zoning district(s), commercial overlay, special district, built FAR and the
    maximum residential / commercial / community-facility FAR, lot area, floor area, floors and year
    built. Owner names and other personal fields are never requested (``$select`` whitelist).

Access: official Socrata API (``/resource/<id>.json``), bounded to the cell's bounding box
(``within_box`` / latitude-longitude range), ``$limit`` paging, no app token (shared, throttled
pool, so requests stay slow and sequential). Terms: NYC Open Data is published without
registration, licence requirement or usage restrictions (NYC Open Data Law / Technical Standards
Manual); users agree to the NYC.gov Terms of Use. Retrieved 2026-09-18.
"""

from __future__ import annotations

from typing import Any

from shapely.geometry import Point

from pingala_datahub.cells import Cell
from pingala_datahub.stages._official_common import (
    FEET_TO_M,
    SQFT_TO_M2,
    Coverage,
    OfficialStage,
    area_m2,
    clean_geometry,
    compact,
    geojson_of,
    in_cell,
    num,
    owned_by_cell,
    rnd,
    socrata_rows,
    year,
)
from pingala_datahub.stages.base import RateLimit, StageItem

NYC = Coverage("New York City", ((-74.26, 40.49, -73.69, 40.92),))
BUILDINGS_URL = "https://data.cityofnewyork.us/resource/5zhs-2jue.json"
PLUTO_URL = "https://data.cityofnewyork.us/resource/64uk-42ks.json"
TERMS_URL = "https://cityofnewyork.github.io/opendatatsm/publicpolicies.html"
LICENCE = (
    "NYC Open Data terms (no registration, licence requirement or usage restrictions; "
    "NYC.gov Terms of Use apply)"
)

BUILDING_FIELDS = (
    "the_geom",
    "bin",
    "doitt_id",
    "base_bbl",
    "construction_year",
    "ground_elevation",
    "height_roof",
    "feature_code",
    "geom_source",
    "last_status_type",
)
FEATURE_CODES = {
    "2100": "building",
    "5100": "building under construction",
    "5110": "garage",
    "1001": "gas station canopy",
    "1002": "storage tank",
    "1003": "placeholder",
    "1004": "auxiliary structure",
    "1005": "temporary structure",
}
SKIPPED_FEATURE_CODES = {"2110"}  # skybridges are not buildings on the ground
#: Feature codes whose roof height is a building height (canopies, tanks, auxiliary or temporary
#: structures keep their value as ``roof_height_m`` only, so they never stand in for a building).
BUILDING_FEATURE_CODES = {"2100", "5100", "5110"}

PLUTO_FIELDS = (
    "bbl",
    "zonedist1",
    "zonedist2",
    "zonedist3",
    "zonedist4",
    "overlay1",
    "overlay2",
    "spdist1",
    "spdist2",
    "spdist3",
    "builtfar",
    "residfar",
    "commfar",
    "facilfar",
    "lotarea",
    "bldgarea",
    "numfloors",
    "yearbuilt",
    "landuse",
    "bldgclass",
    "latitude",
    "longitude",
    "version",
)
LAND_USE = {
    "01": "one and two family buildings",
    "02": "multi-family walk-up buildings",
    "03": "multi-family elevator buildings",
    "04": "mixed residential and commercial buildings",
    "05": "commercial and office buildings",
    "06": "industrial and manufacturing",
    "07": "transportation and utility",
    "08": "public facilities and institutions",
    "09": "open space and outdoor recreation",
    "10": "parking facilities",
    "11": "vacant land",
}


def within_box(cell: Cell, column: str = "the_geom") -> str:
    x0, y0, x1, y1 = cell.bbox
    return f"within_box({column},{y1},{x0},{y0},{x1})"


def lat_lon_range(cell: Cell) -> str:
    x0, y0, x1, y1 = cell.bbox
    return f"latitude >= {y0} AND latitude < {y1} AND longitude >= {x0} AND longitude < {x1}"


# ---------------------------------------------------------------------------------- footprints


def building_features(rows: list[dict[str, Any]], cell: Cell) -> list[dict[str, Any]]:
    """Canonical payload features (rounded geometry, whitelisted fields) owned by the cell."""
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        if str(row.get("feature_code", "")) in SKIPPED_FEATURE_CODES:
            continue
        geom = clean_geometry(row.get("the_geom"))
        if geom is None or not owned_by_cell(geom, cell):
            continue
        props = {
            k: row.get(k) for k in BUILDING_FIELDS if k != "the_geom" and row.get(k) is not None
        }
        key = row.get("doitt_id") or f"{row.get('bin')}@{geom.centroid.x:.6f},{geom.centroid.y:.6f}"
        ref = f"nyc_bldg:{key}"
        out[ref] = {"ref": ref, "geometry": geojson_of(geom), "properties": props}
    return [out[k] for k in sorted(out)]


def building_items(payload: dict[str, Any]) -> list[StageItem]:
    items = []
    for feat in payload.get("features", []):
        props = feat["properties"]
        geom = clean_geometry(feat["geometry"])
        if geom is None:
            continue
        height_ft = num(props.get("height_roof"))
        ground_ft = num(props.get("ground_elevation"))
        code = str(props.get("feature_code") or "")
        roof_m = rnd(height_ft * FEET_TO_M, 2) if height_ft and height_ft > 0 else None
        is_building = code in BUILDING_FEATURE_CODES or not code
        attrs = compact(
            {
                "area_m2": area_m2(geom),
                "height_m": roof_m if is_building else None,
                "roof_height_m": None if is_building else roof_m,
                "ground_elevation_m": rnd(ground_ft * FEET_TO_M, 2)
                if ground_ft is not None
                else None,
                "year_built": year(props.get("construction_year")),
                "bin": props.get("bin"),
                "bbl": props.get("base_bbl"),
                "structure": FEATURE_CODES.get(code, code or None),
                "status": props.get("last_status_type"),
                "geometry_source": props.get("geom_source"),
            }
        )
        if "height_m" in attrs:
            attrs["height_estimated"] = False
            attrs["height_source"] = (
                "measured: NYC building footprints roof height above ground (photogrammetry)"
            )
        attrs["official"] = True
        items.append(
            StageItem(
                external_ref=feat["ref"],
                geometry=feat["geometry"],
                attributes=attrs,
                estimation=None,
            )
        )
    return items


class NycBuildingFootprintsStage(OfficialStage):
    source_id = "nyc_building_footprints"
    layer = "heights"
    licence = LICENCE
    terms_url = TERMS_URL
    attribution = (
        "NYC Open Data: Building Footprints, NYC Office of Technology and Innovation (OTI)"
    )
    access_mode = "official_api"
    coverage = NYC
    dataset = "nyc-opendata/5zhs-2jue"
    rate_limit = RateLimit(requests_per_minute=20)
    noun = "building"

    def __init__(self, *, url: str = BUILDINGS_URL, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.url = url

    def fetch(self, cell: Cell, cache_dir: str, refresh: bool) -> dict[str, Any]:
        rows, truncated = socrata_rows(
            self.http, self.url, where=within_box(cell), select=BUILDING_FIELDS, order=":id"
        )
        return {"truncated": truncated, "features": building_features(rows, cell)}

    def items(self, payload: dict[str, Any]) -> list[StageItem]:
        return building_items(payload)

    def summary(self, items: list[StageItem]) -> str:
        measured = sum(1 for i in items if "height_m" in i.attributes)
        return (
            f"{len(items)} official NYC building footprints, {measured} with measured roof heights."
        )


# --------------------------------------------------------------------------------------- PLUTO


def lot_features(rows: list[dict[str, Any]], cell: Cell) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        lon, lat = num(row.get("longitude")), num(row.get("latitude"))
        if lon is None or lat is None or not in_cell(lon, lat, cell):
            continue
        bbl = str(row.get("bbl") or "").split(".")[0]
        if not bbl:
            continue
        props = {k: row.get(k) for k in PLUTO_FIELDS if row.get(k) is not None}
        props["bbl"] = bbl
        props.pop("latitude", None)
        props.pop("longitude", None)
        out[bbl] = {
            "ref": f"nyc_pluto:{bbl}",
            "geometry": geojson_of(Point(lon, lat)),
            "properties": props,
        }
    return [out[k] for k in sorted(out)]


def lot_items(payload: dict[str, Any]) -> list[StageItem]:
    items = []
    for feat in payload.get("features", []):
        p = feat["properties"]
        zones = [p[k] for k in ("zonedist1", "zonedist2", "zonedist3", "zonedist4") if p.get(k)]
        if not zones:
            continue  # lots without a zoning district (e.g. streets/parks records) add nothing
        land_use_code = str(p.get("landuse") or "").zfill(2) if p.get("landuse") else None
        lot_ft2, floor_ft2 = num(p.get("lotarea")), num(p.get("bldgarea"))
        floors = num(p.get("numfloors"))
        attrs = compact(
            {
                "plan_name": f"NYC Zoning Resolution (PLUTO {p.get('version') or 'current'})",
                "zone_code": zones[0],
                "zone_codes": zones,
                "commercial_overlay": [p[k] for k in ("overlay1", "overlay2") if p.get(k)],
                "special_district": [p[k] for k in ("spdist1", "spdist2", "spdist3") if p.get(k)],
                "far_built": rnd(num(p.get("builtfar")), 2),
                "far_max_residential": rnd(num(p.get("residfar")), 2),
                "far_max_commercial": rnd(num(p.get("commfar")), 2),
                "far_max_community_facility": rnd(num(p.get("facilfar")), 2),
                "lot_area_m2": rnd(lot_ft2 * SQFT_TO_M2, 1) if lot_ft2 else None,
                "floor_area_m2": rnd(floor_ft2 * SQFT_TO_M2, 1) if floor_ft2 else None,
                "floors": rnd(floors, 1) if floors else None,
                "year_built": year(p.get("yearbuilt")),
                "land_use": LAND_USE.get(land_use_code or ""),
                "land_use_code": land_use_code,
                "building_class": p.get("bldgclass"),
                "bbl": p.get("bbl"),
                "status": "adopted",
            }
        )
        attrs["official"] = True
        items.append(
            StageItem(external_ref=feat["ref"], geometry=feat["geometry"], attributes=attrs)
        )
    return items


class NycPlutoStage(OfficialStage):
    source_id = "nyc_pluto"
    layer = "plan_zones"
    licence = LICENCE
    terms_url = TERMS_URL
    attribution = (
        "NYC Open Data: Primary Land Use Tax Lot Output (PLUTO), NYC Department of City Planning"
    )
    access_mode = "official_api"
    coverage = NYC
    dataset = "nyc-opendata/64uk-42ks"
    rate_limit = RateLimit(requests_per_minute=20)
    noun = "tax lot"

    def __init__(self, *, url: str = PLUTO_URL, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.url = url

    def fetch(self, cell: Cell, cache_dir: str, refresh: bool) -> dict[str, Any]:
        rows, truncated = socrata_rows(
            self.http, self.url, where=lat_lon_range(cell), select=PLUTO_FIELDS, order="bbl"
        )
        versions = sorted({str(r.get("version")) for r in rows if r.get("version")})
        return {
            "truncated": truncated,
            "release": versions[-1] if versions else None,
            "features": lot_features(rows, cell),
        }

    def items(self, payload: dict[str, Any]) -> list[StageItem]:
        return lot_items(payload)

    def summary(self, items: list[StageItem]) -> str:
        zones = sorted({str(i.attributes.get("zone_code")) for i in items})
        shown = ", ".join(zones[:6]) + (" ..." if len(zones) > 6 else "")
        return f"{len(items)} NYC tax lots with official zoning ({shown})."
