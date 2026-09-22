# Conformance baseline, 2026-09-23: 500 scenarios, 500 edits, Claude as the reference

**What ran:** the conformance harness ([spec](conformance-spec.md)) on `003-policy-lab` after the
RFC-0020 engine fixes (stated values bind, named places drive the form, stated chat edits).
Kernel 0.9.0, UPS 1.11.0, rule brief reader, 8 options per study (1 improvement round), the top
option as the headline.

**Where:** `D:/pingala-data/rnd/conformance-2026-09-22/` (outside the repo). Inputs: the area
bundles and R&D library built from the read-only Data Hub copy; the live `datahub.db` was never
opened.

| | |
|---|---|
| Scenarios | 500 (tiers: numbers 150, place 110, feel 80, mix 75, contradiction 45, site-only 40) |
| Sites | 500 R&D sites in 55 cities, 12 of them replaced by the Mumbai demo site; 101 DCPR sites |
| Modes | Explore 425, Comply 75 (all on DCPR sites) |
| Split | held out 100 (20% of every tier), training 400 |
| Edits | 500, one per scenario, 12 kinds |
| Checks | 5,531 hard checks written into the scenario file; 2,264 + 2,126 judged on this run, plus 4,769 oracle checks |
| Runs done | 499 of 500 (1 deterministic error, below); 0 native crashes (`faults.log` empty) |
| Run time | 13.2 CPU-hours: mean 95 s a scenario (median 40 s, max 1,276 s), 3 workers |
| Claude oracle | 500 of 500 scenarios answered, **54 CLI calls** (10 per call, all cached) |
| Claude edit reader | a 36-scenario sample (3 per edit kind), **36 CLI calls** |
| CLI calls used | **90 of the 120 budgeted** |

## Headline pass rates (top option)

"Hard" = what the brief or the edit states, plus the safety floors. "Oracle" = Claude's
expectation with a tolerance band (checks a hard check already covers are excluded).
"Before" is the same 500 scenarios, checks and oracle answers on the pre-fix engine (label
`prefix`, run 2026-09-22 21:05–23:16).

| | Before the fixes | **This baseline** |
|---|---|---|
| Hard checks, the design | 91.9% (2,111/2,297) | **97.0% (2,196/2,264)** |
| Hard checks, after the edit | 71.7% (1,010/1,408) | **88.7% (1,885/2,126)** |
| Oracle checks, the design | 48.5% | **50.5% (1,797/3,559)** |
| Oracle checks, the edit | 37.4% | **39.7% (480/1,210)** |
| Scenarios with every hard check passing | 71.8% | **88.0% (440/500)** |
| Scenarios whose edit passes every hard check | 21.7% | **52.5% (262/499)** |
| Edits applied at all (rule fallback) | 35.9% (179) | **65.1% (325)** |
| Stated FSI met within ±5% | 52 | **186** (plus 145 explained by a cap) |

The as-briefed option (the intent unchanged, no optimiser search) scores 95.5% / 87.3% on the
hard checks: the option ranking is not what carries the result.

### Per tier, split and mode (top option)

| Group | Hard (design) | Hard (edit) | Oracle (design) | Oracle (edit) |
|---|---|---|---|---|
| numbers | 96.5% | 89.3% | 51.7% | 43.3% |
| place | 100% | 89.2% | 51.9% | 36.8% |
| feel | 100% | 90.0% | 48.9% | 40.8% |
| site-only | 100% | 89.3% | 49.4% | 37.9% |
| mix | 96.4% | 86.3% | 47.6% | 33.3% |
| contradiction | 91.8% | 86.4% | 52.4% | 44.5% |
| **held out** | **96.9%** | **86.3%** | **50.0%** | **35.7%** |
| training | 97.0% | 89.2% | 50.6% | 40.6% |
| Explore | 96.9% | 89.3% | 51.7% | 40.3% |
| Comply | 97.2% | 85.5% | 43.8% | 34.8% |

Held out and training agree closely, so nothing in the harness is tuned to the training half.
The place, feel and site-only tiers have 100% hard rates because those briefs state no numbers:
only the safety floors and the mode checks apply there. The oracle rates carry those tiers.

### Per check type (top option)

| Check | Pass | Fail | n/a | Rate |
|---|---|---|---|---|
| Safety: spacing | 499 | 0 | 0 | 100% |
| Safety: workable streets | 499 | 0 | 0 | 100% |
| Safety: heights present | 497 | 2 | 0 | 99.6% |
| Stated FSI / homes / people / built-up area | 199 | 5 | 0 | **97.5%** |
| Stated storeys (cap) | 82 | 0 | 0 | 100% |
| Stated max height (cap) | 45 | 14 | 0 | **76.3%** |
| Stated max height / storeys (tallest reaches it) | 52 | 14 | 75 | 78.8% |
| Stated open space | 47 | 23 | 0 | **67.1%** |
| Car-free | 65 | 0 | 0 | 100% |
| Contradiction surfaced | 35 | 9 | 0 | 79.5% |
| Comply: honest, within code FSI | 150 | 0 | 0 | 100% |
| Explore on DCPR: code delta reported | 26 | 0 | 0 | 100% |
| Edit applied | 325 | 174 | 0 | **65.1%** |
| Edit: stated FSI | 132 | 3 | 98 | 97.8% |
| Edit: stated height / storeys | 159 | 4 | 58 | 97.5% |
| Edit: open space | 32 | 12 | 42 | 72.7% |
| Edit: direction (more green, denser, …) | 93 | 37 | 57 | 71.5% |
| Edit: safety floors | 973 | 2 | 522 | 99.8% |
| Oracle: open space | 323 | 106 | | 75.3% |
| Oracle: street pattern | 332 | 167 | | 66.5% |
| Oracle: block size | 281 | 218 | | 56.3% |
| Oracle: typology | 274 | 225 | | 54.9% |
| Oracle: tallest height | 186 | 172 | | 52.0% |
| Oracle: car access | 168 | 266 | | 38.7% |
| Oracle: FSI | 100 | 242 | | 29.2% |
| Oracle: pedestrian share | 133 | 366 | | 26.7% |

Of the 331 stated-FSI checks that pass (199 on the design, 132 after an edit), 186 are met within
±5% and 145 are short but explained by a user cap or a safety floor: the brief's own height (63),
the plot's size (60), spacing that grows with height (17) and, in Comply, the code (5). 8 fail.

### The edit kinds (rule fallback, all 500)

| Edit | n | Applied | Hard (edit) | Oracle (edit) |
|---|---|---|---|---|
| set_storeys | 67 | 100% | 99.2% | 42.1% |
| denser | 29 | 100% | 98.2% | 49.5% |
| taller / lower / less_dense | 64 | 100% | 93–95% | ~40% |
| car_free | 34 | 76.5% | 93.8% | 42.2% |
| set_height | 48 | 70.8% | 88.0% | 37.2% |
| more_green | 60 | 61.7% | 84.5% | 39.9% |
| set_fsi | 77 | 57.1% | 87.4% | 36.6% |
| place | 66 | 36.4% | 75.6% | 31.5% |
| **set_open_space** | 20 | **0%** | — | — |
| **smaller_blocks** | 35 | **0%** | — | — |

### The same edits read by the Claude Code CLI (36-scenario sample, 3 per kind)

| | Rule fallback | Claude Code CLI |
|---|---|---|
| Edits applied | 24 of 36 (67%) | **36 of 36** (29 directly, 7 after choosing the first offered option) |
| Hard checks on the edit | 88.9% (144/162) | **93.2% (205/220)** |
| Scenarios whose edit passes every hard check | 50% | **63.9%** |
| Oracle checks on the edit | 43.0% | 37.6% |

Claude applied every edit kind, including the two the rules never apply (`set_open_space`,
`smaller_blocks`) and named places. Its oracle rate is no better: a design that moves *something*
can still move it by the wrong amount, which is what the oracle measures.

## The top 10 mismatch clusters

Every cluster is `kind:subject:check:reason`, with the number of scenarios (held out in
brackets), the stage it comes from, and where in the code or the data it starts. The full list of
25 is in `report.json`; every evaluated check is in `reports/checks-baseline.jsonl`.

1. **`oracle:original:pedestrian_share:intent_low` — 319 (71).** The design has no pedestrian-only
   streets (median 0.0) where Claude expects 8–28%. The intent's `pedestrian_only_share` is a
   quantile of the library's measured places, and 44 of 105 of those have no mapped pedestrian
   street at all, so the quantile sits near zero; a named place ("superblocks", Venice, a pol)
   does not raise it. *Data + builder:*
   `services/intent/src/pingala_intent/builder.py:519`; data: `layer_stats:global` pedestrian
   share. Example C0013 (Mumbai, Comply).
2. **`oracle:original:car_access:full_not_limited` — 242 (50).** Car access stays `full`
   wherever the brief does not say otherwise; Claude expects `limited` for most European and
   fine-grain briefs. *Brief reader / builder default:*
   `services/intent/src/pingala_intent/signals.py:493`.
3. **`oracle:original:fsi:intent_low` — 189 (33).** With no stated amount, the intent's FSI
   (median 1.08) lands below Claude's range: the density hierarchy falls to the site's
   surroundings (`context` tier) or to a feel reading whose measured places are sparser than the
   named place implies. *Builder + data:* `services/intent/src/pingala_intent/density.py:968`,
   `:518` (named place), `:658` (feel), `:834` (context). Example C0016 "Design the site. Max 32
   storeys." — 0.84 against 2.4–4.0.
4. **`hard:edit:edit_applied:edit_not_understood` — 170 (36).** The rule fallback applies stated
   values (RFC-0020) but still cannot read "30% open space", "make blocks smaller" or a named
   place in an edit. *Edit reader:* `services/intent/src/pingala_intent/mock.py:356` (`EDIT_RULES`)
   and `:817`. With the Claude Code reader all 36 sampled edits applied.
5. **`oracle:original:block_area_m2:kernel_low` — 129 (32).** The intent's block size is in
   Claude's range but the built blocks are smaller (median 3,125 m² against 5,000–13,000 m²):
   the surrounding streets continued into the site cut it finer than the intent asks.
   *Kernel:* `libs/kernel/src/pingala_kernel/stages/s3_parcels.py:571`.
6. **`oracle:original:street_pattern:kernel_grid_not_mixed` — 112 (25).** The measured street
   orientation is a grid where Claude expects a mixed pattern; the context streets the kernel
   continues dominate the orientation. *Kernel:*
   `libs/kernel/src/pingala_kernel/stages/s1_network.py:479`. (A further 39 are
   `kernel_grid_not_organic`, 27 of them in the place tier: Siena, pols, Venice.)
7. **`oracle:original:typology:typology:detached_pavilion` — 97 (21).** Free-standing low blocks
   where Claude expects perimeter blocks, courtyard houses or slabs. *Kernel typology selection:*
   `libs/kernel/src/pingala_kernel/typology.py:1127`, plus the reader's place patterns
   (`signals.py:483`). A further 27 land on `terrace_row`.
8. **`oracle:original:height_max_m:intent_high` — 91 (21).** The intent's tallest height (the
   library's measured mean + 2 SD for the region) is above Claude's range, mostly in the place
   tier (39) — "like Manhattan" on a Mumbai site gives 57.6 m where Claude wants 28–32 m under
   the code. *Builder + data:* `services/intent/src/pingala_intent/builder.py:630`.
9. **`oracle:original:open_share:intent_low` — 73 (17).** The intent's open-space ratio (median
   0.136) is below Claude's range. *Builder + data / kernel open space:*
   `libs/kernel/src/pingala_kernel/stages/s7_open_space.py:463`.
10. **`oracle:original:block_area_m2:intent_low` — 55 (7).** The intent's own block size is too
    small for the named place (median 2,627 m² against 6,000–13,000 m² for Haussmann Paris).
    *Builder + data:* `services/intent/src/pingala_intent/builder.py:730`.

Behind those, the largest *hard* failures are:

- **20 × `stated.open_space:not_read`** — "60% of the site as park", "Keep 40% of the site as
  parks": the reader's pattern is `N% green|open|park`, so these phrasings are missed
  (`signals.py:489`). 10 more fail the same way after an edit.
- **13 × `stated.height_cap:not_read`** — "nothing taller than 12 m" is not one of the reader's
  height patterns (`signals.py:478`), so the cap never reaches the intent; the kernel then raises
  buildings to reach the stated FSI (C0069: 179 m against a stated 112 m; C0068: 96 m against
  84 m). This is the one place where a *user-stated* value is still silently broken.
- **9 × `contradiction.surfaced:not_surfaced`** — "Car-free streets, but every plot must be
  reachable by car", "FSI 5.5 but nothing taller than 12 m": nothing in the intent's conflicts
  says the brief contradicts itself (conflicts are only `brief_vs_code`,
  `services/intent/src/pingala_intent/conflicts.py:538`).
- **14 × the tallest does not reach a stated height** when the FSI falls short (`plot_size`,
  `plate_shrinks_with_height`): the design gives up floor area before it uses the height the user
  allowed.
- **2 × `safety_heights`** and **1 run error**: C0303 ("FSI 6.3, max 2 storeys", Kochi) and, on
  the pre-fix run, C0139 ("Manhattan density, but max 2 floors") fail schema validation —
  `massing/height_mean` becomes 2.9 m, below the UPS minimum of 3 m, when a 2-storey cap scales
  the mean height (`services/intent/src/pingala_intent/builder.py:632`). A user-stated 2-storey
  brief cannot be designed at all.

## Honest reading

1. **The engine fixes did what they claim.** Stated FSI, storeys and amounts are now met or
   explained in 97.5% of the checks (against 86.6% on the numbers tier before), and the edits
   apply nearly twice as often. On the held-out half the numbers are the same as on the training
   half, so this is not tuning.
2. **The remaining hard failures are all readings, not geometry.** Two phrasings ("nothing taller
   than N m", "N% of the site as park") and the missing contradiction report account for 42 of
   the 68 failing hard checks; the safety floors never failed (0 spacing violations, 0 street
   issues in 499 designs).
3. **Claude and Pingala agree about half the time on the fuzzy parts** (50.5%), and the
   disagreement is systematic, not noisy: pedestrian streets, car access, FSI where nothing is
   stated, block size and typology. Those are four data questions and one kernel question, not
   500 separate cases.
4. **Claude's numbers are expectations.** Where the brief states a value, the hard check decides;
   the oracle check on that metric is excluded from these rates (it is reported separately as
   `:covered`, and there the software agrees with Claude 62–92% of the time).
5. **The oracle asked once.** 54 calls, 10 scenarios each, cached; the answers are fixed to the
   prompt digest `cc7738ba8b5b`, so a rerun compares like for like.

## What the follow-up loop should try first (held-out judged)

1. Teach the brief reader "nothing taller than N m" and "N% of the site as park"
   (`signals.py`) — 33 hard checks, no design change needed.
2. Surface brief-internal contradictions as conflicts (`conflicts.py`) — 9 hard checks and the
   constitution's "conflicts are surfaced, never silent".
3. Keep a 2-storey brief valid (`builder.py:632`, height_mean floor) — 1 error, 2 safety failures.
4. Pedestrian share and car access: change what the data says for a named place or a car-free /
   walkable feel (the two largest oracle clusters, 561 checks) — a dataset and weighting question,
   not a kernel one.
5. Block size and typology for named places: the lead place's measured block size and building
   type should carry into `blocks.size_*` and the kernel's typology selection.

Nothing here should be fixed by special-casing a scenario, and no change may lower the safety
floors or the Comply-mode code limits. Use
`uv run pingala rnd conformance iterate --label fix-1 --split heldout --limit 60` (or
`--cluster "<key from report.json>"`) to measure a fix on the held-out set before a full rerun.

## Files

| File | What |
|---|---|
| `scenarios/conformance-scenarios.json` | the 500 scenarios and their checks (sha256 `cc74bc20c07db10d`) |
| `runs/baseline/`, `runs/prefix/` | one result per scenario, this engine and the pre-fix engine |
| `variants/baseline/` | the top variant of each design and edit (gzipped) |
| `oracle/answers-cc7738ba8b5b.json` | Claude's 500 answers; `oracle/calls.jsonl` the call ledger |
| `report.json` | the full report (rates, 25 clusters, Claude sample) |
| `reports/checks-baseline.jsonl` | every evaluated check, top and as-briefed |
| `reports/report-prefix.json`, `reports/baseline-tables.md` | the before/after report and the raw tables |
