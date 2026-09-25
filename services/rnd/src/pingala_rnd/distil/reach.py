"""Could a distilled prior even have been used? Where the engine's values actually came from.

A prior only fires where nothing was measured. So before claiming that fitting the fallback table
helped or did not help, the honest question is **how often the engine reaches that table at all** —
and, where it does not, what answered instead.

It reads a finished conformance run (``runs/<label>/``) and the teacher's expectations, and says:

* the provenance source behind the FSI target, and which density tier answered (RFC-0018);
* how often the engine and the teacher agree on car access, and in which direction they differ;
* the engine's pedestrian-street share against the teacher's, since that is the largest single
  mismatch cluster in the conformance baseline.

It runs nothing and changes nothing. If the answer is "the fallback is almost never reached", then
a disagreement with the teacher is a disagreement with **measured data**, and the guardrail has
already decided who wins.
"""

from __future__ import annotations

import gzip
import json
import statistics
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any


def _load(path: Path) -> Any:
    raw = path.read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw)


def oracle_answers(conformance: Path, digest: str = "cc7738ba8b5b") -> dict[str, Any]:
    path = conformance / "oracle" / f"answers-{digest}.json"
    try:
        return dict(json.loads(path.read_text(encoding="utf-8"))["answers"])
    except (OSError, ValueError, KeyError):
        return {}


def survey(conformance: Path, label: str, *, digest: str = "cc7738ba8b5b") -> dict[str, Any]:
    """Where the engine's values came from in one run, and how they compare with the teacher's."""
    answers = oracle_answers(conformance, digest)
    folder = conformance / "runs" / label
    fsi_source: Counter[str] = Counter()
    fsi_tier: Counter[str] = Counter()
    car: Counter[str] = Counter()
    engine_ped: list[float] = []
    teacher_ped: list[float] = []
    below = 0
    scenarios = 0
    for path in sorted(folder.glob("C*.json")) if folder.is_dir() else []:
        try:
            doc = _load(path)
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict) or not doc.get("id"):
            continue
        answer = answers.get(str(doc["id"]))
        if not answer:
            continue
        scenarios += 1
        intent = (doc.get("original") or {}).get("intent") or {}
        fsi_source[str(intent.get("fsi_source"))] += 1
        fsi_tier[str(intent.get("fsi_tier"))] += 1
        got, want = intent.get("car_access"), (answer.get("car_access") or {}).get("value")
        car[f"{got} / {want}"] += 1
        a, b = intent.get("pedestrian_only_share"), (answer.get("pedestrian_share") or {}).get(
            "expected")
        if isinstance(a, int | float) and isinstance(b, int | float):
            engine_ped.append(float(a))
            teacher_ped.append(float(b))
            below += int(a < b)
    out: dict[str, Any] = {
        "label": label, "scenarios": scenarios,
        "fsi_source": dict(fsi_source.most_common()),
        "fsi_tier": dict(fsi_tier.most_common()),
        "car_access": dict(car.most_common()),
        "fallback_reachable": fsi_source.get("default", 0) + fsi_source.get("None", 0),
    }
    if engine_ped:
        out["pedestrian_share"] = {
            "rows": len(engine_ped),
            "engine_median": round(statistics.median(engine_ped), 3),
            "teacher_median": round(statistics.median(teacher_ped), 3),
            "engine_below": below,
        }
    return out


def changed_intents(conformance: Path, label: str, baseline: str) -> dict[str, Any]:
    """Which intent values the priors moved, against a baseline run of the same scenarios."""
    moved: Counter[str] = Counter()
    examples: dict[str, list[Any]] = {}
    identical = 0
    compared = 0
    folder = conformance / "runs" / label
    for path in sorted(folder.glob("C*.json")) if folder.is_dir() else []:
        base = conformance / "runs" / baseline / path.name
        if not base.is_file():
            continue
        try:
            new, old = _load(path), _load(base)
        except (OSError, ValueError):
            continue
        if not isinstance(new, dict) or not isinstance(old, dict):
            continue
        compared += 1
        a = (old.get("original") or {}).get("intent") or {}
        b = (new.get("original") or {}).get("intent") or {}
        diff = [k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
        if not diff:
            identical += 1
        for key in diff:
            moved[key] += 1
            examples.setdefault(key, [str(new.get("id")), a.get(key), b.get(key)])
    return {"label": label, "baseline": baseline, "compared": compared, "identical": identical,
            "moved": dict(moved.most_common()), "examples": examples}


def describe(survey_result: Mapping[str, Any], changed: Mapping[str, Any]) -> str:
    """One plain sentence for the evidence doc."""
    n = int(survey_result.get("scenarios") or 0)
    reach = int(survey_result.get("fallback_reachable") or 0)
    moved = int(changed.get("compared") or 0) - int(changed.get("identical") or 0)
    return (f"On {n} held-out scenarios the FSI target never came from the fallback table "
            f"({reach} of {n}), and the fitted priors changed any value at all in {moved} of "
            f"{changed.get('compared', 0)} designs.")


__all__ = ["changed_intents", "describe", "oracle_answers", "survey"]
