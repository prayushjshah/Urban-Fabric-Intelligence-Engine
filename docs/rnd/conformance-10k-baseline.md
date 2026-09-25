# Conformance baseline: 10,000 scenarios on the current engine

**What this is.** The conformance harness at 10,000 scenarios instead of 500, run on the current
engine (`003-policy-lab`) with no engine change of any kind: this document is the *before* of a
before/after. The spec is `docs/rnd/conformance-spec.md`, section "Version 2.0.0"; the experiment
records behind every number are described in `docs/ml/experiment-records.md`.

**What a number here means.** A **hard check** is arithmetic on the design the kernel produced — what
the brief *stated*, and the safety floors that always hold. No model is involved, in the generator,
in the checks, or in reading the briefs of this run (the rule reader does that). An **oracle check**
compares the design against what a competent urban designer would expect for a brief that gives no
numbers. Those expectations come from 500 cached Claude answers and from deterministic rules
distilled from them, and the two are reported apart, because a distilled expectation is weaker
evidence than a cached answer. An oracle mismatch is a *machine metric*: it points at something worth
looking at, and it never labels a design wrong on its own.

**The 500 are inside this set, unchanged.** Scenarios `C0001`-`C0500` are byte-identical to the
1.0.0 set, so any number in `docs/rnd/conformance-baseline.md` can be compared with its counterpart
here directly.

**Coverage.** The run order is stratified across tiers, splits and modes in proportion to their share
of the set, so the scenarios finished at any moment are a balanced sample rather than the first N.
Where this document says a coverage below 100%, the rates are that sample's rates, and rerunning
`pingala rnd conformance compare` after more scenarios finish rewrites the document with the fuller
numbers. The `core-1500` set named in the run outcome is the subset the owner re-measures on: it pins
all 500 history scenarios and is representative of the whole 10,000 to within a point on every
stratum.

**Run set:** `core-1500` — the 1500 scenarios this document reports on, out of the 10,000 in the set.

**Label:** `baseline-10k` · **scenarios:** 1500 · **run:** 504 done, 996 not yet run (33.6% coverage)

**Versions:** scenarios `conformance/2.0.0`, checks `conformance-checks/1.1.0`, oracle `conformance-oracle/1.0.0` (prompt `cc7738ba8b5b`), distilled expectations `conformance-distil/1.0.0`.

## Run outcome

| Status | Scenarios |
|---|---|
| `missing` | 995 |
| `done` | 504 |
| `crashed` | 1 |

| Edit status | Scenarios |
|---|---|
| `missing` | 996 |
| `applied` | 479 |
| `no_change` | 23 |
| `not_understood` | 2 |

## Crash statistics

The machine throws native access violations, so the runner shards the work and restarts a dead shard from its checkpoint. Every crash is logged with the scenario it was on.

| Measure | Value |
|---|---|
| Crashes | 3 |
| Scenarios this pass finished | - |
| Crashes per 1,000 finished runs | 6.12 |
| Kinds | {"exit": 3} |
| Native statuses | {"access_violation": 2, "stack_buffer_overrun": 1} |
| Worker restarts (rounds) | 9 |
| Workers | 6 |

Scenarios a crash was attributed to (3): `C0280`, `C0418`, `C0451`

Scenarios that crashed more than once (0): none

## Where the oracle's expectations came from

A scenario with a cached Claude answer is scored against it; one without is scored against the deterministic rules distilled from those answers, which carry the evidence they came from. The two are reported apart, because a distilled expectation is weaker evidence than a cached answer.

| Source | Scenarios | Hard (original) | Oracle (original) |
|---|---|---|---|
| `cached` | 617 | 99.8% | 50.5% |
| `distilled` | 883 | 98.5% | 34.2% |

Claude oracle calls charged to this workspace: 40; cached answers reused: 617.

## Pass rates

| Group | Hard, original | Hard, edit | Oracle, original | Oracle, edit |
|---|---|---|---|---|
| **All (top option)** | 99.7% (2312/2319) | 97.1% (2840/2925) | 49.4% (1771/3588) | 36.6% (663/1812) |
| All (as-briefed option) | 98.6% (2294/2327) | 96.2% (2817/2929) | 47.5% (1705/3588) | 40.2% (729/1812) |
| Tier: contradiction | 99.7% (303/304) | 96.8% (273/282) | 53.0% (142/268) | 36.1% (57/158) |
| Tier: feel | 100.0% (252/252) | 97.6% (370/379) | 49.3% (296/600) | 35.6% (98/275) |
| Tier: mix | 99.5% (361/363) | 96.3% (439/456) | 47.3% (255/539) | 36.0% (100/278) |
| Tier: numbers | 99.6% (881/885) | 97.3% (997/1025) | 49.2% (475/965) | 40.2% (228/567) |
| Tier: place | 100.0% (374/374) | 96.8% (547/565) | 50.1% (445/888) | 30.6% (116/379) |
| Tier: site_only | 100.0% (141/141) | 98.2% (214/218) | 48.2% (158/328) | 41.3% (64/155) |
| Split: heldout | 100.0% (477/477) | 96.8% (576/595) | 48.8% (361/740) | 34.4% (131/381) |
| Split: train | 99.6% (1835/1842) | 97.2% (2264/2330) | 49.5% (1410/2848) | 37.2% (532/1431) |
| Mode: explore | 99.6% (1783/1790) | 97.4% (2294/2355) | 50.7% (1511/2979) | 36.2% (564/1557) |
| Mode: comply | 100.0% (529/529) | 95.8% (546/570) | 42.7% (260/609) | 38.8% (99/255) |

## Per edit type

| Edit type | Scenarios | Run | Applied | Hard (edit) | Oracle (edit) |
|---|---|---|---|---|---|
| car_free | 96 | 31 | 100.0% | 100.0% | 42.9% |
| denser | 97 | 27 | 100.0% | 97.5% | 39.0% |
| less_dense | 78 | 28 | 100.0% | 96.6% | 45.5% |
| lower | 65 | 21 | 100.0% | 95.7% | 39.4% |
| more_green | 165 | 61 | 100.0% | 94.4% | 40.4% |
| place | 184 | 72 | 80.6% | 94.8% | 28.6% |
| set_fsi | 228 | 76 | 88.2% | 97.7% | 34.0% |
| set_height | 186 | 49 | 100.0% | 100.0% | 32.9% |
| set_open_space | 62 | 21 | 90.5% | 98.4% | 43.5% |
| set_storeys | 160 | 70 | 100.0% | 100.0% | 42.2% |
| smaller_blocks | 115 | 32 | 100.0% | 92.6% | 31.8% |
| taller | 64 | 16 | 100.0% | 95.8% | 34.5% |

## Per check

| Check | Pass | Fail | n/a | Rate |
|---|---|---|---|---|
| `hard:edit:car_free` | 96 | 0 | 2 | 100.0% |
| `hard:edit:comply_code_fsi` | 72 | 0 | 13 | 100.0% |
| `hard:edit:comply_code_height` | 0 | 0 | 85 | n/a |
| `hard:edit:comply_honest` | 72 | 0 | 13 | 100.0% |
| `hard:edit:direction` | 130 | 55 | 0 | 70.3% |
| `hard:edit:edit_applied` | 479 | 25 | 0 | 95.0% |
| `hard:edit:explore_delta` | 26 | 0 | 1 | 100.0% |
| `hard:edit:fsi_target` | 212 | 3 | 18 | 98.6% |
| `hard:edit:height_cap` | 91 | 0 | 3 | 100.0% |
| `hard:edit:height_reach` | 18 | 0 | 31 | 100.0% |
| `hard:edit:open_min` | 83 | 0 | 7 | 100.0% |
| `hard:edit:safety_heights` | 477 | 2 | 25 | 99.6% |
| `hard:edit:safety_spacing` | 479 | 0 | 25 | 100.0% |
| `hard:edit:safety_streets` | 479 | 0 | 25 | 100.0% |
| `hard:edit:storeys_cap` | 126 | 0 | 7 | 100.0% |
| `hard:original:car_free` | 67 | 0 | 0 | 100.0% |
| `hard:original:comply_code_fsi` | 85 | 0 | 0 | 100.0% |
| `hard:original:comply_code_height` | 0 | 0 | 85 | n/a |
| `hard:original:comply_honest` | 85 | 0 | 0 | 100.0% |
| `hard:original:contradiction_surfaced` | 43 | 0 | 0 | 100.0% |
| `hard:original:explore_delta` | 27 | 0 | 0 | 100.0% |
| `hard:original:fsi_target` | 210 | 2 | 0 | 99.1% |
| `hard:original:height_cap` | 60 | 0 | 0 | 100.0% |
| `hard:original:height_reach` | 21 | 0 | 39 | 100.0% |
| `hard:original:open_min` | 70 | 2 | 0 | 97.2% |
| `hard:original:safety_heights` | 502 | 2 | 0 | 99.6% |
| `hard:original:safety_spacing` | 504 | 0 | 0 | 100.0% |
| `hard:original:safety_streets` | 504 | 0 | 0 | 100.0% |
| `hard:original:storeys_cap` | 84 | 0 | 0 | 100.0% |
| `hard:original:storeys_reach` | 50 | 0 | 34 | 100.0% |
| `oracle:edit:block_area_m2` | 102 | 174 | 21 | 37.0% |
| `oracle:edit:fsi` | 205 | 250 | 22 | 45.1% |
| `oracle:edit:height_max_m` | 132 | 263 | 22 | 33.4% |
| `oracle:edit:on_street_parking` | 28 | 1 | 0 | 96.5% |
| `oracle:edit:open_share` | 117 | 279 | 21 | 29.5% |
| `oracle:edit:pedestrian_share` | 20 | 114 | 3 | 14.9% |
| `oracle:edit:street_pattern` | 17 | 37 | 8 | 31.5% |
| `oracle:edit:typology` | 42 | 31 | 10 | 57.5% |
| `oracle:original:block_area_m2` | 277 | 227 | 0 | 55.0% |
| `oracle:original:car_access` | 152 | 285 | 0 | 34.8% |
| `oracle:original:car_access:covered` | 59 | 8 | 0 | 88.1% |
| `oracle:original:fsi` | 92 | 251 | 0 | 26.8% |
| `oracle:original:fsi:covered` | 100 | 61 | 0 | 62.1% |
| `oracle:original:height_max_m` | 188 | 172 | 0 | 52.2% |
| `oracle:original:height_max_m:covered` | 92 | 52 | 0 | 63.9% |
| `oracle:original:open_share` | 327 | 105 | 0 | 75.7% |
| `oracle:original:open_share:covered` | 65 | 7 | 0 | 90.3% |
| `oracle:original:pedestrian_share` | 131 | 373 | 0 | 26.0% |
| `oracle:original:street_pattern` | 314 | 190 | 0 | 62.3% |
| `oracle:original:typology` | 290 | 214 | 0 | 57.5% |
| `run:original:run` | 0 | 1 | 995 | 0.0% |

## Stated-FSI outcomes

| Outcome | Checks |
|---|---|
| met | 224 |
| brief_height | 86 |
| plot_size | 79 |
| plate_shrinks_with_height | 22 |
| code | 11 |

## Top mismatch clusters

| # | Cluster | Scenarios (held out) | Example | Likely root cause |
|---|---|---|---|---|
| 1 | `oracle:original:pedestrian_share:intent_low` | 327 (69) | C0013 (Mumbai, numbers): expected [0.08, 0.28], got 0.0 | The intent's pedestrian-only share (a quantile of the library's measured places) is outside Claude's range (e.g. superblocks, Venice, pols want most inner streets pedestrian). `services/intent/src/pingala_intent/builder.py:522` |
| 2 | `oracle:original:car_access:full_not_limited` | 232 (46) | C0033 (Stockholm, place): expected limited, got "full" | Car access differs from Claude's reading of the brief. `services/intent/src/pingala_intent/signals.py:395` |
| 3 | `oracle:original:fsi:intent_low` | 190 (35) | C0016 (Singapore, numbers): expected [2.4, 4.0], got 0.839 | The intent's FSI target is outside Claude's range: the density hierarchy took it from a tier whose data disagrees (named place / feel / surroundings / code tiers), or the named place was not read. `services/intent/src/pingala_intent/density.py:968`; `services/intent/src/pingala_intent/density.py:518`; `services/intent/src/pingala_intent/density.py:658`; `services/intent/src/pingala_intent/density.py:834`; `services/intent/src/pingala_intent/signals.py:688` |
| 4 | `oracle:original:block_area_m2:kernel_low` | 139 (32) | C0013 (Mumbai, numbers): expected [5000.0, 13000.0], got 4259.6 | The intent's block size is in range but the kernel's blocks are not (subdivision, context streets cutting the site). `libs/kernel/src/pingala_kernel/stages/s3_parcels.py:574` |
| 5 | `oracle:original:street_pattern:kernel_grid_not_mixed` | 101 (24) | C0035 (Mumbai, numbers): expected mixed, got "grid" | The intent's organicness points the right way but the built street pattern does not (context streets continued into the site dominate the orientation). `libs/kernel/src/pingala_kernel/stages/s1_network.py:479` |
| 6 | `oracle:original:typology:typology:detached_pavilion` | 98 (22) | C0019 (Cairo, site_only): expected ['closed_perimeter_block', 'courtyard_house', 'open_perimeter_block', 'slab'], got "detached_pavilion" | The dominant building typology differs from Claude's: the kernel's typology selection (site / climate / brief-word evidence) does not map the named place or feel to its type, and the rule reader only reads places written 'like <Capitalised Name>'. `libs/kernel/src/pingala_kernel/typology.py:1127`; `services/intent/src/pingala_intent/signals.py:688` |
| 7 | `oracle:original:height_max_m:intent_high` | 88 (23) | C0034 (Mumbai, mix): expected [28.0, 32.0], got 57.6 | The intent's tallest height (library heights, mean + 2 SD of the region's places) is outside Claude's range for this brief. `services/intent/src/pingala_intent/builder.py:633` |
| 8 | `oracle:original:open_share:intent_low` | 76 (17) | C0016 (Singapore, numbers): expected [0.3, 0.48], got 0.071 | The intent's open-space ratio is outside Claude's range. `libs/kernel/src/pingala_kernel/stages/s7_open_space.py:463` |
| 9 | `oracle:edit:edit.pedestrian_share:direction:same_not_up` | 74 (16) | C0109 (Abidjan, contradiction): expected {'direction': 'up', 'ratio': [1.3, 2.0]}, got {"before": 0.0, "after": 0.0, "direction": "same", "ratio": null} | The edited design moves the wrong way (or not at all) on a metric Claude expects the edit to change. `services/intent/src/pingala_intent/mock.py:383`; `libs/kernel/src/pingala_kernel/stages/s4_massing.py:2008` |
| 10 | `oracle:edit:edit.open_share:direction:same_not_up` | 71 (22) | C0018 (London, contradiction): expected {'direction': 'up', 'ratio': [1.3, 2.0]}, got {"before": 0.226, "after": 0.224, "direction": "same", "ratio": 0.991} | The edited design moves the wrong way (or not at all) on a metric Claude expects the edit to change. `services/intent/src/pingala_intent/mock.py:383`; `libs/kernel/src/pingala_kernel/stages/s4_massing.py:2008` |
| 11 | `oracle:edit:edit.height_max_m:direction:same_not_up` | 61 (15) | C0035 (Mumbai, numbers): expected {'direction': 'up', 'ratio': [1.05, 1.3]}, got {"before": 28.8, "after": 28.8, "direction": "same", "ratio": 1.0} | The edited design moves the wrong way (or not at all) on a metric Claude expects the edit to change. `services/intent/src/pingala_intent/mock.py:383`; `libs/kernel/src/pingala_kernel/stages/s4_massing.py:2008` |
| 12 | `oracle:edit:edit.height_max_m:magnitude:too_big` | 60 (16) | C0049 (Stockholm, feel): expected {'direction': 'up', 'ratio': [1.3, 2.0]}, got {"before": 48.0, "after": 121.6, "direction": "up", "ratio": 2.533} | The edit moves the right way but by a different amount than Claude expects (rule edits use fixed steps: x1.2 / x1.25 / +0.05). `services/intent/src/pingala_intent/mock.py:383` |
| 13 | `oracle:original:fsi:kernel_low` | 59 (14) | C0018 (London, contradiction): expected [1.3, 1.9], got 0.556 | The intent's FSI target is inside Claude's range but the kernel delivers far less (the height caps bind: see the FSI shortfall clusters). `libs/kernel/src/pingala_kernel/stages/s4_massing.py:2008`; `services/intent/src/pingala_intent/builder.py:633` |
| 14 | `oracle:original:block_area_m2:intent_low` | 53 (7) | C0204 (Beijing, place): expected [6000.0, 13000.0], got 2437.1 | The intent's block size (precedents' measured blocks) is outside Claude's range. `services/intent/src/pingala_intent/builder.py:735` |
| 15 | `oracle:edit:edit.open_share:direction:same_not_down` | 49 (6) | C0033 (Stockholm, place): expected {'direction': 'down', 'ratio': [0.6, 0.9]}, got {"before": 0.186, "after": 0.186, "direction": "same", "ratio": 1.0} | The edited design moves the wrong way (or not at all) on a metric Claude expects the edit to change. `services/intent/src/pingala_intent/mock.py:383`; `libs/kernel/src/pingala_kernel/stages/s4_massing.py:2008` |
| 16 | `oracle:edit:edit.fsi:direction:down_not_same` | 43 (12) | C0018 (London, contradiction): expected {'direction': 'same', 'ratio': [0.95, 1.05]}, got {"before": 0.556, "after": 0.526, "direction": "down", "ratio": 0.946} | The edited design moves the wrong way (or not at all) on a metric Claude expects the edit to change. `services/intent/src/pingala_intent/mock.py:383`; `libs/kernel/src/pingala_kernel/stages/s4_massing.py:2008` |
| 17 | `oracle:edit:edit.fsi:direction:same_not_down` | 43 (7) | C0034 (Mumbai, mix): expected {'direction': 'down', 'ratio': [0.9, 1.0]}, got {"before": 1.524, "after": 1.524, "direction": "same", "ratio": 1.0} | The edited design moves the wrong way (or not at all) on a metric Claude expects the edit to change. `services/intent/src/pingala_intent/mock.py:383`; `libs/kernel/src/pingala_kernel/stages/s4_massing.py:2008` |
| 18 | `oracle:edit:edit.fsi:direction:same_not_up` | 43 (13) | C0016 (Singapore, numbers): expected {'direction': 'up', 'ratio': [1.0, 1.15]}, got {"before": 0.839, "after": 0.84, "direction": "same", "ratio": 1.001} | The edited design moves the wrong way (or not at all) on a metric Claude expects the edit to change. `services/intent/src/pingala_intent/mock.py:383`; `libs/kernel/src/pingala_kernel/stages/s4_massing.py:2008` |
| 19 | `oracle:original:pedestrian_share:kernel_low` | 43 (6) | C0185 (Belo Horizonte, feel): expected [0.12, 0.38], got 0.0 | The intent's pedestrian share is in range but the network's is not. `libs/kernel/src/pingala_kernel/stages/s1_network.py:479` |
| 20 | `oracle:edit:edit.block_area_m2:direction:up_not_same` | 41 (8) | C0079 (New York, place): expected {'direction': 'same', 'ratio': [0.9, 1.1]}, got {"before": 4212.2, "after": 4544.4, "direction": "up", "ratio": 1.079} | The edited design moves the wrong way (or not at all) on a metric Claude expects the edit to change. `services/intent/src/pingala_intent/mock.py:383`; `libs/kernel/src/pingala_kernel/stages/s4_massing.py:2008` |
| 21 | `oracle:original:height_max_m:kernel_high` | 41 (11) | C0081 (Lamu, mix): expected [17.0, 24.0], got 80.0 | The intent's height is in range but the built tallest building is not. `libs/kernel/src/pingala_kernel/stages/s4_massing.py:2008` |
| 22 | `oracle:edit:edit.fsi:direction:up_not_same` | 40 (5) | C0199 (Berlin, mix): expected {'direction': 'same', 'ratio': [0.97, 1.03]}, got {"before": 6.292, "after": 6.747, "direction": "up", "ratio": 1.072} | The edited design moves the wrong way (or not at all) on a metric Claude expects the edit to change. `services/intent/src/pingala_intent/mock.py:383`; `libs/kernel/src/pingala_kernel/stages/s4_massing.py:2008` |
| 23 | `oracle:edit:edit.open_share:magnitude:too_big` | 40 (13) | C0019 (Cairo, site_only): expected {'direction': 'up', 'ratio': [1.0, 1.2]}, got {"before": 0.034, "after": 0.149, "direction": "up", "ratio": 4.382} | The edit moves the right way but by a different amount than Claude expects (rule edits use fixed steps: x1.2 / x1.25 / +0.05). `services/intent/src/pingala_intent/mock.py:383` |
| 24 | `oracle:original:street_pattern:kernel_grid_not_organic` | 38 (7) | C0062 (Berlin, mix): expected organic, got "grid" | The intent's organicness points the right way but the built street pattern does not (context streets continued into the site dominate the orientation). `libs/kernel/src/pingala_kernel/stages/s1_network.py:479` |
| 25 | `oracle:original:street_pattern:kernel_grid_not_None` | 36 (10) | C0518 (Osaka, numbers): expected None, got "grid" | The intent's organicness points the right way but the built street pattern does not (context streets continued into the site dominate the orientation). `libs/kernel/src/pingala_kernel/stages/s1_network.py:479` |

## Top failure reasons

| Check : reason | Failures |
|---|---|
| `oracle.pedestrian_share:intent_low` | 327 |
| `oracle.car_access:full_not_limited` | 232 |
| `oracle.fsi:intent_low` | 217 |
| `oracle.block_area_m2:kernel_low` | 139 |
| `oracle.height_max_m:intent_high` | 118 |
| `oracle.street_pattern:kernel_grid_not_mixed` | 101 |
| `oracle.typology:typology:detached_pavilion` | 98 |
| `oracle.fsi:kernel_low` | 91 |
| `oracle.open_share:intent_low` | 77 |
| `oracle.edit.pedestrian_share:direction:same_not_up` | 74 |
| `oracle.edit.open_share:direction:same_not_up` | 71 |
| `oracle.edit.height_max_m:direction:same_not_up` | 61 |
| `oracle.edit.height_max_m:magnitude:too_big` | 60 |
| `oracle.block_area_m2:intent_low` | 53 |
| `oracle.edit.open_share:direction:same_not_down` | 49 |
| `oracle.pedestrian_share:kernel_low` | 43 |
| `oracle.edit.fsi:direction:same_not_up` | 43 |
| `oracle.edit.fsi:direction:same_not_down` | 43 |
| `oracle.edit.fsi:direction:down_not_same` | 43 |
| `oracle.height_max_m:kernel_high` | 41 |
| `oracle.edit.block_area_m2:direction:up_not_same` | 41 |
| `oracle.edit.open_share:magnitude:too_big` | 40 |
| `oracle.edit.fsi:direction:up_not_same` | 40 |
| `oracle.street_pattern:kernel_grid_not_organic` | 38 |
| `oracle.height_max_m:intent_low` | 36 |
| `oracle.street_pattern:kernel_grid_not_None` | 36 |
| `oracle.edit.fsi:magnitude:too_big` | 33 |
| `oracle.edit.open_share:direction:up_not_down` | 33 |
| `oracle.edit.block_area_m2:direction:down_not_same` | 33 |
| `oracle.edit.open_share:direction:down_not_up` | 32 |

## Notes

**Crashes across the whole run, not just the current pass.** The crash table above is the current
supervisor's log (`runs/baseline-10k/_supervisor.json`). This run was restarted twice by hand before
the numbers above were taken, and each restart begins a fresh log, so the earlier passes' crashes are
in their own files and counted here:

| Pass | Log | Crashes | Why it was restarted |
|---|---|---|---|
| 1 | `logs/baseline-10k.log` | 0 | to switch the scenario order to the stratified one |
| 2 | `logs/core-1500-part1.log` | 1 access violation, shard 5 of 8, on `C0100` | to pick up a fix to the supervisor's own resume file |
| 3 | `logs/core-1500.log` | the table above | — |

The access violation in pass 2 is the first the machine threw at this harness, and it behaved as
designed: the shard was detected as dead, the scenario it was on was named, and the shard restarted
from its checkpoint without repeating finished work. No scenario crashed twice, so none was written
out as `crashed`.

**What the restarts did not cost.** A finished scenario is a file on disk, so every restart resumed
from what was already done; the only work repeated is the scenarios that were in flight (at most one
per worker).

**Two faults the run itself found, both fixed and covered by tests.**

1. The first `core-1500` selection was not representative: a round-robin over the (tier, split, mode)
   strata drove the held-out share of a 1,500-scenario subset to 45% and the Comply share to 45%,
   against 20% and 16% in the whole set. The order is now proportional to each stratum's size.
2. The supervisor wrote its crash *list* under the same key `crash_stats` uses for the crash *count*,
   so the resume file never held the log and resuming after a crash would have raised. The log has
   its own key now, is written the moment a crash is detected, and a resume file in the old shape
   loads instead of raising.

**What is not measured here.** Judge v2's fidelity and realism are not computed by this harness, so
the gate's realism row reads `not_measured` until a benchmark run carries them. The property-based
fuzz harness is a separate deliverable in `docs/ml/flywheel-plan.md`; the gate reports its row as
`not_measured` and never counts it as a pass.
