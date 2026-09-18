"""France: IGN BD TOPO buildings with heights and storeys (``fr_ign_bdtopo``, layer ``heights``).

BD TOPO (Institut national de l'information géographique et forestière) is the national
topographic database; its ``batiment`` class carries each building's height (``hauteur``, metres
from ground to gutter/roof), number of storeys (``nombre_d_etages``, from the land-tax files),
dwellings, use and the altimetric acquisition method. We read the official Géoplateforme WFS
(``https://data.geopf.fr/wfs/ows``, feature type ``BDTOPO_V3:batiment``) inside the cell's bounding
box only, well under the documented WFS limit (30 requests/second).

Honesty: BD TOPO heights are measured by stereo-restitution/correlation for many buildings but
*interpolated* for others (``methode_d_acquisition_altimetrique`` such as "Interpolation bâti
BDTopo"). Only heights from a measuring method are stored as measured; the rest keep
``height_estimated: True`` with the source's method in ``height_source``.

Licence: Licence Ouverte / Open Licence version 2.0 (Etalab), as stated for BD TOPO on
https://www.data.gouv.fr/datasets/bd-topo-r (retrieved 2026-09-18); Géoplateforme terms
https://cartes.gouv.fr/cgu (15 Oct 2024) allow commercial use of the APIs. Attribution names the
source and date of last update.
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

# Metropolitan France and Corsica (overseas departments are not in the reference-city list yet).
FRANCE = Coverage("metropolitan France", ((-5.3, 41.3, 9.7, 51.15),))
WFS_URL = "https://data.geopf.fr/wfs/ows"
TYPENAME = "BDTOPO_V3:batiment"
PROPERTIES = (
    "geometrie",
    "cleabs",
    "nature",
    "usage_1",
    "usage_2",
    "construction_legere",
    "etat_de_l_objet",
    "nombre_de_logements",
    "nombre_d_etages",
    "hauteur",
    "altitude_minimale_sol",
    "methode_d_acquisition_altimetrique",
    "date_d_apparition",
    "identifiants_rnb",
)
#: Acquisition methods that measure the height (anything else is treated as estimated).
MEASURED_METHODS = ("corrélation", "correlation", "stéréo", "stereo", "photogramm", "lidar", "levé")


def is_measured(method: str | None) -> bool:
    text = (method or "").lower()
    return any(m in text for m in MEASURED_METHODS) and "interpol" not in text


def features_from(raw: list[dict[str, Any]], cell: Cell) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for feat in raw:
        props = dict(feat.get("properties") or {})
        geom = clean_geometry(feat.get("geometry"))
        if geom is None or not owned_by_cell(geom, cell):
            continue
        ref = f"bdtopo:{props.get('cleabs') or feat.get('id')}"
        keep = {
            k: props.get(k) for k in PROPERTIES if k != "geometrie" and props.get(k) is not None
        }
        out[ref] = {"ref": ref, "geometry": geojson_of(geom), "properties": keep}
    return [out[k] for k in sorted(out)]


def items_from(payload: dict[str, Any]) -> list[StageItem]:
    items = []
    for feat in payload.get("features", []):
        p = feat["properties"]
        geom = clean_geometry(feat["geometry"])
        if geom is None:
            continue
        height, floors = num(p.get("hauteur")), num(p.get("nombre_d_etages"))
        dwellings = num(p.get("nombre_de_logements"))
        uses = [u for u in (p.get("usage_1"), p.get("usage_2")) if u and u != "Indifférencié"]
        method = p.get("methode_d_acquisition_altimetrique")
        attrs = compact(
            {
                "area_m2": area_m2(geom),
                "height_m": rnd(height, 2) if height and height > 0 else None,
                "floors": int(floors) if floors and floors > 0 else None,
                "dwellings": int(dwellings) if dwellings and dwellings > 0 else None,
                "use": ", ".join(uses) or None,
                "nature": p.get("nature"),
                "light_structure": True if p.get("construction_legere") else None,
                "state": p.get("etat_de_l_objet"),
                "ground_elevation_m": rnd(num(p.get("altitude_minimale_sol")), 2),
                "rnb_id": p.get("identifiants_rnb"),
                "bdtopo_id": p.get("cleabs"),
            }
        )
        if "height_m" in attrs:
            measured = is_measured(method)
            attrs["height_estimated"] = not measured
            attrs["height_source"] = (
                f"{'measured' if measured else 'official estimate'}: IGN BD TOPO hauteur "
                f"({method or 'method not stated'})"
            )
        attrs["official"] = True
        items.append(
            StageItem(external_ref=feat["ref"], geometry=feat["geometry"], attributes=attrs)
        )
    return items


class IgnBdTopoBuildingsStage(OfficialStage):
    source_id = "fr_ign_bdtopo"
    layer = "heights"
    licence = "Licence Ouverte / Open Licence 2.0 (Etalab)"
    terms_url = "https://www.data.gouv.fr/datasets/bd-topo-r"
    attribution = (
        "IGN, BD TOPO® via Géoplateforme, Licence Ouverte 2.0 (Etalab); retrieval date in the "
        "dataset record"
    )
    access_mode = "official_api"
    coverage = FRANCE
    dataset = "ign-geoplateforme/BDTOPO_V3:batiment"
    rate_limit = RateLimit(requests_per_minute=30)

    def __init__(self, *, url: str = WFS_URL, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.url = url

    def fetch(self, cell: Cell, cache_dir: str, refresh: bool) -> dict[str, Any]:
        raw, truncated = wfs_features(
            self.http, self.url, TYPENAME, cell, properties=PROPERTIES, sort_by="cleabs"
        )
        return {"truncated": truncated, "features": features_from(raw, cell)}

    def items(self, payload: dict[str, Any]) -> list[StageItem]:
        return items_from(payload)

    def summary(self, items: list[StageItem]) -> str:
        with_height = [i for i in items if "height_m" in i.attributes]
        measured = sum(1 for i in with_height if not i.attributes.get("height_estimated"))
        return (
            f"{len(items)} IGN BD TOPO buildings: {len(with_height)} with heights "
            f"({measured} measured, {len(with_height) - measured} estimated by IGN)."
        )
