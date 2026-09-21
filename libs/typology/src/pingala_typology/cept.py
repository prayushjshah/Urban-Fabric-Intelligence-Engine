"""CEPT case-study records (``libs/typology/data/cept_casestudies.jsonl``), schema in
``cept.schema.json``. Optional: when the file is absent the dataset is built without them.

Invalid records are skipped (never half-used) and reported by :func:`load`.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from pingala_typology.places import city_info, climate_group

HERE = Path(__file__).resolve().parent
SCHEMA_PATH = HERE / "cept.schema.json"
FILE_NAME = "cept_casestudies.jsonl"
RANGE_FIELDS = (
    "setback_front_m",
    "setback_side_m",
    "setback_rear_m",
    "coverage",
    "building_depth_m",
    "spacing_m",
    "height_m",
    "floors",
    "far",
    "plot_area_m2",
    "plot_frontage_m",
    "block_area_m2",
)


@cache
def schema() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return loaded


def default_path() -> Path:
    for candidate in (HERE / "_data" / FILE_NAME, HERE.parent.parent / "data" / FILE_NAME):
        if candidate.exists():
            return candidate
    return HERE.parent.parent / "data" / FILE_NAME


def validate(record: dict[str, Any]) -> list[str]:
    problems = [
        f"{'/'.join(str(p) for p in e.path) or '(record)'}: {e.message}"
        for e in sorted(
            Draft202012Validator(schema()).iter_errors(record), key=lambda e: list(e.path)
        )
    ]
    for key in RANGE_FIELDS:
        rng = record.get(key)
        if isinstance(rng, list) and len(rng) == 2 and rng[0] > rng[1]:
            problems.append(f"{key}: range reversed")
    return problems


def load(path: Path | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """``(valid records with place fields filled in, problems)``; missing file -> ``([], [])``."""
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
        info = city_info(rec["city"])
        rec.setdefault("country", info[0] if info else None)
        rec.setdefault("region", info[1] if info else None)
        rec.setdefault("climate_zone", info[2] if info else None)
        rec["climate_group"] = climate_group(rec.get("climate_zone"))
        rec["source"] = rec["id"]
        rec["licence_refs"] = ["cept_portfolio"]
        records.append(rec)
    return sorted(records, key=lambda r: r["id"]), problems
