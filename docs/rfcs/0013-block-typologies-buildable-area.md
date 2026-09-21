# RFC 0013: Block typologies and the buildable area per plot

| Field | Value |
|---|---|
| Status | Draft, implemented behind additive fields (needs schema owner approval before merge) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-21 |
| Target UPS version | 1.5.0 (MINOR) |
| Implementation PR | `feat(kernel): plot vs buildable area by block typology; UPS 1.5.0 (RFC-0013)` |

## 1. Motivation

The owner's question about the kernel's output was "how will this building breathe?" Up to
kernel 0.5.0 the plot was the building. Without a code pack, every footprint was the parcel shrunk
by 0.05 m, trimmed to the intent's depth and coverage, so buildings met edge to edge in continuous
walls everywhere, with no rear yards, courts or light wells. Buildings 35 m tall stood 0.1 m apart.
With DCPR the Table A open spaces made gaps, but only when the site's `zone` was set. Without it
the pack silently checked only the street width.

The CEPT case studies (`docs/research/cept-block-typologies.md`, lesson 1) and the new unified
typology dataset (`libs/typology`) point the same way. The typology decides the buildable
envelope, not the plot. Setbacks per side, gaps, coverage, depth, courtyards and frontage
continuity vary by typology and climate. A design needs to know which typology each block is,
and a designer needs to be able to ask for one. The UPS has no field for either, so this is a
contract change (constitution II).

## 2. Proposed change (all additive)

`common.schema.json`:

- `$defs.BlockTypology`: enum `closed_perimeter_block, open_perimeter_block, terrace_row,
  semi_detached, detached_pavilion, courtyard_house, tower_in_park, slab, point_block_on_podium,
  informal_organic`. This is the typology dataset's vocabulary, without `mixed` and
  `open_or_undeveloped`.
- `$defs.TypologyPreference`: `auto | off | mixed | <BlockTypology>`.
- `KernelOptions.typology: boolean`. It is written only when `false`, so stamps of the defaults
  keep their shape.
- `ConstraintSource` gains `default`. It covers Pingala's own rules where no code pack says
  otherwise: the spacing floor between buildings and workable streets.

`design-intent.schema.json`, `DesignIntent.blocks`:

- `typology`: ParamEnum of `TypologyPreference`. When absent it means `auto`: the kernel chooses
  a typology per block. `off` gives the kernel 0.5.0 massing, used for reproduction and
  before/after comparison.
- `typology_mix`: `{weights: [{typology, weight}] (1..10), provenance, locked}`. This is a
  weighted mix, as shares of the buildable block area, and it wins over `auto` / `mixed`.

`design-variant.schema.json`:

- `blocks[].typology`, `buildings[].typology`: `BlockTypology`.
- `scores.breathability`: 0-1, light and air.
- `metrics.buildable`: `$defs.BuildableMetrics`. It holds net `coverage`, median front, side and
  rear setbacks, `gap_median_m` and `gap_p10_m`, `attached_share`, `frontage_continuity`,
  `courtyard_share`, the gap-to-height median, minimum and ok share, the light-well needed,
  missing and share, the `typology_mix`, the `climate`, and `breathability`. It also holds the
  validation counts: `spacing_violations`, `spacing_repaired`, `street_issues`,
  `heights_estimated`, `plots_open` and `plots_fallback`.

Bindings (Pydantic, TypeScript, Protobuf) are regenerated. The new Protobuf fields are appended
last, as the bindings test requires. There are 5 new valid and 9 new invalid fixtures.

## 3. Kernel behaviour (0.6.0)

- **Selection** (`pingala_kernel/typology.py`). An explicit preference or mix wins. Otherwise
  each typology is scored from several signals: words in the brief (style keywords, the summary,
  precedent names and places), the brief's height and courtyard signals, and how well the
  intent's precedent-derived parameters fit the typology's profile. The score also counts how
  common the typology is in the site's climate. The climate comes from the nearest listed city
  to the site's UTM centre. The typology of the surrounding buildings (`context.neighbours`,
  classified with `pingala_typology.classify`) counts too. Typologies are penalised or excluded
  for height (a tower needs at least 8 floors, and a courtyard house is not 45 m tall). Rows,
  perimeters, courts and informal fabric score half where the code asks for side open space
  (DCPR Table A). When the runner-up is close, the district is mixed: main-street blocks get the
  denser typology. Blocks too small for a typology take its fallback. Every choice carries its
  reasons (`R-BLK-TYPOLOGY`, `block_metrics.typology_reason`). The output is deterministic
  (tested).
- **Design values.** They come from a committed profile snapshot
  (`pingala_kernel/data/typology_profiles.json`, from `pingala typology export-kernel`). It
  records the dataset build, extraction version, data-status mix and licences. Values are the
  median and IQR per typology and climate group. Setbacks, gaps and courts are drawn from the IQR,
  seeded per block. Coverage, depth and plot size are the intent's values clamped into the IQR
  and then moved halfway to the seeded draw. Values the designer set or locked are kept. Plots
  are sized for the expected height: plate plus open space on each side.
- **Buildable area** (`s4_massing.PlotPlan`). Front setback is max(intent, typology, code).
  Corner plots keep their street-side setback from their other streets. Side open space applies
  only on free sides, so there is none along party walls of rows, perimeters, courtyard houses
  and informal fabric, and one party wall per pair or run. Side and rear open space grow with
  height (gap >= k x height, k = 0.3-0.5 by climate). With a code pack, or with user limits,
  every side and rear line keeps max(code or user, typology). Towers and point blocks get compact
  plates, and slabs are bars spaced 1.5 k x height. Courtyard houses get a chowk of 3-6 m.
  Attached buildings deeper than 15 m, or covering more than 85% of their plot, get a light well
  of at least 8%, are kept shallow, or are reported as missing one. A plot that cannot take its
  typology gets its fallback and is never left empty silently.
- **FSI.** When the target isn't met, floors are added where the typology allows. Tall
  typologies can use the intent's maximum height. What is still missing goes to
  `block_metrics.fsi_shortfall`, which the asked-vs-delivered report quotes.
- **Validation after massing** (`pingala_kernel/validation.py`). Every building pair is checked
  against a global spacing floor: `max(3 m, 0.25 H)` up to 15 m and `max(6 m, 0.3 H)` above. The
  6 m figure is also the fire-access minimum. The basis is DCPR Table A-style distances and
  NBC 2016 fire-tender access / 25-30 degree daylight practice, and it is the Pingala default
  where no code pack applies. Party walls are exempt up to 24 m. In typology mode, pairs are
  repaired first by fewer floors, then by cutting the footprint back. Every street is checked
  against the least carriageway and footpath for its class. Stage 1 builds them to that, and
  street pieces under 20 m are dropped. Every building must have a height. User setbacks are
  checked with or without a code pack. When a missing site input stops a code pack rule from
  running (e.g. DCPR without `zone`), that is reported. Whatever is still broken becomes a
  `constraint_report` violation (`source: default`, `user` or `code`), never a silent pass.
- **Also fixed.** Street widths follow the governing (tallest) height. Pedestrian streets no
  longer count as plot access. The height guideline describes the field that was actually used.
- **Scoring.** The generator weighs breathability at 10% of overall and adds it as an NSGA-II
  objective. The R&D judge folds it into liveability.

## 4. Semver impact

- [ ] **PATCH**
- [x] **MINOR**: new optional fields, new `$defs`, and new enum values (`ConstraintSource.default`,
  `KernelOptions.typology`). Every stored object stays valid. An older receiver that validates a
  1.5.0 variant carrying the new fields would reject it (`additionalProperties: false`). All
  receivers are in this repo and move to 1.5.0 together (`UPS_VERSION = "1.5.0"`).
- [ ] **MAJOR**

## 5. Migration and rollback

Nothing needs migrating. Stored intents have no `blocks.typology`, so they generate with
typologies (`auto`). To reproduce a 0.5.0 design, set `blocks.typology: off`. The kernel 0.5.0
massing is kept byte for byte; only its spacing and setback shortfalls are now flagged in the
constraint report, and the stamp records `kernel_options.typology: false`. Rollback means
dropping the fields, or rolling the schema and kernel back together.

## 6. Open questions

- The spacing floor across streets uses the same rule. A code pack's own street-width rules may
  be laxer, and the owner needs to confirm the Pingala default.
- The climate is read from the nearest listed city within 600 km. A `SiteContext.climate` field
  could replace this lookup later.
- Protected-tree and heritage constraints are not typology inputs yet.
