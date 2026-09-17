"""Load, validate and evaluate code packs."""

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from pingala_schema.factories import fid

HARD_KINDS = {
    "fsi_max",
    "coverage_max",
    "height_max",
    "setback_front",
    "setback_side",
    "setback_rear",
    "road_width_min",
    "parking_min",
    "use_restriction",
    "open_space_min",
}
#: Pack kinds that the UPS HardConstraint enum does not (yet) carry are reported as advisories.
ADVISORY_KINDS = {"plot_area_min", "access_width_min", "advisory"}
UNIT_TO_UPS = {"ratio": "ratio", "share": "share", "m": "m", "spaces_per_100m2": "spaces_per_100m2"}


class PackError(ValueError):
    """A rule file is malformed or inconsistent."""


@dataclass(frozen=True)
class MissingInput:
    name: str
    rule_ids: tuple[str, ...]


@dataclass(frozen=True)
class UncheckedLimit:
    """A hard-limit rule that could not run because site details are missing (never silent)."""

    rule_id: str
    clause: str
    kind: str
    needs: tuple[str, ...]
    #: ``site`` when a site detail is missing (ask the designer); ``design`` when it depends only on
    #: the proposal (building height, use, flat sizes) and is checked against the generated design.
    waiting_for: str = "site"


@dataclass(frozen=True)
class Advisory:
    rule_id: str
    clause: str
    kind: str
    value: float | None
    unit: str
    message: str


@dataclass
class Evaluation:
    pack: str
    version: str
    hard_constraints: list[dict[str, Any]] = field(default_factory=list)
    advisories: list[Advisory] = field(default_factory=list)
    missing_inputs: list[MissingInput] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)
    needs_review: list[str] = field(default_factory=list)
    unchecked_limits: list[UncheckedLimit] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not self.missing_inputs and not self.unmatched


def rules_dir() -> Path:
    here = Path(__file__).resolve().parent
    for candidate in (here / "_rules", here.parent.parent / "rules"):
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError("code pack rules directory not found")


@cache
def _validator() -> Draft202012Validator:
    schema = json.loads((Path(__file__).with_name("pack.schema.json")).read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def packs() -> list[str]:
    return sorted(p.name for p in rules_dir().iterdir() if p.is_dir() and any(p.glob("*.yaml")))


@cache
def load_pack(pack: str) -> tuple[dict[str, Any], ...]:
    """Load and validate every rule file of a pack. Rule ids must be unique across the pack."""
    folder = rules_dir() / pack
    manifest_path = folder / "pack.yaml"
    files = sorted(p for p in folder.glob("*.yaml") if p.name != "pack.yaml")
    if not files:
        raise PackError(f"Code pack '{pack}' has no rule files")
    docs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in files:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        errors = sorted(_validator().iter_errors(doc), key=lambda e: list(e.absolute_path))
        if errors:
            where = "/".join(map(str, errors[0].absolute_path)) or "<root>"
            raise PackError(f"{path.name}: {where}: {errors[0].message}")
        if doc["pack"] != pack:
            raise PackError(f"{path.name}: declares pack '{doc['pack']}', expected '{pack}'")
        for rule in doc["rules"]:
            if rule["id"] in seen:
                raise PackError(f"{path.name}: duplicate rule id {rule['id']}")
            seen.add(rule["id"])
            for case in rule["cases"]:
                unknown = set(case["when"]) - set(rule["inputs"])
                if unknown:
                    raise PackError(
                        f"{path.name}: {rule['id']} case uses undeclared inputs {sorted(unknown)}"
                    )
        doc["_file"] = path.name
        docs.append(doc)
    if manifest_path.exists():
        docs.insert(0, {"_manifest": yaml.safe_load(manifest_path.read_text(encoding="utf-8"))})
    return tuple(docs)


def manifest(pack: str) -> dict[str, Any]:
    docs = load_pack(pack)
    return (
        docs[0]["_manifest"]
        if docs and "_manifest" in docs[0]
        else {"pack": pack, "version": "unversioned", "inputs": {}}
    )


def pack_inputs(pack: str) -> dict[str, Any]:
    """Inputs the pack can use, with descriptions/enums from its manifest."""
    declared = manifest(pack).get("inputs", {})
    used = {
        name for doc in load_pack(pack) for rule in doc.get("rules", []) for name in rule["inputs"]
    }
    return {name: declared.get(name, {"description": name}) for name in sorted(used)}


def _matches(when: dict[str, Any], inputs: dict[str, Any]) -> bool:
    for name, cond in when.items():
        actual = inputs[name]
        if isinstance(cond, list):
            if actual not in cond:
                return False
        elif isinstance(cond, dict):
            if not isinstance(actual, int | float) and set(cond) - {"ne"}:
                return False
            checks = {
                "lt": lambda a, b: a < b,
                "lte": lambda a, b: a <= b,
                "gt": lambda a, b: a > b,
                "gte": lambda a, b: a >= b,
                "ne": lambda a, b: a != b,
            }
            if not all(checks[op](actual, bound) for op, bound in cond.items()):
                return False
        elif actual != cond:
            return False
    return True


def _could_apply(rule: dict[str, Any], inputs: dict[str, Any]) -> bool:
    """False when the inputs already known rule out every case, e.g. industrial setbacks on a
    residential zone. Such rules are not applicable, so they are not reported as gaps."""
    default = rule.get("default")
    if default is not None and not default.get("not_applicable"):
        return True
    known = {k: v for k, v in inputs.items() if v is not None}
    for case in rule["cases"]:
        partial = {k: v for k, v in case["when"].items() if k in known}
        if not case.get("not_applicable") and _matches(partial, known):
            return True
    return False


def _value(case: dict[str, Any], inputs: dict[str, Any]) -> float | None:
    if case.get("not_applicable"):
        return None
    if "value" in case:
        return float(case["value"])
    f = case["formula"]
    v = f["factor"] * float(inputs[f["input"]]) + f.get("offset", 0.0)
    if "max_value" in f:
        v = min(v, f["max_value"])
    if "min_value" in f:
        v = max(v, f["min_value"])
    return round(v, 4)


def _statement(rule: dict[str, Any], value: float | None) -> str:
    template = rule.get("statement") or f"{rule['clause']}: {rule['kind']} = {{value}} {{unit}}"
    shown = "" if value is None else (f"{value:g}")
    return template.replace("{value}", shown).replace(
        "{unit}", "" if rule["unit"] == "none" else rule["unit"]
    )


def evaluate(
    pack: str,
    inputs: dict[str, Any],
    *,
    subject_id: str = "site",
    kinds: Collection[str] | None = None,
) -> Evaluation:
    """Evaluate every rule of ``pack`` against ``inputs``.

    Rules whose inputs are missing are skipped and reported in ``missing_inputs`` (and, for hard
    limits, ``unchecked_limits``) so the caller asks the user; nothing is guessed. Hard-constraint
    kinds become UPS ``HardConstraint`` dicts with code provenance; other kinds become advisories.
    ``kinds`` restricts evaluation to rules of those kinds (e.g. per-building checks in the kernel).
    """
    docs = load_pack(pack)
    info = manifest(pack)
    result = Evaluation(pack=pack, version=str(info.get("version", "unversioned")))
    missing: dict[str, list[str]] = {}
    declared = info.get("inputs", {})
    for doc in docs:
        for rule in doc.get("rules", []):
            if kinds is not None and rule["kind"] not in kinds:
                continue
            absent = [name for name in rule["inputs"] if inputs.get(name) is None]
            if absent:
                for name in absent:
                    missing.setdefault(name, []).append(rule["id"])
                if rule["kind"] in HARD_KINDS and _could_apply(rule, inputs):
                    scopes = {declared.get(name, {}).get("scope", "site") for name in absent}
                    result.unchecked_limits.append(
                        UncheckedLimit(
                            rule["id"],
                            rule["clause"],
                            rule["kind"],
                            tuple(absent),
                            "site" if "site" in scopes else "design",
                        )
                    )
                continue
            case = next(
                (c for c in rule["cases"] if _matches(c["when"], inputs)), rule.get("default")
            )
            if case is None:
                result.unmatched.append(rule["id"])
                continue
            if rule["review"]["status"] != "verified":
                result.needs_review.append(rule["id"])
            value = _value(case, inputs)
            if value is None:
                continue
            if rule["kind"] in HARD_KINDS and rule["unit"] in UNIT_TO_UPS:
                result.hard_constraints.append(
                    {
                        "id": fid(f"hc:{subject_id}:{pack}:{rule['id']}"),
                        "kind": rule["kind"],
                        "value": value,
                        "unit": UNIT_TO_UPS[rule["unit"]],
                        "applies_to": dict(rule["applies_to"]),
                        "provenance": {
                            "source": "code",
                            "code_ref": {"pack": pack, "clause": rule["clause"]},
                            "note": _statement(rule, value)
                            + (f" — {case['note']}" if case.get("note") else ""),
                        },
                    }
                )
            else:
                result.advisories.append(
                    Advisory(
                        rule_id=rule["id"],
                        clause=rule["clause"],
                        kind=rule["kind"],
                        value=value,
                        unit=rule["unit"],
                        message=_statement(rule, value),
                    )
                )
    result.missing_inputs = [
        MissingInput(name, tuple(ids)) for name, ids in sorted(missing.items())
    ]
    result.hard_constraints.sort(key=lambda h: (h["kind"], h["id"]))
    return result
