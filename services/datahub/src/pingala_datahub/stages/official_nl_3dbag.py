"""3DBAG (Netherlands): building heights per BAG footprint (``nl_3dbag``, layer ``heights``).

3DBAG (TU Delft 3D geoinformation group and 3DGI) reconstructs every building of the Dutch
Basisregistratie Adressen en Gebouwen (BAG) from the national AHN airborne LiDAR point clouds.
We read the official 2D WFS (``https://data.3dbag.nl/api/BAG3D/wfs``, feature type
``BAG3D:lod12``: one footprint per BAG building part) inside the cell's bounding box only.

Mapped values:

- ``height_m`` = ``b3_h_70p - b3_h_maaiveld`` (70th percentile roof height above ground, the value
  3DBAG uses for its LoD1.2 blocks) — measured from LiDAR, so **not** estimated;
- ``roof_max_height_m`` = ``b3_h_max - b3_h_maaiveld``; ``ground_elevation_m`` = ``b3_h_maaiveld``
  (NAP);
- ``floors`` = ``b3_bouwlagen`` — 3DBAG's own *estimate* of storeys, flagged ``floors_estimated``;
- ``year_built`` = BAG ``oorspronkelijkbouwjaar`` (BAG placeholder years such as 1005 dropped);
- ``roof_type``, LiDAR source and year, BAG status and id.

Licence: CC BY 4.0 (https://docs.3dbag.nl/en/copyright/, retrieved 2026-09-18); attribution
"© 3DBAG by tudelft3d and 3DGI" with a link to the copyright page; changes must be indicated
(we store derived heights above ground and keep the original fields' names in ``height_source``).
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
    year,
)
from pingala_datahub.stages.base import RateLimit, StageItem

NETHERLANDS = Coverage("the Netherlands", ((3.2, 50.7, 7.3, 53.7),))
WFS_URL = "https://data.3dbag.nl/api/BAG3D/wfs"
TYPENAME = "BAG3D:lod12"
PROPERTIES = (
    "geom",
    "identificatie",
    "b3_pand_deel_id",
    "b3_h_70p",
    "b3_h_max",
    "b3_h_maaiveld",
    "b3_bouwlagen",
    "oorspronkelijkbouwjaar",
    "b3_dak_type",
    "b3_pw_bron",
    "b3_pw_datum",
    "status",
    "b3_kas_warenhuis",
)


def features_from(raw: list[dict[str, Any]], cell: Cell) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for feat in raw:
        props = dict(feat.get("properties") or {})
        geom = clean_geometry(feat.get("geometry"))
        if geom is None or not owned_by_cell(geom, cell):
            continue
        bag_id = str(props.get("identificatie") or feat.get("id") or "")
        ref = f"3dbag:{bag_id}:{props.get('b3_pand_deel_id') or 0}"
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
        ground = num(p.get("b3_h_maaiveld"))
        h70, hmax = num(p.get("b3_h_70p")), num(p.get("b3_h_max"))
        height = h70 - ground if h70 is not None and ground is not None else None
        roof_max = hmax - ground if hmax is not None and ground is not None else None
        floors = num(p.get("b3_bouwlagen"))
        attrs = compact(
            {
                "area_m2": area_m2(geom),
                "height_m": rnd(height, 2) if height is not None and height > 0 else None,
                "roof_max_height_m": rnd(roof_max, 2) if roof_max and roof_max > 0 else None,
                "ground_elevation_m": rnd(ground, 2),
                "floors": int(floors) if floors and floors > 0 else None,
                "year_built": year(p.get("oorspronkelijkbouwjaar"), earliest=1200),
                "roof_type": p.get("b3_dak_type"),
                "lidar": " ".join(str(v) for v in (p.get("b3_pw_bron"), p.get("b3_pw_datum")) if v)
                or None,
                "status": p.get("status"),
                "greenhouse_or_warehouse": True if p.get("b3_kas_warenhuis") else None,
                "bag_id": p.get("identificatie"),
            }
        )
        if "height_m" in attrs:
            attrs["height_estimated"] = False
            attrs["height_source"] = "measured: 3DBAG LiDAR roof height (b3_h_70p - b3_h_maaiveld)"
        if "floors" in attrs:
            attrs["floors_estimated"] = True  # 3DBAG estimates storeys from the model
        attrs["official"] = True
        items.append(
            StageItem(external_ref=feat["ref"], geometry=feat["geometry"], attributes=attrs)
        )
    return items


class ThreeDBagStage(OfficialStage):
    source_id = "nl_3dbag"
    layer = "heights"
    licence = "CC BY 4.0 (3DBAG)"
    terms_url = "https://docs.3dbag.nl/en/copyright/"
    attribution = "© 3DBAG by tudelft3d and 3DGI (https://docs.3dbag.nl/en/copyright), CC BY 4.0"
    access_mode = "official_api"
    coverage = NETHERLANDS
    dataset = "3dbag/wfs-lod12"
    rate_limit = RateLimit(requests_per_minute=20)

    def __init__(self, *, url: str = WFS_URL, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.url = url

    def fetch(self, cell: Cell, cache_dir: str, refresh: bool) -> dict[str, Any]:
        raw, truncated = wfs_features(
            self.http, self.url, TYPENAME, cell, properties=PROPERTIES, sort_by="fid"
        )
        return {"truncated": truncated, "features": features_from(raw, cell)}

    def items(self, payload: dict[str, Any]) -> list[StageItem]:
        return items_from(payload)

    def summary(self, items: list[StageItem]) -> str:
        measured = sum(1 for i in items if "height_m" in i.attributes)
        return f"{len(items)} 3DBAG buildings, {measured} with LiDAR-measured heights."
