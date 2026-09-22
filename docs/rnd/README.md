# Pingala R&D loop (`services/rnd`, package `pingala_rnd`)

Internal research tooling: generate development scenarios worldwide, run the real Pingala 1
pipeline on them, judge the results, learn priors from the best designs and keep them as a vector
dataset (the "design memory"). Not a product surface.

## Working mode (owner direction 2026-09-21)

`PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED=true` makes the R&D library and area builders use
provisional Data Hub areas as if validated. The live Data Hub is never written: `prepare` copies it
with SQLite's online backup from a read-only connection, review/audit records are untouched, and
every sample and bundle keeps its true `data_status` (plus `treated_as_validated`). The product UI
keeps its status labels.

## Run it again

```sh
uv sync --all-packages --all-extras
set PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED=true      # PowerShell: $env:...="true"
uv run pingala rnd prepare --refresh     # DB copy -> D:/pingala-data/rnd/{library,areas}
uv run pingala rnd scenarios --n 500     # deterministic (master seed 20260921)
uv run pingala rnd run                   # eval 0, then 4 x (train r, eval r); resumable
uv run pingala rnd memory                # D:/pingala-data/rnd/memory/{records.parquet,index.npz,meta.json}
uv run pingala rnd report --examples docs/rnd/examples
uv run pingala rnd query S0042 --k 5     # best past designs for a brief + site
```

`run` is resumable: kill it and start it again. Each scenario is one atomic transaction in
`runs.db`; a scenario running during two native crashes is skipped (`skipped_crash`) and logged
(`logs/runner.log`, Python stacks of native crashes in `logs/faults.log`).

## Conformance harness (`pingala rnd conformance`)

500 scenarios in six brief tiers, with pass/fail checks, one chat edit per scenario and Claude
(through the local Claude Code CLI) as a reference. It is a separate harness, and it reuses the sites, the area bundles and the library above. Spec:
[conformance-spec.md](conformance-spec.md). Baseline: [conformance-baseline.md](conformance-baseline.md).

```sh
uv run pingala rnd conformance build | oracle | run | compare | iterate
```

## Pieces

| Module | Role |
|---|---|
| `areas.py`, `library.py` | Data Hub copy -> area layer bundles and the R&D precedent library (Data Hub's own resolve/assemble/sync functions) |
| `briefs.py`, `scenarios.py` | Brief grammar (10 typologies x asks x en/hi/mr, contradictory and over-ambitious briefs, ground-truth asks) and 2-15 ha sites cut from real areas; DCPR 2034 in Mumbai, generic limits elsewhere |
| `pipeline.py` | site (`pingala_site`) -> intent (`pingala_intent`, rule reader; pluggable `BriefReader`) -> options (`pingala_generator` NSGA-II, 8 options) -> judge |
| `judge.py` | Rubric in [judge.md](judge.md) |
| `reinforce.py`, `memory.py` | kNN design memory over brief + context vectors; priors shift precedent-set parameters and seed the optimiser |
| `store.py`, `runner.py` | SQLite checkpoints, crash-tolerant worker processes |
| `dataset.py`, `report.py`, `render.py` | Parquet dataset + cosine index, results report, PNG plans |

## Product hook

`PINGALA_DESIGN_MEMORY=on` (default `off`) makes the generator's options study explore up to three
genomes from the design memory right after the intent as briefed
(`pingala_generator.memory_hook`, `Optimiser.priors`). The memory directory is
`PINGALA_DESIGN_MEMORY_DIR` (default `<data_root>/rnd/memory`). Off, or on without a memory, the
generator behaves exactly as before.
