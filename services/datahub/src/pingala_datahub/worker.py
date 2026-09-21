"""Always-on collection worker (T051, T052; FR-010, FR-013, FR-015; SC-008).

- **Lanes and preemption.** On-demand requests always run first. A background request checks
  between cells whether on-demand work is waiting or running and, if so, gives way: its progress is
  saved, it goes back to ``queued`` and resumes later where it stopped. On-demand work therefore
  waits at most for one cell of one stage (seconds), well inside the 30 s target.
- **Politeness.** One token bucket per source (``Settings.rate_*_per_min`` via the source register)
  paces requests for every lane; on-demand requests never wait for a token but use one, so
  background work slows down behind them. A busy source (429/5xx, timeouts) puts the source in
  exponential cool-down; background requests hit by it are deferred (``not_before``) instead of
  failing, up to :data:`MAX_ATTEMPTS` times.
- **Pause and resume.** The background lane (``hub_state`` row ``lane:background``) and single
  areas (``Area.meta.paused``) can be paused; paused work is skipped, never lost.
- **Restarts.** Requests left ``running`` with a stale heartbeat go back to ``queued``; every stage
  keeps ``cells_done`` and datasets are reused by (cell, layer, source, version), so nothing is
  collected twice.
- **Regional quotas.** Background requests of equal priority are taken from the region furthest
  below its quota share (``services/datahub/queue/priority-areas.yaml``).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select, update

from pingala_datahub.cells import cells_for_bbox
from pingala_datahub.models import LANES, Area, CollectionRequest, HubState, utcnow

log = logging.getLogger("pingala.datahub.worker")

MAX_ATTEMPTS = 5
#: Longest a background-only worker waits for another process's on-demand work before retrying.
ON_DEMAND_WAIT_MAX_S = 600.0
STALE_HEARTBEAT_S = 120.0
PRIORITY_FILE = Path(__file__).resolve().parents[2] / "queue" / "priority-areas.yaml"
ACTIVE = ("queued", "running")


# ---------------------------------------------------------------------------------------------
# Rate limiting and backoff


@dataclass
class _Bucket:
    rate_per_s: float
    capacity: float
    tokens: float
    updated: float
    failures: int = 0
    cooldown_until: float = 0.0


class RateLimiter:
    """Per-source token buckets with exponential cool-down after failures (thread-safe)."""

    def __init__(
        self,
        rates_per_min: dict[str, float] | None = None,
        *,
        default_per_min: float = 10.0,
        base_backoff_s: float = 30.0,
        max_backoff_s: float = 900.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.rates = dict(rates_per_min or {})
        self.default_per_min = default_per_min
        self.base_backoff_s = base_backoff_s
        self.max_backoff_s = max_backoff_s
        self.clock = clock
        self.sleep = sleep
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()
        self.waited_s: dict[str, float] = {}

    @classmethod
    def from_settings(cls, settings: Any, register: Any) -> RateLimiter:
        rates = {}
        for source_id, entry in register.entries.items():
            value = getattr(settings, entry.rate_limit_setting, None)
            if value:
                rates[source_id] = float(value)
        return cls(rates, default_per_min=float(getattr(settings, "rate_default_per_min", 10.0)))

    def _bucket(self, source_id: str) -> _Bucket:
        bucket = self._buckets.get(source_id)
        if bucket is None:
            per_min = self.rates.get(source_id, self.default_per_min)
            rate = max(per_min, 0.001) / 60.0
            capacity = max(1.0, per_min / 10.0)
            bucket = self._buckets[source_id] = _Bucket(rate, capacity, capacity, self.clock())
        now = self.clock()
        bucket.tokens = min(
            bucket.capacity, bucket.tokens + (now - bucket.updated) * bucket.rate_per_s
        )
        bucket.updated = now
        return bucket

    def acquire(self, source_id: str, lane: str = "background") -> None:
        """Take one request token. On-demand never waits; background waits for a token and for
        any cool-down after failures."""
        while True:
            with self._lock:
                bucket = self._bucket(source_id)
                if lane == "on_demand":
                    bucket.tokens -= 1.0
                    return
                wait = max(0.0, bucket.cooldown_until - self.clock())
                if wait <= 0 and bucket.tokens >= 1.0:
                    bucket.tokens -= 1.0
                    return
                if wait <= 0:
                    wait = (1.0 - bucket.tokens) / bucket.rate_per_s
            self.waited_s[source_id] = self.waited_s.get(source_id, 0.0) + wait
            self.sleep(min(wait, 5.0))

    def penalise(self, source_id: str) -> float:
        """A request failed because the source is busy: back off exponentially. Returns seconds."""
        with self._lock:
            bucket = self._bucket(source_id)
            bucket.failures += 1
            delay = min(self.base_backoff_s * 2 ** (bucket.failures - 1), self.max_backoff_s)
            bucket.cooldown_until = max(bucket.cooldown_until, self.clock() + delay)
            return delay

    def succeeded(self, source_id: str) -> None:
        with self._lock:
            bucket = self._bucket(source_id)
            bucket.failures = 0

    def cooldown_s(self, source_id: str) -> float:
        with self._lock:
            return max(0.0, self._bucket(source_id).cooldown_until - self.clock())


# ---------------------------------------------------------------------------------------------
# Priority file and regional quotas


@dataclass(frozen=True)
class PriorityArea:
    name: str
    bbox: tuple[float, float, float, float]
    priority: int
    region: str
    tags: tuple[str, ...] = ()


@dataclass
class PriorityFile:
    regions: dict[str, float]
    areas: list[PriorityArea] = field(default_factory=list)


def load_priority_file(path: Path = PRIORITY_FILE) -> PriorityFile:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    regions = {
        str(k): float((v or {}).get("quota", 0)) for k, v in (data.get("regions") or {}).items()
    }
    areas = []
    for row in data.get("areas") or []:
        bbox = row.get("bbox")
        if bbox is None and row.get("center"):
            lon, lat = row["center"]
            half = float(row.get("half_size_deg", 0.0025))
            bbox = [lon - half, lat - half, lon + half, lat + half]
        areas.append(
            PriorityArea(
                name=str(row["name"]),
                bbox=tuple(round(float(v), 6) for v in bbox),  # type: ignore[arg-type]
                priority=int(row.get("priority", 0)),
                region=str(row.get("region", "unassigned")),
                tags=tuple(row.get("tags") or ()),
            )
        )
    return PriorityFile(regions, areas)


def seed_queue(
    queue: Any, org_id: str, priority: PriorityFile, *, limit: int | None = None
) -> list[dict[str, Any]]:
    """Queue the priority areas (idempotent by cells). Returns ``[{area_id, name, created}]``."""
    out = []
    for area in priority.areas[: limit if limit is not None else None]:
        cells = [c.key for c in cells_for_bbox(*area.bbox)]
        request, created = queue.submit(
            cells=cells,
            lane="background",
            org_id=org_id,
            name=area.name,
            priority=area.priority,
            meta={"bbox": list(area.bbox), "region": area.region, "tags": list(area.tags)},
        )
        out.append(
            {
                "area_id": request.area_id,
                "collection_id": request.id,
                "name": area.name,
                "created": created,
            }
        )
    return out


def region_coverage(session: Any, org_id: str | None, quotas: dict[str, float]) -> list[dict]:
    """Background areas per region against quota shares (collected = a finished request)."""
    query = select(Area).where(Area.origin == "background")
    if org_id is not None:
        query = query.where(Area.org_id == org_id)
    areas = list(session.execute(query).scalars())
    finished = {
        area_id
        for (area_id,) in session.execute(
            select(CollectionRequest.area_id).where(
                CollectionRequest.status.in_(("complete", "partial"))
            )
        ).all()
    }
    regions = sorted({*quotas, *((a.meta or {}).get("region", "unassigned") for a in areas)})
    total_collected = sum(1 for a in areas if a.id in finished) or 0
    out = []
    for region in regions:
        mine = [a for a in areas if (a.meta or {}).get("region", "unassigned") == region]
        collected = sum(1 for a in mine if a.id in finished)
        share = collected / total_collected if total_collected else 0.0
        quota = quotas.get(region, 0.0)
        out.append(
            {
                "region": region,
                "quota_share": quota,
                "areas": len(mine),
                "collected": collected,
                "collected_share": round(share, 3),
                "below_quota": share < quota,
            }
        )
    return out


# ---------------------------------------------------------------------------------------------
# Worker


def lane_state_key(lane: str) -> str:
    return f"lane:{lane}"


def is_lane_paused(session: Any, lane: str) -> bool:
    row = session.get(HubState, lane_state_key(lane))
    return bool(row and (row.value or {}).get("paused"))


def set_lane_paused(
    session: Any, lane: str, paused: bool, *, actor_id: str, reason: str = ""
) -> dict:
    from pingala_datahub import audit

    if lane not in LANES:
        raise ValueError(f"unknown lane {lane!r}")
    row = session.get(HubState, lane_state_key(lane))
    before = bool(row and (row.value or {}).get("paused"))
    value = {"paused": paused, "by": actor_id, "reason": reason, "at": utcnow().isoformat()}
    if row is None:
        session.add(HubState(key=lane_state_key(lane), value=value, updated_at=utcnow()))
    else:
        row.value = value
        row.updated_at = utcnow()
    if before != paused:
        audit.record(
            session,
            actor_id=actor_id,
            action="setting_change",
            entity="queue",
            entity_id=f"lane:{lane}",
            before={"paused": before},
            after={"paused": paused},
            reason=reason or None,
        )
    session.flush()
    return {"lane": lane, **value}


@dataclass
class RunRecord:
    request_id: str
    lane: str
    name: str
    status: str
    started_at: datetime
    finished_at: datetime
    waited_s: float

    @property
    def seconds(self) -> float:
        return (self.finished_at - self.started_at).total_seconds()

    def to_json(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "lane": self.lane,
            "name": self.name,
            "status": self.status,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat(),
            "seconds": round(self.seconds, 2),
            "queued_for_s": round(self.waited_s, 2),
        }


class Worker:
    """Drains the queue: ``run_one(lane)`` for the app's lane workers, ``run(...)`` for the CLI."""

    def __init__(
        self,
        queue: Any,  # CollectionQueue
        *,
        quotas: dict[str, float] | None = None,
        max_attempts: int = MAX_ATTEMPTS,
        now: Callable[[], datetime] = utcnow,
        stale_after_s: float = STALE_HEARTBEAT_S,
    ) -> None:
        self.stale_after_s = stale_after_s
        self.queue = queue
        self.db = queue.db
        self.quotas = quotas if quotas is not None else _default_quotas()
        self.max_attempts = max_attempts
        self.now = now
        #: Requests this process is running right now (never resumed from under it).
        self.running_ids: set[str] = set()
        #: Called with each finished ``RunRecord`` (derived datasets, e.g. the typology dataset);
        #: errors are logged and never affect the collection.
        self.on_collected: Callable[[RunRecord], None] | None = None

    # -- picking -----------------------------------------------------------------------------

    def candidates(self, lane: str) -> list[tuple[CollectionRequest, Area]]:
        with self.db.session() as s:
            if lane == "background" and is_lane_paused(s, lane):
                return []
            rows = s.execute(
                select(CollectionRequest, Area)
                .join(Area, Area.id == CollectionRequest.area_id)
                .where(CollectionRequest.lane == lane, CollectionRequest.status == "queued")
            ).all()
            now = self.now()
            out = []
            for request, area in rows:
                if (area.meta or {}).get("paused"):
                    continue
                not_before = request.not_before
                if not_before is not None and _aware(not_before) > now:
                    continue
                out.append((request, area))
            if lane == "background" and out:
                deficits = {
                    r["region"]: r["quota_share"] - r["collected_share"]
                    for r in region_coverage(s, None, self.quotas)
                }
                out.sort(
                    key=lambda ra: (
                        -ra[0].priority,
                        -deficits.get((ra[1].meta or {}).get("region", "unassigned"), 0.0),
                        ra[0].requested_at,
                        ra[0].id,
                    )
                )
            else:
                out.sort(key=lambda ra: (-ra[0].priority, ra[0].requested_at, ra[0].id))
            return out

    def pick(self, lane: str) -> str | None:
        found = self.candidates(lane)
        return found[0][0].id if found else None

    def claim(self, request_id: str) -> bool:
        """Atomically take a queued request (two workers never run the same one)."""
        with self.db.session() as s:
            result = s.execute(
                update(CollectionRequest)
                .where(CollectionRequest.id == request_id, CollectionRequest.status == "queued")
                .values(status="running", heartbeat_at=utcnow())
            )
            return bool(result.rowcount)

    def on_demand_waiting(self) -> bool:
        with self.db.session() as s:
            row = s.execute(
                select(CollectionRequest.id)
                .where(CollectionRequest.lane == "on_demand", CollectionRequest.status.in_(ACTIVE))
                .limit(1)
            ).first()
            return row is not None

    def _wait_for_on_demand(self, stop: threading.Event | None, poll_s: float) -> None:
        deadline = time.monotonic() + ON_DEMAND_WAIT_MAX_S
        while self.on_demand_waiting() and time.monotonic() < deadline:
            if stop is not None and stop.wait(max(poll_s, 0.05)):
                return
            if stop is None:
                time.sleep(max(poll_s, 0.05))

    # -- running -----------------------------------------------------------------------------

    def run_one(self, lane: str) -> RunRecord | None:
        for request_id in [r.id for r, _ in self.candidates(lane)][:5]:
            if not self.claim(request_id):
                continue
            return self._run(request_id, lane)
        return None

    def _run(self, request_id: str, lane: str) -> RunRecord:
        with self.db.session() as s:
            request = s.get(CollectionRequest, request_id)
            assert request is not None
            area = s.get(Area, request.area_id)
            name = area.name if area else request_id
            waited = (utcnow() - _aware(request.requested_at)).total_seconds()
        started = utcnow()
        should_yield = self.on_demand_waiting if lane == "background" else None
        self.running_ids.add(request_id)
        try:
            status = self.queue.collector.run(request_id, should_yield=should_yield)
        except Exception:
            log.exception("Collection %s failed", request_id)
            self.queue._mark_failed(request_id)
            status = "failed"
        finally:
            self.running_ids.discard(request_id)
        if lane == "background" and status in ("partial", "failed"):
            status = self.defer_if_busy(request_id) or status
        record = RunRecord(request_id, lane, name, status, started, utcnow(), max(waited, 0.0))
        if self.on_collected is not None and status in ("complete", "partial"):
            try:
                self.on_collected(record)
            except Exception:
                log.exception("on_collected hook failed for %s", request_id)
        return record

    def defer_if_busy(self, request_id: str) -> str | None:
        """Background request hit a busy source: queue the failed stages again later."""
        limiter = self.queue.collector.limiter
        with self.db.session() as s:
            request = s.get(CollectionRequest, request_id)
            if request is None or request.attempts + 1 >= self.max_attempts:
                return None
            entries = [dict(e) for e in request.stages]
            retry = [
                e
                for e in entries
                if e.get("retryable") and (e["status"] == "failed" or e.get("cells_failed"))
            ]
            if not retry:
                return None
            delays = [60.0 * 2**request.attempts]
            for entry in retry:
                entry.update(
                    status="queued",
                    finished_at=None,
                    cells_failed=[],
                    message="The source was busy; trying again later.",
                )
                if limiter is not None:
                    delays.append(limiter.cooldown_s(entry["source_id"]))
            request.stages = entries
            request.status = "queued"
            request.finished_at = None
            request.attempts = request.attempts + 1
            request.not_before = utcnow() + timedelta(seconds=min(max(delays), 1800.0))
            return "deferred"

    def run(
        self,
        lanes: Sequence[str] = LANES,
        *,
        max_areas: int | None = None,
        stop: threading.Event | None = None,
        idle_exit: bool = True,
        poll_s: float = 1.0,
        on_record: Callable[[RunRecord], None] | None = None,
    ) -> list[RunRecord]:
        """Run until idle (or ``stop``), always taking on-demand work first."""
        self.queue.resume_incomplete(self.stale_after_s)
        records: list[RunRecord] = []
        finished = 0
        while not (stop and stop.is_set()):
            ran = None
            for lane in _ordered(lanes):
                ran = self.run_one(lane)
                if ran is not None:
                    break
            if ran is None:
                if idle_exit:
                    break
                time.sleep(poll_s)
                continue
            records.append(ran)
            if on_record:
                on_record(ran)
            if ran.status not in ("preempted", "deferred"):
                finished += 1
            elif ran.status == "preempted" and "on_demand" not in lanes:
                # The on-demand work we gave way to runs in another process (e.g. the preview
                # gateway): wait instead of re-claiming and yielding again in a tight loop.
                self._wait_for_on_demand(stop, poll_s)
            if max_areas is not None and finished >= max_areas:
                break
        return records


def _ordered(lanes: Iterable[str]) -> list[str]:
    wanted = set(lanes)
    return [lane for lane in ("on_demand", "background") if lane in wanted]


def _aware(value: datetime) -> datetime:
    from datetime import UTC

    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _default_quotas() -> dict[str, float]:
    try:
        return load_priority_file().regions
    except (OSError, ValueError, yaml.YAMLError):
        return {}
