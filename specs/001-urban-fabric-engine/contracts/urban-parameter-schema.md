# Urban Parameter Schema (UPS) v1 — Contract

- **Owner**: schema architect (single owner). **Status**: draft → frozen at Gate 0 (week 4).
- **Source of truth**: `packages/schema/jsonschema/*.schema.json` (JSON Schema 2020-12).
- **Generated**: Protobuf (`packages/schema/proto`), Pydantic v2 (`pingala_schema`), TypeScript types.
- **Change control**: RFC in `docs/rfcs/NNNN-*.md` → owner approval → semver bump → regenerated
  bindings → updated fixtures → contract tests green in all consumers.

## Versioning

| Change | Bump | Consumer impact |
|---|---|---|
| New optional field / new enum value behind feature flag | MINOR | None |
| New required field, removed field, changed unit/meaning | MAJOR | Migration + dual-read window of one release |
| Description / docs only | PATCH | None |

Receivers MUST reject envelopes with an unsupported MAJOR version with a typed error
(`UNSUPPORTED_SCHEMA_VERSION`).

## Objects (files)

| File | Object | Produced by | Consumed by |
|---|---|---|---|
| `common.schema.json` | Envelope, Provenance, Param, VersionStamp, DatasetRecord, GeoJSON geometry refs | all | all |
| `city-sample.schema.json` | CitySample | M1 | M2, M3 |
| `analysis.schema.json` | Analysis, MetricValue | M2 (registry) | M2, M4, M7, M8 |
| `form-vector.schema.json` | FormVector | M2 | M4, M7 |
| `feel-vector.schema.json` | FeelVector | M3 | M4, M7 |
| `site-context.schema.json` | SiteContext, HardConstraint, ContextStreet, ContextFeature (1.4.0, RFC-0012) | M6 | M5, M7, M8 |
| `design-intent.schema.json` | DesignIntent, Conflict, Lock | M5 | M7, M8 |
| `design-variant.schema.json` | DesignVariant, GuidelineRule | M7 | M8, M2/M3 (re-analysis) |
| `export-bundle.schema.json` | ExportBundle | M8 | clients |
| `brief.schema.json` (1.3.0, RFC-0003) | Brief, BriefSignals, BriefReading | M8 (brief), M5 (reading) | M5, M8, `ml/intent` |
| `precedent.schema.json` (1.3.0, RFC-0004) | PrecedentMatch, PrecedentSearchResult, BlendResult, HeadlineMetric | M4 | M5, M8 |

Current version: **UPS 1.4.0** (1.3.0: RFC-0003…0008; 1.4.0: RFC-0011 `claude-code:` reader prefix, RFC-0012 `context.streets` / `context.features`). Deferred breaking changes: `docs/rfcs/ups-2.0-cleanup.md`.

Field-level definitions: see [data-model.md](../data-model.md).

## Parameter groups (DesignIntent)

| Group | Parameters | Unit / type | Valid range |
|---|---|---|---|
| network | hierarchy_levels | int | 1–5 |
| | row_width_by_level {arterial, collector, local, lane, pedestrian} | m | 3–60 |
| | carriageway_split {level: carriageway_share} | 0–1 | |
| | intersection_spacing | m | 20–400 |
| | block_perimeter_max | m | 80–1600 |
| | connectivity_index, organicness, dead_end_ratio | 0–1 | |
| mobility | car_access_level | enum none/limited/full | |
| | one_way_ratio, pedestrian_only_share | 0–1 | |
| | cycle_network | enum none/shared/segregated | |
| | transit_stops | count | ≥ 0 |
| | parking.ratio_per_100m2 | spaces | 0–10 |
| | parking.type_mix {on_street, podium, basement} | shares sum 1 | |
| blocks | size_range {min, max} | m² | 200–40,000 |
| | shape_irregularity | 0–1 | |
| | parcel_frontage, parcel_depth | m | 4–200 |
| | grain | enum fine/medium/coarse | |
| | courtyard_presence | 0–1 | |
| massing | fsi_target | ratio | 0.1–10 |
| | ground_coverage | 0–1 | |
| | height {min, max, mean, variance} | m | 3–300 |
| | height_field_type | enum uniform/attractor/gradient/painted | |
| | stepback_rules[] {above_m, depth_m} | m | |
| | building_depth | m | 6–40 |
| attractors[] | type | enum plaza/landmark/transit/water/view_axis | |
| | location_rule | enum centroid/access/edge/explicit/axis | |
| | influence_radius | m | 20–1000 |
| | falloff_curve | enum linear/gaussian/step + params | |
| street_edge | wall_continuity, active_frontage_share | 0–1 | |
| | build_to_line, setback | m | 0–30 |
| | hw_ratio | ratio | 0.1–5 |
| | arcade | enum none/partial/continuous | |
| facade | wwr_by_level[] | 0–1 | |
| | bay_width | m | 2–15 |
| | vertical_rhythm | enum regular/syncopated/varied | |
| | base_middle_top {base_floors, top_floors} | floors | |
| | roof_form | enum flat/pitched/terrace/mixed | |
| | material_palette[] | enum list | |
| open_space | ratio, tree_cover_target | 0–1 | |
| | hierarchy[] | enum plaza/square/pocket/green | |
| | nmt_network | enum none/partial/continuous | |
| feel_targets | enclosure, complexity, legibility, human_scale, transparency, liveliness | 0–1 | |
| provenance | per-parameter `Provenance` | refs | required |

## Invariants (contract tests)

1. Every `Param` has `provenance`; `precedent` weights sum to 1 ± 0.001.
2. `locked = true` values are unchanged across any intent diff or regeneration.
3. `DesignVariant.constraint_report.passed = false` ⇒ variant cannot carry `compliant = true` in any export.
4. `DesignVariant` with identical `(intent, site_context, seed, version_stamp)` ⇒ identical `content_hash`.
5. All geometry is valid (OGC), in the declared CRS, and inside `SiteContext.boundary` (roads may meet adjacent roads at access points).
6. All scores and 0–1 fields are within [0, 1]; all lengths are finite and non-negative.
7. Every `CitySample` dataset has a `DatasetRecord` with non-empty `licence` and `acquired_at`.
8. Fixtures: each object has ≥ 3 valid and ≥ 5 invalid fixtures in `packages/schema/fixtures/`.
