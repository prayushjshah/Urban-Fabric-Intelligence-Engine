# Pingala flywheel: our plan (local-only)

**Date:** 2026-09-23
**Source:** the consultants' two documents, kept verbatim in `docs/ml/consultant/`
(`flywheel-2026-09-23.md`, `handover-2026-09-23.md`).
**Owner decisions (2026-09-23):** run **local only** for now (no rented CPUs or GPUs, no site data
leaving this machine); **build the expert rating tools**, the owner rates when time allows.

This file is what we actually do. Where it departs from the consultants' plan, the reason is given.

## What we adopt unchanged

1. **Experiment records.** Every kernel run writes one immutable record (their schema), rejected
   candidates included. Failed designs are data.
2. **A frozen benchmark and a regression gate.** No change ships that fails a gate row, whatever
   else it improves.
3. **Three kinds of truth, never mixed:** hard truth (code, geometry, measured data), machine
   metrics (judge v2, surrogates, the Claude oracle), human preference (expert pairs, user choices).
   Machine metrics filter; they never label.
4. **The cost ladder:** cache → retrieval → surrogate → heuristic → kernel → reward model → human.
   Nothing expensive runs on a candidate a cheaper layer could reject.
5. **Surrogates before Fabric.** Evaluation cost is the bottleneck, not generation quality.
6. **Preference pairs, not 1–10 scores**, kept per rater role.
7. **Research mode and production mode stay separate**, with frozen weights, datasets and seeds in
   production.
8. **Capability gates 0–5** as their table defines them, with our re-baselined numbers (below).

## Where our plan differs, and why

| Their plan | Ours | Why |
|---|---|---|
| Postgres from day 1 | SQLite + Parquet, their schema unchanged | No Docker on this machine; 1–5 M records fit comfortably. The schema moves to Postgres unchanged when we ever go to the cloud |
| 200 cloud CPU workers; 50,000 kernel runs per cycle | 3 local workers; **10,000 runs per cycle**, overnight, resumable | Owner decision: local only. ~4 s per kernel run / 3 workers ≈ 3.5–4 h for 10k |
| Cloud GPU for Fabric v1 | **Fabric stays on hold** (their own Phase 8 ordering) | No cloud GPU; the data and judge are not ready either |
| Four-day cycle | **One-week cycle** | The same content at local throughput, on hardware that crashes at random |
| Hosted LLM paraphrases 5,500 briefs | Reader **cache first**; paraphrase eval built from the local Claude CLI within its limits | The Gemini free tier is exhausted and no paid tier is approved |
| 24 m party-wall rule cited as a binding cap | Gone | Owner ruling 2026-09-22: it was an unfounded assumption. Their `DCPR-24m` failure class does not exist |
| Gate 3 target "FSI within 15% of request ≥ 37%" | **Re-baseline first, then freeze** | Their number came from the pre-fix engine. Since 2026-09-22 a stated FSI of 7 lands at 6.81–6.99; freezing 37% would set the bar below where we already are |
| AutoDCR drawings, cloud ingestion | Kept as a plan; acquisition waits on the owner | PDF acquisition is the human bottleneck; nothing else waits on it |

## Order of work

**Cycle 1 (this week)**

1. **Finish the 500-scenario conformance run** (in progress): hard checks (stated values, safety
   floors, compliance) plus the Claude oracle as a cheap proxy. Its mismatch clusters are the
   first bug list. The Claude oracle is a *machine metric*, per rule 3.
2. **Experiment records.** Their schema, in SQLite + Parquet. Migrate the 900 scored runs, the
   7,200 design-memory rows and the conformance runs into it.
3. **Fuzz harness.** Property tests over random brief × site × seed: determinism, schema validity,
   geometry validity, monotonicity, equivariance, Comply compliance, and honesty (an unreachable
   target must name its binding cap). Every failure becomes a ticket with its seed.
4. **Benchmark, re-baselined and frozen.** 100 briefs (20 Mumbai, 20 other Indian, 20 European,
   20 US, 20 edge cases) and 50 sites, hashed, never trained on. Gate table wired into a script
   that runs old vs new before a merge.
5. **Expert rating tools** (owner decision): the A/B pair screen and the feel-word tagging screen
   for ~106 places, both under the disclosure contract. Convert the existing chat-edit pool
   (shown / picked / edited / exported, with display order logged for position bias) into the
   preference database now, at no human cost.

**Cycle 2**

6. **10,000-run population** (Sobol over the ~40 intent parameters, plus ±5% / ±10% perturbations
   on 500 base designs) → the response surface.
7. **Surrogates** per measurable output (FSI, open space, daylight proxy, spacing, continuity,
   compliance), gradient-boosted trees with ensemble uncertainty, bound to a kernel version hash,
   false-rejection rate under 2% measured against the kernel.
8. **Failure predictor** → discard before geometry when a hard class is near-certain.

**Cycle 3**

9. **Split vector memory** (context / form / intent / performance / failure / preference), embedded
   locally, retrieved by filter-and-re-rank, never by adding vectors. Re-seed the optimiser and
   measure; if the gain stays under 0.01 fidelity, memory stays an audit tool.
10. **Reward model** (Bradley-Terry on features, per rater role), calibrated on the expert pairs.
    It ranks finalists only once it beats judge v2's agreement with the owner.
11. **Active learning:** only pairs the reward model scores between 0.4 and 0.6, or that are far
    from anything in memory, reach the owner. Cap 50 per cycle.

**Later**

12. **Reader:** cache (day 1 win), then a local eval set, then distillation to a small self-hosted
    model on the 12 GB card, with confidence and a follow-up question instead of a guess.
13. **Real Indian data:** AutoDCR drawings and brochures into the precedent schema, with per-value
    confidence and the two-person review queue. Target: Mumbai measured heights from 1% to 20%,
    and 30+ Indian precedent places.
14. **Fabric v1** only when the benchmark, surrogates, failure memory and preference data exist,
    and then as a *hypothesis generator* the kernel must prove.

## Status, 2026-09-25

Where cycle 1 actually stands. Nothing below changes the plan; it records what exists.

| Cycle-1 item | State | Where |
|---|---|---|
| 1. Conformance run, 500 scenarios | Done (2026-09-23), and the set is now **10,000** with the 500 byte-identical inside it | `docs/rnd/conformance-spec.md` §2.0.0, `docs/rnd/conformance-10k-baseline.md` |
| 2. Experiment records, their schema unchanged, in SQLite + Parquet; the 900 runs, 7,200 memory rows and conformance runs migrated | **Done** | `docs/ml/experiment-records.md`, `D:/pingala-data/experiments/` |
| 3. Fuzz harness (property tests over brief x site x seed) | **Not built.** The gate reports its row as `not_measured` and never counts it as a pass | — |
| 4. Benchmark, re-baselined and frozen; the gate table in a script | **Done**: 100 briefs + 50 sites from the held-out split, hashed; `pingala rnd gate` | `lab/benchmark.py`, `lab/gate.py` |
| 5. Expert rating tools (A/B pairs, feel-word tagging) | Not built (human-gated; unchanged) | — |
| 6. 10,000-run population (Sobol/LHS + ±5% / ±10% perturbations) — a **cycle-2** item | **Done early**, because the surrogates needed it: 10,125 runs over 32 intent parameters | `lab/sweep.py`, run group `sweep-10k` |

Two numbers the plan should carry forward:

- **Throughput.** A full conformance scenario (8-option study, the chat edit, the study again) costs
  **95 s on average** — median 40 s, p90 225 s, worst 1,276 s. So 10,000 scenarios is 264 CPU-hours:
  about 44 h at 6 workers, 33 h at 8. The `core-1500` re-measurement set exists for this reason
  (owner direction 2026-09-25): 1,500 scenarios, all 500 history scenarios pinned in, representative
  of the whole set to within a point on every stratum, about 5 h a pass at 8 workers.
- **Crash rate.** The machine's random access violations are now measured rather than assumed. The
  supervisor detects a dead shard, names the scenario it was on, and restarts from the checkpoint;
  the rate is reported as crashes per 1,000 finished runs in every report.

One departure worth naming, beyond the table at the top of this file: the consultants' "fidelity"
gate row is judge v2's fidelity score, a machine metric. The gate uses the **hard-check pass rate**
instead — what the brief stated, measured on the geometry — because rule 3 of this plan says a
machine metric filters and never labels. Judge v2's realism is still gated as they ask, and is
labelled a machine metric where it appears.

## Rules that do not move

The consultants' seven rules match our constitution: our own geometry, provenance on every number,
hard rules win in Comply, only brief and edit text leave for an external model, non-commercial
baselines stay internal, clutter-free UI, and never spend an expensive layer on what a cheap one
could reject. A change that breaks one is rejected regardless of what it improves.
