# RFC 0018: Density hierarchy and design mode (Explore vs Comply)

| Field | Value |
|---|---|
| Status | Draft, implemented behind additive fields (needs schema owner approval before merge) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-22 |
| Target UPS version | 1.9.0 (MINOR; RFC-0016 took 1.8.0, RFC-0017 is reserved for W3) |
| Implementation PR | `feat: data-driven density hierarchy; Explore vs Comply modes (constitution V scoped)` |

## 1. Motivation

Owner direction (2026-09-22): Pingala serves people who design AND people who write new policy.

- **A statutory code must not silently cap designs by default.** Until now DCPR 2034 capped the
  FSI target, heights, setbacks and open space of every design. Two modes are needed:
  - **Explore** (the default for new projects): the code is a baseline, and every result is
    reported against it as a delta;
  - **Comply**: today's behaviour.

  The mode must be recorded on the project, the intent and every variant, so that switching never
  relabels a design (specs/003-policy-lab FR-001 to FR-003, FR-011, FR-024; constitution 2.2.0 V).
- **Density must come from a data-driven hierarchy.** It was the ranked precedents' measured FSI,
  whatever the brief said. In order, the first that answers wins:
  1. an amount the brief states (FSI, population, homes, densities, built-up area, revenue);
  2. a named place ("like New York");
  3. feel words ("cozy", "luxurious");
  4. the site's surroundings;
  5. the code, last.

  The reasoning must be visible ("Why?"), and a factor with no data must be said, not invented.

## 2. Proposed change

### `brief.schema.json`

`BriefSignals` gains two optional list fields, appended last:

- **`quantities`**: a list of `BriefQuantity {kind, value, currency?}`.
  - `kind` is one of `population | homes | dwellings_per_ha | persons_per_ha | built_up_area_m2 | revenue`.
  - `currency` is an ISO 4217 code, for revenue.
  - Only amounts the brief states. FSI itself stays `fsi_target`.
- **`feel`**: a list of `FeelDimension {word?, dimension, direction}`.
  - `dimension` is one of `height | grain | spacing | open_space | green | pedestrian_share | street_width | intensity | street_pattern`.
  - `direction` is `up | down`.
  - The reader (Gemini, Claude Code or the rule reader) says only which measurable dimension a word
    moves and in which direction. The numbers come from the measured library.
  - `word` is the brief's own word: free text, omitted from restricted readings (a new clause in
    the `BriefReading` restricted rule).

### `common.schema.json`

- New `DesignMode` enum: `explore | comply`. Absent on older objects means comply.
- `DataRef.datasets[].kind` gains:
  - `case_study`: the CEPT case-study records in `libs/typology/data`, which give the floor-area
    factors;
  - `site_context`: the site's mapped surrounding buildings.

### `design-intent.schema.json`

- `mode`: `DesignMode`, appended last.
- `massing.fsi_basis`: `DensityBasis {tier, chain[]}`.
  - `tier` is one of `primary | secondary | tertiary | context | statutory | none`.
  - Each chain step is `{tier, key, status, note, value?, unit?, ask?, data_ref?}`.
  - `status` is one of:
    - `used`: the step set the target;
    - `cross_check`: another stated amount;
    - `no_data`: the step was not considered because there is no data. `ask` holds a quiet
      question for Review;
    - `baseline`: the code's value in Explore mode;
    - `cap`: the code's value in Comply mode.
- `Conflict.resolution` gains `reported_as_baseline`: in Explore mode the code is not applied and
  the message states the delta.

### `design-variant.schema.json`

- `mode`: `DesignMode`, appended last.
- `constraint_report.baseline`: `BaselineReport {pack, label?, status: within | exceeds, items[], unchecked?, fsi_permissible?}`.
  - Each item is a code rule the design goes beyond: `actual`, `limit`, `delta` and `delta_share`,
    with the clause.
  - `status: within` requires no items, and `exceeds` requires at least one.
  - In Explore mode, `passed` and `violations` cover only the safety floors and the user's own limits.

### `export-bundle.schema.json`

- New fields `mode` and `baseline_note`, the plain sentence that each export carries.
- `compliant` is false for an Explore design that goes beyond its baseline. The
  `check_export_compliance` invariant enforces this.

## 3. Semver impact

- [ ] PATCH
- [x] **MINOR**:
  - optional fields and enum values only; objects without them validate unchanged;
  - an intent or variant without `mode` is Comply, so stored designs keep their labels;
  - kernels before this change ignore `mode` and always bind the code, as before.
- [ ] MAJOR

## 4. Migration

- **Stored intents and variants:** none. They have no `mode`, so they are Comply, and their
  reports are never recomputed.
- **Gateway migration `0008_design_mode`:** adds `projects.mode`.
  - Existing projects are set to `comply`: their next designs behave as before until the designer
    switches.
  - New projects default to `explore`.
- **Protobuf:** field numbers are appended, so no existing numbers change:
  - `BriefSignals`: 21 and 22;
  - `DesignIntent.mode`: 28;
  - `DesignIntentMassing.fsi_basis`: 12;
  - `DesignVariant.mode`: 22;
  - `DesignVariantConstraintReport.baseline`: 4;
  - `ExportBundle`: 12 and 13.
- **Envelope version:** 1.9.0.
- **Rollback:** every field is additive. A kernel without `mode` support binds the code, as in
  Comply mode.

## 5. The FSI seam

`pingala_codepacks.baseline.baseline_fsi(site) -> {value, pack, label, scheme, citations, conditions}`.

- It is the only source of the code's FSI in both modes, for:
  - the Explore baseline;
  - the Comply cap;
  - the kernel's baseline report;
  - the ranking's goal.
- It reads the code pack's own `evaluate`, with the site's recorded inputs.
- The encoded DCPR pack evaluates base Reg. 30 Table 12 only. `conditions` says so: "base Table 12
  only: schemes (Reg. 33, fungible 31(3)) not yet evaluated".
- The owner's DCPR engine will plug in here by returning its scheme and conditions.

## 6. Fixtures

**Valid:**

- `BriefReading/with-quantities-and-feel`
- `BriefReading/restricted-feel-without-words`
- `DesignIntent/explore-with-density-basis`
- `DesignVariant/explore-with-baseline`
- `ExportBundle/explore-beyond-baseline`

**Invalid:**

- `BriefReading/`:
  - `restricted-with-feel-word`
  - `feel-unknown-dimension`
  - `quantity-zero`
  - `quantity-bad-currency`
- `DesignIntent/`:
  - `unknown-mode`
  - `fsi-basis-unknown-tier`
  - `fsi-basis-empty-chain`
  - `fsi-basis-unknown-status`
  - `data-ref-unknown-dataset-kind-3`
- `DesignVariant/`:
  - `baseline-within-with-items`
  - `baseline-exceeds-without-items`
  - `baseline-item-without-delta`
  - `unknown-mode`
- `ExportBundle/unknown-mode`
