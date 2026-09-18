"""Registry stage: Development Plan land-use zones and reservations import (T065).

Development Plans (DP) are published by planning authorities as sanctioned maps — sometimes as GIS
layers, usually as PDF sheets. No portal is scraped. Operators place official GIS layers, or
validators digitise zones from the published PDF sheets, into the registry folder:

``<data_root>/registry/dp_zones/`` (or ``registry_root`` / ``dp_zones``)

``source.json`` (required)::

    {
      "title": "Nashik Municipal Corporation Development Plan 2017-2036 (sanctioned)",
      "publisher": "Nashik Municipal Corporation / Urban Development Department, GoM",
      "published": "2017-11-14",
      "url": "https://nmc.gov.in/...",      # page where the plan is published
      "retrieved": "2026-09-10",
      "crs": "EPSG:32643"                    # optional; CRS of files without their own CRS
    }

Layer files: ``*.geojson`` (RFC 7946 WGS84, or a legacy ``crs`` member), ``*.shp`` with ``.prj``,
or ``*.csv`` with a ``wkt`` column. Imported properties (anything else is ignored):

=====================  ========  ===========================================================
``plan_name``          required  short plan name, e.g. ``NMC DP 2017``
``zone_code``          one of    land-use zone code as printed (e.g. ``R1``, ``C``, ``I``)
``reservation_code``   one of    reservation number/code (e.g. ``RS-123``)
``zone_name``, ``reservation_name``, ``sheet``, ``plan_year``, ``status`` (draft|sanctioned|
modified), ``digitised_from`` (e.g. "sheet 12 PDF p.3"), ``digitised`` (true when drawn by a
validator from a PDF)
=====================  ========  ===========================================================

Validator digitisation hook: :func:`save_digitised_feature` appends one validator-drawn polygon to
``digitised-<plan>.geojson`` in the folder (never overwriting official GIS files). Digitised items
carry ``estimation.method = "validator digitised from published DP sheet"`` so reviews can weigh
them. Validator identity is recorded by the Data Hub audit log, not in the registry file.

Licence: public government publication — **VERIFY terms at legal review**.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from shapely.geometry import mapping, shape

from pingala_datahub.cells import Cell
from pingala_datahub.stages._heavy_common import (
    build_result,
    cell_dir,
    clip_to_cell,
    load_registry_features,
    read_json,
    read_registry_source,
    registry_dir,
    registry_fingerprint,
    rnd,
    round_coords,
    write_json,
)
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult

PAYLOAD_VERSION = "1"
TEXT_FIELDS = ("zone_name", "reservation_name", "sheet", "plan_year", "status", "digitised_from")
STATUSES = ("draft", "sanctioned", "modified")


def normalise_zone(props: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    plan = str(props.get("plan_name", "")).strip()
    zone = str(props.get("zone_code", "") or "").strip()
    resv = str(props.get("reservation_code", "") or "").strip()
    if not plan:
        return None, "plan_name is required"
    if not zone and not resv:
        return None, "zone_code or reservation_code is required"
    out: dict[str, Any] = {"plan_name": plan}
    if zone:
        out["zone_code"] = zone
    if resv:
        out["reservation_code"] = resv
    for f in TEXT_FIELDS:
        value = str(props.get(f, "") or "").strip()
        if value:
            out[f] = value
    if "status" in out and out["status"].lower() not in STATUSES:
        return None, f"status must be one of {', '.join(STATUSES)}"
    digitised = props.get("digitised")
    out["digitised"] = digitised is True or str(digitised).lower() in ("true", "1", "yes")
    return out, ""


def build_payload(folder: Path, cell: Cell) -> dict[str, Any]:
    source, problem = read_registry_source(folder)
    payload: dict[str, Any] = {
        "payload_version": PAYLOAD_VERSION,
        "cell": cell.key,
        "source": source,
        "problem": problem,
        "zones": [],
        "rejected": [],
    }
    if source is None:
        return payload
    for fname, row, geom, props in load_registry_features(folder, source.get("crs")):
        attrs, reason = normalise_zone(props)
        if attrs is None or geom is None:
            payload["rejected"].append(
                {"file": fname, "row": row, "reason": reason or "no geometry"}
            )
            continue
        clipped, share = clip_to_cell(geom, cell)
        if clipped is None:
            continue
        attrs["cell_overlap_share"] = rnd(share, 4)
        payload["zones"].append(
            {"file": fname, "row": row, "geometry": clipped, "attributes": attrs}
        )
    payload["zones"].sort(key=lambda z: (z["file"], z["row"]))
    return payload


def items_from_payload(payload: dict[str, Any]) -> list[StageItem]:
    items = []
    for z in payload.get("zones", []):
        a = z["attributes"]
        code = a.get("reservation_code") or a.get("zone_code")
        items.append(
            StageItem(
                external_ref=f"dp:{a['plan_name']}:{code}:{z['file']}#{z['row']}",
                geometry=z["geometry"],
                attributes=dict(a),
                estimation={
                    "method": "validator digitised from published DP sheet",
                    "inputs": {"digitised_from": a.get("digitised_from")},
                    "confidence": None,
                }
                if a.get("digitised")
                else None,
            )
        )
    return items


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "plan"


def save_digitised_feature(
    registry_root: str | None, geometry: dict[str, Any], properties: dict[str, Any]
) -> dict[str, Any]:
    """Validator digitisation hook: append a drawn DP polygon to the plan's digitised layer.

    ``geometry`` is GeoJSON in WGS84; ``properties`` follow the import columns and must include
    ``plan_name``, a code, and ``digitised_from`` (which published sheet/page it was traced from).
    Returns the stored feature. Raises ``ValueError`` with a plain message when invalid.
    """
    attrs, reason = normalise_zone({**properties, "digitised": True})
    if attrs is None:
        raise ValueError(reason)
    if not attrs.get("digitised_from"):
        raise ValueError("Say which published sheet and page the zone was traced from.")
    geom = shape(geometry)
    if geom.is_empty or not geom.is_valid or geom.geom_type not in ("Polygon", "MultiPolygon"):
        raise ValueError("Draw a closed, non-self-intersecting polygon.")
    folder = registry_dir(registry_root, "dp_zones")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"digitised-{_slug(attrs['plan_name'])}.geojson"
    doc = (
        json.loads(path.read_text(encoding="utf-8"))
        if path.exists()
        else {"type": "FeatureCollection", "features": []}
    )
    gj = mapping(geom)
    feature = {
        "type": "Feature",
        "geometry": {
            "type": gj["type"],
            "coordinates": round_coords(json.loads(json.dumps(gj["coordinates"]))),
        },
        "properties": attrs,
    }
    doc["features"].append(feature)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(doc, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
    return feature


class DpZonesStage(Stage):
    source_id = "dp_maps"
    layer = "plan_zones"
    speed = "registry"
    licence = "Public government publication — VERIFY terms at legal review"
    terms_url = "Recorded per plan in source.json (url of the publishing authority)"
    attribution = "Development Plan, published by the planning authority named in the source record"
    access_mode = "bulk_download"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=60)

    def __init__(self, *, registry_root: str | None = None) -> None:
        self.folder = registry_dir(registry_root, "dp_zones")
        self._version = "none"

    def source_version(self) -> str:
        return f"dp-zones/import-{self._version}"

    def run(self, cell: Cell, *, cache_dir: str, refresh: bool = False) -> StageResult:
        if not self.folder.is_dir():
            payload = {
                "payload_version": PAYLOAD_VERSION,
                "cell": cell.key,
                "source": None,
                "problem": "no registry folder",
                "zones": [],
                "rejected": [],
            }
            path = cell_dir(cache_dir, self.source_id, cell) / "payload-none.json"
            write_json(path, payload)
            return build_result(
                self,
                cell,
                payload=payload,
                payload_path=path,
                cache_dir=cache_dir,
                items=[],
                source_version=self.source_version(),
                missing=True,
                message="No Development Plan layer has been imported for this area. "
                f"A data admin can add one in {self.folder.as_posix()}.",
            )
        self._version = registry_fingerprint(self.folder)
        path = cell_dir(cache_dir, self.source_id, cell) / (
            f"payload-v{PAYLOAD_VERSION}-{self._version}.json"
        )
        if path.exists() and not refresh:
            payload = read_json(path)
        else:
            payload = build_payload(self.folder, cell)
            write_json(path, payload)
        items = items_from_payload(payload)
        if payload["source"] is None:
            msg = f"Development Plan not imported: {payload['problem']}."
        elif not items:
            msg = "The imported Development Plan has no zone or reservation in this cell."
        else:
            n_dig = sum(1 for i in items if i.attributes.get("digitised"))
            msg = f"{len(items)} plan zone(s)/reservation(s) from {payload['source']['title']}" + (
                f", {n_dig} digitised by validators." if n_dig else "."
            )
        if payload["rejected"]:
            msg += f" {len(payload['rejected'])} feature(s) were skipped as invalid."
        result = build_result(
            self,
            cell,
            payload=payload,
            payload_path=path,
            cache_dir=cache_dir,
            items=items,
            source_version=self.source_version(),
            missing=not items,
            message=msg,
        )
        if payload.get("source"):
            result.terms_url = payload["source"]["url"]
            result.attribution = f"{payload['source']['title']} — {payload['source']['publisher']}"
        return result
