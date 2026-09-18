"""Evaluate a brief reader against labelled briefs (gate metric for the M5 model).

Reads a JSONL file from build_dataset.py. Reports schema validity and per-field accuracy. Without
``--model-url`` it scores the rule reader: the baseline the fine-tuned Gemma model must beat.
Meaningful only on designer-verified labels (``--only-verified``); on weak labels the rule reader
trivially scores 100%.

``--readings`` compares stored readings (UPS ``Brief`` rows with their ``reading``, RFC-0003), for
example Gemini's, with the rule reader on the same real briefs.

Restricted briefs and readings are never evaluated (RFC-0003 section 2b): they are skipped before
any scoring, whatever the flags.

  uv run python ml/intent/eval_signals.py --data data/ml/intent/val.jsonl --only-verified
  uv run python ml/intent/eval_signals.py --data ... --model-url http://127.0.0.1:8080/v1
  uv run python ml/intent/eval_signals.py --readings briefs.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from pingala_intent.local_llm import LocalIntentModel, LocalModelConfig
from pingala_intent.signals import (
    BriefSignals,
    is_restricted,
    read_brief_rules,
    signal_values,
)

FIELDS = [
    "car_access",
    "through_traffic",
    "pedestrian_priority",
    "transit",
    "density",
    "height",
    "storeys_max",
    "fsi_target",
    "open_space_share",
    "green",
    "modern_twist",
    "arcades",
    "courtyards",
]


def _content(row: dict[str, object], role: str) -> str:
    messages = row["messages"]
    assert isinstance(messages, list)
    return str(next(m["content"] for m in messages if m["role"] == role))


def usable(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows that may be evaluated: never a restricted brief or reading."""
    return [r for r in rows if not is_restricted(r)]


def _agree(pred: dict[str, Any], gold: dict[str, Any], field: str) -> bool:
    return pred.get(field) == gold.get(field)


async def run(data: Path, model_url: str | None, only_verified: bool) -> dict[str, object]:
    model = LocalIntentModel(LocalModelConfig(model_url)) if model_url else None
    rows = usable(
        [json.loads(ln) for ln in data.read_text(encoding="utf-8").splitlines() if ln.strip()]
    )
    if only_verified:
        rows = [r for r in rows if r.get("review_status") == "verified"]
    valid, correct = 0, dict.fromkeys(FIELDS, 0)
    for row in rows:
        gold = signal_values(BriefSignals.model_validate_json(_content(row, "assistant")))
        brief = _content(row, "user")
        pred = await model.read_brief(brief) if model else read_brief_rules(brief)
        if pred is None:
            continue
        valid += 1
        values = signal_values(pred)
        for field in FIELDS:
            correct[field] += _agree(values, gold, field)
    n = max(len(rows), 1)
    return {
        "examples": len(rows),
        "reader": model.model_id if model else "rules:brief-reader-v1",
        "schema_valid": round(valid / n, 3),
        "field_accuracy": {f: round(c / n, 3) for f, c in correct.items()},
    }


def compare_readings(briefs: list[dict[str, Any]]) -> dict[str, object]:
    """Per-field agreement of stored readings with the rule reader (restricted skipped)."""
    rows = [b for b in usable(briefs) if b.get("reading")]
    agree = dict.fromkeys(FIELDS, 0)
    readers: dict[str, int] = {}
    for brief in rows:
        stored = brief["reading"]
        readers[stored["reader"]] = readers.get(stored["reader"], 0) + 1
        rules = signal_values(read_brief_rules(brief["text"]))
        for field in FIELDS:
            agree[field] += _agree(stored["signals"], rules, field)
    n = max(len(rows), 1)
    return {
        "briefs": len(rows),
        "skipped_restricted": sum(1 for b in briefs if is_restricted(b)),
        "readers": readers,
        "agreement_with_rules": {f: round(c / n, 3) for f, c in agree.items()},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path)
    ap.add_argument("--model-url")
    ap.add_argument("--only-verified", action="store_true")
    ap.add_argument("--readings", type=Path, help="JSONL of stored UPS Briefs with readings")
    args = ap.parse_args()
    if args.readings:
        lines = args.readings.read_text(encoding="utf-8").splitlines()
        result = compare_readings([json.loads(ln) for ln in lines if ln.strip()])
    elif args.data:
        result = asyncio.run(run(args.data, args.model_url, args.only_verified))
    else:
        ap.error("pass --data or --readings")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
