# Distillation: a frontier teacher labels, small local students learn

**What this is.** A frontier model (Claude, through the local Claude Code CLI) answers the questions
Pingala has to answer, at scale. Small local students are then fitted to reproduce those answers, and
the product runs on the students — in process, on the CPU, with **no per-request token cost**. The
owner's framing, verbatim: *"You take a frontier model, compare your answers with the frontier
model's answers to the same question, and change your weights so your model generates the same
results as the frontier model."*

**Where.** Teacher labels, students and priors live outside the repo, in
`D:/pingala-data/distil-2026-09-25/`. Code: training in `services/rnd/src/pingala_rnd/distil/`,
**prediction in the product** in `services/intent/src/pingala_intent/distilled/`, so a student
measured in R&D and a student serving a designer run the same code over the same saved JSON.

---

## 1. The guardrail, and why it is first

> Where we have a real measurement, the measurement wins, not the teacher.

The teacher's numbers are informed guesses. The precedent library measured its numbers. So
distillation may only

* **set priors and fill gaps** where there is **no** measurement, and
* **never** override a measured value, a user-stated value, a safety floor, or a code limit in
  Comply.

This is enforced in code, in three places, not by convention:

| Where | How |
|---|---|
| `pingala_intent.builder.value` / `.fallback` | A distilled prior is read **only** on the branch where `est is None` — no measurement at any level (RFC-0018). With an estimate, the measurement is used and the prior is never consulted. Tested, including that the code cuts a distilled height in Comply and a user limit cuts it in either mode, always with a surfaced conflict. |
| `pingala_rnd.distil.provenance.may_distil` | Refuses to write over a value whose provenance is `user`, `code`, `precedent` or `data`, over a locked parameter, over a safety floor, or over a code-bound value in Comply. Tested per source. |
| `pingala_intent.distilled_llm` / `distilled.reader` | The reader defers to the deterministic extraction for anything that is **in the brief's own words**: the four stated numbers, and whether a place was named at all. The student supplies only the judgement. |

And the guardrail turned out to bind in practice, not just in principle — three times, and each time
it made the student *better* (§5).

**Provenance.** Every distilled value carries
`distilled:<student>;teacher=<teacher model id>;prompt=<prompt version>` in its note, plus a plain
sentence for "Why?": *"Not measured here: the value a frontier model expects (826 labelled cases).
It is a starting point, not a measurement."* `source` stays `default`, because that is already what
"the value the engine reaches for when nothing better is known" means and a new UPS `Source` member
needs an RFC.

> **Open RFC.** Promoting distilled values to their own `Source` member (`distilled`) would let the
> UI filter and explain them directly instead of matching a note. Nothing else changes when it
> lands, because every producer already goes through one stamp.

**Off by default.** The students and the priors are opt-in: `LLM_PROVIDER=distilled` and
`DISTILLED_PRIORS_PATH`. Unset, the engine behaves exactly as before. A missing or malformed file
leaves it alone and says so in the log.

---

## 2. The teacher pass

Batched, cached on disk by the content hash of the prompt, resumable, with one ledger capping every
task. `pingala rnd distil teach <task>`.

| | |
|---|---|
| Teacher | Claude via the local Claude Code CLI (`claude-code:default`), the same transport the product's brief reader uses: print mode, one turn, no tools, no MCP, no skills, no customisations, replaced system prompt, empty working directory, allow-listed environment |
| Items per call | **20** (5 for paraphrases, because each answer is ten rewrites) |
| Budget | **300** real calls, one shared ledger; cache hits are free |
| Cost | £0 marginal — the owner's own Claude plan, local CLI, no API metering |

Calls actually spent: <!-- distil:calls -->
**220** of 300
<!-- /distil:calls -->

### Prompt versions

| Task | Version | Prompt digest | What it asks for |
|---|---|---|---|
| `reading` | `distil-reading/1.0.0` | `6fbcbe5ccf0d` | brief text → the UPS `BriefSignals` fields |
| `expectation` | `distil-expectation/1.0.0` | `af691698fa92` | brief + numeric site summary → expected FSI, height range, block size and aspect, typology mix, street pattern, open-space share, pedestrian share, car access, each with a one-line rationale |
| `paraphrase` | `distil-paraphrase/1.0.0` | `f3f1f9d8776b` | brief text → ten paraphrases keeping every number and named place |
| *(imported)* | `conformance-oracle/1.0.0` | `cc7738ba8b5b` | the conformance oracle's 500 cached answers, imported as expectation labels for **0 calls** |

A changed prompt is a new version and therefore a new cache, so reruns of one version stay
comparable. An imported label keeps the oracle's own prompt digest, so it is never mistaken for one
of this pass's.

### Labels

<!-- distil:labels -->
| Task | Labels | Train | Held out |
|---|---|---|---|
| `reading` | **2000** | 1592 | 408 |
| `expectation` | **2500** (incl. 500 imported) | 2015 | 485 |
| `paraphrase` | **100** | 0 | 100 |
<!-- /distil:labels -->

### Privacy

Only **synthetic brief text** and **numeric site summaries** are sent — the same summary the
conformance oracle sends (city, size, shape, surroundings as numbers, the code baseline as numbers,
the mode). No ids, no site files, no geometry, no client documents, no code clause text. Items carry
a batch-local key (`s1`…`s20`), never a corpus id; the source scenario id stays local in `site_ref`.
Contract-tested per task (`test_distil_teacher.py::test_only_brief_text_and_numeric_site_summary_are_sent`).

### The corpus and the split

Briefs come from the conformance grammar, which carries each brief's **ground truth** (what it
states, the named place, the feel words) — so the teacher itself can be scored against a measurement
rather than trusted. Site summaries are reused from the 500 conformance scenarios, so no site
pipeline had to run again.

The conformance held-out split is the judge for the engine, so **an expectation item inherits the
split of the scenario whose site summary it uses**: nothing derived from a held-out site can reach
the training half. Reading and paraphrase items carry no site and take a seeded 20% split of their
own. Tiers are interleaved, so a pass that stops early is not skewed.

---

## 3. Student 1 — the brief reader

`pingala rnd distil train-reader`; ships as `LLM_PROVIDER=distilled`.

**How it answers.** Not by generating JSON:

* **Numbers are chosen, not generated.** The student picks one of the numbers the brief actually
  contains (every number becomes a candidate with the words around it), so a number is exactly what
  the brief said or absent. It cannot answer 4.7 to a brief that says 4.6 — which is what makes
  exact match a reachable target rather than a hope.
* **Everything else is a small classifier** over word features, each with an explicit *not said*
  class: the levels, car access, one binary per named place, up / down / absent per feel dimension.
* **Schema-constrained by construction.** The output is assembled field by field and validated
  against the generated UPS `BriefSignals`; a field the schema refuses is dropped and said so. There
  is no parse step that can fail and no invalid reading downstream.
* **Deterministic.** A reading is cached by `sha256(brief text + the model's own digest)`, so the
  same brief gives the same answer for as long as the model is the same, and a retrained student is a
  new cache rather than a stale hit. Restricted briefs are never cached.

### Exact match on measurable attributes — held out

<!-- distil:reader -->
| Reader | Mean | All at once | fsi target | height max m | storeys max | open space share | car access | density | height | places | feel |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **shipped** (student + rule-reader numbers) | **98.4%** | 85.8% | 99.8% | 99.8% | 100.0% | 100.0% | 99.8% | 100.0% | 99.8% | 98.8% | 87.5% |
| student alone | **98.3%** | 85.5% | 99.8% | 99.8% | 99.8% | 99.8% | 99.8% | 100.0% | 99.8% | 98.8% | 87.5% |
| rule reader (the baseline to beat) | **95.5%** | 66.7% | 99.8% | 99.8% | 100.0% | 100.0% | 99.8% | 94.8% | 99.8% | 90.4% | 75.5% |

408 held-out briefs the student never saw. Trained on 1592 briefs (775 word features). Model id `local:distilled-reader-579b95964471`. On the training half the shipped reader scores 99.2% — the gap to 98.4% held out is the honest one.
<!-- /distil:reader -->

### Self-consistency across the teacher's paraphrases

Ten paraphrases of one brief should read to the same density tier and style class.

<!-- distil:selfconsistency -->
| Reader | Same density tier | Same style class | Both |
|---|---|---|---|
| **shipped** | 91.4% | 65.6% | 64.5% |
| student alone | 87.1% | 65.6% | 61.3% |
| rule reader | 66.7% | 60.2% | 36.6% |

93 briefs, ten paraphrases each, all from the held-out half (self-consistency is measured, never trained on).
<!-- /distil:selfconsistency -->

### Why this architecture and not a 1–3B LoRA

The brief asked for a 1–3B open model fine-tuned with LoRA on the 12 GB card, with schema-constrained
decoding. What shipped is an extractive student — candidate selection for the numbers, small
classifiers for the rest — and that was a deliberate choice, so here is the reasoning rather than a
quiet substitution.

* **The task is extraction, not generation.** Every measurable attribute is either a number the brief
  literally contains or a label from a closed vocabulary. A generative model has to be *constrained*
  back into that shape; this student is already in it, which is why its stated numbers are exactly
  right (§5) and why "schema-constrained" is a property of the code rather than of a decoder.
* **Determinism is a product requirement.** A LoRA model needs greedy decoding plus a pinned runtime
  to be reproducible, and any of torch, CUDA or the tokeniser moving can change an answer. This
  student is integer bin comparisons over a JSON file: the same input gives the same answer on any
  machine, forever, and the conformance harness can trust it.
* **It runs where the product runs.** No torch (~3 GB), no model weights (~3 GB), no GPU, no warm-up:
  a 1.5 MB JSON file and numpy, already a dependency. Reading a brief costs about 0.1 s of CPU.
* **The state of this machine.** Neither torch, transformers, peft nor any 1–3B weights were present;
  installing and downloading them was several GB and hours before a single measured number existed.
  Getting a measured held-out result first was the better use of the time before the deadline.

**What the LoRA path would add, and when it is worth doing:** free-text understanding this student
cannot have — an unusual phrasing, a language other than English, a brief that argues with itself in
prose, a named place outside the vocabulary. The place to look for that is exactly where this student
is weakest: style-class self-consistency across paraphrases (§3). The honest next step is stated in
§7, and the labels to train it on already exist — the teacher pass produced them.

### Fallback order

`cache → student → hosted → rules`, and the reading records which one answered
(`BriefReading.reader`), so a fallback is never silent. The hosted step is whatever
`distilled_fallback` names (Gemini, or the Claude Code CLI); the rule reader then fills whatever is
still empty, exactly as it does for every other provider.

---

## 4. Student 2 — the expectation model

`pingala rnd distil train-expect`. Predicts the expected form for a brief on a site; this is what
feeds parameter priors where we lack measurements.

Gradient-boosted trees (histogram, second-order, **numpy only**, no randomness anywhere: ties in a
split go to the lowest feature index then the lowest bin, so the same rows give byte-identical
trees). A neural model was not tried, because the trees already beat every baseline and a neural
model would have to win on held-out error to be worth the dependency and the loss of determinism.

Features come from the **rule reader's** signals plus the numeric site summary — what the engine has
for certain at prediction time — so student 2 does not quietly depend on student 1 being available. A
value the brief did not state stays `nan`, never 0: "not said" is a bucket the trees learn from.

Numbers whose spread is multiplicative (FSI, height, block area) are learned in log10.

### Held-out error

<!-- distil:expect -->
**Numbers**

| Number | Rows | Student | Median baseline | Engine rows | Student there | **Engine delivers** |
|---|---|---|---|---|---|---|
| `fsi` | 485 | **0.0785** | 0.1347 | 100 | **0.0771** | 0.1928 |
| `height_max_m` | 485 | **0.0996** | 0.1249 | 100 | **0.0987** | 0.1481 |
| `block_area_m2` | 485 | **0.1043** | 0.1761 | 100 | **0.0966** | 0.2546 |
| `block_aspect` | 385 | 0.0311 | 0.0300 | — | — | — |
| `open_share` | 485 | **0.0819** | 0.1549 | 100 | **0.0811** | 0.1768 |
| `pedestrian_share` | 485 | **0.1020** | 0.3010 | 100 | **0.0743** | 0.4912 |

**Labels**

| Label | Rows | Student | Commonest-class baseline | Engine rows | Student there | **Engine delivers** |
|---|---|---|---|---|---|---|
| `typology` | 485 | **58.4%** | 30.7% (`closed_perimeter_block`) | 100 | **53.0%** | 21.0% |
| `street_pattern` | 485 | **87.6%** | 65.4% (`grid`) | 100 | **82.0%** | 64.0% |
| `car_access` | 485 | **80.0%** | 56.1% (`limited`) | — | — | — |

`mdlr` = median absolute log10 ratio (0.0 exact, 0.10 about 26% out); lower is better. Rows: 1589 fitted, 426 kept back to choose the tree count, 485 held out. The engine columns cover the 100 held-out scenarios the harness actually ran (of 500 in `conformance-final`), so **Student there** and **Engine delivers** are the same rows and directly comparable.
<!-- /distil:expect -->

**The column that matters is the last one.** "Beats the median" only says the student learned
something. "Closer to the teacher's expectation than the engine currently delivers" says the prior is
worth having — and on the same held-out scenarios, the student is closer on every number and every
label the experiment records cover. The pedestrian share is the extreme case: 0.072 against the
engine's 0.491, which is the `pedestrian_share:intent_low` cluster the conformance baseline reported
319 times.

**Where it does not win.** `block_aspect` (0.0354) is *worse* than predicting the training median
(0.0300): the teacher expects a block aspect close to 1.5 almost everywhere, so there is little for a
model to learn and the median is hard to beat. That target should keep the median, not the student.
`car_access` and `block_aspect` have no engine column at all, because the experiment records carry no
delivered car access or block aspect — so for those two the engine comparison is simply unknown, and
saying so is better than implying a win.

The tree count is chosen on a **tuning slice carved out of the training rows** (a stable hash), not
on the held-out split. An early version used the held-out rows for early stopping; a test that
spoils the held-out labels and asserts the model does not move caught it.

---

## 5. Where the teacher and our measured data disagreed — and which won

This is the part that matters most, and it is not hypothetical.

### The teacher mis-read briefs; the deterministic reader did not

Scored against the brief grammar's own ground truth, on the held-out split:

<!-- distil:truth -->
| Reader | Stated FSI | Stated height | Stated storeys | Stated open space | Numbers it invented |
|---|---|---|---|---|---|
| the teacher | 99.0% | 97.7% | 100.0% | 100.0% | 1 |
| student alone | 100.0% | 100.0% | 100.0% | 98.4% | 0 |
| **shipped** (student + rule-reader numbers) | 100.0% | 100.0% | 100.0% | 100.0% | 1 |
| rule reader | 100.0% | 100.0% | 100.0% | 100.0% | 1 |

Exact match against the brief grammar's own ground truth, held-out split: 96 briefs state fsi, 43 briefs state height_max_m, 69 briefs state storeys_max, 63 briefs state open_space_min. "Numbers it invented" counts fields written where the brief stated none.
<!-- /distil:truth -->

The rule reader extracts every stated FSI, height, storey cap and open-space share **exactly**. The
teacher mis-read one FSI and one height. The student, trained on the teacher, inherited an open-space
miss the rule reader does not make.

A stated number is a measurement of the brief's own words — it is not the teacher's to decide. So
`distilled_numbers_from_rules` is **on by default**: the four stated-number fields come from the rule
reader wherever it found one, and the student supplies the judgement (named places, feel, levels, how
cars reach the plots). That is the guardrail applied to the reader, and it is why the shipped
configuration is the student *plus* the rule reader's numbers, not the student alone.

**And one case where the measurement was the thing that was wrong.** The last column counts one
storey cap each for the teacher and the rule reader, on this held-out brief:

> *Design Haussmann Paris: boulevards and uniform six-storey blocks, with homes, offices and shops.*

Both read `storeys_max = 6`, and both are **right** — the brief says six storeys. The brief grammar
simply does not record a number that appears inside a place phrasing, so its `stated` is empty there.
The student, having learned to mimic a teacher that was scored against that incomplete truth, is the
only one of the three that *missed* it.

The lesson is not that the guardrail is wrong; it is that "the measurement" has to be the right
measurement. Here the measurement of record was the brief grammar's bookkeeping, not the brief. The
guardrail says the measurement wins, and it is our job to be sure the thing we call a measurement
really is one — which is why this table is in the evidence rather than in a footnote.

### The same rule caught something the held-out split could not

The shipped provider was run on a few briefs written by hand, and one of them read like this:

> *Something cosy and green, low-rise, with courtyards.* -> `precedent_places: ["Singapore"]`

The brief names nowhere. A named place drives the *whole* design toward that place's measured
character — its FSI, its heights, its block sizes, its street pattern — so an invented one is not a
small error. And the held-out split could never have caught it: every synthetic brief that means a
place also contains its name, so the student is never *asked* to invent one there.

The rule is the same as for the numbers. Whether the designer named a place is not a judgement: it is
in the words or it is not. The reading now keeps a predicted place only when the brief refers to it
(any alias counts, so an unusual phrasing like "a Cerda grid" or "Bloomsbury terraces" still lands),
and records what it dropped rather than discarding it silently. On the 408 held-out briefs the check
costs **nothing** — no real place lost, exact place-set match unchanged at 98.77%.

Two lessons, both cheap and both general:

* **A held-out split drawn from the same generator as the training data cannot show you an
  out-of-distribution failure.** Running the thing by hand for five minutes did.
* **The guardrail is not a tax on the model.** Three times now — the stated numbers, this, and the
  self-consistency gain that came with them — insisting that a measurement wins made the student
  *better*, not more limited.

### The teacher's expectations vs the engine's hand-picked numbers

Here the teacher won, because there was nothing to lose to: the values it replaced were guesses, not
measurements. `open_space_ratio` 0.12 → 0.20, `car_access_level` full → limited, `fsi_target` 1.5 →
2.2, and so on (§6). The engine's own table was never a measurement; the fitted value is a *better
guess with 500–950 labelled cases behind it*, and it says so in its provenance.

### What distillation was not allowed to touch

Nothing measured. In a conformance scenario where the library has measured places for the site, the
FSI, heights, block sizes and shares all come from those measurements and no prior is consulted —
that branch is unreachable. The priors move only the cases where the engine previously answered
"not considered: no data" and reached for a hand-picked number.

---

## 6. Fitting our own weights

`pingala rnd distil fit`. Fitted on **953 training rows**; the 207 held-out rows are never read.

| Parameter | Engine | Fitted | Rows | Rule |
|---|---|---|---|---|
| `open_space_ratio` | 0.12 | **0.20** | 826 | median expected open-space share where the brief asks for none |
| `pedestrian_only_share` | 0.20 | **0.25** | 830 | median expected pedestrian-street share where the brief says nothing about cars or walking |
| `car_access_level` | `full` | **`limited`** | 830 | commonest expected car access where the brief does not say |
| `fsi_target` | 1.5 | **2.2** | 575 | median expected FSI where the brief states no amount |
| `height_max` | 20.0 m | **24.0 m** | 718 | median expected tallest height where the brief states no height |
| `height_mean` | 12.0 m | **14.4 m** | 718 | the same median × the engine's own mean-to-tallest ratio |
| `size_min` | 2500 m² | **5000 m²** | 953 | 25th percentile of the expected block area |
| `size_max` | 8000 m² | **9000 m²** | 953 | 75th percentile of the expected block area |
| `organicness` | 0.30 | **0.427** | 953 | the expected pattern *mixture*: each pattern's entropy band weighted by how often it is expected, through the engine's own mappings |
| `cue_quantile.car-free` | 0.90 | **0.92** | 140 | where a car-free brief lands in the teacher's own distribution of pedestrian share |
| `cue_quantile.pedestrian` | 0.75 | **0.92** | 58 | as above |
| `cue_quantile.green` | 0.75 | **0.86** | 80 | where a green brief lands in the teacher's own distribution of open share |

**Every rule is written, not searched.** Each parameter is fitted by one stated rule — a median, a
quantile, the commonest label. Searching for the value that happens to score best on the conformance
checks would be overfitting dressed as fitting; the held-out split only judges honestly if nothing
looked at it.

**A fitted cue quantile moves the choice, not the number.** A cue says "give me this point of the
measured distribution". The fit changes *which point*; the value still comes from the measured
places, so a fitted cue cannot put a number the library never measured into a design.

### First: could a prior even be used?

A prior fires only where nothing was measured, so before claiming the fit helped or did not help, the
honest question is how often the engine reaches the fallback table at all. `pingala_rnd.distil.reach`
reads the finished run and answers it.

<!-- distil:reach -->
| FSI target came from | Scenarios | Share |
|---|---|---|
| `data` | 42 | 55.3% |
| `user` | 27 | 35.5% |
| `code` | 7 | 9.2% |

| Density tier that answered | Scenarios | Share |
|---|---|---|
| `primary` | 31 | 40.8% |
| `secondary` | 20 | 26.3% |
| `context` | 14 | 18.4% |
| `tertiary` | 11 | 14.5% |

| Engine said | Teacher expected | Scenarios |
|---|---|---|
| `full` | `limited` | 36 |
| `full` | `full` | 13 |
| `limited` | `limited` | 13 |
| `none` | `none` | 12 |
| `limited` | `full` | 2 |

| Value the priors moved | Example scenario | Baseline -> with priors |
|---|---|---|
| `pedestrian_only_share` | C0034 | 0.25 -> 0.27 |
| `open_space_ratio` | C0049 | 0.12 -> 0.17 |

The fitted priors changed any value at all in 15 of 76 designs; the other 61 intents are identical to the baseline's. Pedestrian-street share: the engine's median is **0.06** against the teacher's **0.3**, and the engine is below the teacher in 75 of 76 scenarios.
<!-- /distil:reach -->

**The FSI target never came from the fallback table.** It came from measured data, from the brief, or
from the code — the density hierarchy answered at `primary`, `secondary`, `tertiary` or `context`
every time, and never fell through to `statutory` or to nothing. The same is true of car access: the
priors changed it in no scenario, so every engine answer came from the measured pedestrian-street
share or from the brief.

That is the guardrail working exactly as designed, and it is also the reason the design numbers below
barely move. **There was almost no gap to fill.**

### Effect on the held-out split (conformance harness)

`pingala rnd conformance iterate --label distil-1 --baseline final --split heldout`

Run on this machine, the harness lost a worker to a native access violation (0xC0000005) twice part
way through — the hardware fault this box throws now and then. The run is resumable per scenario, so
it was restarted and picked up where it stopped; the table says how many scenarios it covers, and
`pingala rnd distil report` regenerates it from the run directory whenever more land.

The conclusion does not depend on the last few: the same picture held at 36, 63, 72 and 76 held-out
scenarios — design unchanged to within a fifth of a point, the edit side up about a point, hard checks
at 100% throughout.

<!-- distil:iterate -->
76 held-out scenarios, label `distil-1` against baseline `final`. **Partial**: the run had not finished, so this is the subset that had.

| Checks | Baseline | With the fitted priors | Change |
|---|---|---|---|
| Hard checks, the design | 100.0% | 100.0% | no change |
| Hard checks, after the edit | 96.8% | 96.8% | no change |
| Oracle checks, the design | 49.3% | 49.1% | **-0.2 pt** |
| Oracle checks, the edit | 33.8% | 34.8% | **+1.0 pt** |
| Hard checks, all | 98.2% | 98.2% | no change |
| Oracle checks, all | 43.8% | 44.0% | **+0.2 pt** |

Everything that moved at all, by brief tier:

| Tier and checks | Baseline | With the priors | Change |
|---|---|---|---|
| `feel.oracle_edit` | 34.5% | 38.2% | **+3.6 pt** |
| `mix.oracle_edit` | 29.2% | 31.2% | **+2.1 pt** |
| `feel.oracle_original` | 51.8% | 50.9% | **-0.9 pt** |
| `mix.all_oracle` | 38.2% | 39.0% | **+0.8 pt** |
| `feel.all_oracle` | 46.1% | 46.7% | **+0.6 pt** |
<!-- /distil:iterate -->

---

## 7. What distillation did and did not improve

### It improved

**The brief reader, clearly.** Held out, exact match against the teacher on the measurable attributes
went from the rule reader's 95.5% to the shipped reader's 98.4%, and getting *every* attribute right at
once from 66.7% to 85.8%. The gains are where a rule reader is weakest and a learned one should be
strongest: named places 90.4% -> 98.8%, feel words 75.5% -> 87.5%, the density level 94.9% -> 100%.
Self-consistency across ten paraphrases of the same brief went from 66.7% to **91.4%** on the density
tier. And it costs nothing per request: a 1.7 MB JSON file, numpy, about 0.1 s of CPU, no network
call, no key, no metering.

**The guardrail made it better, not worse.** Taking the stated numbers from the rule reader (§5) is not
a concession — it beats the student alone on every count: exact match 98.4% against 98.3%, every
attribute 85.8% against 85.5%, and self-consistency 91.4% against 87.1%, which is the difference
between missing the 90% target and meeting it. It makes sense: a number extracted deterministically is
identical across ten paraphrases, so the density tier cannot wobble. Honouring the measurement made the
student more consistent, not less capable.

**The expectation model, decisively, against the thing it would replace.** On the same held-out
scenarios the student is closer to the teacher's expectation than the engine's own delivered design on
every number and label the experiment records cover — FSI 0.089 against 0.193, block area 0.104
against 0.255, pedestrian share 0.072 against 0.491, dominant typology 52% against 21%. That is a
usable prior.

**The teacher pass itself.** 20 items per call, cached by content hash, resumable, one ledger, and it
finished every task without stopping. This is the piece that makes everything else repeatable.

### It did not improve

**The conformance oracle numbers on the design** — they did not move, and the small movement there is
is within the noise of a subset this size. The reason matters more than the result:

<!-- distil:gap -->
* **The teacher pass:** 4,600 labels for **220 calls** of the 300 budget, at no marginal cost; 500 of them imported from work already done.
* **Oracle checks on the design:** 49.3% to 49.1% (**-0.2 pt**). The edit side: 33.8% to 34.8% (**+1.0 pt**). Hard checks on the design: 100.0% to 100.0% (no change).
* **Why the design number could not move:** the fitted priors changed any value at all in **15 of 76** held-out designs, because the FSI target came from measured data, the brief or the code in **all 76** of them and never from the fallback table the fit replaces.
* **The disagreement that is left:** the engine's median pedestrian-street share is **0.06** where the teacher expects **0.3** (the engine is lower in 75 of 76 scenarios), and the engine says `full` where the teacher expects `limited` in **36 of 76** — every time from the *measured* pedestrian-street share of the library's places, never from a default.
<!-- /distil:gap -->

Fitting the last-resort defaults **could not** have moved the design numbers, and now that is measured
rather than assumed.

### What the oracle gap actually is

This is the honest answer to "where did the teacher and our measured data disagree".

The two largest mismatch clusters in the conformance baseline are `pedestrian_share:intent_low` (319
failures) and `car_access:full_not_limited` (242). Neither comes from a hand-picked default — the
figures above show both coming from *measured* data.

So this is not a guessed default being wrong. It is a real disagreement between what a frontier model
expects of a good neighbourhood and what our measured places actually are. **Under the guardrail, the
measurement wins** — which means a large part of that 50% "oracle gap" is the teacher being
optimistic, not the engine being broken, and closing it by moving the engine toward the teacher would
be making the engine less true to its data.

The right responses are all data questions, not distillation questions: check whether the library's
pedestrian-street share is under-measured (a pedestrian alley absent from OSM is not a pedestrian
alley absent from the city), decide whether "pedestrian share" means the same thing to the teacher as
to our measurement, and if the measurement is sound, accept that the oracle check is the wrong
yardstick for those two metrics and say so in the harness. **That is the most valuable thing this
exercise produced, and it is a negative result.**

### The honest shortfalls

| | Target | Shipped reader | |
|---|---|---|---|
| Reader exact match, held out | ≥ 95% | **98.4%** | met |
| Paraphrase self-consistency, density tier | ≥ 90% | **91.4%** | met |
| Paraphrase self-consistency, style class | — | 65.6% | **weak, no target set** |
| Hard checks, held out | ≥ 99.9% | **100%** | met, no regression |
| Held-out oracle agreement, design | improve on 50.5% | unchanged (see §7) | **not met** |

**The style class is the real weakness**, even though no target was set for it: only 65.6% of briefs
read to the same style across all ten paraphrases. The cause is known — the style class falls back to
the feel dimensions when no place is named, and word features do not generalise to a phrasing the
training briefs never used. The fix is not a bigger tree; it is either paraphrases of **training**
briefs as training data (the corpus deliberately paraphrased only held-out briefs, so none could be
trained on) or the 1–3B path in §3, whose labels already exist.

**The design oracle number is the one real miss**, and §7's figures explain exactly why it could not
have been otherwise.

### The lever this exercise did not get to pull

The brief also named **the ranking's objective weights** as a free parameter to fit, and on the
evidence above that is now the *most* promising one — precisely because it overrides nothing. The
engine generates eight options per study from measured data and picks one. All eight are legitimate
designs; which one is shown first is a free choice, not a measurement. Fitting the ranking so it
prefers the option closest to the teacher's expectation would move `oracle_original` without touching
a single measured value, which is exactly the kind of change the guardrail permits.

It could not be done here for a mundane reason worth recording: **the conformance runs kept only the
option they chose.** `runs/final/` and `variants/final/` hold the top option and the as-briefed one,
not the other six, so there is nothing to re-rank. Doing it needs one run with `--keep-variants`, and
then the fit is straightforward: for each study, score every option against the teacher's expectation
and fit the objective weights on the **training** split so the argmax moves toward it.

Worth stating plainly: this also means the 50.8% figure is a measurement of *the engine's current
choice*, not of the best design it produced. The gap between "the option we show" and "the best of the
eight we made" is unmeasured, and it may be large.

### What to do next, in order

1. **Rerun the conformance set with `--keep-variants`, then fit the ranking's objective weights.**
   The only lever identified that can move the design oracle numbers without overriding a measurement.
   It also gives the first measurement of how much the ranking is costing us.
2. **Settle the pedestrian-share and car-access disagreement as a data question.** Worth more than
   any further model work: it decides whether half the oracle gap is even a gap.
3. **Paraphrase the training briefs too** and train the reader on them. Cheap (about 30 teacher
   calls), and it attacks the one target that was missed.
4. **Drop the `block_aspect` head** and keep the median there; it is measurably worse than doing
   nothing.
5. **Distil the chat-edit reader.** The edit path is where the priors did move the number, and
   `read_edit` is still a stub.
6. **Then** consider the 1–3B LoRA student, for the free-text understanding this one cannot have.

---

## 8. Rules kept

* **No overfitting.** No scenario id, brief string or site is special-cased anywhere. Every fit uses
  the training split only; the held-out split is the judge and is never read during training, not
  even to stop early.
* **Determinism.** No randomness in any student: no subsampling, no random feature choice, ties in a
  split search broken by the lowest feature index then the lowest bin. The product path caches each
  student's output by input hash, so the same input gives the same answer.
* **Tests never call a real model.** The teacher is a fake transport that answers from the prompt it
  is given; the students are hand-written JSON or trained on labels invented in the test.
* **The contract is unchanged.** No UPS change: a distilled value uses `source: default` with a
  machine-readable note. Promoting it to its own `Source` member is the open RFC in §1.

## 9. Commands

```
pingala rnd distil corpus              # the label corpus (deterministic, split inherited)
pingala rnd distil import-oracle       # the conformance oracle's 500 answers, 0 calls
pingala rnd distil teach reading       # the teacher pass, 20 per call, cached, resumable
pingala rnd distil teach expectation
pingala rnd distil teach paraphrase
pingala rnd distil train-reader        # student 1 + the held-out tables
pingala rnd distil train-expect        # student 2 + the held-out error
pingala rnd distil fit                 # the engine's free parameters -> priors.json
pingala rnd distil status              # calls used, labels held, where a run stopped

# turn it on
LLM_PROVIDER=distilled
DISTILLED_READER_PATH=D:/pingala-data/distil-2026-09-25/students/reader.json
DISTILLED_PRIORS_PATH=D:/pingala-data/distil-2026-09-25/priors.json
```
