# RFC 0018: Massing previews of the same built-up area, park context features, height-context data

| Field | Value |
|---|---|
| Status | Draft, implemented behind additive fields (needs schema owner sign-off before merge) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-22 |
| Target UPS version | 1.9.0 (MINOR). If RFC-0017 lands first with 1.9.0, this becomes 1.10.0 (only the version string and the "UPS 1.9.0" notes change) |
| Implementation PR | `feat(kernel): volume conservation, data-backed height policy, three previews` |

## 1. Motivation

Items 2–4 of the owner's package (`docs/integration/data-driven-plan.md`, 2026-09-22):

- **Volume conservation.** The built-up area (BUA = FSI × site area) is always consumed. A footprint
  that shrinks goes taller; a height that is lowered grows the plate or moves the area to other
  plots. FSI is lost only where a height cap binds, and that loss is reported.
- **Height policy from data.** A per-plot maximum and suggested height responding to water, parks,
  squares and transit stops (gradients measured on official building heights) and to daylight to
  the street (a height-to-width envelope measured on real places). It is model-suggested, not
  statutory.
- **Three previews of the same BUA**, shown in Refine: As designed, Max height, Max footprint.

The web needs the two extra massings with the design (one segmented control, no round trip), the
site needs to say where parks are, and data references need a kind for the new dataset.

## 2. Proposed change

`design-variant.schema.json`:

- `previews` (optional object, appended last). It has three required members:
  - `as_designed`: `PreviewMetrics`.
  - `max_height`: `MassingPreview`.
  - `max_footprint`: `MassingPreview`.
- `$defs.PreviewMetrics` has these required members:
  - `fsi`, `built_area_m2`;
  - `goal_built_area_m2`: min(FSI target, FSI cap) × site area;
  - `shortfall_m2`;
  - `buildings`;
  - `coverage`: footprints, podiums included, over the site area;
  - `spacing_violations`.

  Optional members: `height_min_m`, `height_max_m`, `height_median_m`, `floors_min`, `floors_max`.
- `$defs.MassingPreview` is `{metrics: PreviewMetrics, buildings: PreviewBuilding[]}`.
- `$defs.PreviewBuilding` is `{id, parcel_id, footprint, height_m, floors, base_m?, structure?}`.
  It uses the same ids and plots as `buildings`. Use and typology are read from there, so they
  are not repeated.

The kernel derives the previews deterministically from the design: the same seed, the same
per-plot allocation of the BUA. Their `built_area_m2` equals the design's unless a height cap
binds, in which case `shortfall_m2` says how much of the goal could not be placed.

`site-context.schema.json`: `ContextFeature.kind` gains `park`. This is a mapped park that the
height policy measures distances from. It is not a street barrier: `context_net` reads only
`water` and `rail`.

`common.schema.json`: `DataRef.datasets[].kind` gains `height_context`. This is the measured
height-context snapshot (`pingala typology export-height-context`), committed with the kernel as
`libs/kernel/src/pingala_kernel/data/height_context.json`.

Everything else goes in the free-form `metrics.block_metrics`, as in earlier waves:

- `volume`: goal, built, allocated, shortfall, max per-plot deviation, plots at cap by reason,
  plots reshaped for spacing, floor area lost to spacing;
- `height_policy`: place, gradients with level, places and counts, envelopes, notes on data
  gaps, terrain.

New guideline rules `R-MAS-HEIGHT-POLICY` and `R-MAS-VOLUME` use the existing `GuidelineRule`.

## 3. Semver impact

- [ ] PATCH
- [x] **MINOR**: one optional variant field, one context-feature kind, one data-reference kind.
  Old variants and sites validate unchanged. Clients that ignore `previews` keep working. A
  client that switches on `ContextFeature.kind` must ignore `park` where it only wants barriers
  (the kernel does).
- [ ] MAJOR

## 4. Migration

- **Stored variants:** none. Variants made before kernel 0.8.0, or with `blocks.typology: off`,
  have no `previews`, and the web then shows no control.
- **Size:** `previews` roughly doubles the building geometry in a variant (two more footprint
  sets). Measured on the Mumbai demo: about +60% JSON.
- **Protobuf:** `DesignVariant.previews = 22` is appended, and new messages
  `DesignVariantPreviews`, `MassingPreview`, `PreviewMetrics` and `PreviewBuilding` are added.
  Existing field numbers are unchanged.
- **Envelope:** version 1.9.0.
- **Rollback:** the fields are additive. A kernel without them omits `previews`, and a site
  without `park` features gets no park gradient.

## 5. Fixtures

- Valid: `DesignVariant/with-massing-previews`.
- Invalid: `DesignVariant/previews-missing-max-height`, `DesignVariant/preview-building-without-floors`.

## 6. Open points for sign-off

1. The site service does not emit `park` features yet (`pingala_site.localdata.FEATURE_KINDS`).
   The benchmark sites carry them. Wiring the site service is left to the owner of
   `services/site`.
2. Paris heights: IGN BD TOPO marks most of its heights as estimated (interpolated), so the
   snapshot is built with `--measured-only` and Paris drops out of most groups. Should official
   estimates count?
3. Should `previews` be derived on request (a `preview` parameter on `GET /variants/{id}`)
   instead of stored? Stored was chosen because it gives one deterministic document with no
   extra round trip.
