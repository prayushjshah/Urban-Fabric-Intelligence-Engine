"""Reinforcement: learn from the best options of past rounds and use them as priors.

After training round ``r`` the model is the design memory of every *training* scenario of rounds
``1..r`` (never the held-out set): brief + context vectors -> the parameters of each scenario's
best-judged options (``gated_total``: non-compliant options never teach). For a new scenario the
model predicts a kernel-weighted blend of its nearest neighbours' parameters
(:meth:`~pingala_rnd.memory.DesignMemory.predict`); the pipeline uses it twice:

- **preset shift**: the intent's own precedent-set parameters move ``0.6 x confidence`` of the
  way to the prediction (brief, user and code values are never touched);
- **population seeding**: the prediction and the best single neighbours' parameters become
  genomes in the optimiser's first population.

Everything is a pure function of the checkpoint store, so a round's priors are reproducible.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from pingala_rnd.memory import PARAM_PATHS, DesignMemory
from pingala_rnd.store import Store

#: options per scenario the model learns from (best by gated judge total)
TOP_PER_SCENARIO = 2


def training_records(store: Store, rounds: Iterable[int]) -> list[dict[str, Any]]:
    """Option records (with the scenario's vectors) of finished training runs."""
    records: list[dict[str, Any]] = []
    for run, scenario, options in store.results("train", rounds):
        best = sorted(
            options, key=lambda o: (-float(o["judge"]["gated_total"]), str(o["variant_id"]))
        )[:TOP_PER_SCENARIO]
        for o in best:
            records.append(
                {
                    "scenario_id": run["scenario_id"],
                    "split": "train",
                    "run_key": run["run_key"],
                    "variant_id": o["variant_id"],
                    "gated_total": float(o["judge"]["gated_total"]),
                    "params": o["params"],
                    "genome": o["genome"],
                    "brief_vec": scenario["brief_vec"],
                    "context_vec": scenario["context_vec"],
                }
            )
    return records


def fit(store: Store, upto_round: int) -> DesignMemory | None:
    """The prior model after training round ``upto_round`` (``None`` before any training)."""
    if upto_round <= 0:
        return None
    records = training_records(store, range(1, upto_round + 1))
    return DesignMemory.from_records(records) if records else None


def param_shift_by_typology(
    rows: Sequence[tuple[Mapping[str, Any], Mapping[str, Any], Sequence[Mapping[str, Any]]]],
    typology_of: Mapping[str, str],
) -> dict[str, dict[str, dict[str, float]]]:
    """Per typology and parameter: mean value as briefed, mean prior, mean of the best option."""
    acc: dict[str, dict[str, dict[str, list[float]]]] = {}
    for run, record, options in rows:
        typ = typology_of.get(run["scenario_id"], "?")
        prior = (record.get("prior") or {}).get("params") or {}
        best = max(options, key=lambda o: float(o["judge"]["gated_total"])) if options else None
        for path in PARAM_PATHS:
            slot = acc.setdefault(typ, {}).setdefault(
                path, {"as_briefed": [], "prior": [], "best": []}
            )
            if path in record.get("as_briefed", {}):
                slot["as_briefed"].append(float(record["as_briefed"][path]))
            if path in prior:
                slot["prior"].append(float(prior[path]))
            if best is not None and path in best["params"]:
                slot["best"].append(float(best["params"][path]))
    return {
        typ: {
            path: {k: round(statistics.fmean(v), 4) for k, v in parts.items() if v}
            for path, parts in by_path.items()
        }
        for typ, by_path in sorted(acc.items())
    }


__all__ = ["TOP_PER_SCENARIO", "fit", "param_shift_by_typology", "training_records"]
