"""Collection queue (T018): two lanes, priorities, idempotent submission, resumable runs.

- ``on_demand`` (a designer's site plus its context band) always runs first: it has its own lane
  worker, so it never waits behind background work (SC-008). Sources still serialise their own
  requests (Overpass allows one at a time), so on-demand waits at most for one source request.
- ``background`` requests are picked by priority (highest first), then age.
- Submitting the same cells again while a request is queued or running returns that request.
- Each lane worker runs requests one at a time through :class:`~pingala_datahub.collect.Collector`
  in a worker thread; progress is persisted, so a restart resumes via :meth:`resume_incomplete`.

Dev and preview run the lane workers on :class:`pingala_common.workflows.LocalJobRunner`;
production runs the same ``Collector.run`` as a Temporal activity (research D4).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import Any

from pingala_common.workflows import LocalJobRunner, Progress
from sqlalchemy import select

from pingala_datahub.collect import Collector
from pingala_datahub.db import Database
from pingala_datahub.models import LANES, Area, CollectionRequest, utcnow
from pingala_datahub.plan import FAST_PLAN, HEAVY_PLAN, PlannedStage

log = logging.getLogger("pingala.datahub.queue")

ON_DEMAND_PRIORITY = 1000
ACTIVE = ("queued", "running")


class CollectionQueue:
    def __init__(
        self,
        db: Database,
        collector: Collector,
        runner: LocalJobRunner | None = None,
    ) -> None:
        self.db = db
        self.collector = collector
        self.runner = runner or LocalJobRunner()
        self._workers: dict[str, asyncio.Task[None] | Any] = {}
        self._resumed = False

    # -- submission --------------------------------------------------------------------------

    def submit(
        self,
        *,
        cells: Sequence[str],
        lane: str,
        org_id: str,
        name: str,
        requested_by: str | None = None,
        project_id: str | None = None,
        priority: int | None = None,
        meta: dict[str, Any] | None = None,
        plan: Sequence[PlannedStage] | None = None,
    ) -> tuple[CollectionRequest, bool]:
        """Create (or reuse) an area and a request. Returns ``(request, created)``."""
        if lane not in LANES:
            raise ValueError(f"unknown lane {lane!r}")
        cells = sorted(set(cells))
        stages = list(plan) if plan is not None else [*FAST_PLAN, *HEAVY_PLAN]
        with self.db.session() as s:
            area = self._find_area(s, org_id, cells, lane)
            if area is None:
                area = Area(
                    org_id=org_id,
                    name=name,
                    cells=cells,
                    origin=lane,
                    requested_by=requested_by,
                    project_ids=[project_id] if project_id else [],
                    priority=ON_DEMAND_PRIORITY if lane == "on_demand" else int(priority or 0),
                    meta=dict(meta or {}),
                )
                s.add(area)
                s.flush([area])
            elif project_id and project_id not in (area.project_ids or []):
                area.project_ids = [*(area.project_ids or []), project_id]
            active = s.execute(
                select(CollectionRequest).where(
                    CollectionRequest.area_id == area.id,
                    CollectionRequest.lane == lane,
                    CollectionRequest.status.in_(ACTIVE),
                )
            ).scalars().first()
            if active is not None:
                return active, False
            request = CollectionRequest(
                area_id=area.id,
                lane=lane,
                priority=ON_DEMAND_PRIORITY if lane == "on_demand" else int(priority or 0),
                status="queued",
                stages=[p.to_entry() for p in stages],
                requested_by=requested_by,
                project_id=project_id,
                requested_at=utcnow(),
            )
            s.add(request)
            s.flush([request])
            return request, True

    def _find_area(self, s: Any, org_id: str, cells: list[str], lane: str) -> Area | None:
        for area in s.execute(
            select(Area).where(Area.org_id == org_id, Area.origin == lane)
        ).scalars():
            if sorted(area.cells) == cells:
                return area  # type: ignore[no-any-return]
        return None

    # -- picking -----------------------------------------------------------------------------

    def next_request_id(self, lane: str) -> str | None:
        with self.db.session() as s:
            row = s.execute(
                select(CollectionRequest.id)
                .where(CollectionRequest.lane == lane, CollectionRequest.status.in_(ACTIVE))
                .order_by(
                    CollectionRequest.priority.desc(),
                    CollectionRequest.requested_at.asc(),
                    CollectionRequest.id.asc(),
                )
                .limit(1)
            ).first()
            return str(row[0]) if row else None

    def resume_incomplete(self) -> list[str]:
        """After a restart: running requests go back to queued (their stages keep progress)."""
        with self.db.session() as s:
            rows = list(
                s.execute(
                    select(CollectionRequest).where(CollectionRequest.status == "running")
                ).scalars()
            )
            for row in rows:
                row.status = "queued"
            ids = [r.id for r in rows]
        self._resumed = True
        return ids

    # -- workers -----------------------------------------------------------------------------

    def kick(self, lane: str | None = None) -> None:
        """Make sure a worker is draining ``lane`` (both lanes when None). Needs a running loop."""
        if not self._resumed:
            self.resume_incomplete()
        for name in [lane] if lane else list(LANES):
            job = self._workers.get(name)
            if job is not None and not job.done:
                continue
            self._workers[name] = self.runner.submit(
                "ingest", self._worker_fn(name), stages=1
            )

    def _worker_fn(self, lane: str) -> Any:
        async def work(progress: Progress) -> None:
            while True:
                request_id = self.next_request_id(lane)
                if request_id is None:
                    return
                progress.stage(0, f"Collecting local data ({lane.replace('_', '-')})")
                try:
                    await asyncio.to_thread(self.collector.run, request_id)
                except Exception:
                    log.exception("Collection %s failed", request_id)
                    self._mark_failed(request_id)

        return work

    def _mark_failed(self, request_id: str) -> None:
        with self.db.session() as s:
            row = s.get(CollectionRequest, request_id)
            if row is not None and row.status in ACTIVE:
                row.status = "failed"
                row.finished_at = utcnow()

    async def wait_idle(self, timeout_s: float = 30.0) -> None:
        """Wait until both lanes have nothing queued or running (tests, smoke runs)."""
        deadline = asyncio.get_running_loop().time() + timeout_s
        while True:
            busy = [j for j in self._workers.values() if j is not None and not j.done]
            if not busy and all(self.next_request_id(lane) is None for lane in LANES):
                return
            if asyncio.get_running_loop().time() > deadline:
                raise TimeoutError("collection queue did not become idle")
            if not busy:
                self.kick()
            await asyncio.sleep(0.05)
