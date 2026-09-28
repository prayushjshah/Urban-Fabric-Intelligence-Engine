# Conformance spec: 500 scenarios, pass/fail checks, one edit each, and Claude as a reference

**Version:** `conformance/1.0.0` (checks `conformance-checks/1.1.0`, oracle `conformance-oracle/1.0.0`).
**Checks 1.1.0** (2026-09-23) corrects three check definitions; the corrections and the evidence
for each are in "Checks 1.1.0: what changed and why" below. The oracle answers and the scenario
file are untouched, so the baseline is re-scored, not re-run.
**Code:** `services/rnd/src/pingala_rnd/conformance/`.
**Results:** outside the repo, under `D:/pingala-data/rnd/conformance-2026-09-22/`.
**Engine:** the baseline runs on `003-policy-lab` after the RFC-0020 engine fixes (stated values
bind, named places drive the form, stated chat edits). The run made before those fixes is kept
under the label `prefix` for a before/after on the same scenarios, checks and oracle answers.

## What this is, in plain words

You asked for three things:
1. 500 test situations.
2. A test for each: what makes it pass or fail.
3. One follow-up edit per situation, with its own pass/fail test.

You also asked to run each situation through Pingala and through Claude in a chat, compare the two, and find out why they differ.

The harness does exactly that:

- **A scenario** is a real site plus a brief.
  - The sites are the R&D loop's 500 sites, cut from 141 Data Hub areas in 55 cities via the read-only copy. 12 of them are replaced by the Mumbai demo site.
  - The brief is written from one of six kinds (see "The 500 scenarios").
- **A test** is a list of checks. There are two kinds:
  - **Hard checks** are about what you *said*: "FSI 6" must give FSI 6, "max 30 m" must mean nothing above 30 m. They also cover the safety floors that must always hold. No AI is involved; a hard check is simple arithmetic on the design Pingala produced.
  - **Oracle checks** are about what you *meant* but did not put in numbers: "like Barcelona's Eixample", "cozy", or nothing at all. For these, Claude is asked what a competent urban designer would deliver (numbers with ranges). Pingala's design passes if it falls inside Claude's range, widened by a tolerance.
- **The edit** is one follow-up request typed into the Refine box, such as "make it FSI 7", "max height 200 m", "give me Barcelona superblocks", "more green" or "remove cars". It goes through Pingala's real chat-edit route, and the design is regenerated. The edit has its own hard checks (for example, "FSI 7" means FSI 7 is delivered) and oracle checks (for example, how much greener Claude expects the design to get).
- **The comparison** does two things:
  - It lists every failed check and groups failures that share a cause into clusters.
  - It traces each cluster to the stage that went wrong: reading the brief, building the intent from data, the kernel, or the edit reader. It points at the code line or the dataset value.

## Honesty notes (read these first)

- **User-stated values are ground truth. Claude's numbers are expectations, not ground truth.** When the brief states a number, the hard check decides. The oracle check on that metric is then marked `covered` and left out of the oracle pass rate.
- **"Matching Claude" must never mean breaking a safety floor or a Comply-mode code limit, and must never mean hard-coding answers per scenario.** The follow-up loop may change dataset weights or the datasets themselves. It must not special-case a scenario, a city or a brief string.
- **Improvements are judged on the held-out set** (100 scenarios, 20% of every tier) to avoid overfitting to the 400 training scenarios. The `iterate` command defaults to the held-out set.
- Claude answers in a chat, so it gives numbers only and cannot see the geometry. Its ranges are one designer's opinion; two runs of the same prompt can differ. The prompt and its version are fixed in the repo (`oracle.py`, `ORACLE_VERSION` plus a prompt digest), so reruns are comparable.
- The bulk run reads briefs and edits with Pingala's **rule-based fallback** (no model). This is the reader used when no model is configured or the model fails. Since RFC-0020 the fallback applies stated values on its own (`stated_edits.py`: "make it FSI 7", "max height 200 m"), so it is stronger than it was, but it still cannot read a feel word or a named place in an edit. The product on the owner's machine reads with the Claude Code CLI (`LLM_PROVIDER=claude_code`). A sample of edits is therefore also run with the Claude Code edit reader (see "Budget"). Rule-reader failures are real failures of the fallback, but they overstate what a user sees when the model reader works.

## The 500 scenarios

`pingala rnd conformance build` writes them to `scenarios/conformance-scenarios.json`. The file is deterministic (master seed `20260922`) and versioned; its sha256 is printed.

| Tier | Count | What the brief says | Examples |
|---|---|---|---|
| `numbers` | 150 | 1–3 explicit numbers: FSI 0.8–8, homes, people, built-up area (m²), max height 12–250 m or storeys (up to 60), open space 10–50%, car-free | "Design the site. FAR 1.7 overall. Car-free." |
| `place` | 110 | A named place: Barcelona Eixample, Barcelona superblocks, Paris Haussmann, Manhattan, Amsterdam canal ring, Siena, Copenhagen, Tokyo, Mumbai Fort, Ahmedabad pol, Singapore, Venice, Georgian London, Hong Kong, Jaipur, Brooklyn | "I want Barcelona superblocks (superilles) with calm inner streets." |
| `feel` | 80 | Feel words: cozy, luxury, walkable, green, dense, quiet, lively, airy | "A cozy and vibrant and lively neighbourhood." |
| `site_only` | 40 | No design words ("", "Design this site.", ...) | "What should go here?" |
| `mix` | 75 | Place + numbers, feel + numbers, place + feel, or all three | "Make it like Siena. Max 5 storeys." |
| `contradiction` | 45 | The brief contradicts itself | "FSI 6.2, max 3 storeys." / "Car-free streets, but every plot must be reachable by car" / "60% park, FSI 5, max 4 storeys" / "Manhattan density, but max 2 floors" |

- **Numbers are consistent** except in the contradiction tier:
  - a stated height or storey count leaves room for the stated FSI at about 30% site coverage;
  - a brief never states both an FSI and an amount (homes, people or built-up area).
- **Modes.**
  - 75 scenarios (15%) run in **Comply** on DCPR 2034 sites: Mumbai areas and the demo site.
  - The other 425 run in **Explore**, the product default.
  - Non-Mumbai sites have no code pack and **no user limits**. The R&D loop's generic "FSI 4 / 90 m" designer limits are deliberately dropped: they would cap an FSI-8 or 250 m brief with a limit no user set.
- **Held out:** every fifth scenario per tier after a seeded shuffle (100 in total).
- **Site summary** (what Claude is told about the site; numbers only):
  - city, area, shape and dimensions;
  - adjacent roads;
  - surroundings within 150 m: building count, mean and tallest height, coverage and street pattern;
  - the code baseline, as numbers (e.g. "DCPR 2034 applies; base permissible FSI about 2.2; height limited to about 32 m by street widths");
  - the mode.

### The edits (one per scenario)

| Edit type | Share | Example text | Hard check on the edited design |
|---|---|---|---|
| `set_fsi` | 15% | "make it FSI 4.7" | FSI within ±5% of 4.7, or the shortfall is explained (as for a stated FSI) |
| `set_height` | 12% | "max height 60 m" | nothing above 60 m; tallest ≥ 90% of 60 m when the FSI falls short |
| `set_storeys` | 10% | "lower the towers to 10 floors" | no building above 10 floors |
| `more_green` | 10% | "more green" | open-space share up by ≥ 1 point |
| `car_free` | 8% | "remove cars" | car access `none` and no on-street parking |
| `place` | 12% | "give me Barcelona superblocks" | applied (oracle checks the form) |
| `smaller_blocks` | 8% | "make blocks smaller" | mean block area down by ≥ 3% |
| `denser` / `less_dense` | 7% / 5% | "make it denser" | FSI up / down by ≥ 3% |
| `taller` / `lower` | 5% / 4% | "make it taller" | tallest height up / down by ≥ 3% |
| `set_open_space` | 4% | "30% open space" | open space ≥ 28% |

Every edit also has these hard checks:
- `edit.applied`: the edit was understood and changed the intent.
- The safety floors and mode checks on the edited design.
- **Keeps what it didn't replace**: the brief's other stated values must still hold after the edit. For example, a stated "max 30 m" must survive "more green", but not "make it taller".

A no-op edit is never drawn: for example, "remove cars" on a car-free brief.

## How a scenario is run (the software side)

`pingala rnd conformance run` runs every scenario the way the product does, in process (`runner.py`):

1. **Site.** `pingala_rnd.pipeline.build_site` prepares the boundary like a map-picked site. Adjacent roads, neighbours and context streets come from the area data, and the DCPR pack is applied on Mumbai sites.
2. **Intent.** `pingala_rnd.pipeline.build_intent` builds it the way the intent service does:
   - the rule brief reader;
   - precedents ranked over the R&D library;
   - the data-driven builder, given the brief text and the site;
   - the scenario's mode;
   - then limits and code conflicts.
3. **Options.** The seeded NSGA-II options study (`Optimiser`, 8 options, 1 improvement round; the same settings as `pingala rnd run`). Two options are measured:
   - the **top** option, which the product shows first; this is the headline;
   - the **"As briefed"** option, which is the intent unchanged.
4. **Edit.** The intent service's own FastAPI routes are driven in process (`editpath.py`: `POST /intents`, then `POST /intents/{id}/edits`):
   - the edit reader sees the editable-parameter catalogue, with the caps that bind in the mode;
   - the measured library and its block corners are passed in, as `pingala_intent.app` passes
     them, so an edit that names a place takes that place's form (`stated_edits`);
   - the reader is the rule fallback, or the Claude Code CLI with `--edit-reader claude`;
   - when the reader offers options, the first enabled one is picked, as a designer clicking the first card would;
   - the options study is then run again on the edited intent, with the same seed.

Runs use at most 3 worker processes with disjoint shards and are resumable: one JSON file per scenario under `runs/<label>/`.
- A worker writes `<id>.running` before starting a scenario.
- If a native crash leaves that marker behind, the scenario is rerun once and the rerun is logged in `logs/runner.log`.
- A second crash marks the scenario `crashed`.
- Python errors are recorded as `error`.
- Every run record carries the versions: kernel, schema, pipeline, checks and edit reader.

## Hard checks: definitions

Every check reads fields the kernel writes on the variant (`metrics`, `metrics.block_metrics`, `buildings`, `network`, `parking`, `previews`, `constraint_report`) or on the intent. The mapping to the variant JSON is in `measure.py`.

| Check | Passes when | Variant / intent fields |
|---|---|---|
| **Stated FSI** (`fsi_target`, basis `fsi`) | achieved FSI within ±5% of the target (Comply: target = min(stated, code FSI)); **or** the FSI falls short and the kernel's explanation names a *legitimate* binding cap on at least half the capped plots | `metrics.fsi_achieved`; `block_metrics.fsi_shortfall.text`; `block_metrics.volume.plots_at_cap` |
| Stated built-up area (basis `bua`) | the same, with target = BUA / site area | the same, plus the site area |
| Stated homes / people (basis `units` / `population`) | the intent read the amount (the density hierarchy's chain used it), then the same FSI test against the intent's converted target (Pingala's own data factors per region), capped by the code in Comply | `massing.fsi_target` (value, provenance), `massing.fsi_basis.tier` and `.chain` |
| **Stated max height** (`height_cap`) | no building above the height + 0.5 m (Comply: min(stated, code height)) | `buildings[].height_m` (not podiums or parking) |
| Tallest reaches it (`height_reach`) | if the FSI falls short (achieved < 95% of the kernel's goal), the tallest building is ≥ 90% of the stated height, **or** it is within one storey of the stated cap (the next floor would break it), **or** the shortfall names a legitimate binding cap (the same list the stated-FSI check uses); otherwise n/a | the same, plus `fsi_shortfall.goal_fsi` and `volume.plots_at_cap` |
| **Stated storeys** (`storeys_cap` / `storeys_reach`) | no building above N floors / tallest ≥ 0.9 N when the FSI falls short, with the same two allowances as `height_reach` (one whole floor, a legitimate cap) | `buildings[].floors` |
| **Stated open space** (`open_min`) | open-space share ≥ stated − 2 points | `metrics.open_space_ratio` |
| **Car-free** (`car_free`) | intent car access `none` **and** no on-street parking | `mobility.car_access_level`; `parking.on_street` |
| Safety: spacing | 0 spacing violations in the design as built | `previews.as_designed.spacing_violations`, `metrics.buildable.spacing_violations` |
| Safety: workable streets | streets exist, 0 street issues, no street right-of-way under 3 m | `network.edges[].row_width_m`, `metrics.buildable.street_issues` |
| Safety: heights present | every building has height > 0 and ≥ 1 floor | `buildings[]` |
| Comply: honest | `passed` is true only with no violations | `constraint_report.passed`, `.violations` |
| Comply: within code FSI / height | FSI ≤ code FSI + 2%; tallest ≤ a *fixed* code height + 0.5 m. A height that depends on the design (DCPR's street-width heights) is checked per building by the kernel and so falls under "Comply: honest"; with no fixed code height the check is n/a | `metrics.fsi_achieved`, `buildings[]`; the site's code constraints (`depends_on_design`) |
| Explore on DCPR: delta reported | the code baseline is present with the permissible FSI | `constraint_report.baseline.{pack, fsi_permissible, items}` |
| Contradiction surfaced | density contradictions: the FSI shortfall names the brief's height cap, or an intent conflict mentions it; others: an intent conflict or reader note mentions it | `intent.conflicts[]`, `fsi_shortfall`, `brief_reading.signals.notes` |

**Legitimate caps for a stated FSI.** These are listed in `checks.py` and are easy to change if the owner rules otherwise.
- **User cap:** `brief_height`, the brief's own maximum height.
- **Safety floors:** `plot_size` (the gaps a taller building needs leave no floor plate) and `plate_shrinks_with_height` (spacing that grows with height, including the 12 m separation above 24 m).
- **Comply only:** the code (`code`, `code_height_limit`).
- **Not legitimate (engine choices):** `intent_height` (the precedents' upper height), `typology_character`, `context_gradient` and `street_envelope` (the daylight envelope to the street). A shortfall at these fails. The failure reason names the cap, e.g. `short:intent_height`, so the cluster shows what to fix.

**Failure reasons say where it broke:**
- `not_read`: the brief reader has no signal for it (`brief_reading.signals`: `fsi_target`, `height_max_m`, `storeys_max`, `open_space_share`, `quantities`).
- `intent_above` / `intent_target_differs`: the builder changed it.
- `kernel_exceeds` / `short:<cap>`: the kernel.
- `edit_not_understood`: the edit reader.

## Checks 1.1.0: what changed and why

Three check definitions were wrong. Each is corrected below with the evidence, and each
correction is *narrow*: nothing that measures the engine's own choices was relaxed. Re-scoring
the same `baseline` runs under 1.1.0 turns **28 of 316 failing hard checks into passes** and
changes nothing else (4,081 -> 4,109 passes, 1,151 n/a unchanged).

**1. "The tallest reaches it" asked for a height the cap forbids.** With whole floors of 3.2 m,
a stated 18 m cap allows 5 floors = 16.0 m; the sixth would be 19.2 m and break the cap. The
check asked for 90% of 18 m = 16.2 m, which no design can reach under the cap. 4 checks
(C0081, C0122, C0304, C0341) failed at exactly 16.0 against 16.2. 1.1.0 passes a tallest
building that is within one whole storey of the stated cap, with the reason
`at_cap_within_a_floor`.

**2. "The tallest reaches it" ignored the caps the stated-FSI check accepts.** The stated-FSI
check passes a shortfall that a *user cap* or a *safety floor* explains (`brief_height`,
`plot_size`, `plate_shrinks_with_height`), because the plot cannot hold more. `height_reach` and
`storeys_reach` read the same `plots_at_cap` labels but failed on every one of them. Example
C0406 ("Make it like Manhattan. No building above 160 m. 35% open space."): 2 plots, both at
`plate_shrinks_with_height`, tallest 48 m; the kernel's own note says the spacing that grows with
height leaves no plate above 15 floors. 1.1.0 passes a reach shortfall whose binding caps are the
same legitimate list (in Comply, the code too), with the reason `explained:<cap>`; an **engine**
cap (`intent_height`, `typology_character`, `context_gradient`, `street_envelope`) still fails,
and one still does (C0046, `tallest_short:intent_height`). 16 checks moved.

**3. A stated amount that the code capped was called "not read".** For basis `units` /
`population` the check required the intent's FSI to still carry `user` provenance. On a Comply
site the code legitimately caps the converted target, so the provenance becomes `code` and the
check reported `not_read` — although the density hierarchy's chain says the amount *was* read
(`primary:homes=used`, `primary:homes_fsi=used`, then `statutory:code_fsi=cap`). C0126
("1,320 housing units") delivered FSI 2.398 against the code's 2.4 and was scored a failure.
1.1.0 accepts the converted target when the chain used the amount, and applies the same code cap
basis `fsi` already applies. 6 checks moved (C0126, C0264, C0408, C0465 and two `edit.keep`).

**What was deliberately not changed.** The stated open-space check has no "explained by a cap"
path, and 1.1.0 does not add one: a stated share is deliverable geometry, and where the kernel
fell short the kernel was fixed instead.

## Oracle checks: definitions

Claude returns a range `[lo, hi]` (plus an expected value and a one-line rationale) for each of these. It uses the same definitions, which are written into the prompt.

| Metric | Definition | Pingala's measure |
|---|---|---|
| `fsi` | total built floor area / whole site area | `metrics.fsi_achieved` |
| `height_max_m` | tallest building (m) | max `buildings[].height_m` |
| `block_area_m2` | mean area of street-bounded blocks inside the site | mean area of `blocks[]` |
| `open_share` | public + communal open space / site area | `metrics.open_space_ratio` |
| `pedestrian_share` | pedestrian-only street length / all street length | `network.edges[class = pedestrian]` length share |
| `typology` | the building type holding most floor area: one of the kernel's 10 (`closed_perimeter_block`, `open_perimeter_block`, `terrace_row`, `semi_detached`, `detached_pavilion`, `courtyard_house`, `tower_in_park`, `slab`, `point_block_on_podium`, `informal_organic`), plus up to 3 acceptable alternatives | the typology with the most floor area in `buildings[]` (footprint × floors) |
| `street_pattern` | grid / mixed / organic | Boeing's street orientation entropy of `network.edges` (normalised, the library's own function): grid ≤ 0.881 (orientation order φ ≥ 0.35), organic ≥ 0.968 (φ ≤ 0.10), mixed between |
| `car_access` | none / limited / full | `mobility.car_access_level` |

RFC-0020 added `blocks.corner_chamfer_m` and `network.superblock` to the intent. The harness
**records** both (and the density hierarchy's chain, so a named place shows as
`secondary:place=used`) but does not score them: the oracle prompt of version 1.0.0 does not ask
for them. Extending the prompt means a new oracle version and a fresh set of calls.

- **Tolerance band:** a number passes if it is inside Claude's range widened by 10% at each end; shares are widened by ±0.05 instead. Labels must match: the typology must be the primary or one of the acceptable alternatives.
- **Stage attribution:** when a number is outside the band, the reason says whether the **intent** was already outside (`intent_low` / `intent_high`: the builder or its data) or the intent was inside and the **kernel** missed it (`kernel_low` / `kernel_high`). The street pattern uses the intent's `organicness` the same way.
- **Edit oracle:** Claude lists 1–4 effects of the edit. Each effect is a metric from `fsi`, `height_max_m`, `block_area_m2`, `open_share`, `pedestrian_share` or `on_street_parking`, with a direction (up / down / same) and a ratio range (edited / original). A named-place edit may also give the typology and street pattern after the edit.
  - The effect passes when the edited top option moves the same way and its ratio is within the range ±10%.
  - "Same" means within ±5%.
  - Shares below 0.02 and zero values are judged on direction only.
- **Not measured:** features Claude expects that these numbers cannot capture, such as chamfered corners or arcades, are recorded in `unmeasured` and not scored.

## The Claude oracle

**Invocation.** It calls the local Claude Code CLI with the same invocation as the product's brief reader (`claude_code_llm.py`):
- print mode, one turn;
- no tools, MCP servers, skills or customisations;
- a replaced system prompt, an empty working directory and an allow-listed environment.

The settings come from the app's settings code (`IntentModelSettings`, reading `.env`). Nothing from `.env` is printed or stored.

**What is sent, and nothing else:**
- the fixed prompt;
- the answer schema;
- per scenario: a batch-local key (`s1`–`s10`, not a scenario id), the synthetic brief text, the site summary and the edit text.

No files, ids, geometry or code clause text are sent. The tests check this (`test_payload_sends_no_ids_or_geometry`).

**Batching and caching.**
- 10 scenarios per call.
- Every raw answer is cached on disk (`oracle/batches/<prompt digest>/`).
- Each answer is validated with Pydantic. Parts outside the vocabulary, such as an effect on a metric we don't measure, are dropped rather than rejecting the whole answer.
- Answers are collected in `oracle/answers-<prompt digest>.json`.
- A rerun or resume costs nothing.

**Budget.**
- `oracle/calls.jsonl` counts every real CLI call. The limit is 120 for the night, shared with the Claude edit-reader sample.
- On a usage-limit answer the loop stops cleanly and records where in `oracle/status.json`. Reruns continue from the cache.

**Tests** use a fake transport and never call a model.

## Commands

```sh
# defaults: --root D:/pingala-data/rnd/conformance-2026-09-22  --source D:/pingala-data/rnd/data-era-2026-09-22
uv run pingala rnd conformance build                      # 500 scenarios + checks + edits + site summaries
uv run pingala rnd conformance oracle --max-calls 60      # Claude's expectations (cached, budgeted)
uv run pingala rnd conformance run --label baseline --workers 3            # rule readers
uv run pingala rnd conformance run --label claude-edit --edit-reader claude --per-edit 4 --workers 1
uv run pingala rnd conformance compare --label baseline --markdown <file>  # report.json (+ tables)
uv run pingala rnd conformance iterate --label fix-1 --split heldout --limit 60        # after a fix
uv run pingala rnd conformance iterate --label fix-1 --cluster "hard:original:fsi_target:short:intent_height"
```

`iterate` runs the chosen subset under a new label and prints the pass-rate deltas against the baseline on the same scenarios: overall, per tier and per split. It writes `reports/iterate-<label>.json`. It defaults to 60 held-out scenarios.

**The run keeps only the option it showed.** `variants/<label>/` holds the top option and the run
record measures the top and the as-briefed one, so a finished run cannot say what the *other six*
options were. To ask what the ranking is costing us — the gap between the option we show and the best
of the eight we made — use `pingala rnd rank dump`, which stores every option's objective scores,
compliance and delivered numbers in `options/<label>/`. The search never reads the weights, so one
dump measures any weighting off-line (`docs/research/ranking/README.md`).

The `--source` workspace holds the area bundles and the R&D library. Both were built from the read-only Data Hub copy (`D:/pingala-data/rnd/datahub-ro-copy.db`); the live `datahub.db` is never opened. Each worker sets `LIBRARY_DIR` to that library copy and turns the design-memory hook off.

## Outputs

| File | What |
|---|---|
| `scenarios/conformance-scenarios.json` | the 500 scenarios with their checks (versioned, deterministic) |
| `oracle/answers-<digest>.json`, `oracle/batches/`, `oracle/calls.jsonl`, `oracle/status.json` | Claude's answers, the raw cached answers, the call ledger, the last oracle status |
| `runs/<label>/<id>.json` | per scenario: the site's code caps, and for the original and the edit: intent facts plus measured top and as-briefed options, edit status, reader and summary, seconds, versions |
| `variants/<label>/<id>-{original,edit}.json.gz` | the top variant JSON, for inspection |
| `options/<label>/<id>.json.gz` | `pingala rnd rank dump`: every option of the study — objective scores, weight units, compliance and delivered numbers — so any weighting can be re-ranked off-line |
| `rank/{pairs,weights,rank-report}.json` | the teacher's preference pairs, the fitted default weight units with their provenance, and the held-out tables |
| `reports/checks-<label>.jsonl` | every evaluated check (top and as-briefed views) |
| `report.json` | pass rates overall, per tier, per check type, per edit type, per split and per mode; top failure reasons; the top 25 mismatch clusters with an example and root cause; the Claude edit-reader sample |
| `logs/` | build, oracle and runner logs; `faults.log` (native crash stacks) |

---

# Version 2.0.0: 10,000 scenarios

**Version:** `conformance/2.0.0` (scenarios), `conformance-distil/1.0.0` (expectation rules),
`benchmark/1.0.0`, `gate/1.0.0`, `experiment-record/1.0.0`, `sweep/1.0.0`.
**Code:** `services/rnd/src/pingala_rnd/conformance/{extend,distil}.py` and
`services/rnd/src/pingala_rnd/lab/`.
**Workspace:** `D:/pingala-data/rnd/conformance-10k/` (the 500-scenario workspace is untouched).
**Records:** `D:/pingala-data/experiments/` — see `docs/ml/experiment-records.md`.

Everything in 1.0.0 above still holds. This section says only what is new.

## The 500 are still the 500

`pingala rnd conformance build-extended` produces `C0001`-`C0500` by calling 1.0.0's own generator
unchanged, and appends `C0501`... from a second seed stream. A test asserts the first 500 are
**byte-identical** to the standalone 1.0.0 set, so every number measured before stays comparable.

The set is **append-only**: tier, demo site, Comply and held-out are each drawn from a hash of the
scenario's own id, so growing the set from 10,000 to 20,000 never moves a scenario already in it.

| | 1.0.0 | 2.0.0 |
|---|---|---|
| Scenarios | 500 | 10,000 |
| Site cuts | 500, from 135 areas | 10,000, from all 141 areas |
| Cities | 55 | 57 |
| Held out | 100 (20%) | 1,988 (19.9%), 20% of every tier |
| Comply | 75 (15%) | 1,569 (15.7%), 0.73 of the DCPR sites as before |
| Hard checks | 5,535 | 110,935 |

No new **cities** are claimed beyond what the extra areas cover: collecting an area is a
data-ingestion job (`docs/ml/flywheel-plan.md`, the real-data track), not a harness job.

Site summaries (what the oracle is told) are built only for the scenarios that need one — the
original 500 and whatever the oracle is about to be asked about — because 10,000 site builds would
cost an hour for nothing.

## Token cost: no model per scenario

- Scenarios come from the grammar. **No LLM per scenario.**
- Hard checks are arithmetic. **No LLM.**
- Briefs and edits in the batch are read by the rule fallback. **No product LLM calls.**
- The Claude oracle is **not** called for 10,000 scenarios. The 500 cached answers are reused, and
  distilled into deterministic expectation rules; at most **40 new calls** (10 scenarios a call) buy
  evidence for the shapes the cache genuinely lacks.

### Distilled expectations (`conformance/distil.py`)

A scenario's *shape keys*, most specific first: `place+feel:<place>+<word>`, `place:<key>`,
`feel:<word>`, `fsi_band:<lo|mid|high|very_high>` for a brief that states an FSI, `city:<city>` for a
brief with no design words at all, `tier:<tier>`, `all`.

For each key and each oracle metric, the cached answers give a rule: the **median** of their `lo` and
`hi` bounds (so one odd answer cannot open a band), the median expected value, and the spread. A
label metric gives the commonest primary plus every label a tenth of the evidence offered. Every rule
records `n` and the ids it came from. A rule below `MIN_EVIDENCE = 4` is **not written**.

The hierarchy applies **per metric**: a place rule that has evidence for the block area but not for
the pedestrian share lets a broader key supply that one. A metric no key covers is simply absent, and
the check reports `no_expectation` rather than scoring against a guess.

Two kinds of gap are reported apart:

- a **hard gap** — a metric no rule covers at all;
- a **thin shape** — a shape whose own key has no rule, so its numbers come from a broader one.

`pick_for_oracle` spends the 40-call budget on hard gaps first, then the widest thin ones, spread so
one shape cannot eat the budget.

Measured on the 10,000: 37 rules, 20 edit rules, **500 cached + 9,500 distilled**, 0 hard gaps, 183
thin shapes over 1,283 scenarios (33 cities with no city-specific evidence, 27 place+feel
combinations). The report keeps the cached and distilled pass rates **apart**: a distilled
expectation is weaker evidence than a cached answer, and the numbers must not be mixed.

## The crash-proof runner (`lab/supervisor.py`)

The machine throws native access violations at random. So:

- the work is **sharded** by a stable hash, one worker process per shard, each process handling a
  batch and then exiting, so leaked native memory is returned;
- a shard that exits non-zero, exits with a Windows native status (`0xC0000005` access violation,
  stack overflow, heap corruption, ...) or produces nothing for `--timeout` seconds is **killed and
  restarted from its checkpoint**, which is the work already on disk;
- `--timeout` is therefore the **per-scenario** budget: it is measured from the last scenario that
  finished, so a single scenario that hangs takes its shard down and is retried once. The worker
  counts attempts in the scenario's own `.running` marker, so a scenario that exhausts the budget
  twice is written out as `crashed` and skipped instead of blocking the run forever. The 500-scenario
  baseline's slowest scenario took 1,276 s, so the default of 900 s is raised for a long run
  (`--timeout 1800`);
- every crash is logged with the **scenario it was on** (from the `.running` markers), the exit code
  and whether it was an exit or a timeout, into `runs/<label>/_supervisor.json` and the log;
- the resume file plus the finished scenarios are the whole state, so a run **survives a reboot**;
- `--workers N` takes 1 to 6, default 3, and one progress line reports done, rate, ETA and crashes
  per 1,000 runs;
- `--order stratified` (the default) interleaves tiers, splits and modes, so a run read while it is
  still going, or stopped at a deadline, is still a balanced sample.

The report picks the crash statistics up from the resume file, so they appear in the document.

## Experiment records

Every run writes one immutable record per measured view (original top, as-briefed, edited top) into
`D:/pingala-data/experiments/`. `docs/ml/experiment-records.md` is the spec.

## The frozen benchmark and the gate

`pingala rnd lab benchmark` freezes **100 briefs** (20 Mumbai, 20 other Indian, 20 European, 20 US,
20 edge cases) and **50 sites** from the held-out split, with the sites drawn from scenarios the
briefs did not use, so 150 distinct held-out scenarios are frozen. The payload is hashed on its
content: a tampered benchmark is refused on load, and the command refuses to overwrite one that
exists.

`pingala rnd gate --old <run group> --new <run group>` applies the consultants' table:

| Condition | Action |
|---|---|
| Comply hard compliance falls at all | reject the build |
| Determinism below 100% | reject the build |
| Any fuzz property fails | reject the build |
| Fidelity, realism or the FSI hit rate drops more than 2 points | reject the change |
| A spacing violation appears where there was none | reject the build |
| Wall time rises more than 25% | flag for investigation |

A row that cannot be measured reports `not_measured` and is **never counted as a pass**. Determinism
needs a second run of the same engine (`--determinism-of <label>`); the fuzz harness is a separate
deliverable, so `--fuzz-failures` is an input and its absence is reported, not assumed.

"Fidelity" here is the **hard-check pass rate** — what the brief stated, measured on the geometry —
not judge v2's fidelity score, because the plan's rule 3 says a machine metric never labels. Judge
v2's realism is gated as the consultants ask, and labelled as a machine metric.

## The parameter sweep

`docs/ml/experiment-records.md` and `lab/sweep.py`: a Latin hypercube over 32 intent parameters plus
the consultants' eight one-factor levers at +/-5% and +/-10% on base designs, 10,125 runs, one kernel
run per item. It is not part of the conformance set — it exists so the surrogates see the kernel's
response surface and not only briefs a person would write.

## Commands (2.0.0)

```sh
# the set
uv run pingala rnd conformance build-extended --root D:/pingala-data/rnd/conformance-10k \
    --source D:/pingala-data/rnd/data-era-2026-09-22 --n 10000 \
    --summaries-from D:/pingala-data/rnd/conformance-2026-09-22/scenarios/conformance-scenarios.json

# the expectations (no model call; then at most 40 calls for the shapes the cache lacks)
uv run pingala rnd conformance distil --root D:/pingala-data/rnd/conformance-10k --max-calls 40
uv run pingala rnd conformance oracle --root D:/pingala-data/rnd/conformance-10k \
    --ids-file D:/pingala-data/rnd/conformance-10k/oracle/oracle-todo.json --max-calls 40 --budget 40

# the run (crash-proof, resumable, 1-6 workers)
uv run pingala rnd lab conformance-run --conformance D:/pingala-data/rnd/conformance-10k \
    --source D:/pingala-data/rnd/data-era-2026-09-22 --label baseline-10k --workers 5

# the report
uv run pingala rnd conformance compare --root D:/pingala-data/rnd/conformance-10k \
    --label baseline-10k --claude-label "" \
    --full-markdown docs/rnd/conformance-10k-baseline.md --title "..."

# the before/after of two runs that already exist (nothing is re-run)
uv run pingala rnd conformance delta --root D:/pingala-data/rnd/conformance-10k     --old baseline-10k --new after-10k --set core-1500

# the benchmark and the gate
uv run pingala rnd lab benchmark --conformance D:/pingala-data/rnd/conformance-10k
uv run pingala rnd gate --old conformance-benchmark-old --new conformance-benchmark-new \
    --determinism-of conformance-benchmark-new-again
```

## Outputs (2.0.0, in addition)

| File | What |
|---|---|
| `scenarios/extra-sites.json` | the 9,500 extra site cuts (deterministic, reused on a rebuild) |
| `oracle/distilled-1.0.0.json` | the expectation rules, each with the evidence it came from |
| `oracle/oracle-todo.json` | the shapes the cache cannot cover and the scenarios picked for the 40 calls |
| `benchmark/frozen-benchmark.json` | the 100 briefs and 50 sites, hashed |
| `benchmark/excluded-from-training.json` | the 150 ids no training job may use |
| `runs/<label>/_supervisor.json` | the resume file and the crash log |
| `runs/<label>/_ids.json` | the run's scenario order (stratified) |
