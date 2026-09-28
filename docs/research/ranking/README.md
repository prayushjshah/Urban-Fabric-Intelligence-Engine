# Fitting the option ranking: showing the option an informed urbanist would pick

**Date:** 2026-09-25. **Code:** `services/rnd/src/pingala_rnd/rank/` (the fit, in R&D),
`services/generator/src/pingala_generator/scoring/weights.py` (the prediction, in the product).
**Data:** outside the repo, in `D:/pingala-data/rnd/conformance-10k/` (`options/`, `rank/`).

The engine generates **eight** options per study and shows one. All eight are legitimate designs
made from measured data, so *which* one is shown first is a free choice, not a measurement. The
distillation pass measured that fitting the last-resort priors could not move the design numbers —
the FSI target came from measured data, the brief or the code in every single scenario — and named
this as the one lever left that can move them **without overriding a single measurement**
(`docs/research/distillation/README.md` §7).

This is that lever, measured.

## The verdict, in four lines

* **The fit works and is honest** — on the 3,540 held-out preference pairs it never trained on it
  orders 59.8% the teacher's way against 57.9% for today's equal weights, it breaks no hard check
  (the harness's own end-to-end run agrees: 100% on the design, 96.1% after the edit, both
  unchanged), and it does not collapse the option set.
* **Its effect on what we show is small**: it changes the option shown in 15 of 185 held-out
  scenarios; of those, 4 become an option the teacher ranks best and **none** stop being one
  (sign test p = 0.13). On the training split the same count is 3 better, 3 worse. So: no harm, and a
  benefit this sample cannot resolve.
* **The measured reason is the features, not the weights.** Ranking the same option sets by *distance
  to the form the distilled expectation student predicts* lifts held-out agreement from 40.5% to
  **63.8%** and the oracle checks from 51.5% to **53.3%**, against a ceiling of 57.1%. No weighting
  of the seven existing objectives can construct that quantity (§8).
* **And a third of the gap is not the ranking's at all**: in most scenarios *no* option of the eight
  is inside the teacher's FSI band, the generator never produces an organic street pattern, and car
  access is identical across a study's options (§5, §8).

---

## 1. Why re-ranking a stored option set is exact

The NSGA-II search never reads the weights. `dominates`, `environmental_selection` and `_better`
work on the objective **vector** (non-dominated rank, then crowding); only `Optimiser.result` sorts
the survivors by `rank_key`, which is the compliance gate and then the weighted `overall`. So:

> For a given brief, site and seed, the **eight options are the same under any weighting**. Only
> their order changes.

That is what makes this affordable and honest. One dump of the option sets
(`pingala rnd rank dump`) records every option's objective scores, its weight units, its compliance
and the delivered numbers the conformance checks read; every weighting after that is re-ranked
off-line, with **no kernel runs** and no chance of a different design sneaking in. It is also why
the distillation pass could not do this: the conformance runs kept only the option they chose.

**It is checked, not asserted**, in three ways:

| Check | Result |
|---|---|
| With today's equal default units, does the off-line re-ranking pick the option the engine actually showed? | **438 of 438** dumped scenarios (`self_check` in the report) |
| Does the dump reproduce the independent baseline run's top option? | 40 of 40 overlapping scenarios, byte-identical `content_hash` |
| With the fitted weights **on** in the engine, does it show the option the off-line re-ranking predicted? | **60 of 60** scenarios of the `rank-1` run (§5), same option sets |

The rounding matters for this and took a correction: the engine multiplies weights already rounded to
four places, rounds the overall to four and then to three, and `rank_key` falls back to the **seed**
when two options tie on that. Computed unrounded, the off-line order disagreed with the engine's in 4
of 438 scenarios.

## 2. What is fitted, and what can never be

Only the **default** weight unit of each objective — the number the engine reaches for **where the
brief is silent**. The engine's weight is `units / total`, with `units = default + one per ask of
the brief`.

| | |
|---|---|
| Fitted | the 7 default units, mean 1, each inside [0.25, 3.0] |
| Not fitted | every ask of the brief (still one unit each, unchanged) |
| Cannot be touched | a stated value, a measured value, a safety floor, a Comply code limit — they are hard checks and the **compliance gate**, which sits *before* the weighted score in `rank_key` |

Three properties hold by construction, and are tested:

1. **The brief stays in charge.** The fitted defaults are normalised to **mean 1**, the same total
   default mass as today's one-unit-each, so an ask of the brief adds exactly the weight it adds
   today. A brief that states a density, a height or a character therefore still dominates.
   Where the brief asked, the weight keeps `source: "brief"` (or `"data"` for the density
   hierarchy's own FSI target); only a silent objective reads a fitted default, and it then says
   `source: "fitted"` with the fit behind it, so "Why?" can still explain the ranking.
2. **No objective is switched off.** Each unit stays in [0.25, 3.0]. A ranking that ignores an
   objective cannot explain itself, and it collapses the option set onto one shape (§6).
3. **Determinism per seed.** No randomness anywhere in the fit (no subsampling, no random restarts;
   a fixed ridge grid, a stable hash for the tuning slice), and the weights are a JSON file the
   product reads, so the same inputs give the same ranking.

**Off by default.** `RANKING_WEIGHTS_PATH` turns the fitted defaults on; unset, the ranking behaves
exactly as before. A missing or malformed file, or a unit outside the band, is refused and logged.

## 3. The preference pairs

Pairs, not absolute scores (`docs/ml/flywheel-plan.md` rule 6). For each stored option set, which of
two options the teacher's expectations prefer — the cached conformance oracle answers, which are a
**machine metric**: they filter, they never label (rule 3).

* **Metrics used:** the ones the teacher actually spoke to *and* a re-ranking can move — FSI,
  tallest height, block area, open share, pedestrian share, dominant typology, street pattern.
  `car_access` is excluded because the oracle reads it from the *intent*, so it is identical for
  every option of a study.
* **A metric the brief states is excluded entirely** (`covered`): a stated value is ground truth
  and a hard check owns it, not the teacher.
* **A pair the compliance gate decides is excluded**: the engine settles those before any weight is
  read, so they say nothing about the weights.
* **Closeness and confidence are written rules, never searched.** 1.0 inside the oracle's own
  widened band; outside it a graded distance (log10 for the multiplicative metrics — a factor of 2
  out scores 0; absolute for the shares — 0.25 out scores 0). Confidence is the room the teacher
  left itself: the band width for a number, the number of acceptable alternatives for the typology.

**Two levels, in this order.** The first fit maximised the graded closeness alone, and it showed:
held-out top-option agreement rose 14 points while the oracle *check* rate fell 0.7 — moving an
option from far outside a band to nearer but still outside raises closeness and passes nothing. So
the preference now asks, in order:

1. **the teacher's own checks**: the confidence-weighted share of its accept/reject bands the option
   passes. This is the thing the oracle rate counts, so it decides first;
2. **how close it is**: the confidence-weighted mean of the closenesses, which separates the many
   options that pass exactly the same checks — a pass/fail count cannot see that 10% outside a band
   is better than twice outside it.

A pair is **decisive** when the checks differ at all, or when the closenesses differ by more than
0.02; otherwise it is a **tie**. Ties are counted and never trained on.

<!-- rank:pairs -->
| Pairs | Count |
|---|---|
| Scenarios with an option set and a teacher answer | **438** |
| Decisive pairs | **8589** |
| — decided by the teacher's own checks | 5799 |
| — decided by how close it is (the same checks) | 2790 |
| Ties (counted, never trained on) | 3661 |
| Dropped: the compliance gate decides them | 14 |
| **Trainable** (decisive, training split, not a frozen benchmark id) | **5049** |
| `train`: decisive / ties | 5049 / 2021 |
| `heldout`: decisive / ties | 3540 / 1640 |
<!-- /rank:pairs -->

## 4. The fit

Bradley-Terry — logistic on the pair difference — which is the right size for this data: seven
numbers and one temperature, on the objective scores the engine already computes. No deep model.

```
logit P(A > B) = beta * sum_k (d_k + a_k) * (s_A[k] - s_B[k])
```

`a_k` is the brief's ask units, given rather than fitted, so it enters as a per-pair offset. The
fit is a deterministic projected gradient descent: after every step the units are projected back
onto "mean 1, inside the band". Ridge toward today's equal defaults keeps them interpretable. Each
scenario's pairs are weighted `1 / (its pairs)`, so a scenario with more decisive pairs does not
count for more than one with fewer.

Two choices are made on a **tuning slice carved out of the training scenarios** by a stable hash —
the ridge strength, and whether to fit every decisive pair or only the pairs where one side is an
option the teacher ranks best (the ones that decide what is *shown* rather than the order of the
also-rans). Both are scored by the **top-option agreement** on that slice, which is what this page
reports, with the pair accuracy as the tie-break: agreement over a few dozen scenarios moves in
steps of a few points, so several settings tie on it, and "ties go to the most conservative" would
hand the fit straight back to today's weights. The held-out split is never read. On this data the
tuning slice picks ridge 0.03 and *all* pairs; the record keeps what every other setting scored.

<!-- rank:weights -->
| Objective | Default unit before | Fitted |
|---|---|---|
| `yield` | 1.00 | **1.13** |
| `character_match` | 1.00 | **1.01** |
| `walkability` | 1.00 | **0.80** |
| `open_space` | 1.00 | **1.11** |
| `realism` | 1.00 | **1.04** |
| `light` | 1.00 | **0.97** |
| `context_fit` | 1.00 | **0.94** |

`source: fitted`, 5049 preference pairs from 244 training briefs, fitted 2026-09-25, teacher `claude-code:default` prompt `cc7738ba8b5b`, ridge 0.03 chosen on the tuning slice, beta 0.724025. Pair accuracy, training: 57.7% -> **58.5%**; held out: 57.9% -> **59.8%** (3540 pairs, never fitted on).
<!-- /rank:weights -->

**Two honest limits of this model.** The teacher's expectations say nothing about *light* or
*context fit*, so those two fitted defaults are driven only by whatever they correlate with in this
data; the unit band is what stops a spurious correlation switching them off. And a linear weighting
can only help where the teacher's preference is **monotone** in an objective score. `yield` is the
clearest counter-example: it is closeness to the FSI target the density hierarchy set, so if the
teacher wants a different FSI from that target, a higher `yield` is *worse* for the teacher and the
fit can only answer by lowering the weight of the whole objective — it cannot say "closer to the
teacher's FSI instead". Moving the target itself would override a measurement, which is exactly what
the guardrail forbids.

## 5. Results, training and held out side by side

Every number below re-ranks the stored option sets (§1), so "before" and "after" are the same eight
options in a different order. The held-out split is the judge; the 150 frozen benchmark ids are
never trained on.

**What the set covers, and why not more.** 900 of the 10,000 conformance scenarios have a teacher
answer (715 training, 185 held out). The dump covers **all 185 held-out** scenarios and **253** of the
training ones — the box was shared with the 1,500-scenario measurement run, so the dump ran on four
workers and the held-out half was dumped first, on purpose: the held-out split is what judges the
result, and more training scenarios only sharpen a fit that is already flat in its own training
measure (§4's tuning table). The dump is resumable, and `rank pairs | fit | report` regenerates
everything from the directory whenever more land.

<!-- rank:results -->
| Measure | Training | Held out |
|---|---|---|
| Top-ranked option is one the teacher ranks best | 40.3% -> **40.3%** | 40.5% -> **42.7%** |
| Top-ranked option is the teacher's single best | 28.8% -> **28.8%** | 31.9% -> **34.1%** |
| Oracle checks, the design | 50.3% -> **50.3%** | 51.5% -> **52.1%** |
| Hard checks, the design | 99.8% -> **99.8%** | 99.8% -> **99.8%** |
| _Oracle checks if the set's **best** option were always shown (the ceiling)_ | _57.5%_ | _57.1%_ |
| _Oracle checks if its **worst** option were always shown (the floor)_ | _39.6%_ | _40.8%_ |
| Scenarios whose shown option the fit changed | 17 of 253 | 15 of 185 |
| — of those, now the teacher's best / no longer / same either way | 3 / 3 / 11 (sign test p = 1.0) | 4 / 0 / 11 (sign test p = 0.125) |
| **Diagnostic:** ranked by distance to the **expected form** instead — agreement | 59.7% | **63.8%** |
| **Diagnostic:** the same, oracle checks on the design | 52.9% | **53.3%** |
| Diversity index (spread of the shown shapes) | 0.373 -> **0.373** | 0.370 -> **0.369** |
<!-- /rank:results -->

### The same thing measured end to end, by the harness itself

The table above re-ranks stored options. This one is the conformance harness running the product
again with `RANKING_WEIGHTS_PATH` set, against the in-progress 1,500-scenario baseline on the same
scenarios — so it also covers the **edit** side, which the off-line measurement cannot reach (a chat
edit re-runs the option study, and the fitted weights re-rank that too).

```
RANKING_WEIGHTS_PATH=…/rank/weights.json \
  pingala rnd conformance iterate --label rank-1 --baseline baseline-10k --split heldout --limit 60
```

<!-- rank:iterate -->
60 held-out scenarios, label `rank-1` against baseline `baseline-10k`, the scenarios both runs completed.

| Checks | Baseline | With the fitted weights | Change |
|---|---|---|---|
| Hard checks, the design | 100.0% | 100.0% | no change |
| Hard checks, after the edit | 96.1% | 96.1% | no change |
| Hard checks, all | 97.8% | 97.8% | no change |
| Oracle checks, the design | 50.5% | 50.9% | **+0.5 pt** |
| Oracle checks, the edit | 30.2% | 30.6% | **+0.4 pt** |
| Oracle checks, all | 43.4% | 43.8% | **+0.4 pt** |
<!-- /rank:iterate -->

### Where a re-ranking can help at all

The ranking can only show what the generator made. Per metric: how often **some** option of the set
passes the teacher's check, against how often the option we *show* passes it. Where the first column
is low, no weighting can fix that metric and only the generator can.

<!-- rank:reach -->
| The teacher's check | Some option of the set passes | Shown, before -> after |
|---|---|---|
| `block_area_m2` (185 scenarios) | 70.3% | 53.5% -> **55.7%** |
| `car_access` (168 scenarios) | 41.7% | 41.7% -> **41.7%** |
| `fsi` (133 scenarios) | 39.1% | 36.1% -> **37.6%** |
| `height_max_m` (152 scenarios) | 61.2% | 52.0% -> **52.6%** |
| `open_share` (164 scenarios) | 84.8% | 73.8% -> **73.8%** |
| `pedestrian_share` (185 scenarios) | 40.0% | 34.1% -> **34.1%** |
| `street_pattern` (185 scenarios) | 68.1% | 64.3% -> **64.3%** |
| `typology` (185 scenarios) | 61.6% | 54.0% -> **54.6%** |
<!-- /rank:reach -->

## 6. Diversity: does the fitted ranking always show the same shape?

A system that always shows the same morphology has failed even if its score rises. Two measures,
both before and after:

* **Within-set rank**: where the shown option sits among its own eight on each form feature (0 =
  the lowest in its set, 1 = the highest). A ranking that always picks the lowest-FSI option has
  mean 0 and spread 0. The **diversity index** is the mean of those spreads across the form
  features.
* **Across scenarios**: how many kinds of typology and street pattern are shown at all, their
  entropy and the commonest one's share.

<!-- rank:diversity -->
| Shown across the held-out scenarios | Before | After |
|---|---|---|
| `typology_dominant`: kinds / entropy / commonest share | 9 / 0.900 / 23.4% | 10 / 0.870 / 22.8% |
| `street_pattern`: kinds / entropy / commonest share | 2 / 0.150 / 97.8% | 2 / 0.150 / 97.8% |
<!-- /rank:diversity -->

**No collapse, so no novelty term.** The diversity index is 0.370 before and 0.369 after on the
held-out split (0.373 both ways on the training split): the shown option still sits all over its own
set on every form feature, and the fitted ranking shows *more* kinds of dominant typology than the
equal weighting, not fewer. A novelty term was therefore not added — it would be machinery against a
problem the measurement says is not there, and the unit band (§2) is what keeps it that way. The
street-pattern row is flat and grim for a different reason, and not the ranking's fault: the generator
makes almost nothing but grids (§8).

## 7. The judge's weighting: why it was not fitted here

Judge v2 (`services/rnd/src/pingala_rnd/judge.py`, rubric `docs/rnd/judge.md`) has its own criterion
weights, and fitting them was on the table. It was not done, and the reason is the evidence, not the
time:

* **The only preference data that exists is the teacher's expectations, and the ranking has just been
  fitted to them.** Fitting the judge on the same pairs would make the judge agree with the ranking
  by construction rather than by evidence — and the judge's job in the flywheel is to *filter* what
  the ranking proposes (`docs/ml/flywheel-plan.md` rule 3: machine metrics filter, they never
  label). A filter fitted to agree with the thing it filters has stopped being a filter.
* The pairs also do not reach the judge's own criteria. The judge scores compliance, continuity,
  liveability, breathability and diversity, and the teacher's expectations speak to none of those
  directly; there would be nothing in the labels to fit those weights *to*.
* **What would support it:** human preference pairs. The A/B pair screen in the flywheel plan
  (cycle 1, item 5) produces exactly the right data, kept per rater role, and a reward model fitted
  on those is the plan's own step 10 — with the stated gate that it ranks finalists only once it
  beats judge v2's agreement with the owner. That gate is the right one, and it cannot be measured
  against a teacher that is itself a machine metric.

So the judge stays exactly as it is: a filter, with hand-set weights, unfitted. If it is ever fitted
on these pairs, the page that reports it has to say that the ranking was fitted on the same pairs.

## 8. What this does not fix, and what the numbers point at instead

### The limit is the features, not the weights

The two diagnostic rows in §5 are the most important numbers on this page. Instead of a weighting of
the seven objective scores, they rank each option set by **how close its delivered form is to the
form the distilled expectation student predicts** for that brief on that site — the student from
`docs/research/distillation/README.md` §4, which runs in process on numpy, costs nothing per
request, is deterministic, and never saw the held-out scenarios. It beats the fitted weighting on
both measures, by a wide margin on agreement.

The reason is structural, and it is worth stating plainly: **none of the seven objectives measures
"how close is this to the form we expect here"**, and no weighting of the seven can construct it.
They are positions among comparable real places; the teacher's checks are bands on delivered
numbers. A weighting can only trade one position against another.

So the honest recommendation out of this exercise is not "ship these weights and stop" — it is
**add that objective**, with the student that already exists. What it would take, and why it was not
done here: the student's features are the rule reader's signals plus the *numeric site summary* the
conformance harness builds, so the product would need a mapping from the UPS `SiteContext` to that
summary, and the prediction code would move from `pingala_rnd.distil` into
`pingala_intent.distilled` beside the reader and the priors (the same split distillation already
uses: training in R&D, prediction in the product). A new objective also changes what "Why?" shows
for a ranking, which is an owner decision, not an implementation detail.

### What a re-ranking cannot fix at all

The reach table (§5) says the rest, and most of it is not about the ranking either.

* **FSI is out of reach.** In 61% of the scenarios the teacher gave an FSI band, *no* option of the
  eight lands inside it, so no weighting can pass that check. The engine's FSI comes from the density
  hierarchy —
  measured data, the brief or the code — and the fit is forbidden to move it. Where the teacher wants
  a different density from our measurement, the measurement wins (the distillation guardrail) and the
  oracle check is simply the wrong yardstick there.
* **The generator never makes an organic street pattern.** Across 3,504 dumped options the street
  pattern is `grid` 3,376 times and `mixed` 128 times — **not once** `organic`. The teacher expects
  organic in 39 of 438 scenarios and `mixed` in 101, and in **121 of 438** no option of the set
  carries the pattern it expects, so no weighting can pass those checks: the generator's
  `organicness` has to reach further. This is a *generator* finding that only the option dump could
  have produced.
* **Car access cannot move at all.** The oracle reads it from the *intent*, so every option of a
  study has the same answer. The `car_access:full_not_limited` cluster the conformance baseline
  reported 242 times is untouchable by a ranking, exactly as the distillation pass said.
* **The objectives are not the teacher's metrics.** The seven objective scores are positions among
  comparable real places; the oracle checks are bands on delivered numbers. Block area sits inside
  *walkability* and *realism*, the tallest height sits inside almost nothing, typology sits inside
  *character match* along with everything else the brief asked. A weighting of seven mixed scores has
  limited leverage on eight specific bands, and that shows in the results.

**Where the remaining headroom actually is:** the metrics whose reach column is well above the shown
column — block size, tallest height, typology and open share. Closing that gap wants either an
objective that speaks to those quantities directly, or an option study that varies them further.

## 9. Commands

```
pingala rnd rank dump   --label opts-1 --split all --workers 4   # every option of every study
pingala rnd rank pairs  --label opts-1                           # preference pairs, ties counted
pingala rnd rank fit                                             # training split only
pingala rnd rank report --label opts-1 --markdown docs/research/ranking/README.md \
  --expectation D:/pingala-data/distil-2026-09-25/students/expectation.json \
  --iterate D:/pingala-data/rnd/conformance-10k/reports/iterate-rank-1.json

# the end-to-end check, with the weights on (also fills the table above)
RANKING_WEIGHTS_PATH=…/rank/weights.json pingala rnd conformance iterate \
  --label rank-1 --baseline baseline-10k --split heldout --limit 60

# turn it on for the product
RANKING_WEIGHTS_PATH=D:/pingala-data/rnd/conformance-10k/rank/weights.json
```

## 10. Rules kept

* **No overfitting.** No scenario id, brief string or place list is special-cased anywhere. The fit
  reads only the training split; the ridge strength and the choice of pair set come from a tuning
  slice carved out of the *training* scenarios by a stable hash. The held-out split was read only to
  report, and the 150 frozen benchmark ids are excluded from training by id.
* **Determinism.** No randomness in the fit: a fixed ridge grid, a stable hash for the tuning slice,
  no subsampling, no restarts. The weights are a JSON file with provenance, and the same inputs give
  the same ranking — checked by a test that runs the option study twice.
* **Provenance on every value.** Each weight records `source` (`brief`, `data`, `fitted` or
  `default`), and a fitted default carries the pair count, the scenario count, the fit date, the
  teacher model and the teacher's prompt digest, plus the plain sentence "Why?" shows.
* **Tests never call a real model.** The teacher's answers and the option sets in the tests are made
  up so the right answer is known in advance; the orchestrator test uses a fake worker and runs no
  kernel.
* **No schema change.** The ranking record still lives in the untyped `metrics.block_metrics.ranking`
  carrier, as it has since W3, so no RFC was needed.
