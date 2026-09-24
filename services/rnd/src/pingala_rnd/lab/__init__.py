"""The experiment laboratory: immutable experiment records, a parameter sweep, a frozen
benchmark and a regression gate.

The consultants' Day-1 backbone (``docs/ml/consultant/handover-2026-09-23.md``), adapted by
``docs/ml/flywheel-plan.md`` to run on one Windows workstation:

- :mod:`.records` — the experiment record (their schema, unchanged) plus the flat Parquet table a
  surrogate trains on, and the store: append-only JSONL from the workers, compacted into Parquet
  shards with a SQLite index on ``brief_hash``, ``site_hash``, ``kernel_version``, ``status`` and
  the failure class. The Postgres DDL ships beside it, so the store moves to Postgres unchanged.
- :mod:`.failures` — the failure taxonomy, derived deterministically from measured metrics and
  from the conformance check results. No model is involved.
- :mod:`.sweep` — the parameter-sweep population: a seeded Latin hypercube (and Halton) over the
  intent parameters the optimiser may move, plus +/-5% and +/-10% one-factor perturbations on base
  designs, so parameter interactions are covered.
- :mod:`.supervisor` — the crash-proof runner: shards, one process per kernel run, a per-scenario
  timeout, a resume file, restart of a dead shard from its checkpoint, and crash statistics.
- :mod:`.benchmark` — the frozen benchmark (100 briefs, 50 sites), drawn from the held-out split,
  hashed and never trained on.
- :mod:`.gate` — old versus new on the benchmark, with the consultants' gate table.
- :mod:`.migrate` — the 900 scored R&D runs, the 7,200 design-memory rows and the conformance runs
  into the record store.
- :mod:`.cli` — ``pingala rnd lab ...`` and ``pingala rnd gate``.

Nothing here calls a model. Every number is measured by the kernel or computed from the record.
"""

LAB_VERSION = "lab/1.0.0"
#: Default store location (outside the repository; the owner's data disk).
DEFAULT_EXPERIMENTS_ROOT = "D:/pingala-data/experiments"

__all__ = ["DEFAULT_EXPERIMENTS_ROOT", "LAB_VERSION"]
