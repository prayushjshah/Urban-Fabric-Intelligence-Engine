# Data Model: Pingala 1 (UPS v1)

Canonical definitions live in `packages/schema/jsonschema/` (source of truth). This document lists
entities, key fields, relationships, validation rules and state transitions. All IDs are ULIDs.
All lengths in metres, areas in m², angles in degrees, scores 0–1 unless stated.

## Common value objects

| Object | Fields | Rules |
|---|---|---|
| `Envelope` | `schema_version`, `object_type`, `id`, `created_at`, `trace_id`, `payload` | Wraps every cross-module message; `schema_version` semver must be supported by receiver |
| `Provenance` | `source` (precedent \| code \| user \| default), `precedent_refs[] {sample_id, weight}`, `code_ref {pack, clause}`, `user_ref {user_id, edit_id}`, `note` | Required on every rule/parameter value; weights sum to 1 ± 0.001 when source = precedent |
| `Param<T>` | `value: T`, `min?`, `max?`, `unit`, `provenance`, `locked: bool` | `min ≤ value ≤ max`; locked values are immutable by generator and intent diffs |
| `VersionStamp` | `schema`, `kernel`, `analysis_catalogue`, `perception_model`, `intent_model`, `codepack` | Required on variants and fingerprints |
| `DatasetRecord` | `id`, `source_id`, `kind`, `access_mode` (official_api \| bulk_download), `licence`, `terms_url`, `attribution`, `acquired_at`, `checksum`, `storage_uri`, `derived_only: bool` | Mandatory for every stored dataset; `access_mode = excluded` sources never produce records |

## Knowledge entities (offline)

### CitySample
- `id`, `name`, `city`, `country`, `region`, `climate_zone` (Köppen), `era_tags[]`, `style_tags[]`
- `tile` (Polygon, EPSG:4326 + local projected CRS), `area_ha`
- `datasets[]` → `DatasetRecord`
- `layers`: streets, blocks, parcels, buildings (footprint, height, height_estimated: bool), open_space, land_use, pois, trees
- `coverage`: `height_pct`, `imagery_pct`, `pricing_available: bool`
- `status`: `acquiring → acquired → analysing → analysed → indexed` (`failed` from any; re-run returns to `acquiring` idempotently keyed on `tile` hash + source versions)
- Validation: `height_pct ≥ 0.9` or all missing heights flagged estimated; ≥ 1 DatasetRecord per layer.

### Analysis (catalogue entry)
- `id` (e.g. `env.solar.annual_radiation`), `version`, `category` (form \| environment \| spatial \| access \| socioeconomic \| perception), `inputs[]` (layer/dataset kinds), `output_kind` (scalar \| distribution \| raster), `unit`, `normalisation` (method + params), `cost_class`
- Relationship: one Analysis → many `MetricValue`

### MetricValue
- `sample_or_variant_id`, `analysis_id`, `analysis_version`, `value` (scalar | histogram | raster_uri), `estimated: bool`, `confidence`

### FormVector
- `subject_id`, `features: float[]` (ordered by `feature_index_version`), `feature_index_version`, `VersionStamp`
- ~150 base form features + environmental/spatial/access/socio-economic features (extensible; index version bumps on addition)

### FeelVector
- `subject_id`, `scores {enclosure, complexity, legibility, human_scale, transparency, imageability, safety, liveliness}`, `facade {wwr_by_level[], bay_width, rhythm, materials[], ground_floor_activity}`, `description` (text for retrieval), `embedding: float[]`, `confidence`

### FabricFingerprint (read model)
- `subject_id`, `form: FormVector`, `feel: FeelVector`, `headline_metrics[4..6]`, `groups{}` (collapsed metric groups for UI)

## Project entities (online)

### Organisation / User / Membership
- `Organisation {id, name, sso_config, training_opt_in: bool}`
- `User {id, email, name, preferences {units, disclosure_state{}}}`
- `Membership {org_id, user_id, role: owner|editor|viewer}`

### Project
- `id`, `org_id`, `name`, `created_by`, `jurisdiction?`, `units` (metric \| imperial)
- has many: `Brief`, `SiteContext`, `DesignIntent`, `DesignVariant`, `Version`, `Comment`, `ExportBundle`, `ShareLink`

### Brief
- `id`, `project_id`, `text`, `language`, `reference_images[]`, `reference_sample_ids[]` (pinned precedents with optional weights), `user_limits {fsi_max?, height_max_m?, setbacks?, program_mix?, parking?}`

### SiteContext
- `id`, `project_id`, `source_file {format, uri, checksum}`, `boundary` (Polygon), `crs`, `area_ha`
- `repairs[] {type, description}`, `confirmed_by_user: bool`
- `context {adjacent_roads[] {geometry, width_m, class}, access_points[], neighbours[], trees[], easements[], levels?}`
- `code_pack {id: udcpr|gdcr|generic, version, zone?, inputs{}}`
- `hard_constraints[]` → `HardConstraint`; `buildable_envelope` (MultiPolygon + height cap field)
- Validation: 0.5 ≤ `area_ha` ≤ 50; boundary valid, closed, single or multi-part confirmed.
- State: `uploaded → repaired → awaiting_confirmation → confirmed → constrained`

### HardConstraint
- `id`, `kind` (fsi_max \| coverage_max \| height_max \| setback \| road_width_min \| parking_min \| use_restriction \| …), `value`, `applies_to` (site \| zone geometry \| road class \| use), `provenance` (source code or user), `strictest_of[]` (when merged)

### DesignIntent (UPS parameter groups)
- `id`, `project_id`, `brief_id`, `site_context_id`, `parent_intent_id?`, `diff?` (JSON Patch from parent)
- `summary` (plain-language character statement), `headline {density, height, street_character}`
- `precedents[] {sample_id, similarity, weight, locked}`
- `network {hierarchy_levels, row_width_by_level{}, carriageway_split{}, intersection_spacing, block_perimeter_max, connectivity_index, organicness, dead_end_ratio}`
- `mobility {car_access_level, one_way_ratio, pedestrian_only_share, cycle_network, transit_stops, parking {ratio_per_100m2, type_mix{on_street, podium, basement}}}`
- `blocks {size_range, shape_irregularity, parcel_frontage, parcel_depth, grain, courtyard_presence}`
- `massing {fsi_target, ground_coverage, height {min, max, mean, variance}, height_field_type, stepback_rules[], building_depth}`
- `attractors[] {type: plaza|landmark|transit|water|view_axis, location_rule, influence_radius, falloff_curve, locked, position?}`
- `street_edge {wall_continuity, build_to_line, setback, hw_ratio, arcade, active_frontage_share}`
- `facade {wwr_by_level[], bay_width, vertical_rhythm, base_middle_top, roof_form, material_palette[]}`
- `open_space {ratio, hierarchy[], tree_cover_target, nmt_network}`
- `feel_targets {enclosure, complexity, legibility, human_scale, transparency, liveliness}`
- Every leaf is `Param<T>` (value + provenance + locked)
- `conflicts[]` → `Conflict`; `assumptions[]` (plain language)
- State: `draft → awaiting_review → confirmed → superseded`. Generation only accepts `confirmed`.

### Conflict
- `id`, `kind` (brief_vs_code \| brief_vs_user_limit \| brief_vs_site \| precedent_vs_precedent), `message` (plain language), `affected_params[]`, `constraint_ref?`, `resolution` (auto_resolved_by_constraint \| needs_user_choice), `options[]?`

### Lock
- `id`, `variant_or_intent_id`, `kind` (road \| attractor \| height_zone \| parcel), `geometry`, `values{}`, `created_by`
- Honoured by every generator stage; persists into derived intents and variants.

### DesignVariant
- `id`, `intent_id`, `site_context_id`, `seed: uint64`, `VersionStamp`, `status`
- `network` (road graph: edges with class, ROW, carriageway/footpath split), `blocks[]`, `parcels[]`, `buildings[] {footprint, height_m, floors, use, stepbacks, facade_params, rule_refs[]}`, `open_spaces[]`, `attractors[]`, `parking {spaces_by_type}`
- `rules[]` → `GuidelineRule`
- `scores {yield, walkability, character_match, daylight_proxy, overall}`
- `metrics {fsi_achieved, built_area_by_use, open_space_ratio, parking_provided, block_metrics}`
- `constraint_report {passed: bool, violations[]}`
- `reanalysis {form_vector_id, feel_vector_id}`
- `content_hash` (determinism check)
- State: `queued → generating(stage n/8) → scoring → ready | failed`; `ready → promoted` (working design)
- Validation: `constraint_report.passed` must be true to be marked valid or exported as compliant.

### GuidelineRule
- `id`, `variant_id`, `group` (UPS group), `statement`, `diagram_spec`, `rationale`, `provenance`, `applies_to` (geometry refs)

### Version
- `id`, `project_id`, `created_at`, `created_by`, `snapshot {intent_id, variant_id, locks[]}`, `label?`
- Restore recreates the exact variant by `seed + VersionStamp + intent` (or loads stored geometry).

### Edit
- `id`, `project_id`, `kind` (chat \| direct), `input_text?`, `intent_diff` (JSON Patch), `locks_added[]`, `affected_stages[]`, `result_variant_id`; supports undo/redo stack per session.

### ExportBundle
- `id`, `variant_id`, `formats[]` (3dm, ifc, dxf, gltf, obj, geojson, pdf_book, xlsx), `files[] {format, uri, size, checksum}`, `attributions[]`, `simplifications[]`, `status` (`queued → building → ready | failed`)

### ShareLink / Comment
- `ShareLink {id, project_id, token_hash, permission: view|view_comment|view_export, expires_at}`
- `Comment {id, project_id, variant_id?, anchor (3D point or element id), body, author, resolved}`

## Relationships (summary)

```text
Organisation 1─* Project 1─* Brief
Project 1─* SiteContext 1─* HardConstraint
Brief + SiteContext ─▶ DesignIntent (tree via parent_intent_id) ─* Conflict
DesignIntent 1─* DesignVariant 1─* GuidelineRule, 1─* ExportBundle
DesignIntent/Variant ─* Lock
CitySample 1─* DatasetRecord, 1─* MetricValue ─* Analysis, 1─1 FormVector, 1─1 FeelVector
DesignVariant 1─1 FormVector/FeelVector (re-analysis)
DesignIntent.precedents ─▶ CitySample
```
