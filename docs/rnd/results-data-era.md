# R&D run 2026-09-22 (W4): 500 scenarios on the data-driven engine, against the preset era

**Engine:** kernel 0.8.0, UPS 1.10.0, judge 0.2.0, rule brief reader (`rules:brief-reader-v1`; no model called), 8 options per scenario (NSGA-II, 1 improvement round).

**Mode:** **Explore** for every run. No scenario sets Comply. The mode is recorded per run (`record.mode`, `option.facts.mode`).

**Data:** read only through `D:/pingala-data/rnd/datahub-ro-copy.db`, via the library and area bundles built from it. The live Data Hub was never opened.

**Baseline:** the preset-era run of 2026-09-21: kernel 0.4.0, judge 0.1.0, parameters from 5 typed archetype presets, and no mode (it behaved as Comply). The baseline is archived at `D:/pingala-data/rnd/archive-preset-era-2026-09-22` and was not modified. It was opened immutable.

**Scenarios:** the same 500 (`scenarios.jsonl`, identical SHA-256), with the same seeds and schedule:
- eval round 0 with no priors;
- then 4 × (train r, eval r).

## Reproduce

```sh
# workspace: copies of the scenarios, area bundles and R&D library (built from the RO copy)
set PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED=true
set LIBRARY_DIR=D:/pingala-data/rnd/data-era-2026-09-22/library
set PINGALA_DESIGN_MEMORY=off
uv run pingala rnd run --root D:/pingala-data/rnd/data-era-2026-09-22 --workers 3 --batch 10
uv run pingala rnd memory --root D:/pingala-data/rnd/data-era-2026-09-22
uv run pingala rnd report --root D:/pingala-data/rnd/data-era-2026-09-22
uv run pingala rnd compare --root D:/pingala-data/rnd/data-era-2026-09-22 \
  --baseline D:/pingala-data/rnd/archive-preset-era-2026-09-22/runs-baseline.db \
  --out D:/pingala-data/rnd/data-era-2026-09-22/reports/compare-preset-vs-data.json
```

The full comparison is in [compare-preset-vs-data.json](compare-preset-vs-data.json).

## Run accounting

| | Preset era (2026-09-21) | Data era (2026-09-22) |
|---|---|---|
| Runs done | 886 / 900 | **900 / 900** |
| Native crashes (skipped after 2) | 13 | **0** (`faults.log` empty) |
| Deterministic failures | 1 (GEOS mixed-dimension, S0102) | 2 at first (S0033, S0195, same GEOS error in stage 4 `_trim_rear`). The kernel was fixed (`bdfa481`); both were rerun once and finished. Logged in `logs/runner.log` |
| Workers | 1 | 3 (disjoint shards, `--workers 3`) |
| Mean time per scenario (8 options + judge) | 6.2 s | 19.6 s (max 85.7 s). Wall time for 900 runs ≈ 2.2 h |

## Before / after (held-out 100, paired on the 99 scenarios finished in both eras)

"Top" is the first-ranked option, which the product shows first; it is judge-independent. The **like-for-like** rows use the same ruler on both eras: the v1 ask formulas applied to each option's stored delivered measures.

| Measure | Preset era, round 0 | Data era, round 0 | Data era, round 4 (priors) | Comparable? |
|---|---|---|---|---|
| **Brief fidelity**, like-for-like, top option | 0.745 | **0.666** | 0.657 | yes |
| — density ask | 0.651 | 0.525 | 0.531 | yes |
| — height ask | 0.815 | 0.796 | 0.788 | yes |
| — street form ask | 0.827 | 0.853 | 0.811 | yes |
| — open-space ask | 0.897 | 0.746 | 0.741 | yes |
| — trees ask | 0.785 | 0.490 | 0.489 | yes |
| — cars ask | 0.548 | 0.497 | 0.481 | yes |
| Brief fidelity, judge (top) | 0.721 (v1) | 0.694 (v2) | 0.684 | **no**: v2 scores the measured form |
| **Realism**, nearest-neighbour part (top) | 0.464 | **0.503** | 0.509 | yes (same formula; library 105 samples in both) |
| Realism, judge (top) | 0.464 (v1) | 0.438 (v2 + typicality) | 0.447 | **no** |
| **FSI reached vs the brief's FSI ask** (35 scenarios with an FSI ask within the generic FSI-4 limit): top option within 15% | 37% | **9%** | 18% | yes |
| — median delivered / asked | 0.69 | 0.52 | 0.55 | yes |
| FSI reached vs the intent target (all 99; tiers: primary 42, secondary 40, context 12, tertiary 5) | not recorded | 24% within 15%, median 0.64 | 28%, median 0.68 | data era only |
| Delivered FSI, median (top) | 1.60 | 1.21 | 1.24 | yes |
| Open-space ratio / tree cover, median (top) | 0.30 / 0.24 | 0.21 / 0.14 | 0.20 / 0.15 | yes |
| **Spacing violations** (every option) | not recorded (no geometry kept; audit v1 showed 0.1 m gaps without a zone) | **0 of 792 options** | 0 of 792 | data era only |
| Compliance pass (constraint report) | 100% | 100% (Explore: user limits and safety floors) | 100% | different meaning |
| Street continuity with the surroundings (top) | 0.33 | 0.84 | 0.83 | partly (kernel measure since 0.5.0) |
| Judge gated total: best / top / all options | 0.632 / 0.595 / 0.583 | 0.641 / 0.616 / 0.597 | 0.642 / 0.614 / 0.602 | **no** (judge changed) |
| Judge total quartiles (best): min, Q1, median, Q3, max | .46 .58 .62 .69 .79 | .47 .61 .65 .68 .76 | .48 .60 .64 .70 .78 | **no** |
| Silent gaps per option | 0.89 | 1.12 | 1.11 | **no** (v2 asks more topics) |
| Intent provenance, mean per intent | presets (not recorded) | data 44.1, user (brief) 6.3, flagged "no data" 26.6, code 0 | same | data era only |

**Priors** (eval round 4 vs round 0, paired, same judge):

| Era | Best option | Top option |
|---|---|---|
| Preset era | +0.006 (51 better / 44 worse, SD 0.034) | -0.002 |
| Data era | +0.001 (51 better / 47 worse, SD 0.034) | -0.002 |

The priors have no measurable effect in either era. Across rounds the held-out best mean is 0.641, 0.642, 0.642, 0.643, 0.642. Diversity stays at 0.56–0.57; it does not collapse, as it did in the preset era (0.50 → 0.46).

## Honest reading

1. **Provenance is now data-driven.** Every intent value comes from data or the brief, or is a flagged "not considered: no data" placeholder. The placeholders cover facade, feel, parking split, connectivity, attractor radius and similar values that have no dataset. No presets remain.
2. **Spacing is fixed.** There are no spacing violations on any option.
3. **Realism is up (like for like).** The nearest-neighbour part rose from 0.46 to 0.50.
4. **Street continuity is up** (0.33 → 0.84), mostly from the context-connected kernel (0.5.0).
5. **Brief fidelity went down, not up, on the same ruler** (0.745 → 0.666). Three asks account for most of the drop:
   - **Density.** With an explicit FSI ask, the intent's target equals the ask (primary tier, `user` provenance), but the kernel delivers a median of 52% of it. The binding caps, counted over plots of the top options in round 0, are:
     - the 24 m party-wall cap (1,764);
     - the brief's own storey limit (1,487);
     - the intent height (824);
     - plates that shrink with height (340);
     - the street envelope (261);
     - plot size (205).

     Extreme cases:
     - S0123, perimeter block, FSI 3.3 asked, 0.31 delivered;
     - S0434, towers, FSI 3.8 asked, 0.39 delivered;
     - a Zurich perimeter block (one of the report's ten worst cases), FSI 3.3 asked, 0.09 delivered.

     The preset era reached more FSI with a flat 0.6–0.7 coverage and no party-wall cap.
   - **Trees and open space.** The data-derived targets (the measured green share, the typology court share) are lower than the preset numbers, so "green" and "tree-lined" asks score lower on the v1 ruler. The v2 judge scores them against real places, where they fare better. This is partly a change of target, not only a failure.
   - **Cars.** Car-free asks are met slightly less often, and the median pedestrian share is 0 in both eras.
6. **The rule reader is still the largest single loss.** Hindi and Marathi briefs dominate the worst cases in both eras.
7. **Judge totals are not comparable.** They are slightly higher in the data era, but the judge changed, so this is not evidence of improvement.

## Design memory (data era)

The data-era memory holds 7,200 option rows from 400 training scenarios, with brief, context and form vectors, judge criteria, parameters and versions:
- `D:/pingala-data/rnd/data-era-2026-09-22/memory/{records.parquet,index.npz,meta.json}`;
- copied to the product hook's default `D:/pingala-data/rnd/memory`, which was empty after the archive. The hook stays off by default (`PINGALA_DESIGN_MEMORY=off`).

The preset-era memory (7,088 rows) stays archived and must not be used.

## Changes made for this run (minimal, listed)

- `services/rnd/src/pingala_rnd/pipeline.py`:
  - **Bug fix.** The R&D pipeline built intents without the library store, the brief text or the site, and in Comply mode, so it could not locate the site or use local, region or global data. It now calls the builder the way the intent service does, in Explore unless a scenario sets Comply.
  - It records the mode, the FSI target (value, source, tier), provenance counts, and per-option facts (FSI, volume goal and shortfall, spacing violations, plots at a cap).
- `services/rnd/src/pingala_rnd/runner.py`, `cli.py`: `--workers N` (1–3), which splits a phase into disjoint shards.
- `services/rnd/src/pingala_rnd/compare.py`, `pingala rnd compare`: this comparison. Both stores are opened read-only and immutable.
- `libs/kernel/src/pingala_kernel/core.py`: a deterministic GEOS "mixed-dimension" failure in `overlay` now falls back to the areal parts. The fallback is reached only where the overlay used to raise.
- `LIBRARY_DIR` points at the workspace copy of the R&D library. Its `layer_stats.json` and `use_stats.json` were built there once, so the precedents, layer statistics, ranking and judge all read the same library (next-package architecture gap 5).

## Gaps found

- **FSI reach in Explore is the top system gap.** On FSI-ask briefs it is 9% within 15% (round 0). The causes are:
  - the 24 m party-wall cap (owner decision);
  - storey limits in the briefs that contradict the FSI ask (should be reported as a contradiction);
  - plots sized before the floor area is shared;
  - pathological perimeter-block and tower sites delivering under 0.1–0.4 FSI.
- The data-derived open-space and tree targets are below what "green" briefs expect on a simple ruler. The data for them should be checked against brief language (a feel / ask corpus).
- Pedestrian share is 0 on the median top option in both eras. Car-free cues are weak (44 of 105 places have no mapped pedestrian streets).
- The rule reader is still English only, and the priors show no effect.
- Generation is ~3× slower per scenario (19.6 s vs 6.2 s).
- The data-era mean has 26.6 flagged no-data placeholders per intent. Those are the collection list: facades, feel, parking split, connectivity, dead ends.
- The baseline did not record spacing, the FSI target or provenance, so those rows have no "before". Future runs record them (`facts`, `fsi_target`, `provenance`).
