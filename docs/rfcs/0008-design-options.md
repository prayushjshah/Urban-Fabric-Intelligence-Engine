# RFC 0008: Design options — option provenance, open-space score and permissible FSI on variants

| Field | Value |
|---|---|
| Status | Accepted (2026-09-18, owner) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-18 |
| Target UPS version | 1.3.0 (MINOR; one bump for RFC-0003..0008) |
| Implementation PR | Phase 1 (schema, UPS 1.3.0): `packages/schema` (JSON Schema, bindings, fixtures, invariants). Phase 2: producers and consumers (see section 2a) |

## 1. Motivation

User Story 4 (compare variants) generates 10–50 *options* for one confirmed intent. The generator
(`services/generator/src/pingala_generator/optimiser.py`) runs a seeded NSGA-II: each option is the
intent with a few parameters moved inside bounds the intent itself sets (block size, mean height,
ground coverage, open-space share, street organicness, courtyards, building depth, plot width) plus
its own seed. Three things the gallery, compare view and "use this option" need have no UPS field:

1. **Option provenance.** Which parameter values produced the option (so it can be regenerated
   byte for byte and promoted into the working intent), its stable label ("As briefed",
   "Option 7"), its genome and base seed, and its Pareto front. `DesignVariant.seed` alone does
   not reproduce an option: the same seed with other parameter values is another design.
2. **Open-space score.** The overall score weighs yield, character, walkability, open space and a
   daylight proxy; `DesignVariant.scores` has no `open_space` entry.
3. **Permissible FSI.** Yield is "achieved vs permissible FSI". The permissible value comes from
   the site's hard constraints, but a variant (or an export read on its own) cannot show "FSI 1.6 of
   2.4 allowed" without the site.

Today (no schema change) the generator writes all three into the free-form object
`DesignVariant.metrics.block_metrics.option`; the gateway's options listing and the web read them
from there. That is additive and schema-valid, but untyped and easy to break silently.

## 2. Proposed change (all additive)

### 2.1 `DesignVariant.option` (optional object)

```json
"option": {
  "type": "object",
  "additionalProperties": false,
  "required": ["label", "index", "base_seed", "genome", "params"],
  "properties": {
    "set_id": { "$ref": "common.schema.json#/$defs/Id", "description": "The options study (job) that made it" },
    "label": { "type": "string", "minLength": 1 },
    "index": { "type": "integer", "minimum": 0 },
    "base_seed": { "type": "integer", "minimum": 0, "maximum": 18446744073709551615 },
    "origin": { "enum": ["explore", "offspring"] },
    "genome": { "type": "object", "additionalProperties": { "type": "number", "minimum": 0, "maximum": 1 } },
    "params": {
      "type": "object",
      "description": "UPS JSON pointer of each DesignIntent parameter the option changed -> the value used",
      "propertyNames": { "pattern": "^/[a-z_]+/[a-z_]+$" },
      "additionalProperties": { "type": "number" }
    },
    "front": { "type": ["integer", "null"], "minimum": 1 },
    "method": { "type": "string", "description": "e.g. nsga2" }
  }
}
```

Absent on variants that are not options (US1 generation, regeneration).

### 2.2 `DesignVariant.scores.open_space` (optional, 0–1)

Provided open space against the larger of the code minimum and the intent's target.

### 2.3 `DesignVariant.metrics.fsi_permissible` (optional number ≥ 0)

The strictest `fsi_max` hard constraint the variant was checked against; absent when the site has
none (the web then shows achieved FSI alone).

### Provenance (constitution III)

Promoting an option ("Use this option") writes `option.params` into a child intent through the
normal edit path; each changed `Param` keeps its source and gains `provenance.note` =
"Set by Option 7, chosen from the design options." No new provenance source is needed.

## 2a. As implemented in UPS 1.3.0 (approved as written)

- `DesignVariant.option` is the named definition `DesignOption` (design-variant `$defs`), appended
  last (proto field 21). Two technical adjustments to 2.1:
  - `front` is `{"type": "integer", "minimum": 1}` and is **omitted** when not ranked. The
    generator cannot express `["integer", "null"]` (it has no type unions), and UPS writes "unknown"
    by leaving a field out. The optimiser's `"front": None` becomes "no key" (phase 2).
  - `params` pointers are restricted to the parameter groups:
    `^/(network|mobility|blocks|massing|street_edge|facade|open_space|feel_targets)/[a-z_]+$`
    (the "outside a parameter group" invalid fixture needs this; every optimiser `Target` path fits).
- `scores.open_space` (0–1, proto field 6) and `metrics.fsi_permissible` (≥ 0, proto field 8, after
  RFC-0007's `fsi_exempt_area_m2`) appended.
- The carrier's extra `open_space_target` is not part of `DesignOption`; it may stay in
  `block_metrics` or be dropped.
- Fixtures: `DesignVariant/valid/{option-7,option-as-briefed}.json` (the latter with empty `params`
  and `front: 2`); invalid `DesignVariant/invalid/{option-genome-over-1,option-params-outside-group,option-negative-index,option-front-null,open-space-score-over-1,negative-fsi-permissible}.json`.
  `factories.design_option()` builds the object.
- Target version moved from 1.4.0 to 1.3.0: shipped with RFC-0003..0007 in one bump.

### Phase 2

- The optimiser writes `option` (with `set_id` = the generation job, `front` omitted until ranked),
  `scores.open_space` and `metrics.fsi_permissible`, and keeps `metrics.block_metrics.option` for
  one release. The gallery summary, the gateway promotion and the web read the typed fields first.

## 3. Semver impact

- [ ] **PATCH**
- [x] **MINOR** — three new optional fields; existing variants stay valid.
- [ ] **MAJOR**

## 4. Migration

- No stored data migration: options live in the generator's store; old variants simply lack the
  fields.
- On approval, the generator writes the typed fields **and** keeps `block_metrics.option` for one
  release (dual write); the gateway and web read the typed fields first, then the old location.
- Rollback: stop writing the typed fields; readers fall back to `block_metrics.option`.

## 5. Fixtures

- Valid: an option variant (`seed-42-option.json`), the as-briefed option (empty `params`), an option
  with `front: 2`. Invalid: genome value > 1, `params` pointer outside a parameter group, negative
  `index`, `open_space` > 1, `fsi_permissible` < 0.
- `pingala_schema.factories.design_variant(..., option=...)`; regenerate Pydantic, Protobuf and
  TypeScript bindings.

## 6. Consumers affected

| Consumer | Impact | Owner | Contract tests updated |
|---|---|---|---|
| M7 generator | writes the typed fields (dual write for one release) | generator | [ ] |
| M8 gateway | options listing and promote read `option` | gateway | [ ] |
| `apps/web` | gallery/compare read `option`, `scores.open_space`, `metrics.fsi_permissible` | web | [ ] |
| Exports / PDF book | may print "FSI x of y allowed" from the variant alone | gateway | [ ] |
| M2/M3 re-analysis | none | — | [ ] |
| Public API (OpenAPI) | `OptionSummary` unchanged; `DesignVariant` gains optional fields | gateway | [ ] |

UX impact: none new. The gallery (one click from Refine) and compare view already show these
values from the current carrier (ui-disclosure.md, Step 4 "One click: variant gallery").

## 7. Alternatives considered

- **Store each option as its own child intent.** Reproducible, but creates 10–50 intents per study
  that the designer never chose; history and undo would fill with noise. Promotion creates exactly
  one intent, for the option the designer picks.
- **Derive the parameter values from the seed alone.** Breaks for NSGA-II offspring (their values
  come from parents), and ties reproduction to the optimiser's code version.
- **Keep everything in `block_metrics`.** Works (it is today's carrier) but is untyped, unvalidated
  and semantically wrong — block metrics describe blocks, not how a design was chosen.

## 8. Approval

- [x] Schema owner approval (2026-09-18: approved as written)
- [ ] Owners of every affected consumer acknowledged (phase 2)
- [ ] Golden-site suite and all contract tests green on the implementation PR (phase 1 schema: all
  suites green; phase 2 consumers pending)

| Role | Name | Decision | Date |
|---|---|---|---|
| Schema owner | @Prayush | Accepted (approved as written), shipped in UPS 1.3.0 | 2026-09-18 |
| Product owner | @Prayush | Accepted | 2026-09-18 |
