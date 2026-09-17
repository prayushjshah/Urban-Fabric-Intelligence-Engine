"""Long-running work (T022): Temporal bootstrap with an in-process fallback.

Production runs workflows on Temporal (``temporalio``, optional extra). Development, tests and
mocks use :class:`LocalJobRunner`, which runs async job functions as asyncio tasks in the same
process and reports progress in the public-API ``Job`` shape::

    {id, kind, status: queued|running|succeeded|failed|cancelled,
     progress: {stage, of, label}, result_ids: [...]}

:func:`get_job_runner` picks the local runner whenever mocks are enabled, ``temporalio`` is not
installed or ``TEMPORAL_ADDRESS`` is unset/unreachable. The Temporal path is intentionally thin:
it connects a client and builds workers; workflow definitions live in each service.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from pingala_schema import new_id

from pingala_common.errors import PingalaError, not_found

if TYPE_CHECKING:
    from pingala_common.config import Settings

log = logging.getLogger("pingala.workflows")

JobKind = Literal["generation", "regeneration", "export", "fingerprint", "ingest", "perception"]
JobState = Literal["queued", "running", "succeeded", "failed", "cancelled"]
TERMINAL_STATES: frozenset[str] = frozenset({"succeeded", "failed", "cancelled"})


@dataclass(slots=True)
class Job:
    id: str
    kind: str
    status: JobState = "queued"
    stage: int = 0
    of: int = 1
    label: str = "Waiting to start"
    result_ids: list[str] = field(default_factory=list)
    error: PingalaError | None = None

    @property
    def done(self) -> bool:
        return self.status in TERMINAL_STATES

    def to_api(self) -> dict[str, Any]:
        """Public-API ``Job`` object (``components.schemas.Job``)."""
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "progress": {"stage": self.stage, "of": self.of, "label": self.label},
            "result_ids": list(self.result_ids),
        }


class Progress:
    """Handle given to job functions to report stage progress and results."""

    def __init__(self, job: Job) -> None:
        self._job = job

    @property
    def job_id(self) -> str:
        return self._job.id

    def stage(self, number: int, label: str) -> None:
        self._job.stage = number
        self._job.label = label

    def add_result(self, result_id: str) -> None:
        self._job.result_ids.append(result_id)


JobFn = Callable[[Progress], Awaitable[None]]


class LocalJobRunner:
    """In-process job runner. Jobs survive only as long as the process (dev/tests/mocks)."""

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def submit(
        self, kind: str, fn: JobFn, *, stages: int = 1, job_id: str | None = None
    ) -> Job:
        job = Job(id=job_id or new_id(), kind=kind, of=stages)
        self._jobs[job.id] = job
        self._tasks[job.id] = asyncio.get_running_loop().create_task(self._run(job, fn))
        return job

    async def _run(self, job: Job, fn: JobFn) -> None:
        job.status = "running"
        try:
            await fn(Progress(job))
        except asyncio.CancelledError:
            job.status = "cancelled"
            job.label = "Cancelled"
            raise
        except PingalaError as exc:
            job.status, job.error, job.label = "failed", exc, exc.message
        except Exception:
            log.exception("Job %s (%s) failed", job.id, job.kind)
            job.status = "failed"
            job.error = PingalaError(
                "GENERATION_FAILED" if job.kind in ("generation", "regeneration") else "INTERNAL",
                "This job stopped unexpectedly. Try again; if it keeps failing, contact support.",
                retryable=True,
            )
            job.label = job.error.message
        else:
            job.status = "succeeded"
            job.stage = job.of
        finally:
            self._tasks.pop(job.id, None)

    def get(self, job_id: str) -> Job:
        try:
            return self._jobs[job_id]
        except KeyError:
            raise not_found("job") from None

    def find(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        task = self._tasks.get(job_id)
        if task is not None:
            task.cancel()
        return job

    async def wait(self, job_id: str, timeout_s: float = 10.0) -> Job:
        """Wait for a job to finish (tests and synchronous callers)."""
        job = self.get(job_id)
        task = self._tasks.get(job_id)
        if task is not None:
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout_s)
            except TimeoutError as exc:
                raise PingalaError(
                    "TIMEOUT", "This is taking longer than expected. Check back shortly."
                ) from exc
            except asyncio.CancelledError:
                pass
        return job


# ---------------------------------------------------------------------------------------------
# Temporal bootstrap (optional)


def temporal_available() -> bool:
    try:
        import temporalio  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return False
    return True


async def connect_temporal(settings: Settings, timeout_s: float = 3.0) -> Any | None:
    """Connect a Temporal client, or return ``None`` if unavailable (never raises)."""
    if not settings.temporal_address or not temporal_available():
        return None
    from temporalio.client import Client  # type: ignore[import-not-found]

    try:
        return await asyncio.wait_for(
            Client.connect(settings.temporal_address, namespace=settings.temporal_namespace),
            timeout_s,
        )
    except Exception as exc:  # unreachable server, DNS, TLS ...
        log.warning("Temporal at %s unreachable: %s", settings.temporal_address, exc)
        return None


def create_worker(
    client: Any,
    task_queue: str,
    workflows: Sequence[type[Any]],
    activities: Sequence[Callable[..., Any]],
) -> Any:
    """Build a Temporal worker for a service's workflows and activities."""
    from temporalio.worker import Worker  # type: ignore[import-not-found]

    return Worker(client, task_queue=task_queue, workflows=workflows, activities=activities)


@dataclass(slots=True)
class RunnerChoice:
    runner: LocalJobRunner
    temporal_client: Any | None
    reason: str


async def get_job_runner(settings: Settings) -> RunnerChoice:
    """Decide how jobs run. The local runner is always available as the executor in Gate 0;
    ``temporal_client`` is returned when a server is reachable so services can start workers."""
    if settings.mocked_modules:
        return RunnerChoice(LocalJobRunner(), None, "mocks enabled: jobs run in-process")
    client = await connect_temporal(settings)
    if client is None:
        return RunnerChoice(
            LocalJobRunner(), None, "Temporal not configured or unreachable: jobs run in-process"
        )
    return RunnerChoice(LocalJobRunner(), client, "Temporal connected")
