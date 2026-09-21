# R&D run 2026-09-21: 500 scenarios, 4 training rounds, held-out judge scores

Code: kernel 0.4.0, rule brief reader, 8 options per scenario (NSGA-II, 1 improvement round),
judge 0.1.0 ([judge.md](judge.md)). Data: read-only copy of the Data Hub (141 provisional areas,
all used as if validated under `PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED=true`; review records
untouched), 105-sample R&D precedent library. Full JSON: `D:/pingala-data/rnd/reports/report.json`.

## Scenarios

500 scenarios over 55 cities; 89 Mumbai sites under DCPR 2034, 411 elsewhere with generic limits
(FSI 4, 90 m, 70 % coverage, entered as the designer's own limits; no code invented). 452 English,
40 Hindi, 8 Marathi briefs; 51 contradictory, 33 over-ambitious. Sites 2-15 ha (median ~5 ha),
cut as assembled street blocks, parcels or L-shapes. 100 held out (10 per typology), 4 x 100
training.

## Schedule and timing

eval 0 (no priors) -> train r (priors from rounds < r) -> eval r (priors from rounds <= r), r = 1..4.
900 runs, 5 477 s of pipeline time (6.2 s mean, 22.8 s max per scenario incl. 8 kernel runs and
judging; ~1.7 h wall). 886 done, 13 skipped after crashing twice (random native access
violations inside Shapely/GEOS, mostly in kernel stage 7 tree planting), 1 deterministic failure
(`eval:0:S0102`, GEOS "Overlay input is mixed-dimension" in kernel stage 4 `_trim_rear`). 64 runs
needed a retry.

## Held-out results (same 100 scenarios every round)

| Round | best option (mean) | all options (mean) | fidelity | context | realism | liveability | diversity | best option came from a prior |
|---|---|---|---|---|---|---|---|---|
| 0 (baseline) | 0.632 | 0.583 | 0.703 | 0.365 | 0.445 | 0.803 | 0.496 | - |
| 1 | 0.637 | 0.586 | 0.703 | 0.368 | 0.459 | 0.812 | 0.470 | 16 % |
| 2 | 0.636 | 0.589 | 0.705 | 0.370 | 0.461 | 0.816 | 0.480 | 24 % |
| 3 | 0.634 | 0.587 | 0.703 | 0.370 | 0.462 | 0.813 | 0.473 | 24 % |
| 4 | 0.637 | 0.587 | 0.701 | 0.371 | 0.464 | 0.820 | 0.460 | 27 % |

Paired per scenario vs round 0 (best option): +0.005 (r1), +0.004 (r2), +0.003 (r3), +0.006 (r4);
better/worse 54/44, 54/42, 47/44, 51/44; SD of the paired difference ~0.035.

**Honest reading:** the priors help a little and consistently in direction (realism +0.019,
liveability +0.017, context +0.006, compliance stays 100 %), but the gain in the total is about
1-1.6 standard errors: not a proven improvement. It also does not grow after round 1, and option
diversity falls (0.50 -> 0.46) as priors pull options towards past winners. Fidelity does not move
at all: the dominant loss is the brief reader, which the priors cannot fix.

## What the learned priors changed (round 4, prior vs as briefed, mean over held-out scenarios)

Prior confidence 0.61 on average. Consistent shifts:

- **Smaller blocks** for almost every typology except organic/courtyard/informal: perimeter block
  -33 %, waterfront -21 %, garden city -21 %, grid -18 %, towers/TOD -16 %, mixed use -14 %
  (walkability and realism reward finer blocks).
- **Less straight streets** for grid-like briefs: organicness up from the builder's 0.05 grid
  preset (grid +180 % relative, i.e. ~0.05 -> ~0.14; perimeter block +97 %, mixed use +77 %, TOD +52 %)
  where the brief did not itself say "grid" (brief/user values are never moved).
- **Lower mean heights** for towers (-12 %), TOD (-11 %), mixed use (-11 %), perimeter block
  (-14 %): taller presets lost on context fit to real surroundings.
- **More open space** for courtyard (+28 %) and mixed use (+17 %); more courtyards for informal
  upgrades (+36 %); fewer courtyards for waterfront/TOD/mixed use.

## Ten worst held-out cases (round 4, best option)

| Scenario | Total | City / typology / lang | Why |
|---|---|---|---|
| S0415 | 0.48 | Buenos Aires, courtyard, hi | silent gaps: cars, height, open space (Hindi brief unread) |
| S0280 | 0.51 | Cairo, mixed use, hi, contradictory | silent gaps: cars, height, open space; low context |
| S0451 | 0.52 | Belo Horizonte, organic, hi | silent gaps: form, height, open space, trees |
| S0111 | 0.53 | Dhaka, organic, hi, contradictory | silent gaps on every ask |
| S0468 | 0.53 | Hanoi, waterfront, en | car-free ask missed; low context (0.21) |
| S0187 | 0.54 | Mumbai, TOD, en, DCPR | car-free ask missed; low context (0.29) |
| S0429 | 0.54 | Ahmedabad, informal upgrade, en | height/form/cars silent; low realism |
| S0045 | 0.54 | Pune, courtyard, mr | Marathi brief unread: four silent gaps |
| S0104 | 0.55 | Marrakech, towers, en | towers not tall enough (form 0.64, silent); low context |
| S0247 | 0.56 | Berlin, TOD, hi, contradictory | silent gaps: cars, density, height |

Six of ten are Hindi/Marathi briefs: the rule reader is English-only, so those designs follow
the precedents, not the brief, and the asked-vs-delivered report cannot surface what was never
read. "Keep vehicles out of the neighbourhood entirely" is also missed in English. These are the
biggest lever (a model reader, or rule-reader vocabulary), not the priors.

## After merging `003-policy-lab` (kernel 0.5.0, context-connected streets, UPS 1.4.0)

The held-out set was run twice more on the merged code, with the site's surrounding streets passed
as `context.streets` (checkpoints in `D:/pingala-data/rnd-kernel050/runs.db`, rounds 10 and 14):

| Held-out run | best option | all options | fidelity | context | continuity | ring metric fit | realism | liveability | diversity |
|---|---|---|---|---|---|---|---|---|---|
| kernel 0.4.0, no priors (round 0) | 0.632 | 0.583 | 0.703 | 0.365 | 0.32 | 0.402 | 0.445 | 0.803 | 0.496 |
| kernel 0.5.0 + context streets, no priors (10) | 0.671 | 0.626 | 0.674 | 0.605 | 0.84 | 0.368 | 0.444 | 0.863 | 0.410 |
| kernel 0.5.0 + priors from rounds 1-4 (14) | 0.674 | 0.630 | 0.676 | 0.610 | 0.85 | 0.369 | 0.453 | 0.867 | 0.415 |

The context-connected kernel is the big step (+0.039 best / +0.042 all options, better on 77 of
99 scenarios), almost entirely from street continuity. Caveat: continuity is now the kernel's own
measure (`continuity_source: "kernel"`), not the judge's vector version, so the context column is
not strictly like for like. It also costs a little: brief fidelity -0.03, ring metric fit -0.03,
diversity -0.09 (the continued streets fix much of the layout, so options look more alike). The
priors (learned on kernel 0.4.0 runs) still add only +0.003 (48 better / 49 worse): no measurable
effect on the new kernel; they should be relearned on 0.5.0 runs before drawing conclusions.

## Examples

`docs/rnd/examples/` (context grey, design coloured by height, site outlined red; best option of a
fresh baseline run, so scores can differ slightly from the round-4 table): S0385, S0035, S0011,
S0399 (best), S0415, S0280 (worst).

## Dataset

`D:/pingala-data/rnd/memory/`: `records.parquet` (7 088 option rows: every option of every
finished run, train and eval, with brief vector 54-d, context vector 13-d, form vector 22-d, judge
criteria, parameters, genome, seeds, versions), `index.npz` (standardised cosine index of the 392
training scenarios), `meta.json`. Scenarios: `D:/pingala-data/rnd/scenarios/scenarios.jsonl`;
checkpoints: `D:/pingala-data/rnd/runs.db`.
