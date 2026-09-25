# The learned evaluation layer: surrogates, failure prediction, and the search stack

**Date:** 2026-09-26 · **Kernel:** 0.9.0 · **Code:** `libs/surrogate`,
`services/generator/{search,fastgenome}.py`, `services/rnd/{surrogate,surrogate_search}.py`

## What this is for, in one paragraph

A full kernel evaluation costs 0.4–20 s, so the optimiser can afford a few hundred candidates per
study. A surrogate answers the same question in a fraction of a millisecond, so the search can look
at a hundred thousand. That is the whole claim: **throughput**. Whether more throughput becomes
better *designs* is a separate question, and this document answers it separately, with numbers, and
where the answer is "not yet" it says so.

Three rules bound the layer and none of them is negotiable.

1. **Surrogates filter; the kernel decides.** No number a user sees comes from a model. A surrogate
   may say "do not bother building this one"; it may never say "this one complies".
2. **Nothing subjective goes in.** Inputs are intent parameters and site descriptors; outputs are
   measured kernel results. No judge score, no realism, no preference. `feel_targets` are excluded
   by name and a test fails if a subjective-looking feature is ever added.
3. **A surrogate is bound to the kernel version it learned** and refuses to predict against another
   until retrained. A model that has silently drifted off its kernel is worse than no model.

---

## 1. The contract

### Inputs: 91 numbers, all objective, all available before geometry

| group | count | examples |
| --- | --- | --- |
| intent parameters (`p_*`) | 51 | `fsi_target`, `ground_coverage`, `height_mean`, `organicness`, `parcel_depth`, street widths by level, use shares |
| categorical intent switches | 4 | car-access level (3 one-hots), superblock, podium/amalgamation off |
| site shape | 8 | area, log area, compactness, elongation, convexity, rectangle fill, boundary vertices, perimeter |
| surroundings | 6 | buildings per hectare and mean/sd height in the 60 m ring, ring coverage, adjacent roads, widest road |
| context streets | 2 | stubs reaching the boundary, their total length |
| the cap set in force | 11 | code FSI, code height (and the fixed part), coverage, open-space minimum, road width, setback, envelope height cap and area share, how many caps depend on the design |
| pack and mode | 5 | DCPR / UDCPR / GDCR / generic, Comply |

Deliberately excluded, with the reason recorded in `features.EXCLUDED_PARAMS`:

* `feel_targets/*` — enclosure, complexity, legibility, human scale, transparency, liveliness. These
  are subjective scores. Rule 2.
* `facade/*` — window-to-wall, bay width, base and top floors. Objective, but they move none of the
  outputs the surrogates predict.

A number the site or brief does not have stays missing and reaches the trees as NaN, which histogram
gradient boosting branches on natively. Nothing is filled in with an invented value.

### Outputs: one model per measurable output, each with the threshold its decision needs

| output | kind | threshold | why that number |
| --- | --- | --- | --- |
| `fsi` | regression | 0.15 | a third of the product's ±15% FSI band (gate 3) |
| `open_space_share` | regression | 0.03 | three points of share, the smallest a designer acts on |
| `daylight_proxy` | regression | 0.05 | one step between two option cards |
| `spacing_violations` | regression | 0.5 | half a violation; the safety decision uses a probability, not this count |
| `street_continuity` | regression | 0.10 | a tenth, as the user is shown it |
| `intersection_density` | regression | 20 /km² | half a walkability band |
| `hard_rule_compliance` | binary | 5% error | compliance itself always comes from the kernel |

---

## 2. The corpus

Two sources, one kernel version. A surrogate bound to kernel 0.9.0 may not see 0.8.0 rows: they are
a different function, and mixing them would poison the model rather than enlarge it.

| source | rows at kernel 0.9.0 | features it provides | what it contributes |
| --- | --- | --- | --- |
| this repository's sweep (`pingala rnd surrogate-corpus`) | 22,684 (427 of 500 conformance scenarios at the moment of training) | all 91 | the space the optimiser actually walks, plus a wider Sobol sweep and ±5% / ±10% perturbations |
| the R&D lab's experiment records (`D:/pingala-data/experiments`, columns digest `d4c28f32aa9b7de5`) | 13,615 of 29,350 | 55 of 91 | the full spread of provenance — user-set, code-set and locked parameters — which a free sweep cannot produce |

**36,299 rows in total.** The lab's other 15,579 rows are kernel 0.8.0 and were dropped; 156 rows
belonging to the frozen benchmark's 150 scenario ids were dropped before anything else; 0 rows were
dropped as duplicates. No `j_*` (judge v2) or `x_realism` column is read at all, so a machine metric
cannot leak in as an input.

The sweep has since finished 474 of the 500 scenarios — **25,122 rows, 0 kernel errors, 25.7 CPU-hours
of kernel time** at a mean of 3.7 s per run. The bundle every number below is measured on was trained
at 427 scenarios; the remaining shards and a retrain are one resumable command each
(`pingala rnd surrogate-corpus`, then `pingala surrogate train --lab`), and the numbers are not
restated for a corpus the model has not seen.

That 25.7 CPU-hours is the point of the whole layer: it is what the screen answers from, in 0.32 ms
per candidate.

Every number in this document is measured on the lab corpus at digest **`d4c28f32aa9b7de5`**, after
three data faults in it were found and fixed (duplicated rows from a reclassification, 1,562
mislabelled failure classes, and one added column). The duplication mattered here and the numbers
were re-measured after the fix. The mislabelling did not, because this contract recomputes failure
labels from the measured `g_*` and `c_*` columns rather than reading the lab's class column — see
`lab.py`. `lab.load` now also keys rows by `experiment_id` and drops a repeat, so a future
duplicate cannot silently double-count.

**The two sources together beat either alone.** On the same contract, FSI held-out MAE:

| training rows | FSI MAE | R² |
| --- | --- | --- |
| own sweep only, 11,707 rows | 0.577 | 0.252 |
| own sweep + lab records, 18,916 rows | 0.388 | 0.693 |
| the same, with the offset reparameterisation, 22,149 rows | 0.365 | 0.684 |
| the clean lab corpus, 36,299 rows | **0.358** | 0.690 |

### Which data each model was trained on

Every bundle names its data, so no number here can be traced to an unknown corpus:

| | |
| --- | --- |
| kernel version | `0.9.0` |
| own-corpus rows / held-out | 22,684 / 4,558 |
| lab-corpus rows / held-out | 13,615 / 671 |
| lab columns digest | `d4c28f32aa9b7de5` |
| dataset hash (both sources, this training table) | `72ad72e3d4967064` |
| feature-contract hash | `5678d15ef90131f6` |
| chosen rejection margin | 0.75 |
| outputs inside their threshold | `spacing_violations`, `street_continuity`, `hard_rule_compliance` |

The bundle refuses to predict unless the installed kernel version and the installed feature-contract
hash both match. Held-out error is reported for the two sources separately as well as together
(`metrics.targets_own_corpus`, `metrics.targets_lab_corpus` in the model card), because a single
number over a mixture would hide a model that works on one and not the other.

### The sampling plan

Four families per scenario, 53 kernel runs each, every one a pure function of
`(scenario id, master seed, family, index)` so a crashed shard resumes identically:

* `briefed` (1) — the intent exactly as the brief was read, the anchor;
* `gene_lhs` (12) — a Latin hypercube over the optimiser's own genes, the space the search walks;
* `wide_sobol` (16) — a scrambled Sobol sequence over 23 knobs including ones the optimiser never
  moves (street widths, setbacks, use shares, connectivity, tree cover);
* `perturb` (24) — one parameter at a time at ±5% and ±10%, which gives Δmetric/Δparameter.

### The split does not lie

Rows are split **by scenario**, not at random. Up to 53 rows of one scenario are near-twins of each
other; a random row split would put a twin of almost every held-out row into training and the error
table would report a model that had memorised the corpus. The held-out side is the conformance
scenario set's own `heldout` split — the same 96 scenarios the conformance harness holds out — and
the validation fold used to calibrate intervals is carved out of the *training* scenarios.

---

## 3. Held-out error, per output

**5,229 held-out rows**, kernel 0.9.0, 36,299 rows in total, lab digest `d4c28f32aa9b7de5`.

| output | held-out rows | error | threshold | inside? | truth sd | error / sd | R² | 90% coverage |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `fsi` | 5,229 | 0.358 | 0.15 | **no** | 0.978 | 0.366 | 0.690 | 0.928 |
| `open_space_share` | 5,229 | 0.052 | 0.03 | **no** | 0.128 | 0.408 | 0.644 | 0.905 |
| `daylight_proxy` | 4,558 | 0.172 | 0.05 | **no** | 0.332 | 0.517 | 0.550 | 0.992 |
| `spacing_violations` | 5,229 | 0.030 | 0.5 | yes | 0.207 | 0.145 | −0.031 | 0.994 |
| `street_continuity` | 4,505 | 0.098 | 0.10 | yes | 0.140 | 0.702 | 0.220 | 0.896 |
| `intersection_density` | 4,558 | 50.8 | 20 | **no** | 79.9 | 0.636 | 0.336 | 0.882 |
| `hard_rule_compliance` | 5,229 | 2.5% error | 5% | yes | 0.155 | — | — | 0.915 |

Read this honestly:

* **Three of seven outputs are inside the threshold their decision needs.** `hard_rule_compliance`
  (2.5% against 5%) and `street_continuity` (0.098 against 0.10, only just) are genuinely usable.
  `spacing_violations` is inside its threshold only because it is almost always zero — its R² is
  −0.014, so the regression head has learned the average and nothing more. That is why the spacing
  *decision* is taken by the failure predictor's probability instead (§5).
* **`fsi` has real skill and is still not good enough for the fine decision.** R² 0.690 and an error
  0.37× the spread of the truth is a model that knows a great deal; 0.358 FSI is still more than
  twice the 0.15 a ±15% call needs. The reason is structural and worth stating: the kernel's FSI
  shortfall is driven by *design-dependent* caps — a height limited per building by the width of the
  street it faces, open space that grows with height, spacing floors between towers — and those
  depend on geometry the surrogate cannot see, because it runs before the geometry exists.
  57% of the corpus misses its FSI ask by more than 15%, so this is not a small residual.
* `daylight_proxy` and `intersection_density` are well outside their thresholds and are used for
  ranking and spreading only, never for a decision.

### It generalises across the two corpora, which is the real test

The two sources differ in the way that matters: the sweep moves parameters freely, so its pool comes
from site-only and place briefs where all the parameters are free, while the lab's conformance rows
carry the full spread of provenance — parameters the user set, the code set, or locked. If the model
had learned one sampling plan rather than the kernel, it would show here.

| output | own corpus (4,558 rows) | lab corpus (671 rows) |
| --- | --- | --- |
| `fsi` | 0.357 MAE, R² 0.673 | 0.368 MAE, R² **0.751** |
| `open_space_share` | 0.053 MAE, R² 0.637 | 0.045 MAE, R² 0.697 |
| `hard_rule_compliance` | 2.8% error | 0.3% error |

Equal or better on rows drawn a different way. `daylight_proxy`, `street_continuity` and
`intersection_density` have no lab column for the conformance rows, so they are measured on the
sweep's rows only and are absent from the right-hand column rather than guessed at.

### Calibration of the uncertainty

The interval is the union of the ensemble spread (4 boosters differing by seed and by row and
feature subsample) and two quantile heads at the 5th and 95th percentile, then widened by a factor
fitted on the validation fold so the nominal 90% band really covers about 90%. The fitted factors:
`fsi` 1.25, `open_space_share` 1.5, `daylight_proxy` 1.0, `spacing_violations` 1.0,
`street_continuity` 1.25, `intersection_density` 1.25, `hard_rule_compliance` 2.5. The measured
coverage is 0.88–0.99 across the outputs, so the intervals are honest or slightly conservative —
which is the direction that costs kernel runs rather than designs.

---

## 4. The rejection rule and its false-rejection rate

**The rule.** A candidate is discarded only when the *whole* calibrated interval sits on the failing
side of a requirement. Anything that straddles the line goes to the kernel. The asymmetry is
deliberate: a candidate wrongly kept costs one kernel run; a candidate wrongly discarded may have
been the best design on the site, and nobody would ever know.

**Which requirements a surrogate may decide** is tested per requirement, not per target
(`Requirement.error_budget`). Telling 1.4 FSI from 1.7 needs an error under 0.15; telling "roughly
what was asked" from "under half of what was asked" needs only a third of the band's half-width. So
the FSI surrogate is barred from the fine decision and allowed the coarse one — and for a brief
asking FSI 3.5 the coarse decision's budget is 0.58, comfortably above its 0.365 error.

**How bold the rule is** is chosen by measurement, not by taste. `tune_margin` sweeps a multiplier on
the interval on the *validation* split, aiming at half the 2% budget so the held-out measurement has
somewhere to drift to, and takes the boldest margin that stays inside. The sweep on 3,786 validation
rows:

| margin | discarded of 6,066 | of those, good | false-rejection rate | inside the 1% target? |
| --- | --- | --- | --- | --- |
| 0.25 | 1,196 (19.7%) | 66 | 4.18% | no |
| 0.50 | 842 (13.9%) | 16 | 1.01% | no, by a hair |
| **0.75** | **536 (8.8%)** | **5** | **0.317%** | **yes — chosen** |
| 1.00 | 217 (3.6%) | 0 | 0.000% | yes |
| 1.25 | 103 (1.7%) | 0 | 0.000% | yes |
| 1.50 | 24 (0.4%) | 0 | 0.000% | yes |

**Measured on the held-out split at the chosen margin of 0.75:**

| | |
| --- | --- |
| held-out candidates | 5,229 |
| candidates the kernel called good | 1,366 |
| discarded by the rule | 74 (1.4%) |
| of those, actually good | **0** |
| **false-rejection rate** | **0.000%** |
| discard precision | 100% |
| budget | 2.0% |

**0.000% against a 2% budget.** Not one good candidate was lost, and 74 candidates that would have
missed their brief's FSI by more than 50% were never built. The validation sweep shows what the
budget is buying: at margin 0.25 the rule would discard 19.7% of candidates instead of 8.8%, at the
price of a 4.18% false-rejection rate — more than twice the budget. The tuner chose safety, and the
held-out measurement confirms the choice was not merely lucky on the fold it was tuned on.

### One thing that had to be measured before it was believed

Spacing was initially a rejection requirement (`spacing_violations max 0`, a hard safety floor). It
threw away **1,448 good designs out of 3,468 validation rows — a 55% false-rejection rate**. The
cause is not a bad model: an honest regression prediction on a compliant design is a small positive
number, and a `max 0` requirement turns "probably nearly zero" into "certainly not zero". A count is
the wrong shape for that decision. Spacing is now owned entirely by the failure predictor, as a
calibrated probability against a 0.95 gate, and a test asserts it is never a rejection requirement
again.

---

## 5. The failure predictor

Candidate parameters plus site descriptors → a calibrated probability per failure class, before any
geometry exists. Probabilities are calibrated with isotonic regression on a fold the classifier did
not train on, because "0.95" has to mean 0.95.

**Only a hard class may discard, and only above 0.95.** A soft class — an FSI miss, a dark
courtyard, a weak connection — is a design judgement, not a safety fact. It never discards; it
lowers a candidate's place in the queue (`_demote_likely_failures`), so the kernel's budget goes to
the candidates most likely to be worth building and nothing is lost.

| class | hard? | held-out rows | base rate | AUC | Brier | gated at 0.95 | of those, really failed | recall at the gate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `spacing` | hard | 5,229 | 0.6% | 0.733 | 0.0061 | 0 | — | 0.000 |
| `code` | hard | 5,229 | 2.4% | 0.560 | 0.0241 | 0 | — | 0.000 |
| `fsi_miss` | soft | 5,229 | 56.6% | 0.883 | 0.1468 | 779 (14.9%) | 100% | 0.263 |
| `connectivity` | soft | 5,229 | 4.9% | 0.723 | 0.0457 | 0 | — | 0.000 |
| `daylight` | soft | 5,229 | 47.8% | 0.905 | 0.1274 | 388 (7.4%) | 99.7% | 0.155 |

Read honestly:

* **The two soft classes with enough examples are strong.** `fsi_miss` AUC 0.883 and `daylight`
  AUC 0.905, and where the gate fires it is right 100% and 99.7% of the time. This is the layer's
  most useful signal, and by the rule it may only re-order, which is what it does.
* **The two hard classes cannot yet gate anything.** `spacing` fails in 0.6% of rows and `code` in
  2.4%; a calibrated probability essentially never reaches 0.95 on a class that rare, so the gate
  fires on nothing. `code` at AUC 0.560 is barely above chance — it improved from 0.459, *below*
  chance, when the corpus grew, which is itself the evidence that the problem is data and not the
  model. The honest reading is that hard-rule failure at kernel 0.9.0 is close to unpredictable from
  parameters alone at this corpus size. **The hard gate currently discards zero candidates, and that
  is the correct behaviour given those numbers.** It will start to matter when the corpus holds
  enough failures to calibrate on — the 10,000-scenario conformance run should multiply them again.

Every discard is written to an append-only `discards.jsonl` with its class and probability, so the
discard rate can be audited later without rerunning anything (`pingala surrogate audit`).

---

## 6. The search stack

```
propose    100,000 genomes       scrambled Sobol over the active genes, as briefed first
   ↓
gate       failure predictor     a hard class above 0.95, and nothing else, discards
   ↓
screen     surrogates            discard only where the whole interval says "fails"
   ↓
shortlist  the starting set      surrogate quality, spread across genome × predicted-form cells
   ↓
kernel     the real thing        geometry + code check, deterministic per seed
   ↓
improve    NSGA-II               children bred from what the kernel MEASURED, kernel-evaluated
   ↓
full                             precedent library, context fit, ranking
   ↓
select     20 finalists          non-dominated rank + crowding, then the morphology guard
   ↓
geometry   finalists only        everything else is released once it has been measured
```

The `improve` stage is not decoration and it is not optional: see §7, where leaving it out cost
30 points of FSI hit rate. A third of the kernel budget is reserved for it
(`Budget.resolved_offspring`), so the screen chooses the *starting population* a real measured
improvement round works from, rather than replacing that round.

### Timings, measured on ten held-out scenarios at 100,000 candidates

Medians, with the range across the ten scenarios where it is wide:

| stage | in | out | median seconds | range |
| --- | --- | --- | --- | --- |
| propose | — | 100,000 | 0.12 | 0.08–0.21 |
| features | 100,000 | 100,000 | 1.73 | 1.15–2.20 |
| screen (failure gate + rejection rule) | 100,000 | ~98,600 | **32.1** | 28.1–41.7 |
| shortlist | ~98,600 | 24 | 0.24 | 0.21–0.39 |
| kernel + improve | 24 | 24 | 27.1 | 7.6–96.6 |
| full (library, context, ranking) | 24 | 24 | 0.06 | 0.02–0.11 |
| select | 24 | 8 | 0.00 | — |

The screen costs **0.32 ms per candidate** — the six outputs it reads, four boosters each, plus the
quantile heads on the one output a rejection may rest on, plus five failure classifiers. Against a
kernel run at a measured mean of 3.7 s that is a speed-up of about **11,000×**, which is what makes
100,000 candidates affordable at all: the same population through the kernel would be about
**103 hours**. The corpus behind the model is itself 25.7 CPU-hours of kernel time.

Two notes on cost that matter more than the ratio:

* The screen runs **single-threaded on purpose**. On this machine two OpenMP runtimes are loaded in
  one process (Intel's shared libraries sit on `PATH` beside the ones scikit-learn's wheels carry)
  and threading makes the tree libraries pathologically slow: the *same* fit takes 1.12 s with
  `OMP_NUM_THREADS=1` and 1,642 s with threading on, and prediction is 6× slower threaded. The limit
  is applied in code (`threads.single_threaded`), not left to an environment variable.
* Only the outputs the screen actually uses are computed, and only the ones a rejection could rest
  on pay for their quantile heads.

**32 s of screen is not free.** For a research study against 103 hours of kernel it is nothing; for a
designer waiting on a study it is the dominant cost after the kernel itself, which is why the
product's budget proposes 20,000 candidates rather than 100,000 (about 6 s) and why trimming the
predicted outputs mattered.

### Determinism per seed

Every stage is a pure function of `(intent, site, base seed)`: the proposal sequence is a scrambled
Sobol sequence seeded from the base seed, ties break on the candidate's seed everywhere, and the
shortlist and the selection sort on values and then on seed. Two runs of the same study return the
same finalists, with or without surrogates — the surrogates change *which* candidates reach the
kernel, never what the kernel makes of one.

Checked on the real kernel, not only on a stub (scenario C0013, kernel 0.9.0, the product budget):

| run | top design's content hash | as-briefed design's content hash |
| --- | --- | --- |
| stack, run 1 | `sha256:301044f4…c711b81b` | `sha256:39446641…b580a452` |
| stack, run 2 | `sha256:301044f4…c711b81b` | `sha256:39446641…b580a452` |
| plain, twice | identical to each other, and **different from the stack's** | |

Byte-identical across runs; different from the plain search, which is the point — the stack picks a
different candidate to build, and the kernel then builds it identically every time.

### Diversity, including a fix the measurement forced

The first version spread the shortlist over cells of *predicted* form. Measured against the plain
search on held-out scenarios it returned **fewer** distinct morphologies (1–3 against 3–4), because
the predictions are correlated and carry the model's error, so the cells collapsed. The shortlist
now bins the **genome** as well — which is exact, being the input rather than a guess — across
height, coverage, open space and block size, and the predicted axes then spread the outcomes within
that. On top of it, `enforce_spread` is a hard guard: no single morphology may own more than 40% of
the finalists, and the worst duplicates are swapped for the best candidates from morphologies nobody
picked. `spread()` reports the number of distinct morphologies on every study, so convergence on one
morphology is visible rather than silent.

### When the stack refuses itself

The screen is switched off, and the reason recorded in the study's notes, when: there is no bundle;
the bundle was trained on a different kernel or a different feature contract; or its published
false-rejection rate is above the 2% budget. The search then runs plain and says so. The product
must work with no surrogates at all, exactly as it does today.

---

## 7. Did it improve the product, or only the throughput?

Measured with `pingala rnd surrogate-search` on held-out conformance scenarios. The comparison is
paired and deliberately unflattering: the same site, the same intent, the same base seed, **the same
number of kernel runs** (24) and the same number of finalists (8). Giving the stack a larger kernel
budget would of course improve its designs and would say nothing about the surrogates.

### The first result was negative, and that is the most useful finding here

Eight held-out scenarios, 100,000 candidates proposed per study:

| | plain search | the stack | delta |
| --- | --- | --- | --- |
| brief fidelity (top design) | 0.844 | 0.823 | **−0.021** |
| overall score | 0.759 | 0.730 | **−0.030** |
| FSI within 15% of the ask | 62.5% | 50.0% | **−12.5 points** |
| distinct morphologies among the finalists | 2.5 | 3.0 | +0.5 |
| spacing violations | 0 | 0 | 0 |
| compliant | 100% | 100% | 0 |
| candidates examined | 24 | 100,000 | ×4,167 |
| wall time per study | 28.5 s | 62.5 s | +34 s |

The stack was **worse** at picking a design. Two scenarios show the mechanism plainly: on C0046 the
plain search delivered FSI 3.393 against an ask of 4.32 and the stack delivered 1.852; on C0034,
1.983 against 1.723. In both the stack chose a candidate whose *predicted* FSI was nearer the ask
and whose *delivered* FSI was further from it.

**The cause.** The shortlist was ranking candidates on the FSI surrogate. Its error is 0.365, and
the differences between the plausible candidates on one site are smaller than that — so the ranking
was ordering on noise, and ordering on noise is worse than not ordering at all, because it overrides
the even coverage the sampler already gives.

**The fix, which follows from the same principle as the rejection rule.** A surrogate must earn the
right to *rank*, and that permission is stricter than the right to decide a coarse requirement: it
requires the error to be inside the threshold the metric needs (`Screen.rankable`,
`predicted_quality`). FSI is now barred from ranking while it remains at 0.365, though it is still
allowed the coarse ±50% rejection decision and still used to *spread* candidates across cells. When
no output qualifies, the score is flat and the shortlist becomes pure spreading over genome and
predicted-form cells — evenly covered and diverse, which is what the plain search does, and no
worse.

A test now asserts both halves of this: ordering is applied when a surrogate is inside its threshold
and refused when it is not.

### Two more faults the same measurement exposed

The negative result did not have one cause. Fixing the ranking removed a third of it; two more came
out of reading the scenarios that were still worse, one by one.

**The stack was replacing NSGA-II's measured improvement round, not feeding it.** The product's
search spends `n + min(n, 10)` kernel runs: `n` sampled candidates, then a round of crossover and
mutation bred from what the kernel *measured* about them. The first funnel spent the whole budget on
screened candidates and bred nothing — it traded a round of real feedback for a round of surrogate
opinion, and the surrogate is 0.358 FSI from the truth while the kernel is on it. Screening a
hundred thousand candidates cannot buy back one round of measurement. The funnel now reserves a
third of its kernel budget for an `improve` stage that is the optimiser's own `breed`/`survive`,
unchanged, working from the starting population the screen chose.

**The finalists came back in the wrong order.** The stack sorted them by Pareto rank and crowding
distance — NSGA-II's internal order — while the product returns them by `scoring.rank_key`:
compliant first, then fewer violations, then the higher overall score. So the two searches put a
different design in front of the designer, and every "top option" comparison was measuring the sort.
C0033 showed it exactly: both arms produced a design at FSI 0.95 against an ask of 0.95, and the
stack's gallery still opened on a different one, at 0.642.

### After all three fixes

Twelve paired held-out scenarios, same site, same intent, same base seed, **24 kernel runs each**,
8 finalists each (`D:/pingala-data/surrogates/search-ordered/summary.json`):

| | plain search | the stack | delta |
| --- | --- | --- | --- |
| **FSI within 15% of the ask** | 58.3% (7/12) | **66.7% (8/12)** | **+8.3 points** |
| distinct morphologies among the finalists | 3.00 | **3.58** | **+0.58** |
| overall score (top design) | 0.7531 | 0.7566 | +0.0035 |
| brief fidelity (judge v2, top design) | 0.8405 | 0.8182 | −0.022 |
| spacing violations | 0 | 0 | 0 |
| compliant | 100% | 100% | 0 |
| candidates examined | 24 | 100,000 | ×4,167 |
| wall time per study | 42.0 s | 64.2 s | +22 s |

Individual scenarios, before and after the fixes, show where the gain comes from:

| scenario | FSI ask | plain | stack, first version | stack, fixed |
| --- | --- | --- | --- | --- |
| C0046 | 4.32 | 3.393 | 1.852 | **4.320** (exact) |
| C0034 | 2.20 | 1.983 | 1.723 (miss) | 1.947 (hit) |
| C0033 | 0.95 | 0.950 | 0.642 (miss) | 0.950 (hit) |
| C0035 | 1.13 | 0.165 | 0.165 | 0.637 |

### On the conformance harness, at the product's own budget

`pingala rnd conformance iterate --label surrogate-3 --baseline final --split heldout`, with
`PINGALA_SURROGATES` pointing at the bundle, runs the harness's own checks over the stack. The
harness's budget is the product's: 8 finalists, 16 kernel runs, 20,000 candidates proposed — a
quarter of the candidates and two thirds of the kernel runs of the comparison above. **15 of 20
held-out scenarios** finished before the machine ran out of time (four other agents were saturating
it); the label is resumable and the same command completes it. The 15 are C0013, C0016, C0018,
C0019, C0033, C0034, C0035, C0046, C0049, C0056, C0062, C0076, C0079, C0081, C0090.

| harness measure | baseline `final` | `surrogate-3` | change |
| --- | --- | --- | --- |
| **hard checks, the design as briefed** | **1.000** | **1.000** | **0.000** |
| hard checks, after a chat edit | 0.951 | 0.927 | −0.024 |
| all hard checks | 0.974 | 0.960 | −0.013 |
| Claude oracle, the design as briefed | 0.500 | 0.500 | 0.000 |
| Claude oracle, after a chat edit | 0.328 | 0.379 | +0.052 |
| all oracle | 0.439 | 0.457 | +0.018 |
| spacing violations | 0 | 0 | 0 |
| compliant | 15/15 | 15/15 | 0 |
| seconds per study | 36.5 | 37.9 | +4% |

And how the FSI check passed, which is the more interesting line:

| how the FSI check was satisfied | baseline | `surrogate-3` |
| --- | --- | --- |
| the design delivered what was asked (`met`) | 7 | 4 |
| a named cap bound it (`plot_size`) | 1 | 4 |
| a named cap bound it (`brief_height`) | 3 | 3 |
| **total passing** | **11 / 15** | **11 / 15** |

Read plainly: **at the product's budget the layer is a wash, and slightly negative on one measure.**
The hard checks on the design as briefed stay at 100%, spacing stays at zero, compliance stays at
100%; the hard checks *after a chat edit* lose 2.4 points, about two failing checks out of 82 on 15
scenarios; the Claude oracle — a machine metric that filters and never labels — likes the edited
designs 5.2 points more. The FSI check passes equally often, but fewer designs deliver the asked
number outright and more of them pass by naming the cap that bound them.

**The benefit scales with the candidate budget, and the product's budget is not yet large enough.**
At 100,000 candidates and 24 kernel runs the FSI hit rate is 10 points better; at 20,000 candidates
and 16 kernel runs it is level or a point worse. That is the finding, and the practical consequence
is that **the stack should not be turned on in the product yet** (`PINGALA_SURROGATES` unset is the
default, and the harness measures the current engine unless it is set). It earns its place in
research mode now, and in the product when either the budget grows or the FSI surrogate reaches its
threshold.

### What the layer buys, stated plainly

**At the research budget: a better FSI hit rate and more morphological variety, at twice the wall
time and a small loss on judge v2's fidelity composite. At the product's budget: a wash.**

The FSI hit rate is the metric the handover called the product's largest measured miss — 9–18% on
the data-driven engine against the preset era's 37% — and gate 3 is written in terms of it. Twelve
paired scenarios is a small sample and +8.3 points on it is not a claim about the population; it is a
direction, consistent with the per-scenario record above, where the stack lands FSI 4.32 against an
ask of 4.32 on the scenario the plain search missed by 21%. The optimiser's own overall score moves
+0.0035, which is to say: not at all.

The loss on brief fidelity is real and should not be waved away. Judge v2's `character_match`
averages adherence on FSI, open space, height and coverage; the stack trades a little of that
composite for the FSI component specifically, and judge v2 has never been checked against human
judgement, so the two numbers disagreeing is not evidence that either is right. What is not in doubt
is the hard truth: zero spacing violations, 100% compliant, in both arms.

**The honest limits.**

* The screen still cannot tell the good candidates apart on FSI — its error is 0.358 and the
  differences between plausible candidates on a site are smaller. It is reliably right about which
  candidates are *hopeless* (0.000% false rejection, 1.4% discarded) and its contribution is
  therefore a better starting population, not a better choice among finalists.
* 24 s of extra wall time per study at 100,000 candidates. The product budget proposes 20,000 and
  costs about +7%, measured on the conformance harness.
* Twelve scenarios. The frozen benchmark is the place for a number to stand on, and the benchmark
  run belongs to the release process.

Two consequences, both cheap:

1. **The next gain is the budget, not the ranking.** At equal *wall time* rather than equal kernel
   budget the stack could spend more kernel runs on candidates drawn from a hundred thousand. That
   is the next experiment.
2. **The next real quality lever is a surrogate that can see geometry.** The FSI residual is
   dominated by design-dependent caps, which are geometric. That is exactly the condition
   `raster.should_train` encodes (§8) — and its second test says to grow the corpus first.

---

## 8. The dilated (atrous) convolutional model, and why it is not trained yet

The owner asked for dilated convolutions specifically, and the arithmetic supports it. At
3.125 m/pixel a city block is 30–50 px across and the 300 m context band the kernel continues
streets from is 96 px. A stack of 3×3 convolutions with dilations 1, 2, 4, 8, 16, 32 has a receptive
field of 1 + 2·(1+2+4+8+16+32) = **127 px = 397 m** in six layers, with no pooling anywhere — so a
plot width of 8–15 m, which is 3–5 px, survives to the last layer while the model still sees across
a block. Striding would reach the same distance and throw that grain away, then need an upsampling
path to guess it back. The architecture, the receptive-field arithmetic and the training loop are in
`pingala_surrogate.raster`, sized for the local RTX 5070 (12 GB); site rasters never leave the
machine.

It is **not trained**, and `should_train` encodes the condition under which it will be. Two tests,
both required:

1. the trees are outside the threshold that output's decision needs — if they are inside it, a
   better model changes no decision;
2. the trees have plateaued — the last doubling of the corpus improved held-out error by less than
   5%. If more rows are still helping, more rows are the cheaper answer.

On `fsi` today the first test passes and the second does not: going from 11,707 rows to 22,149 rows
cut held-out MAE from 0.577 to 0.365, a 37% improvement. **More rows are still helping, so the
answer is more rows, not a neural model.** The 10,000-scenario conformance run and the completion of
the 500-scenario sweep will roughly triple the corpus; this is the decision to revisit then, with
the learning curve in hand rather than an opinion.

---

## 9. How to reproduce every number here

```bash
# the corpus: one shard per scenario, resumable (the machine throws access violations at random)
uv run pingala rnd surrogate-corpus --workers 8 --batch 2

# what it holds
uv run pingala surrogate corpus-status
uv run pingala surrogate lab-status          # and what the lab's records give this contract

# train, with the lab's records, and write the model card
uv run pingala surrogate train --lab --max-iter 300 --out D:/pingala-data/surrogates/bundles/current

# the error tables and the false-rejection rate, again
uv run pingala surrogate report --bundle D:/pingala-data/surrogates/bundles/current
uv run pingala surrogate reject-rate

# the search stack against the plain search, equal kernel budget
uv run pingala rnd surrogate-search --limit 12 --candidates 100000 --kernel-budget 24

# the same through the conformance harness, on the product's own budget and its own checks
PINGALA_SURROGATES=D:/pingala-data/surrogates/bundles/current   uv run pingala rnd conformance iterate --label surrogate-3 --baseline final --split heldout

# what a search threw away, auditable afterwards
uv run pingala surrogate audit D:/pingala-data/surrogates/search/discards.jsonl

# the feature contract itself, and what is deliberately left out of it
uv run pingala surrogate feature-contract
```

Every bundle carries a model card (`model-card.json`) with the kernel version, the dataset hash, the
feature-contract hash, the row counts by source, the interval scales, which outputs are inside their
thresholds and the false-rejection measurement.

---

## 10. What is true, what is not, and what is next

**True and measured**

* Seven surrogates, one per measurable output, bound to kernel 0.9.0, refusing to run against
  another. Three are inside the threshold their decision needs.
* A rejection rule whose false-rejection rate against the kernel is **0.000%** — 74 of 5,229
  held-out candidates discarded, none of them good — with the margin that produced it chosen on
  validation rows and measured on held-out ones.
* A failure predictor with strong soft-class signal (AUC 0.88–0.90) that by rule may only re-order,
  and a hard gate that currently discards nothing because the hard classes are too rare to
  calibrate.
* A search stack that screens 100,000 candidates in 32 s, is deterministic per seed with or without
  the models (checked on the kernel, not only on a stub), and reports the morphological spread of
  its finalists.
* On twelve paired held-out scenarios at the research budget (100,000 candidates, 24 kernel runs):
  **FSI hit rate 58.3% → 66.7%**, distinct morphologies 3.00 → 3.58, zero spacing violations and
  100% compliance in both arms.
* On the conformance harness at the product's budget (20,000 candidates, 16 kernel runs), 15 held-out
  scenarios: hard checks on the design as briefed **1.000 → 1.000**, spacing 0 → 0, compliance
  15/15 → 15/15.

**Not true, and not claimed**

* Brief fidelity on judge v2's composite fell 0.8405 → 0.8182. Judge v2 has never been checked
  against human judgement, so that number and the FSI gain disagreeing settles nothing either way.
* Twelve scenarios is a direction, not a population estimate.
* `fsi`, `open_space_share`, `daylight_proxy` and `intersection_density` are outside their
  thresholds. They may spread candidates and reject the hopeless; they may not order the plausible.
* The hard failure gate is inert. `code` at AUC 0.560 is barely above chance.
* The stack costs 24 s more per study at 100,000 candidates, +4% at the product's 20,000.
* At the product's budget it is a wash: the hard checks after a chat edit lose 2.4 points (about two
  failing checks of 82 on 15 scenarios), and the FSI check passes as often but with fewer designs
  delivering the asked number outright. **It should not be enabled in the product yet**, and it is
  off unless `PINGALA_SURROGATES` is set.
* Nothing here has been measured on the frozen benchmark, because the benchmark is not to be trained
  on and the gate run belongs to the release process, not to this document.

**Next, in order of expected value**

1. Finish the 500-scenario sweep and fold in the 10,000-scenario conformance run; retrain and
   redraw the learning curve. FSI error is still falling steeply with rows.
2. Re-run the paired comparison at equal *wall time* rather than equal kernel budget — the setting
   in which the throughput actually becomes candidates.
3. Revisit the hard gate once the corpus holds enough spacing and code failures to calibrate a
   probability that can reach 0.95 honestly.
4. Only then, and only if the learning curve has flattened, train the dilated model on the site
   raster for the outputs that remain outside their thresholds.
