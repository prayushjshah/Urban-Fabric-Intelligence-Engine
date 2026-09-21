# Decision provenance audit v2: where every number in a Pingala design comes from now

Date: 2026-09-22. Branch based on `003-policy-lab` (head `05bcc95`). Kernel `0.8.0`, UPS `1.10.0`,
judge `0.2.0`, constitution `2.2.0`.

Read-only audit: no code, config or data was changed, no LLM was called and nothing under
`D:/pingala-data` was touched. Every claim cites `path:line` or `path:start-end`; each line was
checked by reading the file in this worktree. Audit v1 (`docs/audit/decision-provenance.md`,
kernel 0.5.0) is unchanged; its rows #1-#28 are re-traced here.

Classes used (exactly this set):

| Class | Meaning |
|---|---|
| DATA | a measured dataset sets it, with local / region / global fallback |
| BRIEF | the brief text sets it, possibly measured by data |
| USER | user limits or edits |
| CODE | a statutory code pack value (DCPR); binding in Comply, baseline in Explore |
| SAFETY-FLOOR | a global, stated, non-silent safety minimum |
| NO-DATA | no dataset exists; a declared placeholder shown as "not considered: no data" |
| HARD-CODED | a number typed into code with no data, not flagged |

Marks in the class column: `*` = the primary class holds, but a typed-in constant on the same path
is HARD-CODED where data exists (listed in section 5); `†` = no data and **not** flagged to the user.

---

## 1. Before / after summary

| # | Decision | v1 verdict | v2 class | Main evidence (v2) | Changed by |
|---|---|---|---|---|---|
| 1 | Which precedents | DATA-DRIVEN | DATA* | ranking on measured metrics `services/intent/src/pingala_intent/precedents.py:61-70`; typed search targets `:161-212` | unchanged |
| 2 | Base parameters | HARD-CODED (labelled "precedent") | DATA | estimator hierarchy `services/intent/src/pingala_intent/estimate.py:771-794`; presets removed, `builder.py:1-16`; guard test `services/intent/tests/unit/test_data_driven.py:166-181` | W1 |
| 3 | FSI target | HARD-CODED (+code cap) | DATA (BRIEF / CODE by tier) | density hierarchy `services/intent/src/pingala_intent/density.py:959-1017`; `builder.py:663`, `:980-1005` | W1, density wave (RFC-0018) |
| 4 | Height min / mean / max | HARD-CODED | DATA | `builder.py:610-659`; named place / feel heights `density.py:529-542`, `:754-769` | W1, density wave |
| 5 | Ground coverage | HARD-CODED | DATA | `builder.py:664-672`; kernel steer into typology IQR `libs/kernel/src/pingala_kernel/typology.py:1367-1369` | W1, W0 |
| 6 | Building depth | HARD-CODED | DATA | `builder.py:700-707` (typology profile); `typology.py:1370` | W1 |
| 7 | Street widths per class | PARTLY | DATA | `builder.py:398-417` from `estimate.py:826-859` (layer stats); floors `libs/kernel/src/pingala_kernel/stages/s1_network.py:362-375` | W1, W0 |
| 8 | Carriageway split | HARD-CODED | DATA | `builder.py:418-427` (measured splits) | W1 |
| 9 | Grid vs organic | HARD-CODED | DATA | `builder.py:430-483` (orientation entropy; "grid" cue at a library quantile) | W1 |
| 10 | Where streets go | HARD-CODED / PARTLY | DATA* | spacing from data `s1_network.py:84-93`; grid generator `:107-130`; context streets `:395-422` | W1 (inputs), W0 (workability) |
| 11 | Street class | HARD-CODED + random | DATA | shares from layer stats `builder.py:496-547`; assignment `s1_network.py:425-458` | W1, W0 |
| 12 | Block size | HARD-CODED | DATA | `builder.py:711-717`, `:1127-1168` | W1 |
| 13 | Plot frontage / depth | HARD-CODED | DATA* | `builder.py:718-723`; plots sized for height `typology.py:1375-1406` | W1, W0 |
| 14 | Footprint in plot | PARTLY / HARD-CODED | DATA (+CODE, USER) | `typology.py:1333-1425`; user set-backs checked `libs/kernel/src/pingala_kernel/evaluate.py:393-439` | W0 |
| 15 | Distance between buildings | MISSING | SAFETY-FLOOR* | `libs/kernel/src/pingala_kernel/validation.py:67-72`; reshaping `libs/kernel/src/pingala_kernel/volume.py:1-29`; k x H `typology.py:174-182` | W0, volume wave |
| 16 | Which building gets which height | HARD-CODED (v1 table later amended to DATA) | DATA* | `libs/kernel/src/pingala_kernel/heightpolicy.py:237-347`, `:475-498`; `libs/kernel/src/pingala_kernel/stages/s4_massing.py:1869-1882`, `:2031-2041` | volume + height wave (kernel 0.8.0) |
| 17 | Use per building | MISSING | DATA (+BRIEF) | `builder.py:1029-1125`; `estimate.py:980-1027`; `libs/kernel/src/pingala_kernel/uses.py:91-100` | W2b |
| 18 | Open-space location | HARD-CODED | DATA | catchment `builder.py:1013-1027`, `estimate.py:902-937`; `libs/kernel/src/pingala_kernel/openspace.py:1-24` | W2b |
| 19 | Trees | HARD-CODED | DATA (target) | `builder.py:772-807`; planting `libs/kernel/src/pingala_kernel/stages/s7_open_space.py:42-74` | W1, W2b |
| 20 | Parking | HARD-CODED | NO-DATA (+CODE, BRIEF) | `builder.py:566-606`; `libs/kernel/src/pingala_kernel/stages/s8_parking.py:22-25`, `:28-60` | W2b |
| 21 | Podium / amalgamation | PARTLY | CODE (Comply) | `s4_massing.py:1757-1778`, `:1573-1605`, `:1410-1438` | W2b, volume wave |
| 22 | Compliance checks | PARTLY | CODE (+SAFETY-FLOOR, USER) | `evaluate.py:238-317`, `:320-383`; `validation.py:210-262` | W0, W2a, density wave |
| 23 | Option ranking | HARD-CODED | DATA* (+BRIEF weights) | `services/generator/src/pingala_generator/scoring/ranking.py:111-162`, `:181-263` | W3, density wave |
| 24 | Brief "uses" | MISSING | BRIEF | `builder.py:1033`, `:1061-1084`, `:1097-1104`, `:1117-1122` | W2b |
| 25 | Terrain / slope | MISSING | NO-DATA | `heightpolicy.py:66`, `:524`, `:576` | volume + height wave |
| 26 | Hydrology / flood / drainage | MISSING | DATA (mapped water) / NO-DATA (flood) | `openspace.py:19-24`, `:59-60`; `libs/kernel/src/pingala_kernel/rules.py:801` | W2b |
| 27 | Sun path / shadow / wind | MISSING | NO-DATA† | no code path; street H/W envelope only (`heightpolicy.py:313-347`); daylight proxy `evaluate.py:462-463` | partly (street envelope) |
| 28 | Building types | MISSING | DATA | 10 typologies `typology.py:87-98`, `:148-169`; profiles snapshot `:280-287` | W0, W2a |

## 2. Counts per class

| v1 verdict | Rows (v1) | | v2 class | Rows (v2) |
|---|---|---|---|---|
| DATA-DRIVEN | 1 (#1) | | DATA | 21 (#1-14, #16-19, #23, #26, #28) |
| PARTLY | 4 (#7, #14, #21, #22) | | BRIEF | 1 (#24) |
| HARD-CODED | 16 (#2-6, #8-13, #16, #18-20, #23) | | USER | 0 as primary (secondary on #3, #4, #14, #22) |
| MISSING | 7 (#15, #17, #24-28) | | CODE | 2 (#21, #22) |
| | | | SAFETY-FLOOR | 1 (#15) |
| | | | NO-DATA | 3 (#20, #25, #27†) |
| | | | HARD-CODED | 0 |

v1 row #10 is counted as HARD-CODED and #14 as PARTLY (v1 gave both two labels). v1's summary
table row #16 was edited after the audit to "DATA (was HARD-CODED)"; the v1 verdict here is the
one in its section D9.

**W4 "done when" (no HARD-CODED rows where data exists): met at row level, not met at constant
level.** No row's primary class is HARD-CODED. But 6 decision rows (#1, #10, #13, #15, #16, #23,
marked `*`) still carry a typed-in constant on their path where data exists. The ones
that matter most:

- `GAP_TO_HEIGHT` (k x height by climate, `typology.py:174-182`), which drives plot sizing
  (#13), the gap preference (#15), breathability and the "light" objective (#23);
- the precedent search targets ("tall" = 90 m, "dense" = FSI 4.0 / 2.8, `precedents.py:161-212`,
  #1);
- the headline density / height labels (`builder.py:855-856`), behind the live "High-rise" chip
  on a 7.7-floor design;
- the street-grid aspect ratio 1.3 (`s1_network.py:93`, #10);
- the height noise factor 0.35 (`s4_massing.py:1876`, #16);
- the optimiser gene ranges (`services/generator/src/pingala_generator/optimiser.py:104-175`);
- the kernel's daylight proxy (`evaluate.py:462-463`), used by the judge (#23).

Row #27 (sun, shadow, wind) is not modelled and not flagged to the user, which breaks the plan's
rule "where data does not exist, say so".

---

## 3. Per-decision detail

Format: inputs -> logic -> source -> numbers -> class -> residual gap.

### A. Brief and precedents

**#1 Which precedents.**
- **Inputs, logic, source:** brief signals and text, library records. `rank_precedents` scores
  each place on its measured form (`precedents.py:266-301`, `:362-414`). The component
  weights are fixed at `precedents.py:61-70`: height 0.35, place 0.30, layout / cues / region
  0.15, FSI / text 0.12, streets 0.08. At most 2 places per city (`:55`). The top 3 are weighted
  by score (`builder.py:185-189`, `app.py:64-71`).
- **Numbers:** the brief is turned into typed search targets (`precedents.py:161-212`):
  - "tall" = 90 m, "low" = 12 m, "mid" = 24 m;
  - "dense" = FSI 4.0 with towers, else 2.8; "low density" = FSI 0.9;
  - grid = 90-130 junctions per km², organic 260-350.

  Measured-cue thresholds are typed too: tower district mean 25 m, low-rise 12 m (`:57-59`).
- **Class:** DATA*.
- **Residual gap:** the targets could be library quantiles (the way `estimate.CUE_QUANTILE`
  does it at `estimate.py:80-88`). The weights are an uncalibrated methodological choice.

**#2 Base parameters.**
- **Inputs, logic:** the ranked precedents' measured metrics, the library, the typology profiles
  and the layer statistics. `Estimator.metric` (`estimate.py:771-794`) goes precedents -> local
  library -> typology (region) -> library (region) -> typology (all) -> library (global). Each
  value is seeded within its IQR (`VARIATION = 0.5`, `estimate.py:78`, `:536-539`).
- **Source:** data with a `data_ref`. `NO_DATA` (`builder.py:82-120`) is used only when every
  level is empty (`builder.py:352-357`). The archetype labels survive as names only
  (`builder.py:166-171`, `estimate.py:92-99`).
- **Guard:** `test_no_preset_or_default_where_data_exists` (`test_data_driven.py:166-181`)
  fails the build on `default` or `precedent` provenance for the W1 parameters.
- **Class:** DATA.
- **Residual gap:** the guard covers intent parameters only, not kernel constants.

**#3 FSI target.**
- **Logic:** `resolve_density` (`density.py:959-1017`) takes the first tier that answers:
  - primary: a stated FSI or amount (`:335-455`); homes and people are converted with CEPT
    medians, `factor` `:234-268`;
  - secondary: a named place or the character's precedents (`:511-577`);
  - tertiary: feel words, from the library places in the implied half of each dimension
    (`:651-824`);
  - context: the surroundings' coverage x floors (`:841-931`), else the library (`:827-839`);
  - statutory last: `baseline_fsi` (`:969-981`).

  The code is written to the chain as a cap in Comply or a baseline in Explore
  (`density.py:1000-1015`). The cap is applied in `services/intent/src/pingala_intent/conflicts.py:272-285`
  (Comply only, `:249-251`).
- **Class:** DATA (BRIEF when the brief states the amount; CODE only when nothing else answers).
- **Residual gap:**
  - the feel-lexicon directions are typed (`services/intent/src/pingala_intent/signals.py:356-384`);
    no "feel word to form" corpus exists, and the reading is shown in `fsi_basis`;
  - the surroundings tier's IQR is a typed ±15% (`density.py:922`) when neighbour heights are
    measured;
  - `NO_DATA fsi_target = 1.5` (`builder.py:83`) is reached only when no tier and no code answers
    (`builder.py:982-987`).

**#4 Height min / mean / max.**
- **Logic:** heights come from a named place or feel words when present (`density.py:529-542`,
  `:754-769`), else from the site's library levels (`:944-956`, `:994-999`), else from the
  estimator (`builder.py:610-620`). min = mean - 1 std (`:621-631`). A brief storey count sets
  max = storeys x 3.2 m and keeps the measured mean-to-upper ratio (`:632-652`). A code cap in
  Comply keeps the ratio (`conflicts.py:252-271`).
- **Class:** DATA (BRIEF for storeys, CODE cap in Comply).
- **Residual gap:**
  - upper height = mean + 2 std (`estimate.py:399-416`) is a methodological constant;
  - `stepback_rules: [{"above_m": 24, "depth_m": 3}] if hmax > 30` (`builder.py:926`) has no
    provenance and no data. It is written onto every building above 24 m (`s4_massing.py:1848-1854`)
    but changes no geometry;
  - the floor height is 3.2 m everywhere (`libs/kernel/src/pingala_kernel/core.py:26`,
    `builder.py:65`, `density.py:58`, `conflicts.py:18`).

**#5 Ground coverage.**
- **Logic:** `E.metric("form.building.coverage", typology_key="coverage")` (`builder.py:664-670`);
  feel words (spacing) can override it (`:671-672`). The kernel steers the value into the chosen
  typology's IQR (`typology.py:1349-1358`, `:1367-1369`). A code or user cap applies
  (`conflicts.py:286-298`).
- **Class:** DATA.
- **Residual gap:** none material.

**#6 Building depth.**
- **Logic:** the typology profile's `building_depth_m` (`builder.py:700-707`), steered and clamped
  6-40 m by the kernel (`typology.py:1370`). Slabs are clamped to 10-16 m (`:1403-1404`, cited as
  CEPT).
- **Class:** DATA.
- **Residual gap:** the slab clamp is literature-derived and typed.

### B. Streets and blocks

**#7 Street widths per class.**
- **Logic:** the median of measured right-of-way widths per class in the precedents -> city ->
  region -> all (`builder.py:398-402`, `estimate.py:826-859`, `MIN_SEGMENTS = 8` `:76`). "Supports
  car traffic" raises the carrying streets to the local median (`builder.py:403-417`).
- **Kernel:** width = max(intent, site `road_width_min`, code minimum) (`s1_network.py:362-365`).
  The code minimum is sized for the tallest building in typology mode (`:133-153`) and exists only
  with a code pack, which Explore strips (`core.py:302-328`). Then the workability floor
  (`s1_network.py:372-375`, `validation.py:54-64`, `:83-89`).
- **Class:** DATA (+CODE in Comply, SAFETY-FLOOR workability).
- **Residual gap:** `DEFAULT_ROW` (`s1_network.py:47`) applies only when the intent has no width.

**#8 Carriageway split.**
- **Logic:** the measured splits per class (`builder.py:418-427`). `NO_DATA["split"]` and the
  kernel's `DEFAULT_CARRIAGE` (`s1_network.py:48-54`) are fallbacks only.
- **Class:** DATA.

**#9 Grid vs organic.**
- **Logic:** organicness = (entropy - 0.35) / 0.6 of the measured orientation entropy
  (`builder.py:270-272`, `:430-440`). A "grid" cue takes the library's 10th percentile
  (`:463-483`, `estimate.py:85`). Feel words can override it (`builder.py:441-448`).
- **Class:** DATA.
- **Residual gap:** the entropy mapping is a shared methodological transform (the ranking uses
  the same).

**#10 Where streets go.**
- **Inputs:** junction spacing from the measured intersection density (`builder.py:484-495`),
  block size and perimeter (#12), and organicness.
- **Logic:** unchanged generator:
  - a grid in the site's minimum-rectangle frame (`s1_network.py:107-130`), phase 0.35-0.65
    (`:117`);
  - bend amplitude organicness x 0.18 x spacing (`:123`);
  - spacing = min(max(junction spacing, sqrt(mean block)), perimeter / 4 x 1.25), at least 30 m,
    **x 1.3 along the long axis** (`:84-93`).
- **Now added:** context streets are continued first (`:395-422`); pieces shorter than 20 m are
  dropped (`:409-410`, `validation.py:64`); water and rail barriers apply to context lines.
- **Class:** DATA* (inputs from data; the layout generator is fixed).
- **Residual gap:**
  - the 1.3 aspect and the 0.18 amplitude are typed; block shape is measured
    (`form.block.shape_compactness`);
  - there is still no connectivity or dead-end logic (`connectivity_index` and `dead_end_ratio` are
    NO-DATA and hidden, `services/intent/src/pingala_intent/edits.py:213-227`);
  - the OpenGen baseline and the methods dataset's network methods are not used.

**#11 Street class.**
- **Numbers from data:** the pedestrian share, one-way share and hierarchy depth
  (`builder.py:496-547`); brief cues move them to library quantiles (`estimate.py:80-88`).
- **Placement rule (unchanged):**
  - the line nearest each access point becomes a collector (`s1_network.py:425-431`);
  - pedestrian lines are a seeded permutation of the rest (`:445-447`);
  - arterials come only from locks or context streets (`:448-458`).
- **Fixed since v1:** pedestrian streets no longer count as vehicle or fire access in typology
  mode (`libs/kernel/src/pingala_kernel/codecheck.py:146`, `:196-200`).
- **Class:** DATA (shares).
- **Residual gap:** where the pedestrian and collector lines go is random / nearest-line, not
  learned from the measured street hierarchies.

**#12 Block size.**
- **Logic:** the measured typical block (precedents, else the typology's block area)
  (`builder.py:711-716`). The range is the typology's (else the library's) IQR spread; the longest
  perimeter = sqrt(4 pi x area / measured compactness) (`:1127-1168`). The kernel realises it
  through the street spacing (#10) and drops pieces under 0.25 x `size_min`
  (`libs/kernel/src/pingala_kernel/stages/s3_parcels.py:105-112`).
- **Class:** DATA.

**#13 Plot frontage / depth.**
- **Logic:** the typology profile's `frontage_m` and `plot_depth_m` (`builder.py:718-723`),
  steered into the block typology's IQR (`typology.py:1371-1372`).
- **Plots sized for height (W0):**
  - side need = max(drawn side, gap / 2, k x expected height / 2) (`typology.py:1379-1383`);
  - tower lots hold the plate plus open space on every side (`:1394-1398`);
  - free-standing plots hold `MIN_PLATE_M = 8` (`:1286`, `:1399-1402`).
- **Class:** DATA*.
- **Residual gap:**
  - k is the typed `GAP_TO_HEIGHT` (`typology.py:174-182`);
  - the tower plate is clamped to 16-32 m (`:1395`);
  - the courtyard plot is at least 15 m deep (`:1405-1406`, CEPT);
  - plots are still sized before volume is allocated (volume-height README, "plot size" cap).

### C. Buildings

**#14 Footprint in plot.**
- **Logic:** per block, `design_for` (`typology.py:1333-1425`):
  - draws the front, side and rear set-backs and the gap from the profile IQR (`:1361-1366`), with
    typology floors `Spec.*_min_m` (`:148-169`);
  - steers coverage, depth, frontage and plot depth (`:1367-1372`).
- **Code (Comply):** max(code, typology) (`typology.py:39-40`).
- **User and site set-backs:** checked building by building with or without a code pack
  (`evaluate.py:386-439`).
- **Class:** DATA (+CODE in Comply, USER set-backs).
- **Residual gap:**
  - `Spec` minimum set-backs (1.5-4 m) are typed practical floors;
  - `WALL_GAP_M = 0.05` (`s4_massing.py:81`, `:401`) is a geometric tolerance only.

**#15 Distance between buildings.**
- **Logic:**
  - **Global floor** `required_gap` (`validation.py:67-72`): max(3 m, 0.25 x H) up to 15 m, and
    max(6 m, 0.3 x H) above. Party walls are exempt only up to 24 m (`:48`, `:161-162`);
  - volume solving treats the floor as an exclusion zone and resolves it by reshaping, never by
    removing floors (`volume.py:1-29`, `:149`, `:293-329`);
  - **typology preference:** k x H by climate (`typology.py:174-182`; `Design.side_at` / `rear_at`
    `:1258-1266`); slabs 1.5 x (`:184`);
  - **code (Comply):** DCPR Table A.
- **How it is stated:** the violation says "Pingala spacing floor: at least 3 m, 0.25 x height up
  to 15 m, 6 m and 0.3 x height above" (`validation.py:226-242`). The cap label for the party
  wall is "(24 m, fire separation)" (`s4_massing.py:2012`).
- **Class:** SAFETY-FLOOR* (+DATA gap draws, CODE in Comply).
- **Residual gap:**
  - `GAP_TO_HEIGHT` is typed by climate, although the kernel measures gap / H
    (`libs/kernel/src/pingala_kernel/breathing.py:169-183`) and official measured heights exist
    for 29 places (`heightpolicy.py:8-19`);
  - R-MAS-LIGHT states k with `source: default` and a note naming the typology dataset
    (`rules.py:365-391`), which suggests that k is data;
  - the owner has not decided whether 0.5 x H is a cap (roadmap).

**#16 Which building gets which height.**
- **Logic:** the height policy (`heightpolicy.py:436-498`) from the committed snapshot of 26,738
  official measured buildings in 29 places:
  - context gradients per feature at the local -> region -> global level (`:237-266`), applied
    only when the ratio is not flat and the places agree (`:168-183`);
  - the street envelope = the measured upper quartile of H/W per typology, region and class
    (`:282-347`).
- **Per plot:** suggested height = intent mean x factor + noise (`:495-498`,
  `s4_massing.py:1869-1882`).
- **Caps:** the brief, the precedents' upper height, the code (Comply), the policy, the party wall
  (`s4_massing.py:1885-1898`) and the spacing floor; character height is a suggestion
  (`:2028-2032`). Volume is water-filled to goal = min(target, cap) x site area (`:2037-2041`).
- **Class:** DATA*.
- **Residual gap:**
  - the noise is N(0, 0.35 x measured std) (`s4_massing.py:1876`): 0.35 is typed, the spread is
    data;
  - the thresholds `FLAT = 0.03`, `MIN_PLACES`, `MIN_STREET_N = 100`, `PARK_MIN_M2 = 2000` and
    `SQUARE_MIN_M2 = 400` (`heightpolicy.py:50-65`) are methodological;
  - the base `Spec.floors_max` character floors (`typology.py:148-169`) are typed but raised by
    the data (`:1434-1464`);
  - no South Asian measured heights: Mumbai uses the global profiles.

**#17 Use per building.**
- **Logic:**
  - commercial and civic floor-area shares and active frontage per class and corner come from
    `use_stats` (precedents -> city -> region -> all, POI-poor places excluded) (`builder.py:1029-1125`,
    `estimate.py:950-1027`, `services/intent/src/pingala_intent/use_stats.py:44`);
  - the kernel ranks plots by the measured class share, then by attractor pull (`uses.py:91-120`);
  - civic plots go next to public open space (`uses.py:130-160`); under DCPR, civic is only placed
    where Table A has a row (`s4_massing.py:1535-1563`).
- **Class:** DATA (+BRIEF).
- **Residual gap:**
  - the attractor pull uses a NO-DATA radius (120 / 150 m, `builder.py:115-116`, `:833-843`) and a
    typed Gaussian sigma of 60 / 75 m with no provenance (`:846`);
  - "homes keep at least 10%" (`uses.py:69-70`) and `CIVIC_MIN_PLOTS = 0.5` (`:42`) are typed.

**#18 Open-space location.**
- **Logic:**
  - the catchment = the median of the methods dataset's set-cover radii (`estimate.py:902-937`);
    people-first briefs take the lower quartile (`builder.py:1013-1027`);
  - the kernel places brief squares and the central park, then parks for unserved homes, then fills
    to the target (`openspace.py:1-24`);
  - the share comes from the measured open-space ratio (`builder.py:762-768`), moved by brief cues
    to library quantiles (`:782-813`); the code minimum applies in Comply (`conflicts.py:319-329`).
- **Class:** DATA.
- **Residual gap:**
  - `BUDGET_CAP = 1.6`, `CELL_M = 15`, `MIN_CARVED_M2 = 900` and `MAX_CARVE_SHARE = 0.4`
    (`openspace.py:45-53`) are methodological;
  - the catchment is straight-line;
  - context parks are not in `SiteContext`;
  - the legacy 60% central park survives only for `blocks.typology: off`
    (`s3_parcels.py:45`, `:339-342`).

**#19 Trees.**
- **Logic:** the tree-cover target = the measured green ground share (`builder.py:772-781`), raised
  by brief cues to library quantiles (`:792-803`). Planting densifies over a spacing ladder until
  the crowns reach the target (`s7_open_space.py:50-56`, `:441-449`).
- **Class:** DATA (target).
- **Residual gap:**
  - crown sizes, the spacing ladder, `LAWN_SHARE = 0.4` and `MAX_TREES = 4000`
    (`s7_open_space.py:42-74`) have no data (no species or canopy layer). Canopy is said to be
    unmapped (`rules.py:821-826`), but the typed spacings are not.

**#20 Parking.**
- **Logic:** the ratio is `NO_DATA` 1.0 per 100 m² with "not considered" (`builder.py:597-606`)
  and the type mix is NO-DATA (`:603-606`). A car-free brief gives 0 on the street; in Comply it
  keeps the code's stand-in underground (`:578-596`), in Explore no parking (`:566-577`). The
  kernel requires max(intent, code minimum) (`s8_parking.py:31-33`). Podium spaces are the built
  podiums / 25 m², stated as "a default basis, not measured data" (`:22-25`, `:61-64`); the rest
  goes underground.
- **Class:** NO-DATA (+CODE minimum in Comply, BRIEF car-free).
- **Residual gap:**
  - `BAY_LENGTH_M = 6` and the 4.5 m carriageway threshold for kerb parking (`s8_parking.py:22`,
    `:40`) are typed and not flagged;
  - DCPR Table 21 (per flat) is not evaluated.

**#21 Podium / amalgamation.**
- **Comply:** row plots combined, then amalgamated against the DCPR minimum plot, then courtyard
  blocks (`s4_massing.py:1757-1776`).
- **Explore:** `amalgamate_free` with the typology's own side gaps, no minimum plot
  (`:1573-1605`).
- **Podiums:** under point blocks in Explore (`:1410-1438`), and where DCPR Reg. 37(31) allows in
  Comply.
- **Class:** CODE (Comply) with typology data in Explore.
- **Residual gap:** `MIN_GAIN = 0.02` (`libs/kernel/src/pingala_kernel/stages/amalgamate.py:45`),
  `RING_MIN_GAIN = 0.02` (`s4_massing.py:1570`), `PODIUM_FLOORS = 1`,
  `MIN_PODIUM_PARKING_M2 = 100` and the building lengths 9 / 30 / 45 m (`:83-96`) are typed
  character knobs. No dataset measures them.

**#22 Compliance checks.**
- **What is checked:**
  - site-wide FSI, height, coverage, street, parking and open space (`evaluate.py:259-304`);
  - per-building code rules when a pack applies (`:305-307`);
  - user and site set-backs with or without a code (`:308`, `:393-439`);
  - the spacing floor and street workability, `source: default` (`:310`, `validation.py:210-262`).
- **Missing code inputs:** reported as `unchecked`, never as passed silently (`evaluate.py:312-316`,
  `codecheck.py:54-56`).
- **Explore:** `baseline_report` lists every DCPR rule exceeded with its delta (`evaluate.py:320-383`);
  the code's FSI comes only from `baseline_fsi` (`:356-362`).
- **Class:** CODE (+SAFETY-FLOOR, USER).
- **Residual gap:** DCPR is the only pack with rule files (`libs/codepacks/rules/dcpr/`); UDCPR and
  GDCR have none.

**#23 Option ranking.**
- **Logic:** positions (weighted CDF) among comparable measured places (city -> region / climate
  -> all, `MIN_PLACES = 5`) (`ranking.py:165-178`, `services/generator/src/pingala_generator/scoring/reference.py:53-56`):
  - yield = closeness to the FSI target (`ranking.py:193-205`);
  - fidelity = brief asks on the measured form;
  - realism = typicality;
  - weights = one default unit each plus one per brief ask, with `brief / data / default`
    provenance (`:111-162`).
- **Without a library:** the legacy hand-set weights, flagged "Not considered: no data"
  (`services/generator/src/pingala_generator/scoring/__init__.py:88-93`).
- **Class:** DATA* (+BRIEF weights).
- **Residual gap:**
  - "light" is the kernel breathability, a typed formula (0.4 / 0.25 / 0.15 / 0.2,
    `breathing.py:197-201`) on the typed k; its detail says "no measured distribution"
    (`ranking.py:245-252`), yet measured H/W exists (`heightpolicy.py:282-347`);
  - the judge's liveability uses the kernel's typed daylight proxy (`evaluate.py:462-463`) and
    typed mixes (`services/rnd/src/pingala_rnd/judge.py:641-653`).

### D. Brief uses, environment, types

**#24 Brief "uses".**
- **Logic:** "homes, not commercial" gives commercial 0; a named use takes the upper quartile of
  the measured share; "mixed / shops" takes the upper quartile of active frontage; "on every
  corner" gives 100% corners (`builder.py:1061-1084`, `:1097-1104`, `:1117-1122`).
- **Class:** BRIEF (measured by DATA).
- **Residual gap:** the towers "residential" brief still places 12-16% civic (roadmap W3).

**#25 Terrain / slope.**
- **Logic:** none. "Terrain not considered: no terrain data" is in the height policy summary and
  "Why?" (`heightpolicy.py:66`, `:524`, `:576`).
- **Class:** NO-DATA.
- **Residual gap:** it is stated only inside the height policy text, not for streets or drainage.

**#26 Hydrology.**
- **Logic:** mapped water polygons and streams (6 m wide) are cut out of the blocks
  (`openspace.py:19-24`, `:59`; `s3_parcels.py:105-111`). Flood and drainage are "Not considered:
  no data" (`rules.py:801`). Water also feeds the height gradient (`heightpolicy.py:360-385`).
- **Class:** DATA (mapped water) / NO-DATA (flood).
- **Residual gap:** edge attractors ("water") are still placed at the boundary's first vertex
  (`libs/kernel/src/pingala_kernel/stages/s2_attractors.py:76-77`), not at the water.

**#27 Sun path / shadow / wind.**
- **Logic:** none. The only daylight logic is the street envelope (DATA, #16) and the kernel's
  daylight proxy `1 - (H/W - 0.5) / 2.5` (`evaluate.py:462-463`, typed).
- **Class:** NO-DATA†: sun position is computable from the site location, but no "not
  considered" note exists (grep of the intent, kernel rules and scoring found none).
- **Residual gap:** say it, as for terrain.

**#28 Building types.**
- **Logic:** 10 typologies (`typology.py:87-98`) with profiles from the typology dataset
  (`:280-287`; 4,805 blocks, all "provisional").
- **Selection:** evidence scores with typed weights `WEIGHTS` (`:71-79`), brief words (`:196-233`),
  a hand-labelled place -> typology map (`:235-259`) and intent-fit spreads (`:266-273`). The
  intent chooses the same way (`estimate.py:486-517`).
- **Class:** DATA.
- **Residual gap:**
  - the selection weights, `PLACES` and `MIX_MARGIN = 0.12` (`typology.py:64`) are typed;
  - the profile heights are mostly modelled: floors = height / 3.2 in the snapshot;
  - there is still no second plate on one lot.

---

## 4. What changed since v1, in one line per wave

- **W0:** safety floors (spacing, workable streets, heights), plots sized for height, set-backs
  checked without a code, typologies (#13-#15, #22, #28).
- **W1:** presets removed; every intent number from data, brief, user or code; guard test (#2-#9,
  #11-#13).
- **W2a:** unchecked is not broken, zone from mapped land use, no empty plots, brief-faithful
  typologies (#22, #28).
- **W2b:** uses (#17, #24), catchment parks (#18), trees said (#19), parking as built (#20), water
  (#26), dead parameters hidden.
- **W3:** data-positioned ranking and judge v2 (#23).
- **Density wave:** the FSI hierarchy and Explore / Comply (#3, #22).
- **Volume + height wave:** volume conservation, the data-backed height policy, terrain said (#15,
  #16, #25).

---

## 5. Remaining hard-coded constants in the decision paths

"HD" = HARD-CODED where data exists (fails W4); "H0" = HARD-CODED, no dataset exists (not a W4
failure, but should be flagged).

| Constant | Value | Where | Class | Justification or gap |
|---|---|---|---|---|
| Party-wall height | 24 m | `validation.py:48`; `s4_massing.py:1886-1898`; label `:2012` | SAFETY-FLOOR | Stated when it binds. It is a fire-separation assumption (≈ the high-rise threshold), not measured. It drives most of the medieval shortfall (roadmap: 198 plots). Owner decision pending. |
| Spacing floor | max(3 m, 0.25 H) ≤ 15 m; max(6 m, 0.3 H) above | `validation.py:49-50`, `:67-72`; message `:229-233` | SAFETY-FLOOR | Basis cited (DCPR Table A-like, NBC 2016 fire access). Stated on violation and in cap reasons. |
| Street workability minimums | carriageway 7 / 6 / 5.5 (3.5 one-way) / 3 m; footpath 2 / 1.8 / 1.5 / 0 / 3 m; length 20 m | `validation.py:54-64` | SAFETY-FLOOR | IRC / street-design practice, stated on violation (`:243-261`). |
| Gap-to-height k by climate | 0.3-0.5 (Mumbai 0.5) | `typology.py:174-182`; slab x1.5 `:184` | **HD** | The kernel already measures gap / H (`breathing.py:169-183`) and 26,738 official heights exist. R-MAS-LIGHT labels it with a dataset note (`rules.py:365-391`). |
| Precedent search targets | tall 90 m, mid 24, low 12; dense FSI 4.0 / 2.8, low 0.9; junctions 90-130 / 260-350 | `precedents.py:161-212`; tower / low-rise means 25 / 12 m `:58-59` | **HD** | Library distributions exist; use quantiles as `estimate.CUE_QUANTILE` does. |
| Precedent component weights | 0.35 / 0.30 / 0.15 / 0.15 / 0.15 / 0.12 / 0.12 / 0.08 | `precedents.py:61-70` | H0 | A method choice; no labelled "right precedent" data to calibrate against. |
| Headline labels | density high ≥ FSI 2.5, low < 1.3; height high ≥ 40 m, low ≤ 12 m; street by lane / H/W | `builder.py:855-860` | **HD** | Library FSI / height tertiles exist. It causes the "High-rise" chip on a 7.7-floor design (the intent's upper height is ≥ 40 m). |
| Stepback rule | `{"above_m": 24, "depth_m": 3}` if hmax > 30 | `builder.py:926`; copied to buildings `s4_massing.py:1848-1854` | H0 | No provenance, no geometry effect, no upper-floor set-back data (volume-height README). Flag it as NO-DATA or drop it. |
| NO_DATA placeholder table | e.g. `fsi_target 1.5` (`builder.py:83`), coverage 0.5, heights 12 / 20 / 6, rows 24 / 15 / 9 / 5 / 4, block 2,500-8,000, plot 10 x 22, open 0.12, trees 0.15 | `builder.py:82-120` | NO-DATA | Used only when no level has data (`builder.py:352-357`, `:982-987`, `:1132-1136`); flagged; guarded. |
| NO_DATA always-used keys | parking 1.0 / 100 m², mix 0.1 / 0.3 / 0.6, car-free 0.35 / 0.65; connectivity 0.75; dead-end 0.1; attractor radius 120 / 150 m; WWR 0.5 / 0.3 / 0.3; bay 4.5 m; feel 0.5 | `builder.py:107-119`, `:575-576`, `:594-606`, `:833-843`, `:889-895`, `:944`, `:963` | NO-DATA | No dataset. Dead-end and connectivity could be derived from the OSM street layers but are not measured (hidden, `edits.py:213-227`). |
| Attractor falloff sigma | 60 m (transit 75) | `builder.py:844-847` | H0 | No provenance; feeds the use ranking pull (`uses.py:101-103`). |
| Modern-twist glazing, material palette, transit stops | +0.1 WWR; palette lists; 2 stops | `builder.py:825-828`, `:949-951`, `:902-904` | H0 | Facade not measured; palette and stops are hidden or not wired. |
| CEPT floor-area conversion factors | median GFA per home / person / people per home | `density.py:185-268` | DATA | Median of CEPT case studies (region ≥ 3, else all). Only Ahmedabad records (n = 7-8). |
| Surroundings FSI spread | ±15% | `density.py:922` | H0 | A stated IQR stand-in when neighbour heights are measured. |
| Feel-word lexicon directions | cozy: height ↓ grain ↓ width ↓; lively; calm; luxurious; royal; airy | `signals.py:356-384` (not density.py; density only labels them `density.py:83-94`) | H0 | The numbers come from data; the directions are typed; no feel-to-form corpus (roadmap, owner input). The reading is shown in `fsi_basis`. |
| Brief cue quantiles | green 0.75, central park 0.9, grid 0.1, car-free 0.9, pedestrian 0.75, tree-lined 0.75, shaded 0.5 | `estimate.py:80-88`; duplicated `scoring/fidelity.py:35-45` | BRIEF (methodological) | A mapping from words to a percentile of measured data. It lives in two places. |
| Floor height | 3.2 m | `core.py:26`, `builder.py:65`, `density.py:58`, `conflicts.py:18` | H0 | Global; the typology snapshot itself derives floors = height / 3.2. Could be measured where OSM levels and heights coexist (unverified). |
| Height noise factor | 0.35 x measured std | `s4_massing.py:1876` (legacy `:1008`) | **HD** | The spread is data; the 0.35 damping is not. |
| Height-policy thresholds | `FLAT` 0.03, `MIN_PLACES` 2 / 3 / 3, `MIN_STREET_N` 100, park ≥ 2,000 m², square ≥ 400 m², `LOCAL_KM` 30 | `heightpolicy.py:50-65` | methodological (evidence thresholds) | Park and square sizes mirror the extraction's definitions. |
| Street grid composition | aspect x1.3, spacing floor 30 m, perimeter / 4 x 1.25, bend 0.18, phase 0.35-0.65 | `s1_network.py:84-93`, `:117`, `:123` | **HD** (aspect), H0 (others) | Block aspect is measurable (compactness, block dimensions). |
| Typology Spec | character floors 8 / 8 / 5 / 4 / 6 / 4 / - / 12 / - / 4; set-back floors 0.75-4 m; tower plates 24 / 22 m (clamp 16-32); least tower floors 8 | `typology.py:148-169`, `:1395` | H0 (plates: HD, profile `building_depth_m` is drawn but clamped) | Character floors are raised by data (`:1434-1464`) and are suggestions in 0.8.0. |
| Typology selection | weights 3 / 1 / 2 / 0.6 / 1.25 / 1; mix margin 0.12; PLACES map; FIT spreads | `typology.py:64-79`, `:235-259`, `:266-273` | H0 | Method choice; the PLACES map could be replaced by the library's classified typology per place. |
| CEPT literature constants | slab depth 10-16 m; courtyard plot ≥ 15 m; light well 8%, chowk 3-6 m; deep 15 m; fully built 0.85 | `typology.py:188-192`, `:1403-1406` | H0 (literature) | Cited to CEPT; typed. |
| Optimiser gene ranges | block 0.7-1.4, height 0.75-1.25, coverage 0.8-1.2, open 0.85-1.35, organic ±0.25, courtyard ±0.3, depth 0.8-1.2, plot width 0.8-1.3 | `optimiser.py:104-175` | **HD** | Every moved value carries its measured IQR in `data_ref` (`estimate.py:188-202`); the genes ignore it. |
| Judge weights | fidelity 0.30, context 0.20, realism 0.20, liveability 0.20, diversity 0.10; unchecked 0.02 / cap 0.2; liveability mixes | `judge.py:77-78`, `:96-102`, `:641-653` | H0 (methodological) | The evaluation rubric, documented in `docs/rnd/judge.md`. v1 ask thresholds (`:208-270`) are used only without a library. |
| Ranking default weights | one unit per objective (+1 per ask) | `ranking.py:68`, `:151-162` | BRIEF / default (declared) | Provenance `default` with "brief silent: one default unit". |
| Legacy scoring weights | 0.3 / 0.3 / 0.25 / 0.1 / 0.05; context 0.15; breath 0.1 | `scoring/__init__.py:51-66` | NO-DATA | Only without a library; flagged (`:88-93`). |
| Kernel scores / daylight proxy | walk 200 / 600 / 120; daylight 1 - (H/W - 0.5) / 2.5; overall 0.3 / 0.3 / 0.3 / 0.1 | `evaluate.py:450-453`, `:462-463`, `:479` | **HD** (daylight) | Measured H/W distributions exist (`heightpolicy.py:282-347`); the judge's liveability still reads it. |
| Breathability | 0.4 / 0.25 / 0.15 / 0.2; comfort ≤ 70% coverage | `breathing.py:197-201` | H0 | Declared "no measured distribution" in the ranking (`ranking.py:251`). |
| Tree spacing and crowns | ladder 16 / 15 / 12 -> 7 / 7.5 / 5.5 m; crowns 3-7 m; lawn 0.4; 4,000 cap; 2 m clearance | `s7_open_space.py:42-74` | H0 | No species or canopy data; only "canopy not mapped" is said (`rules.py:821-826`). |
| Parking bay sizes | 25 m² per space; kerb bay 6 m; kerb carriageway ≥ 4.5 m | `s8_parking.py:22-25`, `:40` | 25 m²: NO-DATA (stated); 6 m and 4.5 m: H0 | 25 m² is stated in the rule (`rules.py:477-480`). |
| Amalgamation / podium knobs | gain 2%; ring gain 2%; podium 1 floor, ≥ 100 m²; lengths 9 / 30 / 45 m | `amalgamate.py:45`; `s4_massing.py:83-96`, `:1570` | H0 | Character knobs (see `docs/dcpr-yield.md`). |
| Open-space placement | budget cap 1.6; cell 15 m; carve ≥ 900 m², ≤ 40%; stream 6 m | `openspace.py:45-59` | H0 (methodological) | |
| Use allocation | homes ≥ 10%; civic ≥ 0.5 median plot | `uses.py:42`, `:69-70` | H0 | |
| Volume tolerances | 1%; plates 25 m² / 144 m²; 3 top-up rounds; 4 spacing passes | `volume.py:49-57` | H0 (numerical) | |
| Code-pack place map | dcpr -> Mumbai / south_asia / Aw | `estimate.py:101-105` | CODE (legal fact) | |
| High-rise threshold | 32 m | `codecheck.py:76`, `conflicts.py:20` | CODE | DCPR Reg. 2(75). |
| Precedent estimator thresholds | `MIN_MASS` 0.2; `MIN_SAMPLES` 2 / 3 / 3; `MIN_RELIABLE` 1 / 1.5 / 2; `MIN_PROFILE_N` 10; `MIN_SEGMENTS` 8; `VARIATION` 0.5 | `estimate.py:68-78` | methodological (evidence thresholds) | |
| Upper height | mean + 2 std, ≤ tallest | `estimate.py:399-416` | methodological | |
| POI-poor cut-off | 2 POIs / ha | `use_stats.py:44` | methodological | |

---

## 6. Gaps found

**Data-exists-but-typed (W4 failures at constant level):**
- `GAP_TO_HEIGHT` (k x H by climate, `typology.py:174-182`). Measure gap / H from the official
  measured heights (the kernel's own `breathing` method) per climate group, and fix R-MAS-LIGHT's
  provenance, which cites the typology dataset for a typed value.
- Precedent search targets (`precedents.py:161-212`, `:57-59`): replace them with library
  quantiles.
- Headline labels (`builder.py:855-860`): use library tertiles. Base the height label on the
  design (floors), not the intent's upper height; this fixes the "High-rise" chip.
- Optimiser gene ranges (`optimiser.py:104-175`): bound each gene by the parameter's measured IQR,
  which is already in `data_ref`.
- The daylight proxy (`evaluate.py:462-463`) and the "light" objective: position H/W and gap / H
  against the measured distributions instead of typed curves.
- Street-grid aspect 1.3 (`s1_network.py:93`) and the height-noise damping 0.35
  (`s4_massing.py:1876`).

**Not flagged where no data exists:**
- Sun, shadow and wind (#27) have no "not considered" note anywhere.
- The stepback rule (`builder.py:926`) has no provenance and does nothing to geometry.
- The attractor sigma (`builder.py:846`), the tree spacing ladder, `BAY_LENGTH_M` and the kerb
  4.5 m threshold carry no note.

**Safety floors and owner decisions:**
- The 24 m party-wall cap is an assumption that binds on most medieval and FSI 3.5 plots.
- Whether the 0.5 x H tower gap is a cap.
- Character height as a suggestion.

**Guard coverage:** the provenance guard (`test_data_driven.py:166-181`) checks intent parameters
only. Kernel, typology, generator and judge constants have no guard; a test listing allowed typed
constants with their class would enforce this audit.

**Street network logic:** unchanged since v1:
- no connectivity or dead-end control;
- no arterials without context;
- pedestrian and collector lines placed at random or on the nearest line.

The OpenGen baseline and the methods dataset's network records are still unused.

**Data to collect:**
- South Asian measured heights (Mumbai uses global profiles);
- tree canopy;
- terrain (DEM);
- flood;
- parking supply and flat sizes (DCPR Table 21);
- a feel-word to form corpus;
- dead-end and connectivity metrics from the OSM layers already held.

**Duplication:**
- `CUE_QUANTILE` lives in both `estimate.py:80-88` and `scoring/fidelity.py:37-45`;
- the floor height 3.2 m is defined in four modules;
- the typology profiles derive floors from height / 3.2, so the same constant is baked into the
  data.

**Placement:** edge ("water") attractors sit at the boundary's first vertex
(`s2_attractors.py:76-77`); use the mapped water the height policy already reads.
