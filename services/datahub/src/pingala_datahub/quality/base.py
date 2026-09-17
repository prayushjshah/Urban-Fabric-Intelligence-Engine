"""Flag value object shared by all quality checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

FlagKind = Literal[
    "estimated", "missing", "conflict", "outlier", "sparse", "uncertain_jurisdiction"
]
Severity = Literal["info", "warn", "high"]


@dataclass(frozen=True)
class FlagSpec:
    kind: FlagKind
    severity: Severity
    message: str
    layer: str
    evidence: dict[str, Any] = field(default_factory=dict)
    item_ref: str | None = None  # external_ref of the flagged item; None = cell-level flag


def item_view(item: Any) -> dict[str, Any]:
    """Accept ORM items or plain dicts."""
    if isinstance(item, dict):
        return item
    return {
        "external_ref": item.external_ref,
        "geometry": item.geometry,
        "attributes": item.attributes or {},
        "estimation": item.estimation,
    }
