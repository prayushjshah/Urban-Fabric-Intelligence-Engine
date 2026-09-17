"""Resolved layers, coverage and library snapshots (T022, research D5).

- **Raw** layers are immutable ``SourceDataset`` + ``Item`` rows.
- **Corrections** are ``ValidationAction`` overlays (accept / correct / reject) made by validators.
- **Resolved** = the latest raw dataset per (layer, source) for a cell, with corrections applied.
  While a cell has no merged ``LibraryVersion`` it is *provisional*, and its version id is
  ``provisional:<collection_id>`` (RFC-0002).
- **Library versions** are immutable JSON snapshots of a resolved cell written at merge time;
  ``Cell.current_version_id`` points at the one new projects use. Rollback moves the pointer.

Helpers for the review stream (T029-T045): :func:`resolve_cell`, :func:`apply_corrections`,
:func:`corrections_for_items`, :func:`write_snapshot`, :func:`read_snapshot`.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from pingala_common.errors import PingalaError
from pingala_common.storage import LocalStorage
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pingala_datahub.collect import latest_dataset
from pingala_datahub.models import (
    AreaVersion,
    Cell,
    Item,
    LibraryVersion,
    QualityFlag,
    SourceDataset,
    ValidationAction,
)
from pingala_datahub.plan import CORE_LAYERS, FAST_LAYERS, LAYER_NAMES

#: Designer-facing order of statuses, weakest first (a site takes its weakest cell's status).
STATUS_ORDER = ("none", "collecting", "returned_to_review", "provisional", "in_review", "verified")
DESIGNER_STATUS = {
    "none": "none",
    "collecting": "collecting",
    "provisional": "provisional",
    "in_review": "provisional",  # still provisional to designers until merged (FR-035)
    "returned_to_review": "returned_to_review",
    "verified": "verified",
}
STATUS_LABELS = {
    "none": "No local data yet",
    "collecting": "Getting local data…",
    "provisional": "Provisional local data",
    "returned_to_review": "Local data returned to review",
    "verified": "Verified local data",
}
PROVISIONAL_NOTICE = (
    "Based on provisional local data: streets, buildings and land use come from open sources and "
    "have not yet been checked by a professional."
)


def weakest(statuses: Iterable[str]) -> str:
    values = [s for s in statuses if s in STATUS_ORDER]
    if not values:
        return "none"
    return min(values, key=STATUS_ORDER.index)


# ---------------------------------------------------------------------------------------------
# Coverage


def cell_view(row: Cell | None, key: str) -> dict[str, Any]:
    if row is None:
        return {"key": key, "status": "none", "layers_available": []}
    out: dict[str, Any] = {
        "key": key,
        "status": row.status,
        "layers_available": sorted(row.layers_available or []),
    }
    if row.current_version_id:
        out["current_version_id"] = row.current_version_id
    return out


def coverage(session: Session, cell_keys: Sequence[str]) -> dict[str, Any]:
    rows = {
        c.key: c
        for c in session.execute(select(Cell).where(Cell.key.in_(list(cell_keys)))).scalars()
    }
    cells = [cell_view(rows.get(k), k) for k in sorted(cell_keys)]
    status = weakest(c["status"] for c in cells)
    missing = sorted(
        {
            layer
            for layer in FAST_LAYERS
            for c in cells
            if c["status"] != "collecting" and layer not in c["layers_available"]
        },
        key=FAST_LAYERS.index,
    )
    return {
        "status": status,
        "designer_status": DESIGNER_STATUS.get(status, status),
        "label": STATUS_LABELS.get(DESIGNER_STATUS.get(status, status), status),
        "cells": cells,
        "missing_layers": missing,
        "core_ready": status not in ("none", "collecting")
        and not any(layer in missing for layer in CORE_LAYERS),
    }


# ---------------------------------------------------------------------------------------------
# Corrections overlay


def corrections_for_items(session: Session, item_ids: Iterable[str]) -> list[ValidationAction]:
    """Validator actions touching these items, oldest first (superseded area versions ignored)."""
    wanted = set(item_ids)
    if not wanted:
        return []
    actions = session.execute(
        select(ValidationAction)
        .join(AreaVersion, AreaVersion.id == ValidationAction.area_version_id)
        .where(AreaVersion.status != "superseded")
        .where(ValidationAction.action.in_(("correct", "reject")))
        .order_by(ValidationAction.at, ValidationAction.id)
    ).scalars()
    return [a for a in actions if wanted.intersection(a.item_ids or [])]


def apply_corrections(
    features: list[dict[str, Any]], actions: Sequence[ValidationAction | dict[str, Any]]
) -> list[dict[str, Any]]:
    """Apply ``correct`` / ``reject`` overlays in order; later actions win. Pure function.

    ``correct.after`` is either ``{attributes?: {...}, geometry?: GeoJSON}`` or a flat attribute
    patch such as ``{"width_m": 12}``.
    """
    by_id = {f["id"]: f for f in features}
    removed: set[str] = set()
    for raw in actions:
        action = raw if isinstance(raw, dict) else {
            "id": raw.id,
            "action": raw.action,
            "item_ids": raw.item_ids,
            "after": raw.after,
            "actor_id": raw.actor_id,
            "at": raw.at.isoformat() if raw.at else None,
        }
        for item_id in action.get("item_ids") or []:
            feature = by_id.get(item_id)
            if feature is None:
                continue
            if action["action"] == "reject":
                removed.add(item_id)
            elif action["action"] == "correct":
                removed.discard(item_id)
                after = dict(action.get("after") or {})
                structured = "attributes" in after or "geometry" in after
                attrs = after.get("attributes", {}) if structured else after
                feature["properties"] = {**feature["properties"], **attrs}
                if structured and after.get("geometry"):
                    feature["geometry"] = after["geometry"]
                for key in attrs:
                    if key.endswith(("_m", "floors")):  # a validator value is no longer estimated
                        stem = "width" if key.startswith("width") else "height"
                        if f"{stem}_estimated" in feature["properties"]:
                            feature["properties"][f"{stem}_estimated"] = False
                feature["properties"]["corrected"] = True
                feature["properties"]["correction_ids"] = [
                    *feature["properties"].get("correction_ids", []),
                    action.get("id"),
                ]
    return [f for f in features if f["id"] not in removed]


# ---------------------------------------------------------------------------------------------
# Resolved layers


def _feature(item: Item, source_id: str) -> dict[str, Any]:
    props = dict(item.attributes or {})
    props.update(external_ref=item.external_ref, source_id=source_id)
    if item.estimation:
        props["estimation"] = item.estimation
    return {"type": "Feature", "id": item.id, "geometry": item.geometry, "properties": props}


def _datasets(session: Session, cell_key: str, layers: Sequence[str]) -> list[SourceDataset]:
    pairs = session.execute(
        select(SourceDataset.layer, SourceDataset.source_id)
        .where(SourceDataset.cell_key == cell_key, SourceDataset.layer.in_(list(layers)))
        .distinct()
    ).all()
    found = [latest_dataset(session, cell_key, layer, source) for layer, source in sorted(pairs)]
    return [d for d in found if d is not None]


def provisional_version_id(session: Session, cell_key: str) -> str | None:
    """``provisional:<collection_id>`` of the latest collection that stored data for the cell."""
    row = session.execute(
        select(SourceDataset.collection_id)
        .where(SourceDataset.cell_key == cell_key, SourceDataset.collection_id.is_not(None))
        .order_by(SourceDataset.collected_at.desc(), SourceDataset.id.desc())
        .limit(1)
    ).first()
    return f"provisional:{row[0]}" if row and row[0] else None


def resolve_provisional(
    session: Session, cell_key: str, layers: Sequence[str]
) -> dict[str, Any]:
    datasets = _datasets(session, cell_key, layers)
    features_by_layer: dict[str, list[dict[str, Any]]] = {layer: [] for layer in layers}
    all_ids: list[str] = []
    for ds in datasets:
        items = session.execute(
            select(Item).where(Item.source_dataset_id == ds.id).order_by(Item.external_ref)
        ).scalars()
        feats = [_feature(i, ds.source_id) for i in items]
        all_ids.extend(f["id"] for f in feats)
        features_by_layer[ds.layer].extend(feats)
    actions = corrections_for_items(session, all_ids)
    for layer, feats in features_by_layer.items():
        features_by_layer[layer] = apply_corrections(feats, actions)
    flag_counts = dict(
        session.execute(
            select(QualityFlag.kind, func.count(QualityFlag.id))
            .where(QualityFlag.cell_key == cell_key, QualityFlag.resolved_by_action_id.is_(None))
            .group_by(QualityFlag.kind)
        ).all()
    )
    available = {d.layer for d in datasets if not d.missing}
    return {
        "layers": {
            layer: {"type": "FeatureCollection", "features": feats}
            for layer, feats in features_by_layer.items()
        },
        "sources": [
            {
                "dataset_id": d.id,
                "layer": d.layer,
                "source_id": d.source_id,
                "source_version": d.source_version,
                "licence": d.licence,
                "terms_url": d.terms_url,
                "attribution": d.attribution,
                "collected_at": d.collected_at.isoformat() if d.collected_at else None,
                "checksum": d.checksum,
                "missing": d.missing,
            }
            for d in datasets
        ],
        "missing_layers": [layer for layer in layers if layer not in available],
        "flags": {str(k): int(v) for k, v in flag_counts.items()},
        "corrections_applied": len(actions),
    }


def resolve_cell(
    session: Session,
    cell_key: str,
    layers: Sequence[str] = CORE_LAYERS,
    version: str = "current",
) -> dict[str, Any]:
    """Resolved layers for one cell (internal; services only)."""
    row = session.get(Cell, cell_key)
    if row is None:
        raise PingalaError("NOT_FOUND", "There's no local data for that place yet.")
    layer_names = [layer for layer in layers if layer in LAYER_NAMES]
    target = row.current_version_id if version == "current" else version
    if target and not target.startswith("provisional:"):
        lib = session.get(LibraryVersion, target)
        if lib is None or lib.cell_key != cell_key:
            raise PingalaError("NOT_FOUND", "That library version doesn't exist for this place.")
        snapshot = read_snapshot(lib.resolved_layers)
        return {
            "cell_key": cell_key,
            "status": "verified" if lib.id == row.current_version_id else "superseded",
            "version_id": lib.id,
            "layers": {k: v for k, v in snapshot.get("layers", {}).items() if k in layer_names},
            "sources": snapshot.get("sources", []),
            "missing_layers": [
                layer for layer in layer_names if layer not in snapshot.get("layers", {})
            ],
            "flags": {},
            "corrections_applied": snapshot.get("corrections_applied", 0),
            "provenance": lib.provenance,
        }
    resolved = resolve_provisional(session, cell_key, layer_names)
    return {
        "cell_key": cell_key,
        "status": DESIGNER_STATUS.get(row.status, row.status),
        "version_id": provisional_version_id(session, cell_key),
        **resolved,
    }


# ---------------------------------------------------------------------------------------------
# Snapshots (merge writes, resolve reads)


def write_snapshot(
    storage_root: Path, cell_key: str, number: int, resolved: dict[str, Any]
) -> tuple[str, str]:
    """Store an immutable resolved snapshot; returns ``(uri, checksum)``."""
    data = json.dumps(resolved, sort_keys=True, separators=(",", ":")).encode()
    storage = LocalStorage(storage_root)
    key = f"library/{cell_key.replace(':', '_')}/v{number:04d}.json"
    if storage.exists(key):
        raise PingalaError("CONFLICT", "That library version already exists.", detail=key)
    stored = storage.put_bytes(key, data, "application/json")
    return stored.uri, stored.checksum


def read_snapshot(uri: str) -> dict[str, Any]:
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        raise PingalaError("INTERNAL", "Library snapshot storage isn't readable here.", detail=uri)
    path = Path(unquote(parsed.path.lstrip("/") if ":" in parsed.path[:4] else parsed.path))
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data
