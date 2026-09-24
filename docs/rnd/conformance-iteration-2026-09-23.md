# Conformance iteration, 2026-09-23: the hard failures and the edit path

**What this is.** The fix-and-measure loop run against the conformance harness
([spec](conformance-spec.md)) on the [2026-09-23 baseline](conformance-baseline.md). Scope: the
**hard** checks (what the brief or the edit states, plus the safety floors) and the **edit path**.
The oracle clusters — pedestrian share, car access, FSI where nothing is stated, block size,
typology — were deliberately left alone; they are a separate pass, and they are data and
weighting questions, not readings.

**Where:** `D:/pingala-data/rnd/conformance-2026-09-22/`, labels `fix-1`, `fix-2`, `fix-4`, `fix-5`,
`final`. The scenario file (sha256 `cc74bc20c07db10d`) and the oracle answers (prompt digest
`cc7738ba8b5b`) are untouched, so every number below is on the same 500 scenarios and the same
oracle answers. Checks are at version **1.1.0**; where a before/after is given, both sides are
scored with 1.1.0 so the delta is the engine's, not the checks'.

**Rules kept.** No scenario id, brief string or site is special-cased anywhere; every fix is a
general rule with unit tests. The safety floors, determinism per seed, provenance on every value
and Comply-mode code binding are unchanged. No new data was collected, the schema did not change,
and no test calls a real model.

## The fixes

| # | Cluster | Root cause | What changed | Before → after (affected checks) |
|---|---|---|---|---|
| 1 | `hard:original:*:not_read` — a stated value never reaches the intent (33 checks) | `services/intent/src/pingala_intent/signals.py:478` (height), `:489` (open space): the reader's patterns covered only a few phrasings | `read_height_max_m` widened; new `read_storeys_max` and `read_open_space_share`; "change the FSI to N"; a stated *upper* bound on open space is no longer read as a floor; contradictions recorded as reader notes. English only, and said so. | stated height cap **19/32 → 31/32** (held out 1/3 → 3/3); stated open space **10/30 → 27/30** (1/5 → 4/5); tallest reaches the stated height 10/11 → 16/16; the edit keeps the brief's open space 10/20 → 20/20; contradiction surfaced 10/16 → 15/16. Subset total **553/639 → 621/653** |
| 2 | `hard:original:contradiction.surfaced:not_surfaced` (9) and the 2-storey brief error (1 error + 2 safety failures) | `services/intent/src/pingala_intent/conflicts.py:538` — conflicts were only `brief_vs_code`; `services/intent/src/pingala_intent/builder.py:632` — a 2-storey cap scaled `height_mean` to 2.9 m, below the UPS floor of 3 m | `conflicts.add_brief_conflicts`: the stated density against the brief's own height / storey / open-space statement, and car-free asked together with car access; every place a cap scales the mean keeps it at the floor (`builder`, `conflicts.apply_limits`, `mock.apply_limits`) | contradiction surfaced **30/35 → 35/35** (held out 7/7); safety: heights present 86/87 → 87/87; **run errors 1 → 0** |
| 3 | `hard:edit:edit_applied:edit_not_understood` (170) — `set_open_space` and `smaller_blocks` at 0% | `services/intent/src/pingala_intent/mock.py:356` (`EDIT_RULES`) and `stated_edits.py` — whole edit kinds had no pattern; `services/rnd/src/pingala_rnd/conformance/editpath.py:38` — the harness never passed the measured library, so a place edit had nothing to work from | a stated open-space share read like a stated FSI; new rules for smaller / bigger blocks; the missing wordings for "make it greener", "remove cars", "less green"; an edit that cannot be honoured says why; the edit path now passes `library` and `corners` as `pingala_intent.app` does | **edit applied 44/87 → 82/87** (held out **17/41 → 39/41**); edit: stated open space 0/0 → 8/8; edit: block size moved down 0/0 → 6/9; the edit keeps the brief's open space 10/18 → 26/26. Subset total **744/832 → 1016/1039** |
| 4 | `hard:original:open_min:kernel_below` — the delivered open space falls short of the intent's (9 of 499 designs) | `libs/kernel/src/pingala_kernel/stages/s3_parcels.py:307` — the fill skipped a block when what was still needed was more than one carve may take (40% of a piece), so with no whole block fitting either it gave up | the fill takes what a carve may take and comes back for the rest; whole blocks still preferred, one carve per block, catchment budget and safety floors untouched | designs more than 2 points short of their intent's ratio 3 → 2 on the subset; C0142 0.536 → 0.599 of 0.6, C0465 0.417 → 0.458 of 0.45, C0113 0.287 → delivered |
| 5 | `hard:original:height_cap:kernel_exceeds` — a stated cap exceeded | `libs/kernel/src/pingala_kernel/stages/s4_massing.py:1415` — `typology_podiums` (no code pack) lifted a tower by the podium's height with no cap guard, unlike `add_podiums` | the podium is refused when it would push its tower past the cap | stated height cap **5/7 → 7/7** on the eight podium scenarios; C0101 57.6 m → 54.4 m of 56 m, C0237 102.4 m → 99.2 m of 100 m |
| 6 | `hard:edit:height_cap:kernel_exceeds` — the same cap broken after an edit | `libs/kernel/src/pingala_kernel/stages/s4_massing.py` — a podium is refused at the height the tower has *then*; the top-up that follows can still add floors | once the massing has settled, a tower standing above the cap on a podium loses the podium and stands on the ground; floor area is untouched (podium floors are parking, free of FSI) | C0143 32.0 m → 28.8 m of a stated 30 m with the achieved FSI unchanged (1.199 → 1.200); stated height cap 2/4 → 4/4 and the edit's height cap 1/1 → 3/3 on the six podium scenarios |
| C | Three checks scored the engine unfairly | `services/rnd/src/pingala_rnd/conformance/checks.py` | see [the spec](conformance-spec.md#checks-110-what-changed-and-why) | **28 of 316 failing hard checks** were the checks' own fault (4,081 → 4,109 passes on the *same* baseline runs) |

Fixes 2, 3 and 4 were measured in one run (`fix-2`, 87 scenarios, 41 held out) because they are
in the same working tree; they touch disjoint checks, so the attribution above is by check, not
by guess. Fix 1 was measured on its own (`fix-1`, the 56 scenarios whose reading changes), fix 5
on `fix-4` (8 scenarios) and fix 6 on `fix-5` (6 scenarios). Fix 6 was found by reading the
partial `final` run: the guard of fix 5 was necessary but not sufficient, so the full run was
thrown away and started again with fix 6 in, rather than shipping a number the code no longer
matched.

## The full run against the baseline

500 scenarios, 500 edits, the rule readers, 8 options per study, the top option as the headline.
`runs/final/`, `reports/report-final.json`, `reports/final-tables.md`. **Both columns are scored
with checks 1.1.0**, so the baseline column is not the one published in
[the baseline doc](conformance-baseline.md) (which used 1.0.0): 28 of its failures were the
checks' own fault and are counted as passes on both sides here.

| | Baseline (2026-09-23) | **This run** |
|---|---|---|
| Hard checks, the design | 97.5% (2,213/2,270) | **99.9% (2,273/2,276)** |
| Hard checks, after the edit | 89.1% (1,896/2,127) | **97.2% (2,829/2,909)** |
| Hard checks, **held out**, the design | 97.8% (441/451) | **100.0% (454/454)** |
| Hard checks, **held out**, after the edit | 87.3% (356/408) | **97.2% (563/579)** |
| Scenarios with every design check passing | 454/500 (90.8%) | **497/500 (99.4%)** |
| Scenarios whose edit passes every hard check | 272/500 (54.4%) | **421/500 (84.2%)** |
| Edits applied at all (rule fallback) | 325 (65.1%) | **479 (95.8%)** |
| Edits the reader could not read | 170 | **2** |
| Run errors | 1 | **0** |
| Oracle checks, the design | 50.5% | 50.7% (1,807/3,565) |
| Oracle checks, the edit | 39.7% (1,210 judged) | 36.5% (670/1,836 judged) |

Held out and training agree to a tenth of a point on the design checks and exactly on the edit
checks, so none of this is tuned to the training half.

### The checks the loop was aimed at

| Check | Baseline | **This run** |
|---|---|---|
| Stated max height (cap) | 76.3% (45/59) | **100% (59/59)** |
| Stated max height / storeys (tallest reaches it) | 78.8% | **100%** (21/21 and 52/52) |
| Stated open space | 67.1% (47/70) | **97.1% (68/70)** |
| Contradiction surfaced | 79.5% (35/44) | **100% (45/45)** |
| Safety: heights present, the design | 99.6% (497/499) | **100% (500/500)** |
| Edit applied | 65.1% (325/499) | **95.8% (479/500)** |
| Edit: open space | 72.7% (32/44) | **100% (79/79)** |
| Edit: stated height / storeys | 97.5% | **100%** (89/89 and 124/124) |
| Edit: stated FSI | 97.8% | 98.6% (215/218) |
| Edit: direction (more green, denser, ...) | 71.5% (93/130) | 71.3% (134/188) |

### The edit kinds (rule fallback, all 500)

| Edit | n | Applied, baseline | **Applied, now** | Hard (edit), now |
|---|---|---|---|---|
| set_storeys | 67 | 100% | 100% | 100% |
| set_height | 48 | 70.8% | **100%** | 100% |
| car_free | 34 | 76.5% | **100%** | 100% |
| more_green | 60 | 61.7% | **100%** | 94.7% |
| smaller_blocks | 35 | **0%** | **100%** | 93.1% |
| set_open_space | 20 | **0%** | **90%** | 98.3% |
| set_fsi | 77 | 57.1% | **90.9%** | 98.3% |
| place | 66 | 36.4% | **81.8%** | 95.1% |
| denser / less_dense / taller / lower | 93 | 100% | 100% | 95-99% |

The oracle rate on edits falls from 39.7% to 36.5% because far more edits now apply: 1,836 edit
effects are judged where 1,210 were before, and an edit that moves something can still move it by
the wrong amount. On the *same* footing — the design's oracle checks, which do not depend on
whether an edit applied — the rate is unchanged (50.5% -> 50.7%). The oracle clusters were out of
scope for this pass.

### What is left, in full

132 hard checks fail out of 5,196 evaluated. They are:

- **54 direction checks** ("more green", "taller", "denser", "smaller blocks"): the family
  described below — the edit moves the intent, the intent is a bound the design is already
  inside.
- **21 `edit.applied`**, none of them a reading failure any more:
  - **11** are "Copenhagen-style perimeter blocks please", where the library holds five
    Copenhagen places and none leads, so the edit answers *"Copenhagen: 5 measured places and
    none leads; name a neighbourhood to take its block form."* rather than guessing. A data
    question (which place leads a city), not a reading one.
  - **7** are Comply-mode FSI ceilings: *"The built intensity (FSI) stops at 2.2: that is the
    most the building rules allow."*
  - **2** are edits the brief had already satisfied ("30% open space" on a brief that already
    says 30%) — a no-op the scenario generator could not see before the reader read the brief's
    share. The reply should say "it is already 30%"; it still says "we couldn't turn that into a
    design change".
  - **1** is a genuine miss.
- **2 stated open space** (C0148 0.567 of 0.6, C0245 0.422 of 0.45): the fill gets closer than
  it did but still stops 3 points short on two sites.
- **1 stated FSI**, **3 edit FSI**, **2 `edit.floor.heights`** and **2 `edit.keep.*`**: all on
  place edits that set a very large measured block size (Amsterdam's canal ring at 11,005 m2),
  after which some plots hold no building at all.

## What was not fixed, and why

**1. A relative edit moves the intent, but the intent is a bound the design is already inside.**
This is one family, and it is what is left of the direction checks ("more green", "taller",
"denser"). Three worked examples from the `fix-2` run:

- **C0035** "At least 25% green open space" + "add more parks": the edit raised
  `open_space.ratio` from 0.25 to 0.30, exactly as asked. The design already delivered 0.514,
  because the option the optimiser shows first carries more open space than the intent's floor.
  Nothing moved.
- **C0199** "Bloomsbury-style terraces and squares. FSI 7.6. Up to 44 floors" + "add more parks":
  ratio 0.05 → 0.10, delivered 0.383 → 0.381.
- **C0056** "FSI 6.3, max 3 storeys" + "taller buildings": `height_max` 9.6 m → 12.0 m, which is
  still three whole floors (12.0 / 3.2 = 3.75), so the building stayed at 9.6 m. The relative
  step is smaller than one storey.
- **C0301** "No building above 82 m" + "lower buildings": the cap came down 82 m → 65.6 m, but
  the design was only 64.0 m to begin with, so lowering the cap changed nothing.

The honest fix is for a relative edit to move from **what was delivered**, not from the intent's
bound, and to take at least one whole storey when it is a height. That means the edit route
reading the current variant's measured values, which it does not do today (it sees the intent and
the editable-parameter catalogue). It is a real change to the edit contract and wants an RFC, so
it was left alone rather than half-done.

**2. "The tallest does not use the allowed height" where a safety floor binds.** After the check
correction (below), what is left is the engine genuinely giving up floor area on small plots:
C0406 ("like Manhattan. No building above 160 m") cuts a small site into **two** plots, builds on
18% of it and reaches 48 m of the 160 m allowed, because the spacing that grows with height
leaves no floor plate higher. The only way to use the allowed height there is to draw bigger
plots (amalgamate), which is a deep change to stages 3 and 4 with a wide blast radius. Left for
its own pass, with the evidence above.

**3. Place edits that resolve to no measured place.** The harness now passes the library, and
every place the edit grammar uses resolves against the R&D library copy. Where a place's *lead*
has no measured block form the edit still says so rather than changing the design. That is a data
question (the oracle pass), not a reading one.

**4. The oracle clusters.** Out of scope by instruction: pedestrian share, car access, FSI where
nothing is stated, block size and typology. They are four data questions and one kernel question.

## Checks that are wrong

Three were wrong and are fixed in checks 1.1.0, listed in
[the spec](conformance-spec.md#checks-110-what-changed-and-why) with the evidence: the reach
check asked for a height its own cap forbids; the reach check ignored the caps the stated-FSI
check accepts; and a stated amount that the code capped was reported as "not read".

**One more is arguable and was left alone.** `edit.applied` counts an edit as failed unless it
changed the intent. In Comply mode an edit can be understood perfectly and still be impossible:
C0013 "FSI 4 please" on a site where DCPR permits 2.2 answers *"The built intensity (FSI) stops
at 2.2: that is the most the building rules allow."* — which is exactly what the owner asked for
("an edit that cannot be honoured must say so"), and it is scored a failure. 5 of the 87 `fix-2`
scenarios are in this state, all of them Comply, all of them naming the binding code cap.

It was not changed because the same `no_change` status also covers an edit the rules half-read,
and loosening the check would hide that. The right change is probably a third outcome —
*understood, refused, with a reason* — counted apart from *not understood*. That is the owner's
call, so it is reported rather than taken.
