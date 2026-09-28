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
Since 2026-09-25 the set also exists at **10,000 scenarios** (`conformance/2.0.0`), with the 500
inside it byte-identical so earlier numbers stay comparable. Spec: the "Version 2.0.0" section of
[conformance-spec.md](conformance-spec.md). Baseline:
[conformance-10k-baseline.md](conformance-10k-baseline.md).

```sh
uv run pingala rnd conformance build-extended --root D:/pingala-data/rnd/conformance-10k --n 10000
uv run pingala rnd conformance distil --root D:/pingala-data/rnd/conformance-10k   # no model call
uv run pingala rnd lab conformance-run --label baseline-10k --set core-1500 --workers 8
```

## The experiment laboratory (`pingala rnd lab`, `pingala rnd gate`)

The consultants' Day-1 backbone: every kernel run becomes one immutable experiment record, a
parameter sweep gives the surrogates coverage of the response surface, a frozen benchmark and a gate
decide what ships, and a crash-proof supervisor makes a long run survive this machine. Spec:
[../ml/experiment-records.md](../ml/experiment-records.md); the plan it serves is
[../ml/flywheel-plan.md](../ml/flywheel-plan.md).

```sh
uv run pingala rnd lab migrate            # the 900 scored runs, 7,200 memory rows, conformance runs
uv run pingala rnd lab stats | schema     # what is in the store, and the Parquet column contract
uv run pingala rnd lab sweep-plan | sweep-run     # the parameter-sweep population
uv run pingala rnd lab runset --name core-1500    # an id list you can run twice and compare
uv run pingala rnd lab benchmark          # freeze 100 briefs + 50 sites from the held-out split
uv run pingala rnd gate --old <run group> --new <run group>
```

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
| `lab/records.py`, `lab/features.py`, `lab/failures.py` | The experiment record (the consultants' schema), the 141-column training table, and the closed failure taxonomy |
| `lab/sweep.py`, `lab/sweeprun.py` | Latin-hypercube and one-factor-perturbation population over the intent parameters, one kernel run per item |
| `lab/supervisor.py` | Shards, restarts a dead shard from its checkpoint, logs every crash with the scenario it was on, resumes after a reboot |
| `lab/runsets.py`, `lab/benchmark.py`, `lab/gate.py` | Named frozen id lists, the frozen benchmark, and the regression gate table |
| `lab/migrate.py` | The existing corpora into the record store, read-only on their sources |
| `conformance/extend.py`, `conformance/distil.py` | The set at 10,000 scenarios, and the cached oracle answers turned into deterministic expectation rules |
| `dataset.py`, `report.py`, `render.py` | Parquet dataset + cosine index, results report, PNG plans |
| `distil/` | Teacher pass (batched, cached, budgeted), the label corpus, the two students, the free-parameter fit, and the evidence tables |
| `rank/` | Option-set dump, the teacher's preference pairs, the Bradley-Terry fit of the ranking's default weights, and the held-out tables |

## Product hook

`PINGALA_DESIGN_MEMORY=on` (default `off`) makes the generator's options study explore up to three
genomes from the design memory right after the intent as briefed
(`pingala_generator.memory_hook`, `Optimiser.priors`). The memory directory is
`PINGALA_DESIGN_MEMORY_DIR` (default `<data_root>/rnd/memory`). Off, or on without a memory, the
generator behaves exactly as before.
