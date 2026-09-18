"""ml/intent dataset builder and evaluator: restricted readings are never used (RFC-0003 §2b)."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from pingala_intent.signals import is_restricted, read_brief_rules, reading
from pingala_schema import iter_errors
from pingala_schema.factories import fid

ML_INTENT = Path(__file__).resolve().parents[4] / "ml" / "intent"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"ml_intent_{name}", ML_INTENT / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_dataset = _load("build_dataset")
eval_signals = _load("eval_signals")


def _brief(label: str, text: str, confidentiality: str = "standard") -> dict[str, Any]:
    brief_id = fid(f"brief:{label}")
    brief = {
        "id": brief_id,
        "project_id": fid("project:ml"),
        "text": text,
        "language": "en",
        "confidentiality": confidentiality,
        "reading": reading(
            brief_id,
            read_brief_rules(text),
            "gemini:gemini-flash-latest+rules:brief-reader-v1",
            confidentiality=confidentiality,  # type: ignore[arg-type]
        ),
    }
    assert not list(iter_errors("Brief", brief))
    return brief


@pytest.fixture
def briefs() -> list[dict[str, Any]]:
    return [
        _brief("open", "Car-free lanes around a market square"),
        _brief("client", "Six-storey client housing near the metro", "restricted"),
        _brief("open-2", "Tall towers with FSI 3"),
    ]


def test_is_restricted_at_any_level(briefs: list[dict[str, Any]]) -> None:
    assert [is_restricted(b) for b in briefs] == [False, True, False]
    # a reading marked restricted inside a brief that forgot its own flag still counts
    leaky = {**briefs[0], "confidentiality": "standard"}
    leaky["reading"] = {**leaky["reading"], "confidentiality": "restricted"}
    assert is_restricted(leaky)
    assert is_restricted({"brief_reading": {"confidentiality": "restricted"}})
    assert not is_restricted({"id": "x"})


def test_dataset_skips_restricted_readings(briefs: list[dict[str, Any]]) -> None:
    items = build_dataset.stored_readings(briefs)
    assert [i["id"] for i in items] == [f"BRIEF-{briefs[0]['id']}", f"BRIEF-{briefs[2]['id']}"]
    texts = json.dumps([build_dataset.to_example(i, {}) for i in items])
    assert "client housing" not in texts.lower()
    example = build_dataset.to_example(items[0], {})
    assert example["review_status"] == "model_reading_needs_review"
    label = json.loads(example["messages"][-1]["content"])
    assert label["car_access"] == "none" and None not in label.values()


def test_weak_labels_omit_unsaid_fields() -> None:
    example = build_dataset.to_example({"id": "X", "brief": "FSI 2 homes", "source": "t"}, {})
    label = json.loads(example["messages"][-1]["content"])
    assert label == {"fsi_target": 2.0, "uses": ["residential"], "notes": label["notes"]}


def test_evaluation_skips_restricted(briefs: list[dict[str, Any]], tmp_path: Path) -> None:
    compared = eval_signals.compare_readings(briefs)
    assert compared["briefs"] == 2 and compared["skipped_restricted"] == 1
    assert compared["readers"] == {"gemini:gemini-flash-latest+rules:brief-reader-v1": 2}

    rows = [
        build_dataset.to_example({"id": "A", "brief": "car-free lanes", "source": "t"}, {}),
        {
            **build_dataset.to_example({"id": "B", "brief": "tall towers", "source": "t"}, {}),
            "confidentiality": "restricted",
        },
    ]
    data = tmp_path / "val.jsonl"
    data.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")

    result = asyncio.run(eval_signals.run(data, None, only_verified=False))
    assert result["examples"] == 1
