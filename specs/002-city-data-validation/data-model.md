# Data Model: On-demand City Data with Professional Validation

Storage: PostgreSQL + PostGIS in production (SQLite + JSON files in dev). Geometry is stored in WGS84
together with local UTM coordinates, as in feature 001. All ids are ULIDs unless noted.

## Cell
- `key` (`g5:<lat_idx>:<lon_idx>`, PK), `bbox` (Polygon), `utm_epsg`
- `current_version_id` → LibraryVersion (nullable)
- `status`: `none | collecting | provisional | in_review | verified | returned_to_review`
- `last_collected_at`, `layers_available[]`
- Status is derived from the current version and any open area version. It is exposed to designers as
  Collecting / Provisional / Verified / Returned to review.

## Area (review unit)
- `id`, `org_id`, `name` (e.g. "Nashik site + surroundings"), `cells[]` (Cell keys), `origin`: `on_demand | background`
- `requested_by` (user id, nullable for background), `project_ids[]` (projects using it)
- `priority` (int; on_demand > background), `created_at`

## CollectionRequest
- `id`, `area_id`, `lane`: `on_demand | background`, `priority`, `requested_at`, `status`: `queued | running | partial | complete | failed`
- `stages[]`: `{layer, source_id, status: queued|running|done|skipped|failed, started_at, finished_at, message}`
- Idempotency key: hash(cells, layer, source_id, source_version)

## SourceDataset (raw, immutable)
- `id`, `cell_key`, `layer`: `streets | buildings | land_use | open_space | trees | pois | transit | heights | terrain | greenery | climate | population | imagery_measurements | land_rates | plan_zones`
- `source_id`, `source_version`, `access_mode`, `licence`, `terms_url`, `attribution`, `collected_at`, `checksum`, `storage_uri`, `derived_only`
- Must be UPS `DatasetRecord`-compatible (FR-002). Never updated; re-collection creates a new row.

## Item (reviewable feature in a raw layer)
- `id`, `source_dataset_id`, `cell_key`, `layer`, `external_ref` (e.g. `osm:way/123`)
- `geometry`, `attributes` (e.g. `{class, width_m, width_estimated}` or `{height_m, floors, height_estimated}`)
- `estimation`: `{method, inputs, confidence}` (nullable)

## QualityFlag
- `id`, `item_id` (or `cell_key` for tile-level flags), `kind`: `estimated | missing | conflict | outlier | sparse | uncertain_jurisdiction`
- `severity`: `info | warn | high`, `message` (plain language), `evidence` (source values, thresholds)
- `resolved_by_action_id` (nullable)

## AreaVersion (candidate for merge)
- `id`, `area_id`, `number`, `status`: `open | awaiting_reviews | merged | returned | superseded`
- `required_reviews` (2–5, copied from org setting at creation), `max_reviewers` = 5
- `layers[]`: `{layer, review_state: not_started|in_progress|reviewed, lease_holder, lease_expires_at}`

## ValidationAction
- `id`, `area_version_id`, `actor_id`, `at`, `layer`, `item_ids[]`
- `action`: `accept | correct | reject | flag_problem`
- `before` (attributes/geometry), `after` (for correct), `reason`
- `training_example_id` (for correct)

## Review
- `id`, `area_version_id`, `reviewer_id`, `ordinal` (1..5), `started_at`, `completed_at`
- `outcome`: `approved | flagged`, `notes`
- Constraints: unique (area_version_id, reviewer_id); ordinal ≤ 5; approvals from distinct reviewers
  count towards `required_reviews`

## LibraryVersion (immutable)
- `id`, `cell_key`, `number`, `created_at`, `created_by_merge_of` → AreaVersion
- `resolved_layers` (URI to snapshot), `provenance` (source datasets, corrections applied, reviewers)
- `rolled_back_from` (nullable, for rollback-created pointers)

## TrainingExample
- `id`, `task`: `height | street_width | street_class | footprint | land_use`, `item_id`
- `features` (inputs used by the estimator), `label` (validator value), `previous_estimate`, `validator_id`, `created_at`

## AuditEntry (append-only)
- `id`, `at`, `actor_id`, `org_id`, `action` (collect, flag, accept, correct, reject, approve, review, merge, rollback, setting_change, source_pause)
- `entity`, `entity_id`, `before`, `after`, `reason`

## DataNotice
- `id`, `project_id`, `user_id`, `kind`: `now_provisional | verified | verified_with_changes | returned_to_review | rolled_back | layer_missing`
- `summary` (plain language), `changes[]` (`{what, old, new, affects}`), `created_at`, `seen_at`

## OrgDataSettings
- `org_id`, `required_reviews` (default 2; 2–5), `context_band_m` (default 300), `source_switches` (`{source_id: enabled|paused}`)

## Capabilities (gateway, org level)
- `user_id`, `org_id`, `capabilities[]`: `validator | senior_validator | data_admin`

## State transitions

```text
Cell:        none → collecting → provisional → in_review → verified
                                        ↑            ↓ (flag)
                                        └── returned_to_review
AreaVersion: open → awaiting_reviews → merged
                ↑           ↓ (any flag)
                └─────── returned
LibraryVersion: immutable; Cell.current_version_id moves forward on merge, or back on rollback
```

## UPS changes (RFC-0002, UPS 1.2.0, additive)
- `SiteContext.local_data`: `{status, layers: [{layer, status, version_id?}], notice?}`
- `VersionStamp.data_versions`: `[{cell_key, version_id | "provisional:<collection_id>"}]`
- `ExportBundle.data_notice` (string, required when any data is provisional)
