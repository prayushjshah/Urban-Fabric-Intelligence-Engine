"""Berlin building heights (``berlin_building_heights``, layer ``heights``).

The Senate Department for Urban Development, Building and Housing publishes "Gebäudehöhen
(Umweltatlas)": roof heights of every building, computed from Berlin's official LoD2 3D building
models, on the ALKIS cadastre footprints, with the ALKIS number of storeys above ground. We read
the official WFS (``https://gdi.berlin.de/services/wfs/ua_gebaeudehoehen``, feature type
``ua_gebaeudehoehen:gebaeudehoehen``) inside the cell's bounding box only. Street names and house
numbers in the service are not stored.

Mapped values: ``height_m`` = ``hoehe`` (roof height above ground from LoD2, measured — **not**
estimated), ``floors`` = ``geschosse`` (ALKIS register), roof form, building function, footprint
date and the source of the roof height.

Licence: Datenlizenz Deutschland - Zero - Version 2.0 (dl-de/zero-2.0): "Any use is permitted
without restrictions or conditions" (https://www.govdata.de/dl-de/zero-2-0; dataset page
https://daten.berlin.de/datensaetze/gebaudehohen-umweltatlas-wfs-d918088d, retrieved 2026-09-18).
Attribution is not required; we still name the publisher.
"""

from __future__ import annotations

from typing import Any

from pingala_datahub.cells import Cell
from pingala_datahub.stages._official_common import (
    Coverage,
    OfficialStage,
    area_m2,
    clean_geometry,
    compact,
    geojson_of,
    num,
    owned_by_cell,
    rnd,
    wfs_features,
)
from pingala_datahub.stages.base import RateLimit, StageItem

BERLIN = Coverage("Berlin", ((13.08, 52.33, 13.77, 52.68),))
WFS_URL = "https://gdi.berlin.de/services/wfs/ua_gebaeudehoehen"
TYPENAME = "ua_gebaeudehoehen:gebaeudehoehen"
PROPERTIES = (
    "geom",
    "gml_id",
    "hoehe",
    "geschosse",
    "dachart_txt",
    "funktion_txt",
    "grundrissaktualitaet",
    "quelledachhoehe_txt",
)


def features_from(raw: list[dict[str, Any]], cell: Cell) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for feat in raw:
        props = dict(feat.get("properties") or {})
        geom = clean_geometry(feat.get("geometry"))
        if geom is None or not owned_by_cell(geom, cell):
            continue
        ref = f"berlin_alkis:{props.get('gml_id') or feat.get('id')}"
        keep = {k: props.get(k) for k in PROPERTIES if k != "geom" and props.get(k) is not None}
        out[ref] = {"ref": ref, "geometry": geojson_of(geom), "properties": keep}
    return [out[k] for k in sorted(out)]


def items_from(payload: dict[str, Any]) -> list[StageItem]:
    items = []
    for feat in payload.get("features", []):
        p = feat["properties"]
        geom = clean_geometry(feat["geometry"])
        if geom is None:
            continue
        height, floors = num(p.get("hoehe")), num(p.get("geschosse"))
        attrs = compact(
            {
                "area_m2": area_m2(geom),
                "height_m": rnd(height, 2) if height and height > 0 else None,
                "floors": int(floors) if floors and floors > 0 else None,
                "roof_type": p.get("dachart_txt"),
                "use": p.get("funktion_txt"),
                "footprint_date": p.get("grundrissaktualitaet"),
                "alkis_id": p.get("gml_id"),
            }
        )
        if "height_m" in attrs:
            attrs["height_estimated"] = False
            method = p.get("quelledachhoehe_txt") or "LoD2 building model"
            attrs["height_source"] = f"measured: Berlin LoD2 roof height ({method})"
        attrs["official"] = True
        items.append(
            StageItem(external_ref=feat["ref"], geometry=feat["geometry"], attributes=attrs)
        )
    return items


class BerlinBuildingHeightsStage(OfficialStage):
    source_id = "berlin_building_heights"
    layer = "heights"
    licence = "dl-de/zero-2.0 (Datenlizenz Deutschland - Zero - Version 2.0)"
    terms_url = "https://www.govdata.de/dl-de/zero-2-0"
    attribution = (
        "Gebäudehöhen (Umweltatlas), Senatsverwaltung für Stadtentwicklung, Bauen und Wohnen "
        "Berlin, dl-de/zero-2.0"
    )
    access_mode = "official_api"
    coverage = BERLIN
    dataset = "berlin-gdi/ua_gebaeudehoehen"
    rate_limit = RateLimit(requests_per_minute=20)

    def __init__(self, *, url: str = WFS_URL, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.url = url

    def fetch(self, cell: Cell, cache_dir: str, refresh: bool) -> dict[str, Any]:
        raw, truncated = wfs_features(
            self.http, self.url, TYPENAME, cell, properties=PROPERTIES, sort_by="gisid"
        )
        return {"truncated": truncated, "features": features_from(raw, cell)}

    def items(self, payload: dict[str, Any]) -> list[StageItem]:
        return items_from(payload)

    def summary(self, items: list[StageItem]) -> str:
        measured = sum(1 for i in items if "height_m" in i.attributes)
        return f"{len(items)} official Berlin buildings, {measured} with LoD2 roof heights."
