"""Evaluate a brief reader against labelled briefs (gate metric for the M5 model).

Reads a JSONL file from build_dataset.py. Reports schema validity and per-field accuracy. Without
``--model-url`` it scores the rule reader: the baseline the fine-tuned Gemma model must beat.
Meaningful only on designer-verified labels (``--only-verified``); on weak labels the rule reader
trivially scores 100%.

  uv run python ml/intent/eval_signals.py --data data/ml/intent/val.jsonl --only-verified
  uv run python ml/intent/eval_signals.py --data ... --model-url http://127.0.0.1:8080/v1
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from pingala_intent.local_llm import LocalIntentModel, LocalModelConfig
from pingala_intent.signals import BriefSignals, read_brief_rules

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


async def run(data: Path, model_url: str | None, only_verified: bool) -> dict[str, object]:
    model = LocalIntentModel(LocalModelConfig(model_url)) if model_url else None
    rows = [json.loads(ln) for ln in data.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if only_verified:
        rows = [r for r in rows if r.get("review_status") == "verified"]
    valid, correct = 0, dict.fromkeys(FIELDS, 0)
    for row in rows:
        gold = BriefSignals.model_validate_json(_content(row, "assistant"))
        brief = _content(row, "user")
        pred = await model.read_brief(brief) if model else read_brief_rules(brief)
        if pred is None:
            continue
        valid += 1
        for field in FIELDS:
            correct[field] += getattr(pred, field) == getattr(gold, field)
    n = max(len(rows), 1)
    return {
        "examples": len(rows),
        "reader": model.model_id if model else "rules:brief-reader-v1",
        "schema_valid": round(valid / n, 3),
        "field_accuracy": {f: round(c / n, 3) for f, c in correct.items()},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--model-url")
    ap.add_argument("--only-verified", action="store_true")
    args = ap.parse_args()
    print(json.dumps(asyncio.run(run(args.data, args.model_url, args.only_verified)), indent=2))


if __name__ == "__main__":
    main()
