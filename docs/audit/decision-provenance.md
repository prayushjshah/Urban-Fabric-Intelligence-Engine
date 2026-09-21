# Decision provenance audit — where every number in a Pingala design comes from

Branch `003-policy-lab`, kernel `0.5.0`, audited 2026-09-21. Read-only audit: no code, config or data
was changed. Every claim cites `file:line`. "Unverified" means I could not prove it from the code
or a read-only run.

---

## 0. The short version (for the owner)

The model is not one black box. It is a chain of about 30 small decisions. The audit sorts them
into four groups:

| Verdict | Meaning | How many of the ~30 decisions |
|---|---|---|
| **DATA-DRIVEN** | a measured dataset sets the number | **1** (which precedents are chosen; their *measured* heights/FSI/street pattern rank them) |
| **PARTLY** | data or a legal rule is mixed with hand-set presets | ~8 (code limits, heights under DCPR, amalgamation, podium, compliance) |
| **HARD-CODED** | a number typed into the code by a developer | ~17 (street widths, block size, plot size, coverage, depth, use, parks, trees, parking, …) |
| **MISSING** | the system has no logic for it at all | ~7 (distance between buildings without a code, land-use mix, terrain, drainage/flood, sun/shadow, street workability, building types other than a street-facing bar) |

The three most important findings:

1. **Precedents do not set the numbers.** The system picks 3 real places using their *measured*
   data. Then it throws those measurements away. It looks only at each place's style *tags*, puts
   the place into one of 5 fixed "archetypes", and copies that archetype's hand-typed numbers
   (`services/intent/src/pingala_intent/builder.py:43-304`, `:349-352`, `:382`, `:399-404`;
   `services/intent/src/pingala_intent/app.py:67`). The design still records these numbers as
   `source: precedent`, which is misleading.
2. **Tall buildings 0.1 m apart is the expected result, not a bug that happens by chance.** Space
   between buildings exists only when a supported code pack (DCPR) is set **and** the site has a
   `zone`. Without a zone, or with the generic pack or UDCPR/GDCR (no rule files yet), neighbouring
   buildings are only 0.1 m apart. This holds even for 35 m towers and even when the user typed a
   6 m side setback, and the compliance report still says **passed**. A read-only run proves it (§5).
3. **The large datasets are not connected to design generation.** The typology dataset
   (4,805 blocks, 42,758 plots, 153 profiles, including measured setbacks and *gaps between
   buildings*), the 53 methods, the 112 CEPT case studies and the OpenGen baseline (42,272 blocks)
   are never read when a design is made. Design memory (7,088 rows) is off by default, and it
   learns only from designs made by this same kernel.

---

## 1. How a design is made (pipeline order)

```
Brief text ─► read_brief (LLM or rules) ─► BriefSignals
          └► rank_precedents (library, measured metrics) ─► top 3 + weights
BriefSignals + top 3 ─► Builder (archetype presets blended, brief overrides) ─► DesignIntent
DesignIntent + SiteContext (code pack limits) ─► apply_limits / add_code_conflicts
Confirmed intent ─► Optimiser (NSGA-II genes, optional memory priors) ─► N kernel runs
Kernel: S1 streets ─► S2 attractors ─► S3 blocks/open space/plots ─► S4 massing (+code check,
        amalgamation, podium) ─► S5 arcades ─► S6 facades ─► S7 open space/trees ─► S8 parking
        ─► rules.py (explanations) ─► evaluate.py (metrics, scores, compliance)
```

- Intent pipeline: `services/intent/src/pingala_intent/app.py:133-151`.
- Kernel stage order: `libs/kernel/src/pingala_kernel/__init__.py:24-33`, run loop `:50-54`.
- Options study: `services/generator/src/pingala_generator/app.py:144-145`, genes
  `services/generator/src/pingala_generator/optimiser.py:101-172`.

---

## 2. Datasets: what we HAVE vs what generation ACTUALLY USES

| Dataset | Size (checked today) | Where it lives | Used when a design is generated? |
|---|---|---|---|
| Precedent library (seed + Data Hub + ingest) | **106 samples**; 105 have measured metrics; most Data Hub ones "provisional"; "feel" scores are `synthetic-seed` (`pingala library list`) | `data/cache/library` + seed library, via `pingala_intent.app.knowledge_store` (`app.py:51-60`) | **Partly.** Measured metrics are used **only to rank** (`precedents.py:266-297`, `:362-413`). The numbers that go into the intent come from the style tags → 5 presets (`app.py:67`, `builder.py:382`). 35 of 106 samples have **no archetype tag** and fall back to `dense_mixed` (`builder.py:352`). The mapping gives dense_mixed 43, perimeter_grid 36, organic 15, courtyard_cluster 11, garden_city **1**, tower **0** (no tower archetype exists). |
| Typology dataset | **4,805 blocks / 42,758 plots / 153 profiles** (`D:\pingala-data\typology`); 1,087 blocks are "open_or_undeveloped"; profiles include median setbacks F/S/R, **gap between buildings**, coverage, plot area, depth, height, FAR, wall continuity | `libs/typology` | **NO.** Only `services/datahub/.../app.py` (refresh hooks) and the CLI import `pingala_typology`. Nothing in intent, generator or kernel imports it. Caveat: heights are mostly modelled. The median block has 0% measured heights, and only 30% of built blocks have ≥50% measured. |
| Methods dataset | **53 records** (CEPT 43, general 10), 8 stages | `libs/methods/data/methods.jsonl` | **NO.** Imported only by `pingala_typology/query.py` (prompt cards) and the CLI. |
| CEPT case studies | **112 records** (`cept_casestudies.jsonl`; 112 rows in `cept_casestudies.parquet`) | `libs/typology/data` | **NO.** Folded into typology profiles only (e.g. "point block on podium [south_asia] … CEPT cases 6"). |
| OpenGen baseline | **42,272 blocks** (`opengen_blocks.parquet`) + `services/opengen` GAN/inpaint runtime | `libs/typology/.../opengen.py`, `services/opengen` | **NO.** `pingala_opengen` is imported only by its own `spike/` scripts. It is not called by the gateway or web. |
| Design memory (R&D) | **7,088 rows** (`D:\pingala-data\rnd\memory\records.parquet`) | `services/rnd` | **Off by default** (`libs/common/src/pingala_common/config.py:187`, `pingala_design_memory = "off"`). When on, it only *seeds up to 3 optimiser genomes* (`memory_hook.py:42-54`, `optimiser.py:563-564`). It is learned from designs made **by this same kernel**, so it can repeat the kernel's own mistakes. It never adds outside evidence. |
| DCPR 2034 code pack | 13 YAML files | `libs/codepacks/rules/dcpr/*.yaml` | **YES**, when the site's pack is `dcpr`. Only 6 rule kinds are checked per building (`codecheck.py:42-51`). Others (internal access widths Table 7/8, pathways, LOS geometry, Reg. 43 high-rise front margins, Reg. 47 fire access) are advisory or not modelled. |
| UDCPR / GDCR | listed as planned; **no rule files** | — | **NO.** `codecheck.for_ctx` returns `None` for any pack without rule files (`codecheck.py:403`), so the kernel treats such sites as having no code. The canonical GS-01 fixture site is `udcpr`. |

---

## 3. Decision-by-decision trace

Each entry lists: **Inputs** → **Logic path** → **Data source** → **Numbers** → **Verdict** →
**Failure it explains**.

### A. Reading the brief

#### A1. What the brief "says" (density, height, storeys, FSI, green, uses, cues)
- **Inputs:** brief text only.
- **Logic:** `app.read_brief` (`services/intent/src/pingala_intent/app.py:84-101`). It uses the LLM
  (Gemini `gemini_llm.py:220-232`, temperature 0 `:167`, schema-constrained `:155-157`, or the
  local Claude Code CLI `claude_code_llm.py`). Then `merge_signals` (`signals.py:79-100`) lets the
  regex rule reader fill only the fields the model left empty. On any model failure the rule
  reader is used alone (`app.py:100-101`).
- **Rule reader regexes:** `signals.py:245-356`. The main ones:
  "dense|high-density|compact|intense" → `density=high` (`:293-296`);
  "high-rise|tall|towers|skyscraper" → `height=high` (`:297-302`);
  "N storeys/floors" → `storeys_max` (`:304-314`); "FSI/FAR x" → `fsi_target` (`:315-317`);
  "NN% green/open/park" → `open_space_share` (`:318-320`); "green|parks|trees|garden" →
  `green=True` (`:321-322`); uses → `uses` list (`:326-335`); attractors (`:288-344`).
- **Data source:** NONE (regex lists and an LLM).
- **Verdict:** HARD-CODED (keyword rules). This is fine for reading text.
- **Failure explained:** `uses` is read but **never used to shape the design**. Its only consumer
  is the summary sentence (`summary.py:39`). The kernel has no "use" input (see D6).

#### A2. Which precedents are chosen
- **Inputs:** BriefSignals, brief text, library samples.
- **Logic:** `precedents.form_target` (`precedents.py:161-219`) turns words into targets:
  - "tall" → height_max 90 m (`:168-169`); "low" → 12 m; "mid" → 24 m.
  - "dense" → FSI 4.0 if towers, else 2.8 (`:178-179`).
  - "grid" → organicness 0 and 90–130 junctions/km² (`:188-189`).

  `sample_form` (`:266-297`) reads each sample's **measured** `form.height.mean/max`, `form.fsi`,
  `orientation_entropy` and `intersection_density`. `score_components` (`:362-413`) then scores
  each component on a log scale. The weights are fixed (`:61-70`): height 0.35, place 0.30,
  layout 0.15, cues 0.15, region 0.15, FSI 0.12, text 0.12, streets 0.08. The top 3 are chosen
  with at most 2 per city (`:55`, `:465-494`). Weights are proportional to score
  (`builder.normalise_weights`, `builder.py:364-371`).
- **Data source:** precedent library (Data Hub / ingest analysis metrics). Tag-only priors
  (`precedents.py:109-115`) are shrunk to 0.35 reliability (`:116`, `:310-315`).
- **Statistic:** weighted mean of component fits. The top 3 are weighted by score.
- **Verdict:** **DATA-DRIVEN** (the only one in the pipeline). The component weights themselves
  are hand-set.
- **Failure explained:** no failure here. The failure is what happens next (B1).

### B. Turning precedents + brief into parameters (the DesignIntent)

#### B1. Base value of almost every parameter
- **Inputs:** style tags of the 3 chosen precedents, and their weights.
- **Logic:** `app.retrieve` builds `Precedent(..., tuple(r.record.style_tags))` (`app.py:66-68`).
  **The measured metrics are dropped here.** `Builder.__init__` maps each precedent to an
  archetype with `archetype_for(tags)` (`builder.py:382`). That function counts tag overlaps with
  `ARCHETYPE_TAGS` (`:306-346`) and returns `dense_mixed` when nothing matches (`:352`).
  `Builder.num` takes the weighted mean of the archetype presets (`:399-404`). `Builder.enum`
  takes the heaviest vote (`:406-412`).
- **Data source:** NONE. The presets are typed into `builder.py:43-304`.
- **Numbers (presets):**

| preset | FSI | cover | h min/mean/max (m) | depth | block m² min–max | plot frontage×depth | int. spacing | organic | row widths art/col/loc/lane/ped (m) | field |
|---|---|---|---|---|---|---|---|---|---|---|
| organic | 1.8 | 0.65 | 6/11/18 | 13 | 600–3,200 | 7×18 | 55 | 0.75 | 20/12/7.5/4.5/3.5 | attractor |
| perimeter_grid | 3.0 | 0.60 | 15/22/28 | 15 | 7,000–13,000 | 14×24 | 115 | 0.05 | 30/20/15/8/6 | uniform |
| courtyard_cluster | 1.6 | 0.60 | 6/10/15 | 12 | 900–4,000 | 8×20 | 60 | 0.60 | 20/12/8/4/3 | attractor |
| garden_city | 1.2 | 0.35 | 9/14/24 | 14 | 15,000–40,000 | 20×35 | 220 | 0.10 | 45/24/12/7/5 | gradient |
| dense_mixed | 2.5 | 0.60 | 12/20/32 | 15 | 2,500–8,000 | 10×22 | 90 | 0.30 | 27/18/12/6/4 | attractor |

- **Provenance written:** `source: precedent` with the precedent ids and weights
  (`builder.py:385-393`, used by `pn`/`pe` `:414-425`). This labels hand-set numbers as
  precedent data.
- **Verdict:** **HARD-CODED** (presented as data-driven).
- **Failure explained:** **one repeated typology.** There are only 5 presets. 35 of 106 samples
  fall back to `dense_mixed`. There is no tower, slab or point-block preset. `garden_city` is
  reachable from only 1 sample. So most briefs end up as a weighted average of `perimeter_grid`
  and `dense_mixed`. Example: "A walkable neighbourhood with shops and homes" matched Patan,
  Mumbai Fort and Amsterdam, three very different places. It still produced block 4,583–9,433 m²,
  plots 11.6×22.4 m, FSI 2.45 (§5).

#### B2. Density "high/low" → FSI target
- **Logic:** preset blend FSI (`builder.py:482`). "modern twist" ×1.15 (`:484-485`). `density=high`
  → **×1.3**, low → **×0.7** (`:498-501`). An explicit brief FSI wins (`:502-503`). Clamped to
  0.1–10 (`:660`). Code/user `fsi_max` then caps it (`conflicts.py:123-134`).
- **Data source:** presets plus a fixed multiplier. The ranked precedents' *measured* FSI is not
  used.
- **Verdict:** HARD-CODED (the code cap is data).
- **Example:** a "dense, tall" brief gives FSI 3.4. That is ≈ the preset blend 2.6 × 1.3; the
  measured FSI of Lower East Side etc. is ignored.

#### B3. Height "high/low", storeys → height min / mean / max
- **Logic:** preset blend (`builder.py:481`). `height=high` → min ≥ **18**, max ≥ **60**, mean ≥
  **36** (`:486-488`). low → max ≤ 12, mean ≤ 9, min ≤ 6 (`:489-491`). `storeys_max` → max =
  storeys × 3.2, mean ≤ 0.75·max, min ≤ 0.5·max (`:492-495`). Order fix (`:496`). Code/user
  `height_max` caps max and sets mean ≤ **0.75 × limit** (`conflicts.py:107-122`, `:119`).
- **Data source:** presets and fixed numbers.
- **Verdict:** HARD-CODED.
- **Failure explained:** "tall" jumps straight to 60 m on 11.7 m plots with 62% coverage (§5), a
  combination no precedent shows.

#### B4. Ground coverage, building depth, height variance, field type
- **Logic:** preset blend only (`builder.py:661`, `:665-668`). No brief override exists for coverage
  or depth. Code/user `coverage_max` caps coverage (`conflicts.py:135-145`).
- **Verdict:** HARD-CODED.
- **Failure explained:** `height_field_type` is an enum vote (`:666`, `enum` `:406-412`). When
  `perimeter_grid` wins the vote the field is **`uniform`**, so every building gets the same height
  (§5: min = median = 35.2 m). This is why the massing looks repetitive.

#### B5. Street widths per class (right-of-way) and carriageway split
- **Logic:** preset blend (`builder.py:440`). "supports car traffic" → collector ≥ 15 m, arterial
  ≥ 24 m (`:445-450`). The carriageway split is **fixed** at 0.65/0.60/0.50 (`:619-623`). Kernel
  fallbacks when absent: `DEFAULT_ROW` 24/15/9/5/4 m and `DEFAULT_CARRIAGE` 0.65/0.6/0.5/0.3/0
  (`libs/kernel/src/pingala_kernel/stages/s1_network.py:47-54`). The final width is
  max(intent, site `road_width_min`, code minimum) (`s1_network.py:355-358`). The code minimum is
  computed from **height_min capped at 32 m** (`:133-146`), so it is 6 m under DCPR Reg. 19
  (`libs/codepacks/rules/dcpr/19-access.yaml`).
- **Data source:** presets. DCPR sets the floor only.
- **Verdict:** PARTLY (presets + code floor).
- **Failure explained:** the street minimum is sized for the *lowest* building, not the tallest.
  High-rises (> 32 m need 9 m, > 70 m need 12 m) are then refused plot by plot in S4 (blank plots,
  see D3). The DCPR internal-access Table 7/8 widths are not checked
  (`access_width_min` is not in `CHECKED_KINDS`, `codecheck.py:42-51`).

#### B6. Block size, intersection spacing, street pattern (grid vs organic)
- **Logic:** preset blend of `size_min/max`, `intersection_spacing`, `block_perimeter_max`,
  `organicness` (`builder.py:624-628`, `:651-652`). "grid" cue → organicness ≤ **0.05**,
  irregularity ≤ 0.1 (`:463-466`).
- **Data source:** presets.
- **Verdict:** HARD-CODED.

#### B7. Open space share, hierarchy, tree cover
- **Logic:** preset blend (`builder.py:505`). "green" → ratio ≥ **0.30**, tree ≥ 0.30 (`:508-515`).
  "central park" → ratio ≥ **0.38**, tree ≥ 0.35, hierarchy `[green, plaza, pocket]`
  (`:516-519`, `:533-534`). "tree-lined" → tree ≥ **0.45** (`:520-524`). "shaded" → 0.25
  (`:525-526`). An explicit % wins (`:527-531`). Code `open_space_min` (DCPR Reg. 27 LOS share)
  raises it (`conflicts.py:165-175`).
- **Verdict:** HARD-CODED (plus a code floor).

#### B8. Parking ratio and type mix; attractors; facade; stepbacks
- Parking ratio: preset (`builder.py:646`). Type mix is **fixed** 0.1/0.3/0.6, or 0/0.35/0.65 when
  car-free (`:467-479`).
- Attractors: a plaza by default; radius **120 m** (transit 150), sigma 60 (75) (`:554-577`).
- Stepback: a fixed **3 m above 24 m** when max > 30 m (`:667`).
- Facade base/top floors: fixed 1 (`:688-689`).
- **Verdict:** HARD-CODED.

#### B9. Intent parameters that are computed but NEVER used by the kernel or optimiser
`hw_ratio`, `active_frontage_share`, `connectivity_index`, `dead_end_ratio`, `grain`,
`cycle_network`, `transit_stops`, `build_to_line`, `vertical_rhythm`, `material_palette`,
`nmt_network`, `feel_targets` have 0 references in `libs/kernel/src` and
`services/generator/src` (grep). The designer sees and edits them, but they change nothing in the
geometry. **Verdict: MISSING (dead parameters).**

### C. Code limits (site service + code packs)

#### C1. Which code applies
- **Logic:** `jurisdiction.suggest` uses coarse hand-traced outlines: Mumbai → dcpr, Gujarat →
  gdcr, Maharashtra → udcpr, else generic (`services/site/src/pingala_site/jurisdiction.py:110-133`).
  Only packs with rule files are enforced. `codecheck.for_ctx` returns `None` for generic or
  unknown packs (`libs/kernel/src/pingala_kernel/codecheck.py:397-410`).
- **Verdict:** PARTLY.
- **Failure explained:** every site outside Greater Mumbai is generated with **no per-building
  rules** (see D4).

#### C2. Site-wide limits (FSI max, height max, coverage, setbacks, road min, parking, open space)
- **Logic:** the site service evaluates the pack and merges it with user limits, stricter value
  winning (`services/site/src/pingala_site/constraints.py:1-18`, `:130-160`, `:175-196`). The
  kernel resolves them in `Limits.from_site` (`libs/kernel/src/pingala_kernel/core.py:184-224`).
  Rules that depend on the design (`depends_on_design`) are excluded there (`:197-199`) and
  checked per building later.
- **Data source:** code pack YAML (DCPR) and user limits.
- **Verdict:** DATA-DRIVEN for DCPR (legal text, many rules flagged `needs_expert_review`).
- **Caveat:** the site's `buildable_envelope` polygon (`constraints.py:230-250`) is **not used
  geometrically** by the kernel. Only its height cap is read (`core.py:209-224`).

#### C3. Per-building code rules (side/rear/front open space, street width, plot size, podium)
- **Logic:** `CodeCheck.rules(plot, use, height)` → `_evaluate` (`codecheck.py:257-258`,
  `:466-478`). Table A: side/rear = max(3.6 m, H/5) on small plots (H/4 on plots > 1,000 m² with
  sides ≥ 20 m), H/5 capped at 12 m for 32–70 m, no value for small plots above 70 m
  (`libs/codepacks/rules/dcpr/41-open-spaces.yaml:13-94`). Front Table 18A: 3.0/4.5 m
  (`:212-254`); "not applicable" above 32 m (Reg. 43 not encoded).
- **Verdict:** DATA-DRIVEN from the code, **but only when all inputs are present.**
- **Failure explained (critical):** `_evaluate` reads only `hard_constraints`, `advisories` and
  `unmatched`. It **ignores `missing_inputs`** (`codecheck.py:466-478`; the evaluator skips such
  rules, `libs/codepacks/src/pingala_codepacks/evaluator.py:300-326`). Table A and Table 18A need
  `zone` (and 18A needs `area_type`). With no `zone`, DCPR returns only `road_width_min = 6`. There
  are no side, rear or front setbacks, and no finding either. Checked by a read-only evaluate call:
  without zone → `[road_width_min 6.0]`, missing `zone, area_type, plot_use_category`; with
  `zone=residential` → side 6.0, rear 6.0 for a 30 m building.

### D. Kernel stages

#### D1. S1 — where streets go and how many
- **Inputs:** intersection_spacing, block size, block perimeter, organicness, access points,
  context streets, locks.
- **Logic:** `spacing()` = min(max(spacing, √mean block), perimeter/4 × 1.25), with a floor of
  30 m. Long axis ×1.3 (`s1_network.py:84-93`). Straight lines are laid on the site's minimum
  rotated rectangle with a random phase 0.35–0.65 (`:107-130`, `:117`). The organic bend is
  2 sine waves of amplitude `organicness × 0.18 × spacing` (`:96-104`, `:123`). Lines are clipped
  to the boundary; pieces < 12 m are dropped (`core.py:28`, `s1_network.py:395-404`). Context
  streets are joined first when present (`:383-393`, `:407-411`, `context_net.py`).
- **Numbers (centreline spacing, long×short axis):** organic 71.5×55, courtyard 78×60,
  dense_mixed 117×90, perimeter_grid 149.5×115, garden_city 286×220 m.
- **Data source:** presets. Context streets (RFC-0012) come from site data when present.
- **Verdict:** HARD-CODED (grid-with-noise), PARTLY when context streets exist.
- **Failure explained:** **unworkable streets.**
  - The network is always a clipped 2-direction grid.
  - There is no connectivity check and no dead-end control (`dead_end_ratio` is unused).
  - There are no junction or turning-radius rules.
  - Water/rail barriers apply only to context extensions (`context_net.py:117-134`), not to the
    infill grid.
  - The 12 ha fixture got only **6 street segments** (§5).

#### D2. S1 — street class per line (hierarchy)
- **Logic:**
  - The line nearest each access point becomes a collector (`s1_network.py:413-419`).
  - A random share `pedestrian_only_share` becomes pedestrian or lane (`:420-445`, random
    permutation `:436`).
  - All other lines are local (`:445`).
  - **Arterials never appear** unless they come from a lock or a context street.
  - One-way is random, with probability `one_way_ratio` (`:447`).
- **Verdict:** HARD-CODED + random.
- **Failure explained:** the pedestrian choice ignores which plots it cuts off. The code check
  counts **every** edge as an access street, pedestrian ones included (`codecheck.py:180-195`). A
  plot facing only a car-free street is treated as having vehicle/fire access at that street's
  width.

#### D3. S2 — squares and landmarks
- **Logic:** default radius 120 m (`s2_attractors.py:63`). Placed at the site centroid, an access
  point or the boundary's first vertex (`:74-83`), nudged up to 25% of the radius at random
  (`:84-87`).
- **Verdict:** HARD-CODED.
- **Failure explained:** "edge" attractors (e.g. water) are placed at `boundary.exterior.coords[0]`,
  an arbitrary vertex (`:76-77`), not at the actual water.

#### D4. S3 — blocks and where open space / parks go
- **Logic:** blocks = site minus road corridors. Blocks smaller than 0.25 × `size_min` are
  discarded (`s3_parcels.py:177-182`); **water or other features are not subtracted.** Open-space
  target = max(intent ratio, code minimum) × site area (`:209-211`). A central park takes **60%**
  of the target from the most central blocks (`:133`, `:185-204`, `:221-226`). A plaza takes the
  block nearest the attractor, or a square of side √min(0.4·block, target) (`:228-260`). Pockets
  are then taken from the **smallest remaining blocks** until the target is met, capped at 1.6×
  (`:262-281`).
- **Data source:** NONE (plus the code minimum).
- **Verdict:** HARD-CODED.
- **Failure explained:** parks land on leftover small blocks, not on catchment, walking distance
  or drainage logic. DCPR Reg. 27 LOS minimum area/dimension rules are advisory only.

#### D5. S3 — plot sizes, frontage, depth, courtyards
- **Logic:** each block piece is cut in the site frame. There is one row if the piece is shorter
  than 1.3×depth, otherwise a front row and a rear row of depth `parcel_depth` plus an optional
  middle row. The middle becomes a courtyard with probability `courtyard_presence`
  (`s3_parcels.py:296-312`). Plots are cut along local x at `parcel_frontage` × (1 ± 0.4 ×
  irregularity), doubled on deep rows, minimum 4 m (`:313-325`). Minimum parcel area is 40 m²
  (`core.py:27`).
- **Data source:** presets (typology has measured plot area, depth and frontage but is not read).
- **Verdict:** HARD-CODED.
- **Failure explained:**
  - **No plot-vs-buildable logic.** Plots are cut with no regard to the building they must carry.
    A 60 m tower brief still gets ~11.7 m × 22 m plots.
  - Plots face only the two long sides of each block in the site frame. The ends of blocks get
    plots that do not face their street.

#### D6. S4 — use per building (residential / commercial / mixed)
- **Logic:** `use = "mixed"` if the plot fronts an arterial or collector within 1.5 m, else
  `"residential"` (`s4_massing.py:244-253`, `:287`, `:306`). "commercial", "civic" and
  "parking" (except podiums) are never assigned. The brief's `uses` is ignored.
- **Verdict:** **MISSING** (no land-use allocation logic).

#### D7. S4 — building footprint inside a plot (setbacks, depth, coverage)
- **Logic:** `PlotPlan.create` (`s4_massing.py:297-330`) runs these steps:
  1. Shrink the parcel by **0.05 m** (`WALL_GAP_M`, `:60`, `:323`).
  2. Cut the front set-back zone from the roads.
  3. Keep only the band within `building_depth` of the street (`:318-326`).
  4. Trim the rear or shrink to `coverage × parcel area` (`_finish`, `:395-409`).

  With a code pack, `_fit` also insets from side and rear plot lines by max(Table A,
  site setback) (`:363-393`). **Without a code pack `_fit` returns the same footprint at every
  height and applies no side or rear setback at all (`:364-367`).** The site/user
  `setback_side_m` and `setback_rear_m` are read **only** in the code branch (`:374-375`,
  `:434`).
- **Numbers:** kernel defaults if absent: depth 15 m, coverage 0.5, setback 0 (`:152-170`).
- **Verdict:** PARTLY (DCPR with zone) / HARD-CODED (otherwise).
- **Failure explained:** **tall buildings ~0.1 m apart.** Adjacent plots each lose 0.05 m, so the
  buildings stand 0.1 m apart whatever their height. §5 shows 35 m buildings 0.1 m apart under
  generic, DCPR-without-zone, **and with a user side setback of 6 m**.

#### D8. Distance between buildings (spacing by height)
- **Logic:** there is **no building-to-building rule.** Spacing appears only indirectly: each
  building is inset from its own plot line by the DCPR Table A side/rear value, so two neighbours
  are ≈ side_a + side_b apart (`codecheck.py:326-340`). The DCPR notes say fire-safety open
  spaces (Reg. 47) and multi-wing distances are **not modelled**
  (`41-open-spaces.yaml:62-77`). `constraint_report` never measures separation
  (`evaluate.py:157-226`).
- **Data source:** DCPR Table A (indirect). The typology dataset's measured `gap_median_m` is not
  used.
- **Verdict:** **MISSING** without a zoned DCPR site; PARTLY with one.

#### D9. S4 — which buildings get which height
- **Logic:** height field = attractor influence (Gaussian, normalised to 1 at the strongest), or
  an x-gradient, or uniform (`s4_massing.py:502-519`). Noise ~N(0, 0.35·height_variance)
  (`:519`). Floors = round((low + (hmax − low)·field + noise)/3.2), clamped to
  [hmin, cap] (`:172-174`). `low` is raised by bisection until the FSI target is met, but not
  above mean + 1×variance (`MEAN_HEIGHT_ALLOWANCE`, `:67`, `:535-563`). The tallest buildings then
  lose floors until FSI ≤ min(fsi_max, **1.1 × target**) (`:566-584`). Floor height is **3.2 m**
  (`core.py:26`).
- **Data source:** presets + attractor. No view, sun, street width or catchment logic.
- **Verdict:** HARD-CODED.
- **Failure explained:**
  - **"Missing" heights.** With a zoned DCPR site, plots whose asked height needs a wider street
    (Reg. 19) or has no Table A value are dropped entirely (`_fit` returns `None`,
    `s4_massing.py:369-370`; `best` `:346-356`). §5: 224 buildings (generic) vs **39** (DCPR
    zoned) on the same plots.
  - The explanation text always says heights rise "towards the main square", even when the field
    is uniform (`rules.py:174`, `:194`).
  - Whether "missing heights" in the UI has a further cause is **unverified**. The kernel always
    writes `height_m` (`s4_massing.py:116`).

#### D10. S4 — plot combining, amalgamation, podium
- **Logic:**
  - **Combining (code mode):** row plots are combined until the width is ≥ 2·side + 9 m, aiming
    for 2·side/(1−continuity) and at most 2·side + 30 m (`s4_massing.py:438-496`).
  - **Amalgamation:** through plots or deepened rows, kept only if they give ≥ 2% more floor area
    (`amalgamate.py:45`), and never below the DCPR Table 10 minimum plot (`codecheck.py:447-463`).
  - **Podium:** 1 parking floor (`s4_massing.py:74`) when DCPR Reg. 37(31) allows it, the building
    is not high-rise, it adds ≥ 100 m² of parking, and it stays within the mean-height allowance
    (`:750-817`).
- **Data source:** DCPR rules + hard-coded character knobs (9/30/45 m lengths, 2% gain).
- **Verdict:** PARTLY.
- **Failure explained:** these run only in code mode, so non-Mumbai sites never amalgamate, which
  leaves narrow plots under tall buildings.

#### D11. S5 / S6 — arcades and facades
- Arcades: on classes by the `arcade` enum, buildings with ≥ 2 floors (`s5_street_edge.py:8-21`).
- Facade: copies intent WWR, bay and roof; "mixed" roof = pitched when ≤ 4 floors (`s6_facade.py:31-49`).
- **Verdict:** HARD-CODED.

#### D12. S7 — tree placement and open-space metrics
- **Logic:** street trees go at the footpath middle, only if the footpath is ≥ 1.5 m
  (`s7_open_space.py:390-400`). Parks use Poisson-disc groves with 40% lawn (`:62`). Spacing
  steps (16/15/12 → 7/7.5/5.5 m) tighten until canopy ≥ `tree_cover_target`, capped at 4,000
  trees (`:50-56`, `:72`, `:436-456`). Trees keep 2 m from buildings (`:69`, `:381-387`).
- **Data source:** NONE (no species, climate or soil data).
- **Verdict:** HARD-CODED (target from the intent).

#### D13. S8 — parking
- **Logic:** required = ceil(max(intent ratio, code minimum) × built floor area / 100). On-street
  capacity = kerb length of collector/local streets with carriageway ≥ 4.5 m ÷ 6 m. The podium and
  basement split uses the fixed intent shares (`s8_parking.py:62-80`).
- **Verdict:** HARD-CODED.
- **Failure explained:** the parking "podium" count is a share of demand. It is **not linked to
  the podiums actually built in S4**, and basement capacity is never checked.

#### D14. Compliance checks (constraint report)
- **Logic:** site-wide checks: FSI, tallest height, coverage, narrowest street, parking, open space
  (`evaluate.py:157-222`). Per-building DCPR findings (Table A side/rear, 18A front, Reg. 19
  street, plot size, podium height) are added only when `codecheck.for_ctx` is not `None`
  (`:223-225`). A repair loop re-fits up to 3 passes (`s4_massing.py:68`, `:590-609`).
- **Verdict:** PARTLY.
- **Failure explained:** **"passed = true" on designs with 0.1 m gaps.** Side and rear setbacks
  (including user-typed ones) are never checked without a code pack, and missing DCPR inputs are
  silent. This breaks the constitution rule "conflicts are surfaced, never silent".

### E. Optimiser and scoring

#### E1. Which variations are explored
- **Logic:** 8 genes move block size ×0.7–1.4, height_mean ×0.75–1.25, coverage ×0.8–1.2, open
  space ×0.85–1.35, organicness ±0.25, courtyards ±0.3, depth ×0.8–1.2, plot width ×0.8–1.3
  (`optimiser.py:101-172`). User, code and locked values are frozen (`:55`, `:181-186`).
- **Verdict:** HARD-CODED ranges around hard-coded presets.

#### E2. How options are ranked
- **Logic:** objectives are yield (FSI ÷ permissible), walkability (block perimeter and junction
  density), open space, and context fit (`scoring/objectives.py:62-99`). The "character match"
  compares the design to the intent's own (preset) numbers, and its docstring admits this
  (`scoring/character.py:1-12`, `:29-49`). The daylight proxy is street height-to-width only
  (`evaluate.py:243-250`).
- **Verdict:** HARD-CODED formulas. No objective looks at building-to-building distance, sun or
  privacy, so **yield pushes options towards crowding.**

#### E3. Design-memory priors
- **Logic:** off by default (`config.py:187`). When on, the nearest past scenarios' best genomes
  (`services/rnd/src/pingala_rnd/memory.py:513-526`) are explored first.
- **Verdict:** DATA-DRIVEN in form, but the data is self-generated. Not wired by default.

---

## 4. Summary table

| # | Decision | Main input | Data source today | Statistic / numbers | Verdict |
|---|---|---|---|---|---|
| 1 | Which precedents | brief form | library measured metrics | weighted component fit, top 3 | DATA-DRIVEN |
| 2 | Base parameters | precedent **tags** | 5 presets | weighted mean of presets | HARD-CODED (labelled "precedent") |
| 3 | FSI target | preset, "dense" | presets | ×1.3 / ×0.7, then code cap | HARD-CODED (+code cap) |
| 4 | Height min/mean/max | preset, "tall", storeys | presets | 18/36/60 m for "tall"; 0.75×limit | HARD-CODED |
| 5 | Ground coverage | preset | presets | 0.35–0.65 | HARD-CODED |
| 6 | Building depth | preset | presets | 12–15 m | HARD-CODED |
| 7 | Street widths per class | preset | presets + DCPR 6 m floor | e.g. 27/18/12/6/4 m | PARTLY |
| 8 | Carriageway split | none | fixed | 0.65/0.6/0.5 | HARD-CODED |
| 9 | Grid vs organic | preset, "grid" | presets | organicness 0.05–0.75 | HARD-CODED |
| 10 | Where streets go | spacing, access pts | presets (+context streets) | clipped noisy grid, random phase | HARD-CODED / PARTLY |
| 11 | Street class | access, ped share | none | nearest line = collector; random ped | HARD-CODED + random |
| 12 | Block size | preset | presets | 600–40,000 m² | HARD-CODED |
| 13 | Plot frontage/depth | preset | presets | 7–20 m × 18–35 m | HARD-CODED |
| 14 | Footprint in plot | depth, coverage, code | DCPR if zoned | 0.05 m wall gap | PARTLY / HARD-CODED |
| 15 | Distance between buildings | none (code indirect) | DCPR Table A if zoned | 0.1 m otherwise | **MISSING** |
| 16 | Which building gets which height | data-backed height policy + volume conservation (kernel 0.8.0) | height_context snapshot (official measured heights, 29 places), precedents (mean, variance), brief | none (safety floors: spacing, 24 m party wall) | DATA (was HARD-CODED) |
| 17 | Use per building | street class | none | mixed on collector/arterial | **MISSING** |
| 18 | Open space location | target ratio | none (+code min) | 60% central park; smallest blocks | HARD-CODED |
| 19 | Trees | cover target | none | spacing ladder, 4,000 cap | HARD-CODED |
| 20 | Parking | ratio, mix | preset + code min | 0.1/0.3/0.6 split | HARD-CODED |
| 21 | Podium / amalgamation | code | DCPR | 1 floor; ≥2% gain | PARTLY |
| 22 | Compliance checks | code, limits | DCPR / user | side/rear unchecked without code | PARTLY |
| 23 | Option ranking | metrics | none | yield/walk/open/context | HARD-CODED |
| 24 | Brief "uses" | brief | — | read but ignored | **MISSING** |
| 25 | Terrain / slope | — | — | none (no DEM anywhere in kernel) | **MISSING** |
| 26 | Hydrology / flood / drainage | — | — | water only as a context-street barrier | **MISSING** |
| 27 | Sun path / shadow / wind | — | — | none; "daylight" = street H/W | **MISSING** |
| 28 | Building types (tower, slab, point block, courtyard building) | — | typology has them | kernel makes one street-facing bar per plot (+podium) | **MISSING** |

---

## 5. Evidence runs (read-only, in-process, no live services)

The scripts lived in the session scratchpad (not in the repo). They imported the intent builder
and the kernel in-process on the canonical `site_context()` fixture: 12 ha, pack `udcpr`, which
has no rule files.

**Brief → intent** (`read_brief_rules` → `retrieve` → `Builder.build`):

| Brief | Top 3 (tags → preset) | Resulting intent |
|---|---|---|
| "A dense, tall mixed-use district with towers near the metro in Mumbai" | NY Lower East Side (grid, high-rise → perimeter_grid), NY Upper West Side (→ perimeter_grid), Melbourne CBD laneways (→ **organic**) | FSI 3.4, cover 0.62, h 18/36/60 m, depth 14.4 m, plots 11.7×22.1 m, blocks 4,933–9,835 m², rows 26.8/17.4/12.6/6.9/5.2 m. FSI provenance = user; coverage provenance = "precedent" |
| "A walkable neighbourhood with shops and homes" | Patan (→ courtyard_cluster), Mumbai Fort (→ perimeter_grid), Amsterdam Canal Ring (→ perimeter_grid) | FSI 2.45, h 11.4/17.2/22.8, plots 11.6×22.4 m. Three different places produce near-identical numbers |

**Kernel on the "dense, tall" intent, seed 7:**

| Site code setting | Buildings | Height min/median/max | Nearest-neighbour gap min/median | Tall (≥30 m) buildings with a neighbour < 3 m | Uses | Report |
|---|---|---|---|---|---|---|
| generic | 224 | 35.2 / 35.2 / 38.4 | **0.1 / 0.1 m** | 182 | 77 mixed, 147 residential | **passed** |
| generic + user side setback 6 m | 224 | same | **0.1 / 0.1 m** | 182 | same | **passed** |
| dcpr, no zone | 184 | 32 / 32 / 35.2 | **0.1 / 0.1 m** | 184 | 67/117 | **passed** |
| dcpr, zone=residential, area_type=suburbs | 39 | 32 / 35.2 / 35.2 | 15.1 / 17.8 m | 0 | 26/13 | passed |

The same site had only 6 street segments (2 collector, 3 local, 1 pedestrian) and no arterial.

---

## 6. Decision map

```mermaid
flowchart LR
  subgraph IN[Inputs]
    BR[Brief text]
    SITE[Site boundary + context]
    CODE[Code pack: DCPR only has rules]
    EDIT[User edits / limits]
  end
  subgraph DS[Datasets]
    LIB[(Precedent library 106\nmeasured metrics)]
    PRE[[5 archetype presets\nbuilder.py - HARD-CODED]]
    TYP[(Typology 4,805 blocks / 153 profiles\nsetbacks, gaps, plot sizes)]:::unwired
    MET[(Methods 53)]:::unwired
    CEPT[(CEPT case studies 112)]:::unwired
    OG[(OpenGen 42,272 blocks + GAN)]:::unwired
    MEM[(Design memory 7,088\nself-generated, OFF)]:::off
  end
  subgraph D[Decisions]
    P[Which precedents]:::data
    PARAM[FSI, heights, coverage, depth,\nblock & plot size, street widths]:::hard
    NET[Street layout & classes]:::hard
    OS[Parks & plazas location]:::hard
    PLOT[Plot cutting]:::hard
    FP[Footprint in plot]:::partly
    GAP[Distance between buildings]:::missing
    HT[Which building how tall]:::hard
    USE[Use per building]:::missing
    TREE[Trees]:::hard
    PARK[Parking]:::hard
    CHK[Compliance report]:::partly
    OPT[Option ranking]:::hard
    ENV[Terrain / flood / sun]:::missing
  end
  BR --> P
  LIB --> P
  P -- tags only --> PRE
  PRE --> PARAM
  BR -- dense/tall/green cues --> PARAM
  EDIT --> PARAM
  CODE --> PARAM
  PARAM --> NET & PLOT & HT & OS & TREE & PARK
  SITE --> NET
  CODE -- only if zone set --> FP
  PLOT --> FP --> GAP
  CODE -. Table A indirect .-> GAP
  CODE --> CHK
  PARAM --> OPT
  MEM -. genomes, off by default .-> OPT
  TYP -. not wired .-> GAP
  TYP -. not wired .-> PLOT
  TYP -. not wired .-> PARAM
  MET -. not wired .-> NET
  CEPT -. not wired .-> PARAM
  OG -. not wired .-> NET
  classDef data fill:#cfe8cf,stroke:#2e7d32
  classDef partly fill:#fff3c4,stroke:#b8860b
  classDef hard fill:#ffd9b3,stroke:#c75b00
  classDef missing fill:#f8c4c4,stroke:#b71c1c
  classDef unwired fill:#eeeeee,stroke:#888,stroke-dasharray: 5 5
  classDef off fill:#eeeeee,stroke:#888,stroke-dasharray: 2 2
```

Green = data-driven, yellow = partly, orange = hard-coded, red = missing, dashed grey = dataset
not connected to generation.

---

## 7. Prioritised black-box points and the smallest fix for each

Ranked by how much each one explains the owner's reported failures, and by how little code the fix
needs.

1. **Buildings 0.1 m apart without a zoned DCPR site** (D7, D8, D14).
   Smallest fix: in `s4_massing.PlotPlan._fit` (`s4_massing.py:364-367`), apply
   `max(limits.setback_side_m, typology gap/2)` and the rear setback in the no-code branch too.
   Add a generic height-based spacing floor, e.g. the typology profile's `gap_median_m` or a
   documented H/5 fallback marked as a "Pingala default". Add a side/rear/separation check to
   `evaluate.constraint_report` (`evaluate.py:157-226`) so it can never pass silently.
2. **Missing DCPR inputs are silent** (C3).
   Smallest fix: in `codecheck._evaluate` (`codecheck.py:466-478`), carry `ev.missing_inputs`. The
   kernel then reports "zone not set: side/rear open spaces not applied" as a violation or
   conflict. The site service can also refuse a DCPR site without `zone` / `area_type`.
3. **Precedent measurements are discarded; presets are labelled "precedent"** (B1).
   Smallest fix: in `app.retrieve` (`app.py:66-68`), pass the ranked records' measured
   `form.fsi`, `form.height.mean/max`, `intersection_density` and coverage into `Builder`. In
   `Builder.num` (`builder.py:399-404`), blend the **measured** value where reliability ≥ 0.5 and
   fall back to the preset otherwise. Label preset-only values `source: default`.
4. **Typology dataset not wired** (D5, D7, D8, B4).
   Smallest fix: add a `typology_prior(signals, site climate/region)` call in `Builder.build`. It
   uses `pingala_typology.query` (it already ranks profiles for a context) to set `parcel_frontage`
   / `parcel_depth` (plot area, depth), `ground_coverage`, `building_depth`, `setback` and a new
   spacing value from the matched profile's medians. Record the provenance as the profile id.
5. **Plots not sized for the building** (D5).
   Smallest fix: in `s3_parcels._subdivide` (`s3_parcels.py:289-333`), set the minimum frontage
   from the target height: least width = 2 × side open space(H) + minimum building width. This is
   the same formula as `s4_massing._plot_widths` (`:438-442`), and it should run in every mode,
   not only in code mode.
6. **Uniform heights and one building type** (B4, D9, row 28).
   Smallest fix:
   - Stop voting `height_field_type` by enum. Default to `attractor` unless the brief asks for
     uniform.
   - Add a second footprint type in `PlotPlan._finish` (a point block / tower footprint: square,
     centred, inset) that is chosen when the height exceeds a threshold. Its dimensions come from
     the typology `point_block_on_podium` / `tower_in_park` profiles.
7. **No land-use allocation** (D6, A1).
   Smallest fix: in `PlotPlan` (`s4_massing.py:287`, `:306`), assign use from the brief `uses`
   shares (e.g. commercial near attractors and collectors up to a share, civic on one central
   plot) instead of street class only. Carry the shares in the intent (needs a UPS RFC).
8. **Street network workability** (D1, D2).
   Smallest fix:
   - After `s1_network.run`, check that every block touches a car street (non-pedestrian, ≥ code
     minimum). Downgrade a pedestrian street back to local if it would leave plots without one.
   - In `CodeCheck.streets()` (`codecheck.py:180-195`), exclude pedestrian edges from access.
   - Size `_code_min_width` from `height_max`, not `height_min` (`s1_network.py:143`).
9. **Dead intent parameters** (B9).
   Smallest fix: hide them in the UI until wired (clutter-free principle), or wire the easiest ones:
   `hw_ratio` → cap building height per street width in S4, `dead_end_ratio` → prune grid
   segments.
10. **Parks placed on leftover blocks** (D4).
    Smallest fix: in `_reserve_open_space` (`s3_parcels.py:262-281`), choose pocket parks by
    distance coverage (the methods dataset already has catchment / facility-location entries)
    instead of smallest-first.
11. **Parking podium count not linked to built podiums** (D13).
    Smallest fix: in `s8_parking.run`, set podium spaces from the S4 podium floor area ÷ ~25 m²
    per space, and put the rest in the basement.
12. **Terrain, flood, sun** (rows 25–27).
    Smallest fix (first step): subtract water/flood polygons from blocks in `s3_parcels._blocks`
    (`:179`) using the same `context.features` the barriers already read. Sun and terrain need new
    data inputs (DEM, solar) and an RFC.
13. **Design memory** (E3).
    Keep it off until it is trained on judged designs with the fixes above. Otherwise it learns
    the 0.1 m gaps.

---

## 8. Unverified / not covered

- Whether "missing heights" in the web viewer has a UI-side cause. The kernel always writes
  `height_m` (`s4_massing.py:116`); the blank plots in code mode are proven (§5).
- `edits.py` (chat edits) and `gap.py` (brief gap) were not traced line by line. They change
  intent parameters through the same catalogue and do not add data sources (unverified beyond a
  skim).
- The Gemini and Claude Code readers only produce `BriefSignals` (`gemini_llm.py:1-17`). Their
  actual answers for a given brief were not sampled (no live calls were made).
- The typology profile heights are mostly modelled (median block 0% measured heights), so wiring
  them in needs a reliability weight, like the precedent ranker already uses.
