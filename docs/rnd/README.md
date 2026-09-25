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

## Distillation (`pingala rnd distil`)

A frontier teacher (Claude, through the same local CLI) labels at scale; small local students learn to
reproduce its answers, so the product runs with **no per-request token cost**. Evidence, with every
table generated from the measured JSON:
[../research/distillation/README.md](../research/distillation/README.md).

```sh
uv run pingala rnd distil corpus | import-oracle | teach <task> | train-reader | train-expect | fit
uv run pingala rnd distil report          # fill the evidence tables from the measured JSON
uv run pingala rnd distil status          # calls used against the budget, labels held
```

**The guardrail:** where we have a real measurement, the measurement wins, not the teacher.
Distillation sets priors and fills gaps where nothing was measured, and never overrides a measured
value, a stated one, a safety floor or a code limit in Comply. It is off unless
`LLM_PROVIDER=distilled` (the brief reader) and `DISTILLED_PRIORS_PATH` (the fitted parameters) are set;
prediction lives in the product (`pingala_intent.distilled`), training here.

## Option ranking (`pingala rnd rank`)

The engine makes eight options and shows one. All eight are legitimate designs from measured data,
so *which* one is shown first is a free choice — the one lever distillation found that can move the
design numbers without overriding a measurement. `rank` fits the ranking's **default** weight units
to the teacher's preference over the stored option sets. Evidence:
[../research/ranking/README.md](../research/ranking/README.md).

```sh
uv run pingala rnd rank dump --label opts-1    # every option of every study (kernel runs once)
uv run pingala rnd rank pairs | fit | report   # pairs -> weights.json -> the held-out tables
```

The search never reads the weights, so one dump is enough: every later weighting is re-ranked
off-line over the same eight options. The brief stays in charge (fitted defaults are the *default*,
normalised to mean 1, and an ask of the brief still adds its own unit), the compliance gate and the
hard checks sit before the weighted score, and it is off unless `RANKING_WEIGHTS_PATH` is set.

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
| `distil/` | Teacher pass (batched, cached, budgeted), the label corpus, the two students, the free-parameter fit, and the evidence tables |
| `rank/` | Option-set dump, the teacher's preference pairs, the Bradley-Terry fit of the ranking's default weights, and the held-out tables |

## Product hook

`PINGALA_DESIGN_MEMORY=on` (default `off`) makes the generator's options study explore up to three
genomes from the design memory right after the intent as briefed
(`pingala_generator.memory_hook`, `Optimiser.priors`). The memory directory is
`PINGALA_DESIGN_MEMORY_DIR` (default `<data_root>/rnd/memory`). Off, or on without a memory, the
generator behaves exactly as before.
