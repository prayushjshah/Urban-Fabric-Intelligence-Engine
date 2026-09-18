"""Registry stage: Maharashtra IGR Annual Statement of Rates (ready reckoner) import (T065).

No web scraping: the IGR portal's interactive search is never queried. An operator (data admin)
places an extract of the **officially published** Annual Statement of Rates in the registry
folder, together with a description of the document. With no folder or no ``source.json`` the stage
returns ``missing=True`` with a plain message.

Input folder: ``<data_root>/registry/igr_rates/`` (or ``registry_root`` / ``igr_rates``)

``source.json`` (required)::

    {
      "title": "Annual Statement of Rates 2025-26, Nashik district",
      "publisher": "Department of Registration and Stamps, Government of Maharashtra",
      "published": "2025-04-01",
      "url": "https://igrmaharashtra.gov.in/...",          # page where the document is published
      "retrieved": "2026-09-10",
      "crs": "EPSG:4326",                                  # optional, CRS of CSV/GeoJSON geometry
      "notes": "Zone polygons digitised from the published zone map"   # optional
    }

Rate files (one or more; UTF-8):

- ``*.geojson`` — FeatureCollection, one feature per valuation zone (polygon), or
- ``*.csv`` — one row per zone with a ``wkt`` geometry column (or ``lon``,``lat`` for a point), or
- ``*.shp`` (+ ``.dbf``/``.prj``) — Shapefile.

Columns / properties (only these are imported; anything else — e.g. owner names — is ignored):

========================  ========  =====================================================
``zone_id``               required  zone / sub-zone code as printed in the statement
``rate_year``             required  financial year, e.g. ``2025-26``
``open_land_inr_sqm``     rate      open land rate, ₹ per m²
``residential_inr_sqm``   rate      residential flat rate, ₹ per m²
``office_inr_sqm``        rate      office rate, ₹ per m²
``shop_inr_sqm``          rate      shop rate, ₹ per m²
``industrial_inr_sqm``    rate      industrial rate, ₹ per m²
``district``, ``taluka``, ``village``, ``locality``, ``survey_numbers``, ``zone_description``,
``page_ref``              optional  text (``page_ref`` = page of the published document)
========================  ========  =====================================================

At least one rate column is required. Numbers may contain thousands separators. Rows that fail
validation are counted and listed by file and row number (no content) in the payload.

Licence: public government publication; no explicit open licence found — **VERIFY at legal
review**. Used internally for aggregated indicators only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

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
    write_json,
)
from pingala_datahub.stages.base import RateLimit, Stage, StageItem, StageResult

PAYLOAD_VERSION = "1"
RATE_FIELDS = (
    "open_land_inr_sqm",
    "residential_inr_sqm",
    "office_inr_sqm",
    "shop_inr_sqm",
    "industrial_inr_sqm",
)
TEXT_FIELDS = (
    "district",
    "taluka",
    "village",
    "locality",
    "survey_numbers",
    "zone_description",
    "page_ref",
)


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, int | float):
        return float(value)
    try:
        return float(str(value).replace(",", "").replace("₹", "").strip())
    except ValueError:
        return None


def normalise_rate(props: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """Whitelisted, typed attributes for one zone, or (None, reason)."""
    zone = str(props.get("zone_id", "")).strip()
    year = str(props.get("rate_year", "")).strip()
    if not zone or not year:
        return None, "zone_id and rate_year are required"
    out: dict[str, Any] = {"zone_id": zone, "rate_year": year}
    for f in RATE_FIELDS:
        raw = props.get(f)
        num = _number(raw)
        if raw not in (None, "") and (num is None or num < 0):
            return None, f"{f} is not a valid amount"
        if num is not None:
            out[f] = rnd(num, 2)
    if not any(f in out for f in RATE_FIELDS):
        return None, "no rate columns"
    for f in TEXT_FIELDS:
        if str(props.get(f, "")).strip():
            out[f] = str(props[f]).strip()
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
        attrs, reason = normalise_rate(props)
        if attrs is None:
            payload["rejected"].append({"file": fname, "row": row, "reason": reason})
            continue
        if geom is None:
            payload["rejected"].append({"file": fname, "row": row, "reason": "no geometry"})
            continue
        clipped, share = clip_to_cell(geom, cell)
        if clipped is None:
            continue
        attrs["cell_overlap_share"] = rnd(share, 4)
        payload["zones"].append(
            {"file": fname, "row": row, "geometry": clipped, "attributes": attrs}
        )
    payload["zones"].sort(
        key=lambda z: (
            z["attributes"]["rate_year"],
            z["attributes"]["zone_id"],
            z["file"],
            z["row"],
        )
    )
    return payload


def items_from_payload(payload: dict[str, Any]) -> list[StageItem]:
    src = payload.get("source") or {}
    return [
        StageItem(
            external_ref=f"igr:{z['attributes']['rate_year']}:{z['attributes']['zone_id']}:{z['row']}",
            geometry=z["geometry"],
            attributes=dict(z["attributes"]),
            estimation=None
            if not src.get("notes")
            else {
                "method": "operator import of published statement",
                "inputs": {"notes": src["notes"]},
                "confidence": None,
            },
        )
        for z in payload.get("zones", [])
    ]


class IgrRatesStage(Stage):
    source_id = "maharashtra_igr"
    layer = "land_rates"
    speed = "registry"
    licence = "Public government publication — VERIFY terms at legal review"
    terms_url = "https://igrmaharashtra.gov.in/"
    attribution = (
        "Annual Statement of Rates, Department of Registration and Stamps, Government of "
        "Maharashtra"
    )
    access_mode = "bulk_download"
    derived_only = False
    rate_limit = RateLimit(requests_per_minute=60)

    def __init__(self, *, registry_root: str | None = None) -> None:
        self.folder = registry_dir(registry_root, "igr_rates")
        self._version = "none"

    def source_version(self) -> str:
        return f"igr-asr/import-{self._version}"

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
                message="No official rate statement has been imported yet. A data "
                f"admin can add one in {self.folder.as_posix()}.",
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
            msg = f"Rate statement not imported: {payload['problem']}."
        elif not items:
            msg = "The imported rate statement has no zone covering this cell."
        else:
            msg = f"{len(items)} ready-reckoner zone(s) from {payload['source']['title']}."
        if payload["rejected"]:
            msg += f" {len(payload['rejected'])} row(s) were skipped as invalid."
        return build_result(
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
