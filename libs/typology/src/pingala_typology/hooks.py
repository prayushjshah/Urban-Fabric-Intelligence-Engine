"""Data Hub hooks: keep the typology dataset in step with collected / merged areas.

Wired in ``pingala_datahub.app`` next to the precedent-library refresh (FR-045):

- :func:`merge_hook` (``ReviewHooks.on_merge`` / rollback): after a merge or rollback, the
  background areas touching the cells are re-extracted (validated data; provisional too in the R&D
  working mode), then profiles are recomputed;
- :func:`collect_hook` (``Worker.on_collected``): after a background collection finishes, the area
  is extracted when provisional data may be used (R&D working mode), else nothing happens.

Both read through the Data Hub session they are given and never write the Data Hub. Failures are
logged and swallowed: a merge or a collection never fails because of the typology dataset.
Settings: ``DATAHUB_TYPOLOGY_REFRESH`` (default on), ``PINGALA_TYPOLOGY_DIR``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


def _root(settings: Any) -> Path:
    configured = getattr(settings, "pingala_typology_dir", None)
    return Path(configured) if configured else Path(settings.data_root) / "typology"


def refresh(session: Any, settings: Any, area_ids: Iterable[str], event: str) -> None:
    """Re-extract the given areas and recompute profiles (incremental)."""
    if not getattr(settings, "datahub_typology_refresh", True):
        return
    ids = sorted(set(area_ids))
    if not ids:
        return
    try:
        from pingala_typology.build import BuildReport, build_areas, finalize
        from pingala_typology.store import Store

        store = Store(_root(settings))
        report = BuildReport()
        report.areas = build_areas(
            session,
            store,
            storage_root=Path(settings.data_root),
            area_ids=ids,
            include_provisional=bool(settings.pingala_rnd_treat_provisional_as_validated),
        )
        if any(a.action in ("built", "removed") for a in report.areas):
            finalize(store, report)
        for a in report.areas:
            log.info("typology refresh after %s: %s %s (%s)", event, a.action, a.name, a.message)
    except Exception:  # the Data Hub event itself must never fail because of this dataset
        log.exception("typology refresh after %s failed; run `pingala typology build`", event)


def merge_hook(settings: Any) -> Callable[[Any, Any, Any, list[dict[str, Any]]], None]:
    def hook(session: Any, area: Any, version: Any, merged: list[dict[str, Any]]) -> None:
        from pingala_datahub.precedents import LANES_DEFAULT, areas_with_cells

        session.flush()
        ids = areas_with_cells(session, [m["cell_key"] for m in merged], LANES_DEFAULT)
        refresh(session, settings, ids, f"merge {getattr(version, 'id', '?')}")

    return hook


def rollback_hook(settings: Any) -> Callable[[Any, dict[str, Any]], None]:
    def hook(session: Any, result: dict[str, Any]) -> None:
        from pingala_datahub.precedents import LANES_DEFAULT, areas_with_cells

        session.flush()
        ids = areas_with_cells(session, [result["cell_key"]], LANES_DEFAULT)
        refresh(session, settings, ids, f"rollback of {result['cell_key']}")

    return hook


def collect_hook(settings: Any, db: Any) -> Callable[[Any], None]:
    """``record`` is the worker's ``RunRecord`` (``request_id``, ``lane``, ``status``)."""

    def hook(record: Any) -> None:
        if getattr(record, "lane", None) != "background":
            return
        if getattr(record, "status", None) not in ("complete", "partial"):
            return
        if not getattr(settings, "pingala_rnd_treat_provisional_as_validated", False):
            return  # provisional data only enters in the R&D working mode; merges cover the rest
        try:
            from pingala_datahub.models import CollectionRequest

            with db.session() as session:
                request = session.get(CollectionRequest, record.request_id)
                if request is not None:
                    refresh(session, settings, [request.area_id], f"collection {record.request_id}")
        except Exception:
            log.exception("typology refresh after collection %s failed", record.request_id)

    return hook
