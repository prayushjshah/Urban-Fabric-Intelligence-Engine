"""The search stack: the funnel, determinism per seed, and the promise that it keeps diversity.

No model is called here. The surrogate screen is exercised through a stub bundle, so the test
checks the stack's behaviour, not scikit-learn's.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, ClassVar

import numpy as np
import pytest
from pingala_generator import search
from pingala_generator.optimiser import Candidate
from pingala_generator.scoring import objectives
from pingala_schema.factories import design_intent, design_variant, site_context

BUDGET = search.Budget(
    candidates=600, to_kernel=24, to_full=24, finalists=6, offspring=6, generations=1
)


# ------------------------------------------------------------------------------------ the stubs


@dataclass
class StubPrediction:
    mean: Any
    lo: Any
    hi: Any
    sigma: Any


class StubBundle:
    """A bundle whose FSI prediction is a known function of the candidate's height feature."""

    kernel_version = "0.9.0"
    #: a held-out error table good enough to let the FSI band decide, and nothing else
    BASE_METRICS: ClassVar[dict[str, Any]] = {
        "false_rejection": {"false_rejection_rate": 0.01},
        "targets": {"fsi": {"mae": 0.05}, "daylight_proxy": {"mae": 0.40}},
    }

    def __init__(
        self,
        usable: bool = True,
        targets: list[str] | None = None,
        fsi_scale: float = 0.15,
    ) -> None:
        self._usable = usable
        self.fsi_scale = fsi_scale
        self._targets = targets if targets is not None else ["fsi", "daylight_proxy"]
        self.metrics = {
            **self.BASE_METRICS,
            "targets": {
                name: row
                for name, row in self.BASE_METRICS["targets"].items()
                if name in self._targets
            },
        }
        self.notes: dict[str, Any] = {}

    def usable(self, kernel_version: str | None = None) -> bool:
        return self._usable

    def usable_targets(self) -> list[str]:
        """As a real bundle does it: only outputs inside the threshold their metric needs."""
        from pingala_surrogate.targets import TARGET_BY_NAME

        return [
            name
            for name, row in (self.metrics.get("targets") or {}).items()
            if name in TARGET_BY_NAME and row["mae"] <= TARGET_BY_NAME[name].threshold
        ]

    def predict(
        self,
        x: Any,
        *,
        names: Any = None,
        intervals: Any = None,
    ) -> dict[str, Any]:
        from pingala_surrogate.features import FEATURE_NAMES

        height = np.asarray(x)[:, FEATURE_NAMES.index("p_massing_height_mean")]
        # scaled so a briefed height of ~15 m lands on the fixture's FSI ask of 2.3
        fsi = self.fsi_scale * np.nan_to_num(height, nan=12.0)
        daylight = np.clip(1.1 - np.nan_to_num(height, nan=12.0) / 80.0, 0.0, 1.0)
        open_share = np.full(fsi.shape, 0.2)
        out = {
            "fsi": StubPrediction(fsi, fsi - 0.05, fsi + 0.05, np.full(fsi.shape, 0.03)),
            "daylight_proxy": StubPrediction(
                daylight, daylight - 0.05, daylight + 0.05, np.full(fsi.shape, 0.03)
            ),
            "open_space_share": StubPrediction(
                open_share, open_share - 0.02, open_share + 0.02, np.full(fsi.shape, 0.01)
            ),
        }
        return out if names is None else {k: v for k, v in out.items() if k in set(names)}


def _variant_for(candidate: Candidate) -> dict[str, Any]:
    """A deterministic pseudo-kernel: the variant's metrics follow the candidate's genome."""
    variant = copy.deepcopy(design_variant())
    u = candidate.genome.get("height", 0.5)
    v = candidate.genome.get("open_space", 0.5)
    variant["id"] = f"variant:{candidate.index}:{candidate.seed}"
    variant["seed"] = candidate.seed
    variant["metrics"]["fsi_achieved"] = round(0.5 + 4.0 * u, 3)
    variant["metrics"]["open_space_ratio"] = round(0.05 + 0.5 * v, 3)
    bm = variant["metrics"]["block_metrics"]
    bm["intersections_per_km2"] = round(40 + 240 * v, 1)
    bm["mean_block_area_m2"] = round(1000 + 30_000 * u, 1)
    variant["scores"] = {
        "yield": round(min(1.0, u + 0.2), 3),
        "walkability": round(v, 3),
        "character_match": round(1 - abs(u - 0.5), 3),
        "daylight_proxy": round(1 - u * 0.6, 3),
        "overall": round(0.4 + 0.4 * u + 0.2 * v, 3),
    }
    variant["constraint_report"] = {"passed": True, "violations": []}
    return variant


def _score(candidate: Candidate, variant: dict[str, Any]) -> None:
    candidate.scored = {
        "scores": variant["scores"],
        "open_space_score": variant["metrics"]["open_space_ratio"],
        "passed": True,
        "violations": 0,
        "context_fit": None,
        "breathability": None,
        "ranking": None,
    }
    candidate.objectives = objectives(candidate.scored)


def _stack(**kwargs: Any) -> search.SearchStack:
    return search.SearchStack(
        intent=design_intent(), site=site_context(), base_seed=4242, budget=BUDGET, **kwargs
    )


# ------------------------------------------------------------------------------------- proposing


def test_the_first_proposal_is_the_intent_as_briefed() -> None:
    genomes = search.sobol_genomes(50, ["height", "coverage"], 99)
    assert genomes[0] == {"height": 0.5, "coverage": 0.5}
    assert len(genomes) == 50


def test_proposals_are_deterministic_per_seed() -> None:
    a = search.sobol_genomes(200, ["height", "coverage"], 7)
    b = search.sobol_genomes(200, ["height", "coverage"], 7)
    c = search.sobol_genomes(200, ["height", "coverage"], 8)
    assert a == b
    assert a != c


# -------------------------------------------------------------------------------------- the stack


def test_the_funnel_narrows_and_reports_every_stage() -> None:
    result = _stack(bundle=StubBundle()).run(_variant_for, _score)
    names = [s.name for s in result.stages]
    assert names == [
        "propose", "features", "screen", "shortlist", "kernel", "improve", "full", "select",
    ]
    counts = {s.name: (s.inputs, s.outputs) for s in result.stages}
    assert counts["propose"][1] == BUDGET.candidates
    assert counts["shortlist"][1] <= BUDGET.to_kernel
    assert counts["kernel"][1] <= BUDGET.to_kernel
    assert counts["full"][1] <= BUDGET.to_full
    assert len(result.finalists) <= BUDGET.finalists
    assert result.timings()["kernel_runs"] <= BUDGET.to_kernel


def test_the_kernel_runs_far_fewer_times_than_candidates_proposed() -> None:
    """The whole point: a hundred thousand looked at, a couple of thousand built."""
    result = _stack(bundle=StubBundle()).run(_variant_for, _score)
    proposed = next(s.outputs for s in result.stages if s.name == "propose")
    built = next(s.outputs for s in result.stages if s.name == "kernel")
    assert built * 10 < proposed


def test_the_same_seed_gives_the_same_finalists() -> None:
    a = _stack(bundle=StubBundle()).run(_variant_for, _score)
    b = _stack(bundle=StubBundle()).run(_variant_for, _score)
    assert [c.variant_id for c in a.finalists] == [c.variant_id for c in b.finalists]
    assert [c.seed for c in a.finalists] == [c.seed for c in b.finalists]


def test_a_different_seed_gives_a_different_search() -> None:
    a = _stack(bundle=StubBundle()).run(_variant_for, _score)
    other = search.SearchStack(
        intent=design_intent(), site=site_context(), base_seed=99, budget=BUDGET,
        bundle=StubBundle(),
    )
    b = other.run(_variant_for, _score)
    assert [c.seed for c in a.finalists] != [c.seed for c in b.finalists]


def test_the_intent_as_briefed_always_reaches_the_kernel() -> None:
    result = _stack(bundle=StubBundle()).run(_variant_for, _score)
    assert any(
        v["id"] == "variant:0:4242" for v in result.variants.values()
    ) or any(c.label == "As briefed" for c in result.finalists)


# -------------------------------------------------------------------------------- when to say no


def test_without_a_bundle_the_search_still_runs_and_says_why() -> None:
    result = _stack(bundle=None).run(_variant_for, _score)
    assert result.notes["screen"]["enabled"] is False
    assert "no surrogate bundle" in result.notes["screen_off_reason"]
    assert result.finalists


def test_a_bundle_on_another_kernel_is_refused() -> None:
    result = _stack(bundle=StubBundle(usable=False)).run(_variant_for, _score)
    assert result.notes["screen"]["enabled"] is False
    assert "different kernel" in result.notes["screen_off_reason"]


def test_a_bundle_over_its_false_rejection_budget_is_refused() -> None:
    bundle = StubBundle()
    bundle.metrics = {**bundle.metrics, "false_rejection": {"false_rejection_rate": 0.12}}
    result = _stack(bundle=bundle).run(_variant_for, _score)
    assert result.notes["screen"]["enabled"] is False
    assert "above the" in result.notes["screen_off_reason"]


def test_a_target_outside_its_threshold_gets_no_vote() -> None:
    result = _stack(bundle=StubBundle(targets=[])).run(_variant_for, _score)
    report = result.notes["screen"]
    assert report["enabled"] is True
    assert report["rejection_rule"]["discarded"] == 0


# ------------------------------------------------------------------------------------- diversity


def test_the_shortlist_spreads_over_morphology_cells() -> None:
    """Quality alone would take twenty copies of one design; cells force genuine variety."""
    quality = np.array([0.9, 0.89, 0.88, 0.2, 0.1])
    cells = [(0,), (0,), (0,), (1,), (2,)]
    picked = search.shortlist(quality, cells, [1, 2, 3, 4, 5], 3)
    assert set(picked) == {0, 3, 4}


def test_the_shortlist_is_deterministic() -> None:
    quality = np.array([0.5, 0.5, 0.5, 0.5])
    cells = [(0,), (0,), (1,), (1,)]
    assert search.shortlist(quality, cells, [4, 3, 2, 1], 3) == search.shortlist(
        quality, cells, [4, 3, 2, 1], 3
    )


def test_spread_reports_convergence_on_one_morphology() -> None:
    variants = {}
    finalists = []
    for i in range(5):
        candidate = Candidate(index=i, seed=i, genome={}, origin="explore", label=f"o{i}")
        candidate.variant_id = f"v{i}"
        variant = copy.deepcopy(design_variant())
        variant["metrics"]["fsi_achieved"] = 1.0  # every finalist identical in form
        variant["metrics"]["open_space_ratio"] = 0.1
        variants[f"v{i}"] = variant
        finalists.append(candidate)
    report = search.spread(finalists, variants)
    assert report["distinct_morphologies"] == 1
    assert report["converged"] is True


def test_the_morphology_guard_swaps_duplicates_out() -> None:
    variants: dict[str, dict[str, Any]] = {}
    chosen: list[Candidate] = []
    pool: list[Candidate] = []
    for i in range(10):
        candidate = Candidate(index=i, seed=i, genome={}, origin="explore", label=f"o{i}")
        candidate.variant_id = f"v{i}"
        candidate.rank = 1 + i // 5
        variant = copy.deepcopy(design_variant())
        # the first five are identical in form, the rest are all different
        variant["metrics"]["fsi_achieved"] = 1.0 if i < 5 else 0.5 + i * 0.6
        variant["metrics"]["open_space_ratio"] = 0.1 if i < 5 else 0.05 * i
        variants[f"v{i}"] = variant
        pool.append(candidate)
        if i < 5:
            chosen.append(candidate)
    guarded, swaps = search.enforce_spread(list(chosen), pool, variants)
    assert swaps > 0
    assert search.spread(guarded, variants)["distinct_morphologies"] > 1


def test_the_finished_search_reports_its_spread() -> None:
    result = _stack(bundle=StubBundle()).run(_variant_for, _score)
    report = result.notes["spread"]
    assert report["finalists"] == len(result.finalists)
    assert report["distinct_morphologies"] >= 1


def test_geometry_can_be_kept_for_finalists_only() -> None:
    result = _stack(bundle=StubBundle()).run(_variant_for, _score, keep_geometry=False)
    assert len(result.variants) == len(result.finalists)
    assert result.notes["geometry_kept"] == "finalists only"


# ---------------------------------------------------------------------------------- the discards


def test_discards_are_logged_when_the_screen_is_on(tmp_path: Any) -> None:
    from pingala_surrogate.failure import DiscardLog, audit

    log = DiscardLog(path=tmp_path / "discards.jsonl")
    _stack(bundle=StubBundle(), discard_log=log).run(_variant_for, _score)
    assert (tmp_path / "discards.jsonl").exists()
    assert audit(tmp_path / "discards.jsonl")["candidates"] == BUDGET.candidates


def test_predicted_quality_prefers_the_briefed_fsi() -> None:
    intent = design_intent()
    intent["massing"]["fsi_target"]["value"] = 2.0
    predictions = {
        "fsi": StubPrediction(np.array([2.0, 0.2]), None, None, None),
    }
    quality = search.predicted_quality(intent, predictions, [0, 1])
    assert quality[0] > quality[1]


def test_the_product_budget_spends_what_nsga2_spends_today() -> None:
    """The same kernel budget as the current engine: a comparison measures the screen."""
    product = search.Budget.product(finalists=8)
    assert product.candidates < search.CANDIDATES
    assert product.finalists == 8
    assert product.to_kernel == 8 + 8  # NSGA-II: n + min(n, 10) for one improvement round
    assert search.Budget.product(finalists=20).to_kernel == 20 + 10


@pytest.mark.parametrize("candidates", [1, 2, 5])
def test_a_tiny_budget_still_produces_a_design(candidates: int) -> None:
    stack = search.SearchStack(
        intent=design_intent(),
        site=site_context(),
        base_seed=1,
        budget=search.Budget(candidates=candidates, to_kernel=2, to_full=2, finalists=1),
        bundle=StubBundle(),
    )
    result = stack.run(_variant_for, _score)
    assert result.finalists


def test_the_shortlist_spreads_over_the_genome_not_only_the_predictions() -> None:
    """The genome is exact; predictions are correlated and carry the model's error."""
    predictions = {"fsi": StubPrediction(np.array([1.0, 1.0, 1.0]), None, None, None)}
    genomes = [{"height": 0.1}, {"height": 0.1}, {"height": 0.9}]
    flat = search.morphology_cells(predictions, [0, 1, 2])
    assert len(set(flat)) == 1  # predictions alone see one cell
    with_genome = search.morphology_cells(predictions, [0, 1, 2], genomes=genomes)
    assert len(set(with_genome)) == 2  # the genome separates the third candidate
    assert with_genome[0] == with_genome[1]


def test_the_stack_keeps_at_least_as_many_morphologies_as_it_has_room_for() -> None:
    result = _stack(bundle=StubBundle()).run(_variant_for, _score)
    report = result.notes["spread"]
    assert report["distinct_morphologies"] >= 2, report
    assert report["converged"] is False, report


def test_a_confidently_hopeless_candidate_is_discarded() -> None:
    """A stub that predicts a third of what the brief asked: the rule should throw those away."""
    result = _stack(bundle=StubBundle(fsi_scale=0.03)).run(_variant_for, _score)
    report = result.notes["screen"]
    assert report["rejection_rule"]["discarded"] > 0
    assert "fsi" in report["rejection_rule"]["requirements_allowed"]
    assert result.finalists  # and a design still comes back


def test_a_surrogate_outside_its_threshold_may_not_order_candidates() -> None:
    """Measured: ordering on the FSI surrogate cost 12.5 points of FSI hit rate. It is barred."""
    intent = design_intent()
    intent["massing"]["fsi_target"]["value"] = 2.0
    predictions = {"fsi": StubPrediction(np.array([2.0, 0.2]), None, None, None)}
    ordered = search.predicted_quality(intent, predictions, [0, 1], rankable=["fsi"])
    assert ordered[0] > ordered[1]
    barred = search.predicted_quality(intent, predictions, [0, 1], rankable=[])
    assert barred[0] == barred[1] == 0.0


def test_the_screen_reports_what_it_ranked_on() -> None:
    result = _stack(bundle=StubBundle()).run(_variant_for, _score)
    assert result.notes["screen"]["ranked_on"] == ["fsi"]
    blind = _stack(bundle=StubBundle(targets=[])).run(_variant_for, _score)
    assert blind.notes["screen"]["ranked_on"] == []
    assert blind.finalists  # with nothing to rank on it still returns a spread set


def test_the_screen_feeds_the_improvement_round_rather_than_replacing_it() -> None:
    """Measured: replacing NSGA-II's measured round cost 30 points of FSI hit rate."""
    result = _stack(bundle=StubBundle()).run(_variant_for, _score)
    counts = {s.name: (s.inputs, s.outputs) for s in result.stages}
    assert counts["shortlist"][1] == BUDGET.initial()  # the screen picks the starting population
    assert counts["improve"][1] == BUDGET.resolved_offspring()  # the kernel measures them
    assert counts["improve"][0] + counts["improve"][1] <= BUDGET.to_kernel
    bred = [c for c in result.finalists if c.origin == "offspring"]
    assert bred or len(result.finalists) < BUDGET.finalists


def test_the_offspring_reserve_comes_out_of_the_kernel_budget() -> None:
    budget = search.Budget(candidates=10, to_kernel=24, to_full=24, finalists=8, offspring=10)
    assert budget.initial() == 14
    assert budget.initial() + budget.resolved_offspring() == budget.to_kernel
    no_breeding = search.Budget(candidates=10, to_kernel=24, to_full=24, finalists=8, offspring=0)
    assert no_breeding.initial() == 24
    # the default scales with the budget instead of being a fixed count
    assert search.Budget(to_kernel=24).resolved_offspring() == 8
    assert search.Budget(to_kernel=2_000).resolved_offspring() == 200
    assert search.Budget(to_kernel=3).resolved_offspring() == 1


def test_breeding_is_deterministic_per_seed() -> None:
    a = _stack(bundle=StubBundle()).run(_variant_for, _score)
    b = _stack(bundle=StubBundle()).run(_variant_for, _score)
    bred_a = [c.genome for c in a.finalists if c.origin == "offspring"]
    bred_b = [c.genome for c in b.finalists if c.origin == "offspring"]
    assert bred_a == bred_b


def test_the_finalists_come_back_in_the_products_gallery_order() -> None:
    """Compliant first, then fewer violations, then the higher overall score — `scoring.rank_key`.

    Ordering by Pareto rank and crowding instead put a different design first from the one the plain
    search would have shown, so every "top option" comparison measured the ordering, not the search.
    """
    from pingala_generator.scoring import rank_key

    result = _stack(bundle=StubBundle()).run(_variant_for, _score)
    keys = [rank_key(c.scored, c.seed) for c in result.finalists]
    assert keys == sorted(keys)
    # and the first finalist really is the best-scoring compliant design of the set
    best = max(result.finalists, key=lambda c: c.scored["scores"]["overall"])
    assert result.finalists[0].scored["scores"]["overall"] == best.scored["scores"]["overall"]
