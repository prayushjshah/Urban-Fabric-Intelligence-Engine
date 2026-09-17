"""T057 — kernel determinism (Constitution IV): same inputs + seed ⇒ byte-identical output."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pingala_kernel import generate

pytestmark = pytest.mark.determinism


def _canonical(variant: dict[str, Any]) -> str:
    return json.dumps(variant, sort_keys=True, separators=(",", ":"))


def test_same_seed_is_byte_identical(intent: dict[str, Any], site: dict[str, Any]) -> None:
    a = generate(intent, site, seed=42)
    b = generate(copy.deepcopy(intent), copy.deepcopy(site), seed=42)
    assert a["content_hash"] == b["content_hash"]
    assert _canonical(a) == _canonical(b)


def test_different_seeds_differ(intent: dict[str, Any], site: dict[str, Any]) -> None:
    hashes = {generate(intent, site, seed=s)["content_hash"] for s in (1, 2, 3)}
    assert len(hashes) == 3


def test_input_dict_order_does_not_matter(intent: dict[str, Any], site: dict[str, Any]) -> None:
    shuffled = json.loads(json.dumps(intent, sort_keys=True))
    reordered = dict(reversed(list(shuffled.items())))
    assert (
        generate(intent, site, seed=7)["content_hash"]
        == generate(reordered, site, seed=7)["content_hash"]
    )


def test_inputs_are_not_mutated(intent: dict[str, Any], site: dict[str, Any]) -> None:
    before = (_canonical(intent), _canonical(site))
    generate(intent, site, seed=5)
    assert (_canonical(intent), _canonical(site)) == before


@settings(
    max_examples=12, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(seed=st.integers(min_value=0, max_value=2**63 - 1))
def test_any_seed_reproducible(intent: dict[str, Any], site: dict[str, Any], seed: int) -> None:
    assert (
        generate(intent, site, seed=seed)["content_hash"]
        == generate(intent, site, seed=seed)["content_hash"]
    )


def test_performance_budget_12ha(intent: dict[str, Any], site: dict[str, Any]) -> None:
    """Guard against regressions: PRD gate is 25 ha < 90 s; chat edits need < 30 s end to end."""
    import time

    generate(intent, site, seed=1)  # warm caches
    start = time.perf_counter()
    generate(intent, site, seed=2)
    assert time.perf_counter() - start < 5.0
