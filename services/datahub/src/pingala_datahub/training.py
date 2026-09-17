"""Validator corrections as labelled training examples (T033, FR-037).

Every ``correct`` action on a street width or class, a building height or a land use becomes a
``TrainingExample``: the estimator's inputs (``features``), the validator's value (``label``) and
what the pipeline had before (``previous_estimate``), linked to the corrected item and its evidence.
Self-hosted estimators are retrained from these later (T068); nothing leaves our infrastructure.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pingala_datahub.models import Item, QualityFlag, SourceDataset, TrainingExample

#: corrected attribute -> training task
TASK_BY_KEY: dict[str, str] = {
    "width_m": "street_width",
    "class": "street_class",
    "floors": "height",
    "height_m": "height",
    "zone": "land_use",
    "kind": "land_use",
}
#: attributes that describe the item to an estimator (never personal data)
FEATURE_KEYS = (
    "class",
    "lanes",
    "oneway",
    "width_source",
    "use",
    "footprint_area_m2",
    "height_source",
    "area_m2",
    "kind",
)


def tasks_for(after: Mapping[str, Any]) -> list[str]:
    """Training tasks touched by a correction, in a stable order, without duplicates."""
    return list(dict.fromkeys(TASK_BY_KEY[k] for k in after if k in TASK_BY_KEY))


def _previous(task: str, attrs: Mapping[str, Any]) -> dict[str, Any]:
    if task == "street_width":
        return {
            "width_m": attrs.get("width_m"),
            "estimated": bool(attrs.get("width_estimated")),
            "method": attrs.get("width_source"),
        }
    if task == "street_class":
        return {"class": attrs.get("class")}
    if task == "height":
        return {
            "height_m": attrs.get("height_m"),
            "floors": attrs.get("floors"),
            "estimated": bool(attrs.get("height_estimated")),
            "method": attrs.get("height_source"),
        }
    return {"kind": attrs.get("kind")}


def _label(task: str, after: Mapping[str, Any]) -> dict[str, Any]:
    keys = [k for k, t in TASK_BY_KEY.items() if t == task and k in after]
    return {k: after[k] for k in keys}


def examples_for_correction(
    session: Session,
    item: Item,
    after: Mapping[str, Any],
    *,
    validator_id: str,
    action_id: str | None = None,
) -> list[TrainingExample]:
    """Create (and add to the session) one example per task the correction touches."""
    attrs = dict(item.attributes or {})
    dataset = session.get(SourceDataset, item.source_dataset_id)
    flags = [
        {"kind": f.kind, "severity": f.severity, "evidence": f.evidence}
        for f in session.execute(
            select(QualityFlag).where(QualityFlag.item_id == item.id)
        ).scalars()
    ]
    features: dict[str, Any] = {k: attrs[k] for k in FEATURE_KEYS if attrs.get(k) is not None}
    features.update(
        layer=item.layer,
        cell_key=item.cell_key,
        external_ref=item.external_ref,
        source_id=dataset.source_id if dataset else None,
        source_version=dataset.source_version if dataset else None,
        estimation=item.estimation,
        flags=flags,
        action_id=action_id,
    )
    examples = []
    for task in tasks_for(after):
        example = TrainingExample(
            task=task,
            item_id=item.id,
            features=features,
            label=_label(task, after),
            previous_estimate=_previous(task, attrs),
            validator_id=validator_id,
        )
        session.add(example)
        examples.append(example)
    session.flush(examples)
    return examples


def correction_summary(session: Session) -> dict[str, int]:
    """Examples per task (the SC-009 trend report builds on this; T068)."""
    counts: dict[str, int] = {}
    for (task,) in session.execute(select(TrainingExample.task)).all():
        counts[task] = counts.get(task, 0) + 1
    return counts
