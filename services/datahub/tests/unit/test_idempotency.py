"""T016: same cells + source versions twice => no new SourceDataset rows (FR-013); resumable."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

from pingala_common.config import Settings
from pingala_datahub.cells import cells_for_bbox
from pingala_datahub.collect import Collector, idempotency_key
from pingala_datahub.db import Database
from pingala_datahub.models import AreaVersion, AuditEntry, CollectionRequest, Item, SourceDataset
from pingala_datahub.plan import StageSet
from pingala_datahub.queue import CollectionQueue
from pingala_datahub.registry import default_register
from pingala_datahub.testing import GRID_BBOX, ORG
from sqlalchemy import func, select


def _queue(database: Database, stages: StageSet, settings: Settings) -> CollectionQueue:
    collector = Collector(database, default_register(), stages, Path(settings.data_root) / "raw")
    return CollectionQueue(database, collector)


def _counts(database: Database) -> tuple[int, int, int]:
    with database.session() as s:
        return (
            s.execute(select(func.count(SourceDataset.id))).scalar_one(),
            s.execute(select(func.count(Item.id))).scalar_one(),
            s.execute(select(func.count(AreaVersion.id))).scalar_one(),
        )


def _submit(queue: CollectionQueue, cells: list[str]) -> str:
    request, _ = queue.submit(cells=cells, lane="on_demand", org_id=ORG, name="Grid")
    return request.id


def test_key_is_order_independent_and_version_sensitive() -> None:
    a = idempotency_key(["g5:1:2", "g5:1:1"], "streets", "osm_overpass", "v1")
    assert a == idempotency_key(["g5:1:1", "g5:1:2"], "streets", "osm_overpass", "v1")
    assert a != idempotency_key(["g5:1:1", "g5:1:2"], "streets", "osm_overpass", "v2")
    assert a != idempotency_key(["g5:1:1", "g5:1:2"], "buildings", "osm_overpass", "v1")


def test_repeating_a_collection_creates_no_new_datasets(
    database: Database, stages: StageSet, settings: Settings
) -> None:
    queue = _queue(database, stages, settings)
    cells = [c.key for c in cells_for_bbox(*GRID_BBOX)]
    first = _submit(queue, cells)
    assert queue.collector.run(first) == "complete"
    datasets, items, versions = _counts(database)
    assert datasets > 0 and items > 0 and versions == 1

    second = _submit(queue, cells)
    assert second != first
    assert queue.collector.run(second) == "complete"
    assert _counts(database) == (datasets, items, versions)
    with database.session() as s:
        req = s.get(CollectionRequest, second)
        assert req is not None
        assert all(e["new_datasets"] == 0 for e in req.stages)
        keys = {e["idempotency_key"] for e in req.stages if e["idempotency_key"]}
        first_req = s.get(CollectionRequest, first)
        assert first_req is not None
        assert keys == {e["idempotency_key"] for e in first_req.stages if e["idempotency_key"]}
        collects = s.execute(
            select(func.count(AuditEntry.id)).where(AuditEntry.action == "collect")
        ).scalar_one()
        assert collects == datasets


def test_interrupted_request_resumes_without_duplicates(
    database: Database, stages: StageSet, settings: Settings, monkeypatch: Any
) -> None:
    queue = _queue(database, stages, settings)
    cells = [c.key for c in cells_for_bbox(*GRID_BBOX)]
    request_id = _submit(queue, cells)

    # Interrupt: the buildings stage crashes the worker after the first cell is stored.
    calls = {"n": 0}
    original = queue.collector._store

    def crash_after_one(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        if args[2].layer == "buildings":
            calls["n"] += 1
            if calls["n"] == 1:
                raise KeyboardInterrupt  # simulated process stop (not a stage error)
        return result

    monkeypatch.setattr(queue.collector, "_store", crash_after_one)
    with contextlib.suppress(KeyboardInterrupt):
        queue.collector.run(request_id)
    monkeypatch.setattr(queue.collector, "_store", original)
    with database.session() as s:
        req = s.get(CollectionRequest, request_id)
        assert req is not None and req.status == "running"

    assert queue.resume_incomplete() == [request_id]
    assert queue.next_request_id("on_demand") == request_id
    assert queue.collector.run(request_id) == "complete"
    with database.session() as s:
        rows = s.execute(
            select(SourceDataset.cell_key, SourceDataset.layer, SourceDataset.source_id)
        ).all()
    assert len(rows) == len(set(rows)), "a cell/layer/source was stored twice"


def test_on_demand_lane_is_picked_before_background_and_by_priority(
    database: Database, stages: StageSet, settings: Settings
) -> None:
    queue = _queue(database, stages, settings)
    low, _ = queue.submit(cells=["g5:1:1"], lane="background", org_id=ORG, name="a", priority=1)
    high, _ = queue.submit(cells=["g5:1:2"], lane="background", org_id=ORG, name="b", priority=9)
    urgent, _ = queue.submit(cells=["g5:1:3"], lane="on_demand", org_id=ORG, name="site")
    assert queue.next_request_id("background") == high.id
    assert queue.next_request_id("on_demand") == urgent.id
    assert urgent.priority > high.priority > low.priority
    again, created = queue.submit(cells=["g5:1:2"], lane="background", org_id=ORG, name="b")
    assert again.id == high.id and not created
