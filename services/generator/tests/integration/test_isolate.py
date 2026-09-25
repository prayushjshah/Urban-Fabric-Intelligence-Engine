"""Isolated kernel runs: a crash in the kernel must not take the API down.

What is proved here:

1. isolated runs are byte-identical per seed (determinism survives the process boundary), and
   stage progress still reaches the job;
2. a child that dies mid-run is replaced and **the same seed is run again**;
3. a seed that dies twice fails with a message that says so, and never hangs;
4. an error inside the kernel arrives as its own ``PingalaError``, not as a crash;
5. a worker that stops answering is stopped rather than left hanging;
6. the health status counts the crashes and retries honestly.

The crash is injected with ``PINGALA_KERNEL_FAULT`` (``isolate.FAULT_ENV``), which runs the real
worker loop and makes it exit the way the owner's machine exits. The kernel itself is never made
to crash.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pingala_kernel
import pytest
from pingala_common.config import reset_settings
from pingala_common.errors import PingalaError
from pingala_generator import isolate
from pingala_schema import factories as f


@pytest.fixture
def intent() -> dict[str, Any]:
    return f.design_intent("GS-01", "confirmed")


@pytest.fixture
def site() -> dict[str, Any]:
    return f.site_context("GS-01")


@pytest.fixture(autouse=True)
def _fresh_pool() -> Any:
    isolate.reset_pool()
    isolate._STATS.runs = isolate._STATS.crashes = isolate._STATS.retries = 0
    isolate._STATS.spawned = 0
    isolate._STATS.last_crash = None
    yield
    isolate.reset_pool()


def _canonical(variant: dict[str, Any]) -> str:
    return json.dumps(variant, sort_keys=True, separators=(",", ":"))


def test_isolated_runs_are_byte_identical_per_seed(
    intent: dict[str, Any], site: dict[str, Any]
) -> None:
    """Determinism per seed survives the process boundary, and stage progress still arrives.

    The reference run is a second isolated run, not an in-process one: on this machine an
    in-process kernel run can take the test process down with it, which is the whole reason this
    module exists.
    """
    stages: list[tuple[int, str]] = []
    first = isolate.generate_isolated(
        copy.deepcopy(intent), copy.deepcopy(site), 42, lambda n, label: stages.append((n, label))
    )
    second = isolate.generate_isolated(copy.deepcopy(intent), copy.deepcopy(site), 42)
    assert first["content_hash"] == second["content_hash"]
    assert _canonical(first) == _canonical(second)
    other = isolate.generate_isolated(copy.deepcopy(intent), copy.deepcopy(site), 43)
    assert other["content_hash"] != first["content_hash"]
    # progress still reaches the job: the stages arrive in order, with their plain labels
    assert [n for n, _ in stages] == sorted(n for n, _ in stages)
    assert "Laying out streets" in [label for _, label in stages]
    assert isolate.status()["runs"] == 3


def test_the_worker_is_reused_between_designs(
    intent: dict[str, Any], site: dict[str, Any]
) -> None:
    """The process cost is paid once, not per design: a demo has to stay fast.

    A worker is started when there is no idle one and when one has died. This machine really does
    fault at random, so the count is checked against the crashes actually seen, not against 1.
    """
    isolate.generate_isolated(intent, site, 1)
    isolate.generate_isolated(intent, site, 2)
    status = isolate.status()
    assert status["workers_started"] == 1 + status["worker_crashes"]


def test_inprocess_mode_runs_the_kernel_here(
    intent: dict[str, Any], site: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """``GENERATION_ISOLATION=inprocess`` keeps the old behaviour for hosts without child
    processes: the kernel is called in this thread and no worker is started."""
    monkeypatch.setenv("GENERATION_ISOLATION", "inprocess")
    reset_settings()
    seen: list[Any] = []

    def fake_generate(i: Any, s: Any, seed: int, on_stage: Any = None, options: Any = None) -> Any:
        seen.append((i["id"], s["id"], seed))
        return {"id": "v", "content_hash": "sha256:stub"}

    monkeypatch.setattr(pingala_kernel, "generate", fake_generate)
    try:
        assert not isolate.isolated()
        assert isolate.generate_isolated(intent, site, 7)["content_hash"] == "sha256:stub"
        assert seen == [(intent["id"], site["id"], 7)]
        assert isolate.status()["workers_started"] == 0
    finally:
        monkeypatch.delenv("GENERATION_ISOLATION", raising=False)
        reset_settings()


# --------------------------------------------------------------------------------------------
# A dying child


def test_a_dying_child_is_replaced_and_the_same_seed_is_run_again(
    intent: dict[str, Any],
    site: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marker = tmp_path / "crashed-once"
    monkeypatch.setenv(isolate.FAULT_ENV, "crash_once")
    monkeypatch.setenv(isolate.MARKER_ENV, str(marker))
    labels: list[str] = []

    variant = isolate.generate_isolated(intent, site, 42, lambda _n, label: labels.append(label))

    # The retry ran the same seed, so the design is the one that seed always gives.
    again = isolate.generate_isolated(copy.deepcopy(intent), copy.deepcopy(site), 42)
    assert variant["content_hash"] == again["content_hash"]
    assert marker.exists(), "the first child really did die"
    # Lower bounds: this machine can fault on its own during the same test, which is the fault the
    # isolation exists for. What matters is that a crash was seen, retried and recovered from.
    status = isolate.status()
    assert status["worker_crashes"] >= 1
    assert status["retries_after_crash"] >= 1
    assert status["workers_started"] >= 2, "the dead child is replaced, never reused"
    assert "access violation" in (status["last_crash"] or "")
    assert isolate.CRASH_LABEL in labels, "the designer is told we are trying again"


def test_two_deaths_on_the_same_seed_report_honestly(
    intent: dict[str, Any], site: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(isolate.FAULT_ENV, "crash")
    with pytest.raises(PingalaError) as raised:
        isolate.generate_isolated(intent, site, 42)
    assert raised.value.code == "GENERATION_FAILED"
    assert raised.value.message == isolate.NOTHING_TO_SHOW
    assert "the same seed was run twice" in (raised.value.detail or "")
    assert isolate.status()["worker_crashes"] == 2


def test_a_worker_that_stops_answering_is_stopped_rather_than_left_hanging(
    intent: dict[str, Any], site: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(isolate.FAULT_ENV, "hang")
    with pytest.raises(PingalaError) as raised:
        isolate.pool().call(isolate.GENERATE, intent, site, 42, timeout_s=2.0)
    assert raised.value.code == "TIMEOUT"


def test_an_error_in_the_kernel_is_relayed_not_treated_as_a_crash(site: dict[str, Any]) -> None:
    """An exception in the child comes back as an error, with the exception named in ``detail``.
    Nothing is counted as a crash, and the worker keeps working."""
    with pytest.raises(PingalaError) as raised:
        isolate.generate_isolated({"id": "not an intent"}, site, 42)
    assert raised.value.code == "GENERATION_FAILED"
    assert "Error" in (raised.value.detail or ""), raised.value.detail
    status = isolate.status()
    assert status["worker_crashes"] == 0
    assert status["retries_after_crash"] == 0


def test_fault_injection_is_refused_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(isolate.FAULT_ENV, "crash")
    monkeypatch.setenv("PINGALA_ENV", "production")
    assert isolate._fault() == ""
