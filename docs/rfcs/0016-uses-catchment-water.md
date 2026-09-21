# RFC 0016: Use per building, park catchment, water as open space

| Field | Value |
|---|---|
| Status | Draft, implemented behind additive fields (needs schema owner approval before merge) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-22 |
| Target UPS version | 1.8.0 (MINOR; RFC-0015 took 1.7.0) |
| Implementation PR | `feat(w2b): data-driven uses, catchment open space, parking, water, FSI recovery` |

## 1. Motivation

Wave W2b of `docs/integration/data-driven-plan.md` (audit rows #17, #18, #24, #26 in
`docs/audit/decision-provenance.md`):

- **Use per building** was a street-class rule (mixed on arterials and collectors), and the
  brief's `uses` were read but ignored. Uses must come from the brief and from measured land use
  and POIs of comparable places, with provenance. The intent has no field to carry use shares or
  where active ground floors go.
- **Open space location** was "60% of the target as a central park, then the smallest blocks".
  Parks must follow a walking catchment (the methods dataset's facility-location records), and
  the catchment is a parameter with provenance.
- **Water** was only a barrier for context streets: mapped water bodies inside the site stayed in
  the buildable blocks. They are now cut out and kept as open space, which needs an open-space
  kind of its own (water is not a green).

## 2. Proposed change

`design-intent.schema.json`:

- `uses` (optional object, appended last):
  - `shares` (required): `residential` (required), `commercial`, `civic` — whole-building
    floor-area shares (`ParamNumber`, unit `share`); residential takes what the others leave.
  - `active_frontage` (optional): `arterial | collector | local | lane | pedestrian` — the share
    of buildings fronting each street class with an active (commercial or mixed) ground floor in
    comparable places; the kernel ranks where active ground floors go by it.
  - `corner_active` (optional): the same share for buildings at a junction.
  How many ground floors are active stays `street_edge.active_frontage_share` (now wired: it was
  a dead parameter, audit B9).
- `open_space.catchment_m` (optional `ParamNumber`, unit `m`, 50-2000): the straight-line walking
  distance within which every home should have a public park or square. Absent = 250 m.

`common.schema.json`: `DataRef.datasets[].kind` gains `use_stats` (the library's land-use and
active-frontage statistics, `services/intent/.../use_stats.py`) and `methods` (a record of the
methods dataset, `libs/methods`).

`design-variant.schema.json`: `open_spaces[].kind` gains `water` (a mapped water body kept out of
the buildable blocks; not counted in `open_space_ratio`).

Everything else W2b reports (achieved use shares, homes within the catchment, courts, water, the
parking split and basis, courtyard blocks, the FSI arithmetic) goes in the free-form
`metrics.block_metrics`, as earlier waves did.

## 3. Semver impact

- [ ] PATCH
- [x] **MINOR**: two optional intent fields, two data-reference kinds, one open-space kind. Old
  intents and variants validate unchanged. Kernels before 0.7.0 ignore `uses` and
  `catchment_m`; kernel 0.7.0 keeps the old street-class use rule for intents without `uses`.
  A client that renders open spaces by kind must treat an unknown kind like `green` (the web
  viewer now draws `water` in its water colour).
- [ ] MAJOR

## 4. Migration

- Stored intents and variants: none. New intents carry `uses` and `open_space.catchment_m`.
- Protobuf: `DesignIntent.uses = 27` and `DesignIntentOpenSpace.catchment_m = 5` are appended, so
  existing field numbers are unchanged.
- Envelope version 1.8.0.
- Rollback: the fields are additive; a kernel without them falls back to its previous rules.

## 5. Fixtures

- Valid: `DesignIntent/with-uses-and-catchment`, `DesignIntent/uses-shares-only`,
  `DesignVariant/with-water-open-space`.
- Invalid: `DesignIntent/uses-without-residential`, `uses-share-over-1`, `uses-unknown-class`,
  `catchment-too-small`, `data-ref-unknown-kind-2`; `DesignVariant/unknown-open-space-kind`.
