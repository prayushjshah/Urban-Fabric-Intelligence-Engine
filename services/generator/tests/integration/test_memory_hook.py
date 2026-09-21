"""Design-memory priors (``PINGALA_DESIGN_MEMORY``): off by default, additive when on."""

from __future__ import annotations

from typing import Any

from pingala_common.config import Settings
from pingala_generator.memory_hook import design_memory_priors
from pingala_generator.optimiser import CENTRE, Optimiser, active_genes
from pingala_schema.factories import design_intent, site_context


def _gs01() -> tuple[dict[str, Any], dict[str, Any]]:
    return design_intent("GS-01", "confirmed"), site_context("GS-01")


def _provider(calls: list[dict[str, Any]]) -> Any:
    def provide(intent: Any, site: Any, *, memory_dir: Any, limit: int) -> list[dict[str, float]]:
        calls.append({"memory_dir": memory_dir, "limit": limit})
        genes = [g.name for g in active_genes(intent)]
        return [{g: 0.9 for g in genes}, {g: 0.1 for g in genes}, {g: 0.7 for g in genes}]

    return provide


def test_off_by_default_never_asks_the_memory() -> None:
    intent, site = _gs01()
    calls: list[dict[str, Any]] = []
    settings = Settings(_env_file=None)
    assert settings.pingala_design_memory == "off"
    assert design_memory_priors(intent, site, 8, settings, _provider(calls)) == []
    assert calls == []


def test_on_returns_the_memory_genomes_capped_by_n(tmp_path: Any) -> None:
    intent, site = _gs01()
    calls: list[dict[str, Any]] = []
    settings = Settings(
        _env_file=None, pingala_design_memory="on", pingala_design_memory_dir=tmp_path
    )
    priors = design_memory_priors(intent, site, 3, settings, _provider(calls))
    assert len(priors) == 2  # n - 1: the intent as briefed always comes first
    assert calls == [{"memory_dir": tmp_path, "limit": 2}]


def test_on_without_a_memory_or_on_failure_gives_no_priors(tmp_path: Any) -> None:
    intent, site = _gs01()
    settings = Settings(
        _env_file=None, pingala_design_memory="on", pingala_design_memory_dir=tmp_path
    )

    def broken(*_: Any, **__: Any) -> list[dict[str, float]]:
        raise OSError("no memory yet")

    assert design_memory_priors(intent, site, 8, settings, broken) == []


def test_setting_accepts_true_false_words() -> None:
    assert Settings(_env_file=None, pingala_design_memory="true").pingala_design_memory == "on"
    assert Settings(_env_file=None, pingala_design_memory="0").pingala_design_memory == "off"


def test_optimiser_without_priors_explores_exactly_as_before() -> None:
    intent, site = _gs01()
    a = Optimiser(intent, site, 6, 11).explore()
    b = Optimiser(intent, site, 6, 11, priors=[]).explore()
    assert [c.genome for c in a] == [c.genome for c in b]
    assert [c.seed for c in a] == [c.seed for c in b]


def test_optimiser_explores_priors_right_after_the_intent_as_briefed() -> None:
    intent, site = _gs01()
    genes = [g.name for g in active_genes(intent)]
    prior = {g: 0.8 for g in genes}
    plain = Optimiser(intent, site, 6, 11).explore()
    seeded = Optimiser(intent, site, 6, 11, priors=[prior]).explore()
    assert len(seeded) == len(plain) == 6
    assert seeded[0].genome == {g: CENTRE for g in genes}
    assert seeded[1].genome == prior
    # the remaining slots keep the same Latin-hypercube points, in order
    assert [c.genome for c in seeded[2:]] == [c.genome for c in plain[1:5]]
    assert all(c.origin == "explore" for c in seeded)


def test_prior_values_are_clipped_to_the_unit_range() -> None:
    intent, site = _gs01()
    genes = [g.name for g in active_genes(intent)]
    seeded = Optimiser(intent, site, 4, 3, priors=[{g: 1.7 for g in genes}]).explore()
    assert all(v == 1.0 for v in seeded[1].genome.values())
