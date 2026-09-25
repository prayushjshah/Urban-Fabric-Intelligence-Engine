"""Measuring the search stack on real scenarios: the same brief, with and without the surrogates.

The comparison is deliberately paired. For each scenario the same site, the same intent and the same
base seed are searched twice:

* **plain** — the product's NSGA-II as it ships today (``pingala_generator.optimiser.Optimiser``),
  with the same number of kernel runs it uses today;
* **stack** — the funnel (``pingala_generator.search.SearchStack``), which looks at tens of
  thousands of candidates, screens them in milliseconds and spends the *same* kernel budget on the
  ones that survive.

Holding the kernel budget equal is the point. If the stack is given more kernel runs it will of
course find better designs, and the comparison would say nothing about the surrogates. Equal budget
asks the only question worth asking: does screening a hundred thousand candidates and building the
best two dozen beat building two dozen sampled ones?

What is reported per scenario: brief fidelity and the other option scores of the top design, the FSI
hit against what was asked, spacing violations, whether the design complies, the number of distinct
morphologies among the finalists, and wall time split by stage.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_OUT = Path("D:/pingala-data/surrogates/search")


@dataclass
class Outcome:
    """One search of one scenario."""

    scenario_id: str
    arm: str
    seconds: float
    kernel_runs: int
    candidates_seen: int
    fidelity: float | None
    overall: float | None
    fsi: float | None
    fsi_goal: float | None
    fsi_within_15: bool | None
    open_share: float | None
    spacing_violations: int
    compliant: bool
    finalists: int
    morphologies: int
    largest_cell_share: float | None
    stages: list[dict[str, Any]]
    screen: dict[str, Any]

    def to_json(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


def _facts(
    scenario_id: str,
    arm: str,
    variant: Mapping[str, Any],
    intent: Mapping[str, Any],
    *,
    seconds: float,
    kernel_runs: int,
    candidates_seen: int,
    finalists: int,
    spread: Mapping[str, Any] | None,
    stages: Sequence[Mapping[str, Any]],
    screen: Mapping[str, Any],
) -> Outcome:
    from pingala_surrogate.targets import fsi_goal, measure

    measured = measure(variant)
    scores = variant.get("scores") or {}
    report = variant.get("constraint_report") or {}
    goal = fsi_goal(variant, intent)
    delivered = measured["fsi"]
    within = (
        abs(delivered - goal) / goal <= 0.15
        if goal and goal > 0 and delivered is not None
        else None
    )
    return Outcome(
        scenario_id=scenario_id,
        arm=arm,
        seconds=round(seconds, 3),
        kernel_runs=kernel_runs,
        candidates_seen=candidates_seen,
        fidelity=scores.get("character_match"),
        overall=scores.get("overall"),
        fsi=delivered,
        fsi_goal=goal,
        fsi_within_15=within,
        open_share=measured["open_space_share"],
        spacing_violations=int(measured["spacing_violations"] or 0),
        compliant=bool(report.get("passed")),
        finalists=finalists,
        morphologies=int((spread or {}).get("distinct_morphologies") or 0),
        largest_cell_share=(spread or {}).get("largest_cell_share"),
        stages=[dict(s) for s in stages],
        screen=dict(screen),
    )


def _spread_of(variants: Mapping[str, Any], ranked: Sequence[Any]) -> dict[str, Any]:
    from pingala_generator.search import spread

    return spread(list(ranked), dict(variants))


def run_scenario(
    scenario: Mapping[str, Any],
    *,
    source: Path,
    bundle_dir: Path | None,
    candidates: int,
    kernel_budget: int,
    finalists: int,
) -> list[Outcome]:
    """Search one scenario twice — plain, then through the stack — and measure both."""
    import joblib
    from pingala_generator.optimiser import Optimiser
    from pingala_generator.search import Budget, SearchStack
    from pingala_surrogate.bundle import Bundle

    from pingala_rnd.areas import load_area
    from pingala_rnd.library import open_store
    from pingala_rnd.pipeline import build_intent, build_site

    sid = str(scenario["id"])
    area = load_area(source / "areas" / f"{scenario['area']['key']}.json")
    site = build_site(scenario, area)
    store = open_store(source / "library")
    intent = build_intent(scenario, site, store)
    seed = int(scenario.get("seed") or 1) % (2**62)

    out: list[Outcome] = []

    # ---- plain: the product's search today, at the same kernel budget and finalist count.
    # NSGA-II spends n + min(n, 10) kernel runs for one improvement round, so n is chosen to
    # spend the budget exactly; otherwise the comparison would be measuring the budget.
    n = max(3, min(50, kernel_budget - 10 if kernel_budget > 20 else kernel_budget // 2))
    t0 = time.perf_counter()
    optimiser = Optimiser(intent, site, n, seed, generations=1)
    ranked, variants = optimiser.run()
    elapsed = time.perf_counter() - t0
    top = variants[ranked[0].variant_id or ""]
    shown = ranked[:finalists]  # the same number of designs the stack returns
    out.append(
        _facts(
            sid, "plain", top, intent,
            seconds=elapsed,
            kernel_runs=len(variants),
            candidates_seen=len(variants),
            finalists=len(shown),
            spread=_spread_of(variants, shown),
            stages=[{"stage": "nsga2", "in": 0, "out": len(variants),
                     "seconds": round(elapsed, 3)}],
            screen={"enabled": False, "reason": "the product's search today"},
        )
    )

    # ---- stack: the funnel, same kernel budget
    bundle = None
    predictor = None
    if bundle_dir is not None and (bundle_dir / "surrogates.joblib").exists():
        bundle = Bundle.load(bundle_dir)
        if (bundle_dir / "failure.joblib").exists():
            predictor = joblib.load(bundle_dir / "failure.joblib")
    from pingala_generator.scoring import objectives, score_option

    def realise(candidate: Any) -> dict[str, Any]:
        from pingala_generator.optimiser import realise as realise_one

        return realise_one(
            intent, site, candidate.seed, candidate.genome,
            label=candidate.label, index=candidate.index, base_seed=seed,
            origin=candidate.origin,
        )

    def score(candidate: Any, variant: dict[str, Any]) -> None:
        from pingala_generator.scoring.objectives import breathability, context_fit

        scored = score_option(variant, intent, site)
        candidate.scored = {
            "scores": variant["scores"],
            "open_space_score": variant["scores"].get("open_space"),
            "passed": variant["constraint_report"]["passed"],
            "violations": len(variant["constraint_report"]["violations"]),
            "context_fit": context_fit(variant),
            "breathability": breathability(variant),
            "ranking": (variant["metrics"].get("block_metrics") or {}).get("ranking"),
        }
        candidate.objectives = objectives(candidate.scored)
        _ = scored

    t0 = time.perf_counter()
    stack = SearchStack(
        intent=dict(intent),
        site=dict(site),
        base_seed=seed,
        budget=Budget(
            candidates=candidates, to_kernel=kernel_budget,
            # every design the kernel built is scored, exactly as NSGA-II scores its whole
            # population, so the selection stage has the same pool to choose twenty from
            to_full=kernel_budget, finalists=finalists,
        ),
        bundle=bundle,
        predictor=predictor,
        study=sid,
    )
    result = stack.run(realise, score)
    elapsed = time.perf_counter() - t0
    best = result.finalists[0]
    out.append(
        _facts(
            sid, "stack", result.variants[best.variant_id or ""], intent,
            seconds=elapsed,
            kernel_runs=result.timings()["kernel_runs"],
            candidates_seen=candidates,
            finalists=len(result.finalists),
            spread=result.notes.get("spread"),
            stages=result.timings()["stages"],
            screen=result.notes.get("screen") or {},
        )
    )
    return out


def summarise(outcomes: Sequence[Outcome]) -> dict[str, Any]:
    """Per-arm means of the numbers that matter, plus the before/after deltas."""
    import statistics

    arms: dict[str, list[Outcome]] = {}
    for outcome in outcomes:
        arms.setdefault(outcome.arm, []).append(outcome)

    def mean(values: Sequence[float | None]) -> float | None:
        live = [float(v) for v in values if v is not None]
        return round(statistics.fmean(live), 4) if live else None

    table: dict[str, Any] = {}
    for arm, rows in sorted(arms.items()):
        hits = [r.fsi_within_15 for r in rows if r.fsi_within_15 is not None]
        table[arm] = {
            "scenarios": len(rows),
            "fidelity": mean([r.fidelity for r in rows]),
            "overall": mean([r.overall for r in rows]),
            "fsi_hit_rate_15pct": round(sum(hits) / len(hits), 4) if hits else None,
            "spacing_violations_total": sum(r.spacing_violations for r in rows),
            "compliant_share": round(sum(r.compliant for r in rows) / len(rows), 4),
            "morphologies": mean([float(r.morphologies) for r in rows]),
            "kernel_runs": mean([float(r.kernel_runs) for r in rows]),
            "candidates_seen": mean([float(r.candidates_seen) for r in rows]),
            "seconds": mean([r.seconds for r in rows]),
        }
    if "plain" in table and "stack" in table:
        table["delta"] = {
            key: None
            if table["plain"].get(key) is None or table["stack"].get(key) is None
            else round(float(table["stack"][key]) - float(table["plain"][key]), 4)
            for key in ("fidelity", "overall", "fsi_hit_rate_15pct", "morphologies", "seconds")
        }
    return table


def run(
    scenarios: Sequence[Mapping[str, Any]],
    *,
    source: Path,
    bundle_dir: Path | None,
    out_dir: Path = DEFAULT_OUT,
    candidates: int = 20_000,
    kernel_budget: int = 24,
    finalists: int = 8,
    log: Any = print,
) -> dict[str, Any]:
    """Run the paired comparison over ``scenarios`` and write the records and the summary."""
    out_dir.mkdir(parents=True, exist_ok=True)
    outcomes: list[Outcome] = []
    for scenario in scenarios:
        try:
            results = run_scenario(
                scenario, source=source, bundle_dir=bundle_dir,
                candidates=candidates, kernel_budget=kernel_budget, finalists=finalists,
            )
        except Exception as exc:  # one scenario failing must not lose the rest
            log(
                json.dumps(
                    {"scenario_id": scenario["id"], "failed": f"{type(exc).__name__}: {exc}"}
                )
            )
            continue
        outcomes.extend(results)
        for outcome in results:
            log(
                json.dumps(
                    {
                        "scenario_id": outcome.scenario_id,
                        "arm": outcome.arm,
                        "seconds": outcome.seconds,
                        "kernel_runs": outcome.kernel_runs,
                        "candidates": outcome.candidates_seen,
                        "fidelity": outcome.fidelity,
                        "fsi": outcome.fsi,
                        "goal": outcome.fsi_goal,
                        "within15": outcome.fsi_within_15,
                        "morphologies": outcome.morphologies,
                    }
                )
            )
    summary = summarise(outcomes)
    (out_dir / "outcomes.json").write_text(
        json.dumps([o.to_json() for o in outcomes], indent=1, default=str), encoding="utf-8"
    )
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=1, default=str), encoding="utf-8"
    )
    return summary


__all__ = ["DEFAULT_OUT", "Outcome", "run", "run_scenario", "summarise"]
