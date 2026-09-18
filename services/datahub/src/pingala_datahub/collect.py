"""Collection pipeline: runs a CollectionRequest's stages cell by cell (T018-T021).

Resumable and idempotent (FR-013):
- every stage entry records ``cells_done``; a restarted request continues where it stopped;
- a cell that already has a dataset for the same (layer, source_id, source_version) is reused, so
  repeating a request never creates new SourceDataset rows;
- each cell's result is committed on its own, so an interruption loses at most one cell.

Speed (SC-001): every source starts fetching the whole area in parallel as soon as the request
starts (one polite Overpass request set, one Overture bbox read), while stages are stored in plan
order. A cell becomes ``provisional`` as soon as its streets, buildings and land use are stored, so
designers don't wait for slower sources. Cells that failed (e.g. a busy source) are retried once at
the end of the request.

Everything here is synchronous; the queue runs it in a worker thread.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from pingala_common.errors import PingalaError
from pingala_common.storage import is_storage_uri, legacy_storage_uri
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pingala_datahub import audit
from pingala_datahub.cells import Cell
from pingala_datahub.db import Database
from pingala_datahub.dedupe import dedupe_footprints
from pingala_datahub.models import (
    MAX_REVIEWERS,
    REVIEW_LAYERS,
    Area,
    AreaVersion,
    CollectionRequest,
    Item,
    QualityFlag,
    SourceDataset,
    utcnow,
)
from pingala_datahub.plan import CORE_LAYERS, planned, top_up
from pingala_datahub.quality import (
    FlagSpec,
    check_buildings,
    check_land_use,
    check_missing,
    check_sparse,
    check_streets,
)
from pingala_datahub.quality.heights import CHECK as HEIGHT_CHECK
from pingala_datahub.quality.heights import (
    HeightSource,
    check_heights,
    footprint_sources,
    ghsl_sources,
)
from pingala_datahub.registry import SourceRegister, check_stage_allowed, org_settings
from pingala_datahub.stages.base import Stage, StageItem, StageResult

log = logging.getLogger("pingala.datahub.collect")

PRIMARY_BUILDINGS_SOURCE = "osm_overpass"


class Preempted(Exception):
    """A background request gave way to on-demand work; its progress is kept (T051)."""


class SourceLimiter(Protocol):
    """Per-source politeness shared by all lanes (see :mod:`pingala_datahub.worker`)."""

    def acquire(self, source_id: str, lane: str) -> None: ...

    def penalise(self, source_id: str) -> float: ...

    def succeeded(self, source_id: str) -> None: ...


def idempotency_key(cells: Iterable[str], layer: str, source_id: str, source_version: str) -> str:
    """hash(cells, layer, source_id, source_version) (data-model.md CollectionRequest)."""
    canonical = json.dumps(
        {"cells": sorted(cells), "layer": layer, "source": source_id, "version": source_version},
        sort_keys=True,
        separators=(",", ":"),
    )
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


def cell_utm_epsg(cell: Cell) -> int:
    lon = (cell.bbox[0] + cell.bbox[2]) / 2
    lat = (cell.bbox[1] + cell.bbox[3]) / 2
    zone = min(60, max(1, int((lon + 180.0) // 6.0) + 1))
    return (32600 if lat >= 0 else 32700) + zone


def latest_dataset(
    session: Session, cell_key: str, layer: str, source_id: str, source_version: str | None = None
) -> SourceDataset | None:
    query = select(SourceDataset).where(
        SourceDataset.cell_key == cell_key,
        SourceDataset.layer == layer,
        SourceDataset.source_id == source_id,
    )
    if source_version is not None:
        query = query.where(SourceDataset.source_version == source_version)
    query = query.order_by(SourceDataset.collected_at.desc(), SourceDataset.id.desc()).limit(1)
    return session.execute(query).scalars().first()


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


@dataclass
class StoredCell:
    dataset: SourceDataset
    items: int
    duplicates: int
    flags: int


class Collector:
    def __init__(
        self,
        db: Database,
        register: SourceRegister,
        stages: Any,  # plan.StageSet
        cache_dir: Path,
        *,
        default_required_reviews: int = 2,
        default_context_band_m: float = 300.0,
        limiter: SourceLimiter | None = None,
    ) -> None:
        self.limiter = limiter
        self.db = db
        self.register = register
        self.stages = stages
        self.cache_dir = Path(cache_dir)
        self.defaults = {
            "required_reviews": default_required_reviews,
            "context_band_m": default_context_band_m,
        }

    def storage_uri(self, raw_uri: str) -> str:
        """UPS 1.3.0 ``StorageUri`` for a stage's raw payload (RFC-0005): stages already return
        ``store://<key>`` (a key under the raw cache, ``<DATA_ROOT>/raw``); a legacy ``file://``
        URI inside the cache is rewritten to its key. Anything else is kept and logged."""
        uri = legacy_storage_uri(raw_uri, self.cache_dir, marker="")
        if not is_storage_uri(uri):
            log.warning("stage payload URI is not a storage URI: %s", uri)
        return uri

    # -- public ------------------------------------------------------------------------------

    def run(
        self,
        request_id: str,
        *,
        refresh: bool = False,
        should_yield: Callable[[], bool] | None = None,
    ) -> str:
        """Run (or resume) a request to the end. Returns the final request status, or
        ``"preempted"`` when ``should_yield`` asked it to give way to on-demand work (the request
        goes back to ``queued`` with its progress kept)."""
        with self.db.session() as s:
            req = s.get(CollectionRequest, request_id)
            if req is None:
                raise PingalaError("NOT_FOUND", "That collection doesn't exist.")
            area = s.get(Area, req.area_id)
            assert area is not None
            cells = list(area.cells)
            org_id = area.org_id
            lane = req.lane
            req.status = "running"
            req.heartbeat_at = utcnow()
            self._mark_cells_collecting(s, cells)
            switches = dict(org_settings(s, org_id, self.defaults).source_switches or {})
            entries = [dict(e) for e in req.stages]
            # Requests queued before a heavy source existed get its stage now (only where the
            # source covers the area and its register entry isn't paused).
            if top_up(entries, cells, self.register):
                req.stages = [dict(e) for e in entries]

        pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="datahub-fetch")
        try:
            fetches = self._start_fetches(pool, entries, cells, switches, refresh, lane)
            for index, entry in enumerate(entries):
                if entry["status"] in ("done", "skipped", "failed"):
                    continue
                self._run_stage(
                    request_id, index, entry, cells, switches, refresh, fetches,
                    lane=lane, should_yield=should_yield,
                )
            for index, entry in enumerate(entries):  # one more try for cells that failed
                if entry.get("cells_failed") and entry["status"] in ("done", "failed"):
                    log.info(
                        "Retrying %s/%s for %s",
                        entry["layer"],
                        entry["source_id"],
                        entry["cells_failed"],
                    )
                    entry["cells_failed"] = []
                    self._run_stage(
                        request_id, index, entry, cells, switches, refresh, {},
                        lane=lane, should_yield=should_yield,
                    )
        except Preempted:
            pool.shutdown(wait=False, cancel_futures=True)
            with self.db.session() as s:
                req = s.get(CollectionRequest, request_id)
                if req is not None and req.status == "running":
                    req.status = "queued"
            log.info("Background collection %s gave way to on-demand work", request_id)
            return "preempted"
        pool.shutdown(wait=True)

        return self._finish(request_id, cells, org_id)

    def _start_fetches(
        self,
        pool: ThreadPoolExecutor,
        entries: list[dict[str, Any]],
        cells: list[str],
        switches: dict[str, Any],
        refresh: bool,
        lane: str = "on_demand",
    ) -> dict[str, Future[None]]:
        """Start one area-wide prefetch per source, in parallel (it only fills caches)."""
        fetches: dict[str, Future[None]] = {}
        for entry in entries:
            source_id = entry["source_id"]
            if source_id in fetches or entry["status"] in ("done", "skipped", "failed"):
                continue
            stage = self.stages.get(entry["layer"], source_id)
            if stage is None:
                continue
            if not check_stage_allowed(
                self.register, source_id, licence=stage.licence, org_switches=switches
            ).allowed:
                continue
            version = stage.source_version()
            with self.db.session() as s:
                need = [
                    Cell.from_key(k)
                    for k in cells
                    if refresh or latest_dataset(s, k, entry["layer"], source_id, version) is None
                ]
            if need:
                fetches[source_id] = pool.submit(self._prefetch, stage, need, refresh, lane)
        return fetches

    def _prefetch(self, stage: Stage, cells: list[Cell], refresh: bool, lane: str) -> None:
        if self.limiter is not None:
            self.limiter.acquire(stage.source_id, lane)
        stage.prefetch(cells, cache_dir=str(self.cache_dir), refresh=refresh)

    # -- stages ------------------------------------------------------------------------------

    def _save_entry(self, request_id: str, index: int, entry: dict[str, Any]) -> None:
        with self.db.session() as s:
            req = s.get(CollectionRequest, request_id)
            assert req is not None
            stages = [dict(e) for e in req.stages]
            stages[index] = dict(entry)
            req.stages = stages  # reassign so the JSON column is flushed
            req.heartbeat_at = utcnow()

    def _run_stage(
        self,
        request_id: str,
        index: int,
        entry: dict[str, Any],
        cells: list[str],
        switches: dict[str, Any],
        refresh: bool,
        fetches: dict[str, Future[None]] | None = None,
        *,
        lane: str = "on_demand",
        should_yield: Callable[[], bool] | None = None,
    ) -> None:
        layer, source_id = entry["layer"], entry["source_id"]
        stage: Stage | None = self.stages.get(layer, source_id)
        entry["started_at"] = entry.get("started_at") or _iso(utcnow())
        if stage is None:
            entry.update(
                status="skipped",
                finished_at=_iso(utcnow()),
                message="This source isn't set up on this server yet.",
            )
            self._save_entry(request_id, index, entry)
            return
        decision = check_stage_allowed(
            self.register, source_id, licence=stage.licence, org_switches=switches
        )
        if not decision.allowed:
            log.info("Stage %s/%s skipped: %s", layer, source_id, decision.reason)
            entry.update(status="skipped", finished_at=_iso(utcnow()), message=decision.reason)
            self._save_entry(request_id, index, entry)
            return
        version = stage.source_version()
        entry.update(
            status="running",
            source_version=version,
            idempotency_key=idempotency_key(cells, layer, source_id, version),
        )
        self._save_entry(request_id, index, entry)

        todo = [k for k in cells if k not in entry["cells_done"]]
        with self.db.session() as s:
            need = [
                k
                for k in todo
                if refresh or latest_dataset(s, k, layer, source_id, version) is None
            ]
        if need:
            background = (fetches or {}).get(source_id)
            try:
                if background is not None:
                    background.result()  # started in parallel at the beginning of the request
                else:
                    self._prefetch(stage, [Cell.from_key(k) for k in need], refresh, lane)
            except PingalaError as exc:
                log.warning("Prefetch %s/%s failed: %s (%s)", layer, source_id, exc, exc.detail)
                if not exc.retryable:  # e.g. the source can't be read on this server at all
                    entry.update(status="failed", finished_at=_iso(utcnow()), message=exc.message)
                    self._save_entry(request_id, index, entry)
                    return
                entry["retryable"] = True
                if self.limiter is not None:
                    self.limiter.penalise(source_id)
                # busy source: fall back to cell-by-cell requests below
            except Exception:  # network or parsing trouble: try cell by cell, never fake data
                log.exception("Prefetch %s/%s failed; trying cell by cell", layer, source_id)
                entry["retryable"] = True

        errors: list[str] = []
        for key in todo:
            if should_yield is not None and should_yield():
                self._save_entry(request_id, index, entry)
                raise Preempted(request_id)
            try:
                if key in need:
                    if self.limiter is not None and _needs_network(fetches, source_id):
                        self.limiter.acquire(source_id, lane)
                    result = stage.run(
                        Cell.from_key(key), cache_dir=str(self.cache_dir), refresh=refresh
                    )
                    stored = self._store(request_id, stage, result, key)
                    entry["new_datasets"] = int(entry.get("new_datasets", 0)) + 1
                    if stored.dataset.missing and not entry.get("message"):
                        entry["message"] = stored.dataset.message
                entry["cells_done"] = [*entry["cells_done"], key]
            except PingalaError as exc:
                log.warning("Stage %s/%s cell %s: %s (%s)", layer, source_id, key, exc, exc.detail)
                errors.append(exc.message)
                entry["cells_failed"] = [*entry.get("cells_failed", []), key]
                if exc.retryable:
                    entry["retryable"] = True
                    if self.limiter is not None:
                        self.limiter.penalise(source_id)
            except Exception as exc:
                log.exception("Stage %s/%s cell %s failed", layer, source_id, key)
                errors.append(_plain_failure(entry, exc))
                entry["cells_failed"] = [*entry.get("cells_failed", []), key]
                entry["retryable"] = True
                if self.limiter is not None:
                    self.limiter.penalise(source_id)
            self._save_entry(request_id, index, entry)

        entry["finished_at"] = _iso(utcnow())
        if errors and not entry["cells_done"]:
            entry.update(status="failed", message=errors[0])
        elif errors:
            entry.update(
                status="done",
                message=f"{errors[0]} Some parts of the area are missing this layer.",
            )
        else:
            entry["status"] = "done"
            entry.pop("retryable", None)
            if self.limiter is not None:
                self.limiter.succeeded(source_id)
        self._save_entry(request_id, index, entry)

    # -- storage -----------------------------------------------------------------------------

    def _store(
        self, request_id: str, stage: Stage, result: StageResult, cell_key: str
    ) -> StoredCell:
        entry = self.register.require(result.source_id)
        if result.licence != entry.licence:  # defence in depth: never store unregistered licences
            raise PingalaError(
                "CONFLICT",
                "This source's licence doesn't match the register, so its data wasn't stored.",
                detail=f"{result.licence} != {entry.licence}",
            )
        detail: dict[str, Any] = {}
        detail_fn = getattr(stage, "detail", None)
        if callable(detail_fn):
            try:
                detail = dict(detail_fn(Cell.from_key(cell_key), str(self.cache_dir)))
            except Exception:  # provenance extras are best effort
                detail = {}
        with self.db.session() as s:
            items = list(result.items)
            conflicts: dict[str, dict[str, Any]] = {}
            duplicates = 0
            if result.layer == "buildings" and result.source_id != PRIMARY_BUILDINGS_SOURCE:
                items, conflicts, duplicates = self._dedupe_buildings(s, cell_key, items)
                detail["duplicates_removed"] = duplicates
            dataset = SourceDataset(
                cell_key=cell_key,
                layer=result.layer,
                source_id=result.source_id,
                source_version=result.source_version,
                access_mode=result.access_mode,
                licence=result.licence,
                terms_url=result.terms_url,
                attribution=result.attribution,
                checksum=result.checksum,
                storage_uri=self.storage_uri(result.raw_uri),
                derived_only=result.derived_only,
                missing=result.missing,
                message=result.message,
                collection_id=request_id,
                detail=detail,
                collected_at=utcnow(),
            )
            s.add(dataset)
            s.flush([dataset])
            if not result.missing:
                self._mark_available(s, cell_key, result.layer)
            rows = [
                Item(
                    source_dataset_id=dataset.id,
                    cell_key=cell_key,
                    layer=result.layer,
                    external_ref=i.external_ref,
                    geometry=i.geometry,
                    attributes=i.attributes,
                    estimation=i.estimation,
                )
                for i in items
            ]
            s.add_all(rows)
            s.flush()
            by_ref = {r.external_ref: r.id for r in rows}
            flags = self._flags(result, items, conflicts, cell_key)
            for flag in flags:
                s.add(
                    QualityFlag(
                        item_id=by_ref.get(flag.item_ref) if flag.item_ref else None,
                        cell_key=cell_key,
                        layer=flag.layer,
                        kind=flag.kind,
                        severity=flag.severity,
                        message=flag.message,
                        evidence=flag.evidence,
                        source_dataset_id=dataset.id,
                    )
                )
            if result.layer in ("buildings", "heights") and not result.missing:
                s.flush()
                self._height_flags(s, cell_key, dataset.id)
            audit.record(
                s,
                actor_id=audit.SYSTEM_ACTOR,
                action="collect",
                entity="source_dataset",
                entity_id=dataset.id,
                after={
                    "cell_key": cell_key,
                    "layer": result.layer,
                    "source_id": result.source_id,
                    "source_version": result.source_version,
                    "licence": result.licence,
                    "checksum": result.checksum,
                    "items": len(rows),
                    "missing": result.missing,
                    "duplicates_removed": duplicates,
                },
                reason=f"collection {request_id}",
            )
            return StoredCell(dataset, len(rows), duplicates, len(flags))

    def _height_flags(self, s: Session, cell_key: str, dataset_id: str) -> int:
        """Height disagreement flags (>= 3 floors) once another height source has landed (T064).
        An unresolved disagreement flag on the same building isn't raised twice."""
        primary = latest_dataset(s, cell_key, "buildings", PRIMARY_BUILDINGS_SOURCE)
        if primary is None or primary.missing:
            return 0
        others: list[HeightSource] = []
        for source_id in self._sources_for(s, cell_key, "buildings"):
            if source_id == PRIMARY_BUILDINGS_SOURCE:
                continue
            ds = latest_dataset(s, cell_key, "buildings", source_id)
            if ds is not None and not ds.missing:
                others.extend(footprint_sources(self._items(s, ds.id), source_id))
        ghsl = latest_dataset(s, cell_key, "heights", "ghsl")
        if ghsl is not None and not ghsl.missing:
            others.extend(ghsl_sources(self._items(s, ghsl.id)))
        for source_id in self._sources_for(s, cell_key, "heights"):
            if source_id == "ghsl":
                continue
            # official footprints with heights (NYC, 3DBAG, Berlin, IGN): measured values carry
            # height_estimated False, so the flag shows official vs estimated heights
            ds = latest_dataset(s, cell_key, "heights", source_id)
            if ds is not None and not ds.missing:
                others.extend(footprint_sources(self._items(s, ds.id), source_id))
        if not others:
            return 0
        buildings = self._items(s, primary.id)
        by_ref = {i.external_ref: i.id for i in buildings}
        existing = {
            f.item_id
            for f in s.execute(
                select(QualityFlag).where(
                    QualityFlag.cell_key == cell_key,
                    QualityFlag.kind == "conflict",
                    QualityFlag.resolved_by_action_id.is_(None),
                )
            ).scalars()
            if (f.evidence or {}).get("check") == HEIGHT_CHECK
        }
        added = 0
        for flag in check_heights(buildings, others):
            item_id = by_ref.get(flag.item_ref or "")
            if item_id is None or item_id in existing:
                continue
            s.add(
                QualityFlag(
                    item_id=item_id,
                    cell_key=cell_key,
                    layer="buildings",
                    kind=flag.kind,
                    severity=flag.severity,
                    message=flag.message,
                    evidence=flag.evidence,
                    source_dataset_id=dataset_id,
                )
            )
            added += 1
        return added

    def _items(self, s: Session, dataset_id: str) -> list[Item]:
        return list(
            s.execute(
                select(Item).where(Item.source_dataset_id == dataset_id).order_by(Item.id)
            ).scalars()
        )

    def _mark_available(self, s: Session, cell_key: str, layer: str) -> None:
        """Layers show up for designers as they land; core layers make the cell provisional."""
        from pingala_datahub.models import Cell as CellRow

        row = s.get(CellRow, cell_key)
        if row is None:
            return
        available = sorted({*(row.layers_available or []), layer})
        if available != list(row.layers_available or []):
            row.layers_available = available
        core = all(core_layer in available for core_layer in CORE_LAYERS)
        if core and row.current_version_id is None and row.status in ("none", "collecting"):
            row.status = "provisional"

    def _dedupe_buildings(
        self, s: Session, cell_key: str, items: list[StageItem]
    ) -> tuple[list[StageItem], dict[str, dict[str, Any]], int]:
        primary = latest_dataset(s, cell_key, "buildings", PRIMARY_BUILDINGS_SOURCE)
        references: list[dict[str, Any]] = []
        if primary is not None:
            references = [
                {"external_ref": r.external_ref, "geometry": r.geometry, "attributes": r.attributes}
                for r in s.execute(
                    select(Item).where(Item.source_dataset_id == primary.id)
                ).scalars()
                if r.geometry
            ]
        candidates = [
            {"external_ref": i.external_ref, "geometry": i.geometry, "attributes": i.attributes}
            for i in items
        ]
        result = dedupe_footprints(candidates, references)
        kept = [items[i] for i in result.kept]
        conflicts = {items[i].external_ref: c for i, c in result.conflicts.items()}
        return kept, conflicts, len(result.duplicates)

    def _flags(
        self,
        result: StageResult,
        items: list[StageItem],
        conflicts: dict[str, dict[str, Any]],
        cell_key: str,
    ) -> list[FlagSpec]:
        views = [
            {
                "external_ref": i.external_ref,
                "geometry": i.geometry,
                "attributes": i.attributes,
                "estimation": i.estimation,
            }
            for i in items
        ]
        source = planned(result.layer, result.source_id)
        source_name = source.source_name if source else result.source_id
        if result.layer == "land_use":
            return check_land_use(views, cell_key=cell_key)
        flags: list[FlagSpec] = []
        if result.missing and result.layer in ("streets", "buildings"):
            primary = result.source_id == PRIMARY_BUILDINGS_SOURCE or result.layer == "streets"
            if primary:
                flags.append(check_missing(cell_key, result.layer, source_name, result.message))
        if result.layer == "streets":
            flags.extend(check_streets(views))
        elif result.layer == "buildings":
            flags.extend(check_buildings(views, conflicts))
        return flags

    # -- finish ------------------------------------------------------------------------------

    def _mark_cells_collecting(self, s: Session, cells: list[str]) -> None:
        from pingala_datahub.models import Cell as CellRow

        for key in cells:
            row = s.get(CellRow, key)
            if row is None:
                cell = Cell.from_key(key)
                s.add(
                    CellRow(
                        key=key,
                        bbox=list(cell.bbox),
                        utm_epsg=cell_utm_epsg(cell),
                        status="collecting",
                        layers_available=[],
                    )
                )
            elif row.status == "none":
                row.status = "collecting"
        s.flush()

    def _finish(self, request_id: str, cells: list[str], org_id: str) -> str:
        from pingala_datahub.models import Cell as CellRow

        with self.db.session() as s:
            req = s.get(CollectionRequest, request_id)
            assert req is not None
            area = s.get(Area, req.area_id)
            assert area is not None
            entries = list(req.stages)
            new_data = sum(int(e.get("new_datasets", 0)) for e in entries)

            building_counts: dict[str, int] = {}
            street_counts: dict[str, int] = {}
            for key in cells:
                row = s.get(CellRow, key)
                assert row is not None
                available = self._available_layers(s, key)
                row.layers_available = available
                row.last_collected_at = utcnow()
                if row.current_version_id is None and row.status in ("none", "collecting"):
                    row.status = "provisional"
                building_counts[key] = self._count_items(s, key, "buildings")
                street_counts[key] = self._count_items(s, key, "streets")

            if new_data:
                self._sparse_flags(s, building_counts, street_counts)
                self._ensure_area_version(s, area, org_id, request_id)

            statuses = {e["status"] for e in entries}
            done = [e for e in entries if e["status"] == "done"]
            failed = [e for e in entries if e["status"] == "failed"]
            core_missing = any(
                e["layer"] in CORE_LAYERS and e["status"] == "failed" for e in entries
            )
            if failed and not done:
                req.status = "failed"
            elif failed or core_missing or statuses - {"done", "skipped", "failed"}:
                req.status = "partial"
            else:
                req.status = "complete"
            req.finished_at = utcnow()
            return req.status

    def _available_layers(self, s: Session, cell_key: str) -> list[str]:
        rows = s.execute(
            select(SourceDataset.layer)
            .where(SourceDataset.cell_key == cell_key, SourceDataset.missing.is_(False))
            .distinct()
        ).scalars()
        return sorted(set(rows))

    def _count_items(self, s: Session, cell_key: str, layer: str) -> int:
        dataset_ids = [
            d.id
            for source_id in self._sources_for(s, cell_key, layer)
            if (d := latest_dataset(s, cell_key, layer, source_id)) is not None
        ]
        if not dataset_ids:
            return 0
        return int(
            s.execute(
                select(func.count(Item.id)).where(Item.source_dataset_id.in_(dataset_ids))
            ).scalar_one()
        )

    def _sources_for(self, s: Session, cell_key: str, layer: str) -> list[str]:
        return sorted(
            set(
                s.execute(
                    select(SourceDataset.source_id).where(
                        SourceDataset.cell_key == cell_key, SourceDataset.layer == layer
                    )
                ).scalars()
            )
        )

    def _sparse_flags(
        self, s: Session, building_counts: dict[str, int], street_counts: dict[str, int]
    ) -> None:
        for flag in check_sparse(building_counts, street_counts):
            key = flag.evidence["cell_key"]
            exists = s.execute(
                select(QualityFlag.id).where(
                    QualityFlag.cell_key == key,
                    QualityFlag.kind == "sparse",
                    QualityFlag.resolved_by_action_id.is_(None),
                )
            ).first()
            if exists is None:
                s.add(
                    QualityFlag(
                        cell_key=key,
                        layer=flag.layer,
                        kind=flag.kind,
                        severity=flag.severity,
                        message=flag.message,
                        evidence=flag.evidence,
                    )
                )

    def _ensure_area_version(
        self, s: Session, area: Area, org_id: str, request_id: str
    ) -> AreaVersion:
        open_version = (
            s.execute(
                select(AreaVersion).where(
                    AreaVersion.area_id == area.id,
                    AreaVersion.status.in_(("open", "awaiting_reviews")),
                )
                .order_by(AreaVersion.number.desc())
            )
            .scalars()
            .first()
        )
        if open_version is not None:
            return open_version
        number = (
            s.execute(
                select(func.max(AreaVersion.number)).where(AreaVersion.area_id == area.id)
            ).scalar_one_or_none()
            or 0
        ) + 1
        settings = org_settings(s, org_id, self.defaults)
        version = AreaVersion(
            area_id=area.id,
            number=number,
            status="open",
            required_reviews=settings.required_reviews,
            max_reviewers=MAX_REVIEWERS,
            layers=[
                {
                    "layer": layer,
                    "review_state": "not_started",
                    "lease_holder": None,
                    "lease_expires_at": None,
                }
                for layer in REVIEW_LAYERS
            ],
            collection_id=request_id,
        )
        s.add(version)
        s.flush([version])
        return version


def _plain_failure(entry: dict[str, Any], exc: Exception) -> str:
    source = planned(entry["layer"], entry["source_id"])
    name = source.source_name if source else entry["source_id"]
    return f"{name} couldn't be reached for this layer right now ({type(exc).__name__})."


def _needs_network(fetches: dict[str, Future[None]] | None, source_id: str) -> bool:
    """A per-cell request goes to the network only when no area prefetch served the source."""
    future = (fetches or {}).get(source_id)
    if future is None:
        return True
    return future.done() and future.exception() is not None
