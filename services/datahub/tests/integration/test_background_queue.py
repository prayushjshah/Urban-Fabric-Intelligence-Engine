"""T050: background queue (quickstart V6; FR-010, FR-013, FR-015; SC-008).

- 20 queued areas, interrupted midway and resumed by a new worker: every area is collected once
  (no cell/layer/source stored twice) and appears in the validation queue.
- An on-demand request submitted while background work runs starts within 30 seconds (in practice
  within one cell of one stage), and the preempted background request resumes afterwards.
- A busy source defers a background request (backoff) instead of failing it.
- Paused lanes and paused areas are skipped, not lost; regional quota coverage is reported.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest
from pingala_common.config import Settings
from pingala_common.errors import PingalaError
from pingala_datahub.collect import Collector
from pingala_datahub.db import Database
from pingala_datahub.models import AreaVersion, CollectionRequest, SourceDataset, utcnow
from pingala_datahub.plan import StageSet
from pingala_datahub.queue import CollectionQueue
from pingala_datahub.registry import default_register
from pingala_datahub.worker import (
    PriorityArea,
    PriorityFile,
    RateLimiter,
    Worker,
    load_priority_file,
    region_coverage,
    seed_queue,
    set_lane_paused,
)
from sqlalchemy import func, select

ORG = "org-background"


def make_queue(
    database: Database, stages: StageSet, settings: Settings, backoff_s: float = 30.0
) -> CollectionQueue:
    collector = Collector(
        database,
        default_register(),
        stages,
        Path(settings.data_root) / "raw",
        limiter=RateLimiter(default_per_min=6000, rates_per_min={}, base_backoff_s=backoff_s),
    )
    return CollectionQueue(database, collector)


def areas(n: int) -> PriorityFile:
    """``n`` one-cell areas far apart (outside the recorded fixture: collected as 'missing')."""
    regions = {"south_asia": 0.5, "europe": 0.5}
    return PriorityFile(
        regions,
        [
            PriorityArea(
                name=f"Area {i}",
                bbox=(10.0 + i * 0.1 + 0.001, 45.001, 10.0 + i * 0.1 + 0.004, 45.004),
                priority=0,
                region="south_asia" if i % 2 else "europe",
            )
            for i in range(n)
        ],
    )


def slow(stages: StageSet, seconds: float) -> None:
    """Make every per-cell run take a little time, like real sources."""
    for stage in list(stages._stages.values()):
        original = stage.run

        def run(cell: Any, *, _orig: Any = original, **kwargs: Any) -> Any:
            time.sleep(seconds)
            return _orig(cell, **kwargs)

        stage.run = run  # type: ignore[method-assign]


def test_twenty_areas_interrupted_and_resumed_are_collected_once(
    database: Database, stages: StageSet, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue = make_queue(database, stages, settings)
    seeded = seed_queue(queue, ORG, areas(20))
    assert len({s["area_id"] for s in seeded}) == 20
    again = seed_queue(queue, ORG, areas(20))  # idempotent by cells
    assert [s["area_id"] for s in again] == [s["area_id"] for s in seeded]
    assert not any(s["created"] for s in again)

    # Interrupt: the process "dies" while storing the 9th area's streets.
    calls = {"n": 0}
    original = queue.collector._store

    def die(*args: Any, **kwargs: Any) -> Any:
        if args[2].layer == "streets":
            calls["n"] += 1
            if calls["n"] == 9:
                raise KeyboardInterrupt
        return original(*args, **kwargs)

    monkeypatch.setattr(queue.collector, "_store", die)
    with pytest.raises(KeyboardInterrupt):
        Worker(queue).run(["background"])
    monkeypatch.setattr(queue.collector, "_store", original)
    with database.session() as s:
        statuses = [r.status for r in s.execute(select(CollectionRequest)).scalars()]
    assert statuses.count("running") == 1 and statuses.count("complete") == 8

    # Restart: a new queue and worker on the same database resume and finish everything.
    restarted = make_queue(database, stages, settings)
    records = Worker(restarted).run(["background"])
    assert len(records) == 12
    with database.session() as s:
        requests = list(s.execute(select(CollectionRequest)).scalars())
        assert len(requests) == 20 and {r.status for r in requests} == {"complete"}
        rows = s.execute(
            select(SourceDataset.cell_key, SourceDataset.layer, SourceDataset.source_id)
        ).all()
        assert len(rows) == len(set(rows)), "an area was collected twice"
        assert len({r[0] for r in rows}) == 20
        versions = s.execute(select(func.count(AreaVersion.id))).scalar_one()
        assert versions == 20  # every collected area waits in the validation queue
        coverage = {r["region"]: r for r in region_coverage(s, ORG, {"south_asia": 0.5})}
        assert coverage["south_asia"]["collected"] == 10 and coverage["europe"]["collected"] == 10


def test_on_demand_starts_within_30_seconds_while_background_runs(
    database: Database, stages: StageSet, settings: Settings
) -> None:
    slow(stages, 0.05)
    queue = make_queue(database, stages, settings)
    seed_queue(queue, ORG, areas(6))
    worker = Worker(queue)
    stop = threading.Event()
    records: list[Any] = []
    thread = threading.Thread(
        target=lambda: records.extend(
            worker.run(["on_demand", "background"], stop=stop, idle_exit=False, poll_s=0.05)
        ),
        daemon=True,
    )
    thread.start()
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:  # wait until background work is really running
        with database.session() as s:
            running = (
                s.execute(
                    select(CollectionRequest).where(
                        CollectionRequest.lane == "background",
                        CollectionRequest.status == "running",
                    )
                )
                .scalars()
                .first()
            )
            if running is not None and any(e["cells_done"] for e in running.stages):
                break
        time.sleep(0.02)
    submitted = utcnow()
    urgent, _ = queue.submit(
        cells=["g5:3703:14761"], lane="on_demand", org_id=ORG, name="Designer site"
    )
    started_at = None
    while time.monotonic() < deadline + 30:
        with database.session() as s:
            row = s.get(CollectionRequest, urgent.id)
            assert row is not None
            first = next((e for e in row.stages if e.get("started_at")), None)
            if first is not None:
                started_at = first["started_at"]
            if row.status in ("complete", "partial"):
                break
        time.sleep(0.02)
    stop.set()
    thread.join(timeout=60)
    assert started_at is not None
    from datetime import datetime

    waited = (datetime.fromisoformat(started_at) - submitted).total_seconds()
    assert waited < 30, f"on-demand waited {waited:.1f} s"
    assert any(r.status == "preempted" and r.lane == "background" for r in records)
    # the preempted background work finishes afterwards without duplicates
    Worker(queue).run(["background"])
    with database.session() as s:
        assert {r.status for r in s.execute(select(CollectionRequest)).scalars()} <= {"complete"}
        rows = s.execute(
            select(SourceDataset.cell_key, SourceDataset.layer, SourceDataset.source_id)
        ).all()
        assert len(rows) == len(set(rows))


def test_background_only_worker_waits_for_on_demand_run_elsewhere(
    database: Database, stages: StageSet, settings: Settings
) -> None:
    # A `--lane background` worker gives way to on-demand work another process (the preview
    # gateway) is running. It must wait for it, not re-claim and yield again in a tight loop.
    queue = make_queue(database, stages, settings)
    seed_queue(queue, ORG, areas(1))
    queue.submit(cells=["g5:3703:14761"], lane="on_demand", org_id=ORG, name="Designer site")
    stop = threading.Event()
    records: list[Any] = []
    thread = threading.Thread(
        target=lambda: records.extend(
            Worker(queue).run(["background"], stop=stop, idle_exit=False, poll_s=0.05)
        ),
        daemon=True,
    )
    thread.start()
    time.sleep(1.0)
    stop.set()
    thread.join(timeout=30)
    preempted = [r for r in records if r.status == "preempted"]
    assert 1 <= len(preempted) <= 2, f"{len(preempted)} preemptions in 1 s"


def test_busy_source_defers_background_request(
    database: Database, stages: StageSet, settings: Settings
) -> None:
    queue = make_queue(database, stages, settings, backoff_s=0.01)
    seed_queue(queue, ORG, areas(1))
    stage = stages.get("streets", "osm_overpass")
    assert stage is not None
    original = stage.run
    failures = {"n": 0}

    def busy(cell: Any, **kwargs: Any) -> Any:
        if failures["n"] < 2:
            failures["n"] += 1
            raise PingalaError("UPSTREAM_UNAVAILABLE", "OpenStreetMap is busy right now.")
        return original(cell, **kwargs)

    stage.run = busy  # type: ignore[method-assign]
    worker = Worker(queue)
    first = worker.run(["background"])
    assert [r.status for r in first] == ["deferred"]
    with database.session() as s:
        request = s.execute(select(CollectionRequest)).scalars().one()
        assert request.status == "queued" and request.attempts == 1
        assert request.not_before is not None
        entry = next(e for e in request.stages if e["layer"] == "streets")
        assert entry["status"] == "queued" and "busy" in entry["message"]
        request.not_before = None  # time passes
    second = worker.run(["background"])
    assert [r.status for r in second] == ["complete"]


def test_paused_lane_and_area_are_skipped_not_lost(
    database: Database, stages: StageSet, settings: Settings
) -> None:
    queue = make_queue(database, stages, settings)
    seeded = seed_queue(queue, ORG, areas(2))
    with database.session() as s:
        set_lane_paused(s, "background", True, actor_id="admin", reason="Source maintenance")
    assert Worker(queue).run(["background"]) == []
    with database.session() as s:
        set_lane_paused(s, "background", False, actor_id="admin")
        from pingala_datahub.models import Area

        area = s.get(Area, seeded[0]["area_id"])
        assert area is not None
        area.meta = {**area.meta, "paused": True}
    done = Worker(queue).run(["background"])
    assert [r.name for r in done] == ["Area 1"]
    with database.session() as s:
        area = s.get(Area, seeded[0]["area_id"])
        assert area is not None
        area.meta = {**area.meta, "paused": False}
    assert [r.name for r in Worker(queue).run(["background"])] == ["Area 0"]


def test_rate_limiter_paces_background_but_never_on_demand() -> None:
    now = {"t": 0.0}
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now["t"] += seconds

    limiter = RateLimiter({"osm_overpass": 6}, clock=lambda: now["t"], sleep=sleep)
    limiter.acquire("osm_overpass", "background")  # the first token is free
    limiter.acquire("osm_overpass", "background")
    assert sum(slept) == pytest.approx(10.0)  # 6 per minute
    slept.clear()
    limiter.acquire("osm_overpass", "on_demand")
    assert slept == []
    limiter.acquire("osm_overpass", "background")  # on-demand used a token: background waits more
    assert sum(slept) == pytest.approx(20.0)
    slept.clear()
    assert limiter.penalise("osm_overpass") == 30.0
    assert limiter.penalise("osm_overpass") == 60.0
    limiter.acquire("osm_overpass", "background")
    assert sum(slept) >= 60.0
    limiter.succeeded("osm_overpass")


def test_priority_file_lists_india_first_then_precedent_cities() -> None:
    """Reference cities with official open data come first (owner, 2026-09-18), then India
    (Mumbai first: DCPR 2034 is the first code pack), then the precedent cities."""
    priority = load_priority_file()
    names = [a.name for a in priority.areas]
    reference = [a for a in priority.areas if "reference" in a.tags]
    assert reference and priority.areas[: len(reference)] == reference
    assert all(a.priority > 100 for a in reference)
    india = [a for a in priority.areas if "reference" not in a.tags]
    assert india[0].name.startswith("Mumbai")
    assert any(n.startswith("Pune") for n in names) and any(
        n.startswith("Ahmedabad") for n in names
    )
    assert len(names) >= 5 + 6 + 5 + 31 - 3  # three precedents duplicate seeded Indian areas
    assert abs(sum(priority.regions.values()) - 1.0) < 1e-6
    for area in priority.areas:
        width = area.bbox[2] - area.bbox[0]
        assert 0 < width <= 0.006, area.name  # small tiles (about 500 m)
        assert area.region in priority.regions, area.name
    first_precedent = next(i for i, a in enumerate(priority.areas) if "precedent" in a.tags)
    assert all(
        a.priority >= priority.areas[first_precedent].priority
        for a in priority.areas[:first_precedent]
    )
