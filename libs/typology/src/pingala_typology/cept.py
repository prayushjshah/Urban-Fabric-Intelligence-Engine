"""CEPT case-study records (``libs/typology/data/cept_casestudies.jsonl``), schema in
``cept.schema.json``. Optional: when the file is absent the dataset is built without them.

Each valid record is normalised for the profiles: the CEPT typology name is mapped to ours
(``TYPOLOGY_MAP``; ``other`` is kept out of the profiles), published metrics become ``[lo, hi]``
ranges under our field names (``METRIC_MAP``), place and climate fill ``city`` / ``country`` /
``region`` / ``climate_zone`` / ``climate_group``. Original fields (``subtype``, ``observations``,
``source``, ...) are kept. Invalid records are skipped (never half-used) and reported.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any, Final

from jsonschema import Draft202012Validator

from pingala_typology.places import city_info, climate_group

HERE = Path(__file__).resolve().parent
SCHEMA_PATH = HERE / "cept.schema.json"
FILE_NAME = "cept_casestudies.jsonl"
LICENCE_REF: Final = "cept_portfolio"
TYPOLOGY_MAP: Final[dict[str, str | None]] = {
    "perimeter_closed": "closed_perimeter_block",
    "perimeter_open": "open_perimeter_block",
    "row_terrace": "terrace_row",
    "detached": "detached_pavilion",
    "semi_detached": "semi_detached",
    "courtyard_house": "courtyard_house",
    "tower_in_park": "tower_in_park",
    "slab": "slab",
    "point_on_podium": "point_block_on_podium",
    "informal_fine_grain": "informal_organic",
    "mixed": "mixed",
    "other": None,
}
#: our range field <- CEPT metric key
METRIC_MAP: Final[dict[str, str]] = {
    "setback_front_m": "setback_front_m",
    "setback_side_m": "setback_side_m",
    "setback_rear_m": "setback_rear_m",
    "coverage": "coverage",
    "building_depth_m": "building_depth_m",
    "spacing_m": "gap_between_buildings_m",
    "floors": "floors",
    "far": "fsi",
    "plot_area_m2": "plot_area_m2",
    "plot_frontage_m": "frontage_m",
    "plot_depth_m": "plot_depth_m",
    "block_area_m2": "block_size_m2",
    "footprint_m2": "footprint_m2",
    "frontage_continuity": "frontage_continuity",
}
RANGE_FIELDS: Final = tuple(METRIC_MAP)


@cache
def schema() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return loaded


def default_path() -> Path:
    for candidate in (HERE / "_data" / FILE_NAME, HERE.parent.parent / "data" / FILE_NAME):
        if candidate.exists():
            return candidate
    return HERE.parent.parent / "data" / FILE_NAME


def _range(value: Any) -> list[float] | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return [float(value), float(value)]
    if (
        isinstance(value, list)
        and len(value) == 2
        and all(isinstance(v, int | float) and not isinstance(v, bool) for v in value)
    ):
        lo, hi = float(value[0]), float(value[1])
        return [lo, hi]
    return None


def validate(record: dict[str, Any]) -> list[str]:
    problems = [
        f"{'/'.join(str(p) for p in e.path) or '(record)'}: {e.message}"
        for e in sorted(
            Draft202012Validator(schema()).iter_errors(record), key=lambda e: list(e.path)
        )
    ]
    for key, value in (record.get("metrics") or {}).items():
        rng = _range(value)
        if key in METRIC_MAP.values() and isinstance(value, list) and rng and rng[0] > rng[1]:
            problems.append(f"metrics/{key}: range reversed")
    return problems


def normalise(rec: dict[str, Any]) -> dict[str, Any]:
    """Our view of a valid record (original fields kept)."""
    out = dict(rec)
    place = rec.get("place") or {}
    city = str(place.get("city") or "generic")
    info = city_info(city) if place.get("city") else None
    out["name"] = ", ".join(x for x in (place.get("neighbourhood"), city) if x)
    out["city"] = city
    out["country"] = place.get("country") or (info[0] if info else None)
    out["region"] = rec.get("region") or (info[1] if info else None)
    out["climate_zone"] = rec.get("climate") or (info[2] if info else None)
    out["climate_group"] = climate_group(out["climate_zone"])
    out["cept_typology"] = rec["typology"]
    out["typology"] = TYPOLOGY_MAP.get(rec["typology"])
    metrics = rec.get("metrics") or {}
    for ours, theirs in METRIC_MAP.items():
        rng = _range(metrics.get(theirs))
        if rng is not None:
            out[ours] = rng
    court = metrics.get("courtyard")
    if isinstance(court, bool):
        out["courtyard"] = court
    elif isinstance(court, str) and court.strip():
        out["courtyard"] = True  # described ("shared chowk", "patio per house", ...)
    out["source_url"] = (rec.get("source") or {}).get("url")
    out["notes"] = rec.get("card")
    out["data_status"] = rec.get("data_status") or "provisional"
    out["source"] = rec["id"]
    out["licence_refs"] = [LICENCE_REF]
    return out


def load(path: Path | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """``(normalised valid records, problems)``; missing file -> ``([], [])``. Records whose
    typology maps to nothing (``other``) are returned with ``typology=None``."""
    target = path or default_path()
    if not target.exists():
        return [], []
    records: list[dict[str, Any]] = []
    problems: list[str] = []
    seen: set[str] = set()
    for n, line in enumerate(target.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as exc:
            problems.append(f"line {n}: {exc}")
            continue
        errs = validate(rec)
        rid = rec.get("id", f"line {n}")
        if rid in seen:
            errs.append("duplicate id")
        if errs:
            problems.extend(f"{rid}: {e}" for e in errs)
            continue
        seen.add(rid)
        records.append(normalise(rec))
    return sorted(records, key=lambda r: r["id"]), problems
