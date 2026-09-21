"""Load and validate the method records (``methods.jsonl``) and their sources (``sources.json``)."""

from __future__ import annotations

import json
import math
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
SCHEMA_PATH = HERE / "record.schema.json"

Record = dict[str, Any]


def data_dir() -> Path:
    """Packaged data (wheel) first, then the workspace copy in ``libs/methods/data``."""
    for candidate in (HERE / "_data", HERE.parent.parent / "data"):
        if (candidate / "methods.jsonl").exists():
            return candidate
    raise FileNotFoundError("methods.jsonl not found in pingala_methods/_data or libs/methods/data")


def estimate_tokens(text: str) -> int:
    """Rough prompt-token estimate (about four characters per token), stable across runs."""
    return math.ceil(len(text) / 4)


@cache
def schema() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return loaded


@cache
def _load(path: str) -> tuple[Record, ...]:
    rows: list[Record] = []
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"methods.jsonl line {n}: {exc}") from exc
    return tuple(rows)


def load_records(path: Path | None = None) -> list[Record]:
    """All records, sorted by id. Returns copies, so callers may modify them."""
    target = path or data_dir() / "methods.jsonl"
    rows = [json.loads(json.dumps(r)) for r in _load(str(target))]
    return sorted(rows, key=lambda r: r["id"])


def load_sources(path: Path | None = None) -> dict[str, dict[str, Any]]:
    target = path or data_dir() / "sources.json"
    return dict(json.loads(target.read_text(encoding="utf-8")))


def validate(
    records: list[Record] | None = None, sources: dict[str, dict[str, Any]] | None = None
) -> list[str]:
    """Every problem found, as readable lines; an empty list means the dataset is valid."""
    records = load_records() if records is None else records
    sources = load_sources() if sources is None else sources
    validator = Draft202012Validator(schema())
    problems: list[str] = []
    seen: set[str] = set()
    for r in records:
        rid = r.get("id", "?")
        for err in sorted(validator.iter_errors(r), key=lambda e: list(e.path)):
            where = "/".join(str(p) for p in err.path) or "(record)"
            problems.append(f"{rid}: {where}: {err.message}")
        if rid in seen:
            problems.append(f"{rid}: duplicate id")
        seen.add(rid)
        for key in r.get("sources", []):
            if key not in sources:
                problems.append(f"{rid}: unknown source {key}")
            elif sources[key].get("kind") != key.split(":")[0]:
                problems.append(f"{rid}: source {key} kind mismatch")
        if r.get("sources") and r.get("source") != r["sources"][0].split(":")[0]:
            problems.append(f"{rid}: 'source' must match the first source's kind")
        lo_hi = r.get("applies_when", {}).get("site_ha")
        if lo_hi and lo_hi[0] > lo_hi[1]:
            problems.append(f"{rid}: site_ha range reversed")
    for key, src in sources.items():
        if src.get("kind") == "cept" and not str(src.get("url", "")).startswith(
            "https://portfolio.cept.ac.in/"
        ):
            problems.append(f"{key}: CEPT source needs a portfolio URL")
        if src.get("kind") == "general" and not src.get("ref"):
            problems.append(f"{key}: general source needs a reference")
    return problems


def with_sources(record: Record, sources: dict[str, dict[str, Any]] | None = None) -> Record:
    """A copy of ``record`` whose ``sources`` are expanded to full citations."""
    sources = load_sources() if sources is None else sources
    out: Record = json.loads(json.dumps(record))
    out["sources"] = [{"key": k, **sources.get(k, {"kind": "unknown"})} for k in record["sources"]]
    return out
