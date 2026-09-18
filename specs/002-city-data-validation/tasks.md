---

description: "Task list for 002: On-demand City Data with Professional Validation"
---

# Tasks: On-demand City Data with Professional Validation

**Input**: Design documents from `/specs/002-city-data-validation/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/datahub-api.md, contracts/ui-validation.md, quickstart.md

**Tests**: INCLUDED. Constitution VII requires contract tests before implementation; network is never used in default tests (recorded fixtures; live tests behind `PINGALA_NETWORK_TESTS=1`).

**Organization**: By user story (spec.md): US1 on-demand + provisional (P1), US2 validation window (P1), US3 designer notices (P2), US4 background queue (P2), US6 reviews/audit/versions/rollback (P2), US5 heavy layers (P3).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: parallelizable (different files, no incomplete dependencies)
- **[Story]**: US1–US6

---

## Phase 1: Setup

- [X] T001 Create `services/datahub` package (`pyproject.toml`, `src/pingala_datahub/__init__.py`, `tests/{contract,unit,integration,live}`) and add it to the root uv workspace in `pyproject.toml`
- [X] T002 [P] Add dependencies to `services/datahub/pyproject.toml`: pingala-schema, pingala-common, pingala-ingest, pingala-analysis, pingala-knowledge, fastapi, sqlalchemy>=2, alembic, shapely, pyproj, duckdb, rasterio, pystac-client, httpx
- [X] T003 [P] Add Data Hub settings (`DATAHUB_URL`, `DATA_ROOT` default `D:/pingala-data` when present else `data/`, `CONTEXT_BAND_M=300`, `REQUIRED_REVIEWS=2`, per-source rate limits, `MAPILLARY_TOKEN`) to `libs/common/src/pingala_common/config.py` and `.env.example`
- [X] T004 [P] Add `datahub` to gateway module registry (mock + inprocess) in `services/gateway/src/pingala_gateway/modules.py` and `libs/common/src/pingala_common/config.py` `MODULES`

---

## Phase 2: Foundational (blocking)

- [X] T005 Write RFC-0002 in `docs/rfcs/0002-local-data-status.md`: add `SiteContext.local_data {status, layers[{layer,status,version_id?}], notice?}`, `VersionStamp.data_versions [{cell_key, version_id|"provisional:<collection_id>"}]`, `ExportBundle.data_notice` (string, required when any data provisional); UPS 1.1.0 → 1.2.0 (MINOR, additive)
- [X] T006 Implement RFC-0002 in `packages/schema/jsonschema/{site-context,common,export-bundle}.schema.json`, bump `UPS_VERSION` to 1.2.0 in `packages/schema/python/pingala_schema/envelope.py`, add fixtures in `packages/schema/fixtures/`, regenerate bindings via `packages/schema/scripts/generate.py`, update `packages/schema/tests`
- [X] T007 [P] Contract tests for Data Hub routes in `contracts/datahub-api.md` (coverage, collections, queue, review, library rollback, settings) against mock and real in `services/datahub/tests/contract/test_contract.py` _(all routes of the contract, incl. queue, review, rollback, settings and data-status, run against mock and real; no xfails left)_
- [X] T008 [P] Data Hub stand-in returning valid shapes in `services/datahub/src/pingala_datahub/mock.py`
- [X] T009 Grid cells: keys `g5:<lat_idx>:<lon_idx>` at 0.005°, `bbox_to_cells`, `cell_bbox`, `context_band(site, band_m)` with unit tests in `services/datahub/src/pingala_datahub/cells.py` and `tests/unit/test_cells.py`
- [X] T010 SQLAlchemy models + Alembic migration for Cell, Area, CollectionRequest, SourceDataset, Item, QualityFlag, AreaVersion (`required_reviews` 2–5, `max_reviewers` = 5), ValidationAction, Review (unique area_version_id+reviewer_id; ordinal ≤ 5), LibraryVersion (immutable), TrainingExample, AuditEntry (append-only), DataNotice, OrgDataSettings in `services/datahub/src/pingala_datahub/models.py` and `migrations/`
- [X] T011 [P] Append-only audit writer (actor, time, entity, action, before, after, reason; no update/delete paths) in `services/datahub/src/pingala_datahub/audit.py` with tests
- [X] T012 [P] Gateway org capabilities `validator`, `senior_validator`, `data_admin` (model, migration, dev-token claims, `require_capability`) in `services/gateway/src/pingala_gateway/{db,auth}/`
- [X] T013 [P] Policy guards: source must have a licence register entry to be enabled; paused sources skipped with logged reason; no bulk library export route; tests in `services/datahub/tests/unit/test_policy_guards.py`
- [X] T014 Data Hub app skeleton (`create_app`, health, actor context, Problem errors) in `services/datahub/src/pingala_datahub/app.py`

**Checkpoint**: schema 1.2.0, models, cells, audit, capabilities, contract tests red → ready for stories.

---

## Phase 3: User Story 1 - Design anywhere with on-the-spot local data (P1) 🎯 MVP

**Goal**: A site in an uncovered area triggers collection; fast layers within 2 minutes; designer designs on provisional data and is always informed.

**Independent Test**: quickstart V1.

### Tests
- [X] T015 [P] [US1] Integration test on-demand flow with recorded OSM + Overture fixtures (bbox → cells → fast stages → provisional → resolved layers) in `services/datahub/tests/integration/test_on_demand.py`
- [X] T016 [P] [US1] Idempotency test: same cells + source versions twice ⇒ no new SourceDataset rows in `services/datahub/tests/unit/test_idempotency.py`
- [X] T017 [P] [US1] Export/book notice test: provisional data ⇒ `ExportBundle.data_notice` present and text in every file in `services/gateway/tests/integration/test_provisional_notice.py`

### Implementation
- [X] T018 [US1] Queue with lanes `on_demand` (always first) and `background`, priorities, resumable stages, idempotency key hash(cells, layer, source_id, source_version) in `services/datahub/src/pingala_datahub/queue.py` _(Dev/preview executor is LocalJobRunner lane workers; Temporal activity wiring and per-source token-bucket limiters/backoff beyond the Overpass client belong to T051)_
- [X] T019 [P] [US1] Fast stage: OSM (reuse `pingala_ingest.adapters.osm` + `normalise`) writing SourceDataset + Items per cell in `services/datahub/src/pingala_datahub/stages/osm.py`
- [X] T020 [P] [US1] Fast stage: Overture buildings via DuckDB bbox read of public GeoParquet, dedupe against OSM footprints, licence record per Overture theme in `services/datahub/src/pingala_datahub/stages/overture.py`
- [X] T021 [US1] Quality checks v1 (estimated, missing, conflict, outlier, sparse; plain messages + evidence) in `services/datahub/src/pingala_datahub/quality/{streets,buildings,land_use}.py`
- [X] T022 [US1] Resolved layers (raw + corrections; provisional when no merged version) and `GET /cells/{key}/resolved` in `services/datahub/src/pingala_datahub/library.py`
- [X] T023 [US1] Routes `GET /coverage`, `POST /collections`, `GET /collections/{id}` with plain stage labels in `services/datahub/src/pingala_datahub/app.py`
- [X] T024 [US1] Site service: on confirm, call coverage; if missing trigger collection; fill `SiteContext.local_data`; use resolved streets for adjacent roads/road width in `services/site/src/pingala_site/{context,app}.py`
- [X] T025 [US1] Kernel/generator: copy data versions into `VersionStamp.data_versions`; add provisional note to guideline rule provenance in `libs/kernel/src/pingala_kernel/__init__.py` and `rules.py`
- [X] T026 [US1] Exports and guideline book: `data_notice` in bundle and in every file (GeoJSON properties, file headers, book cover) in `services/gateway/src/pingala_gateway/exports.py`
- [X] T027 [US1] Web: `LocalDataStatus` chip (Collecting/Provisional/Verified/Returned) + one-click layer details in `apps/web/src/steps/describe/LocalDataStatus.tsx`; provisional label in Review/Refine/Export per `contracts/ui-validation.md` §A
- [X] T028 [US1] Web live + mock API: `data-status`, collection progress polling in `apps/web/src/api/{live,mock,types}.ts`; budget + a11y tests updated in `apps/web/tests/e2e/`

**Checkpoint**: a new city is designable within ~2 minutes with honest provisional labelling.

---

## Phase 4: User Story 2 - Validators review and approve (P1)

**Goal**: Role-gated validation window; layer-by-layer accept/correct/reject; approval sends to second review.

**Independent Test**: quickstart V2 (first review part).

### Tests
- [X] T029 [P] [US2] Review rules unit tests: leases (one holder per layer, 15-min expiry), actions require lease, approve only when all layers reviewed, corrections create TrainingExample in `services/datahub/tests/unit/test_review_rules.py`
- [X] T030 [P] [US2] Access tests: non-validators get 404-style Problem and no queue data in `services/datahub/tests/unit/test_access.py` and `services/gateway/tests/integration/test_validator_access.py` _(Data Hub side in `services/datahub/tests/unit/test_access.py`)_

### Implementation
- [X] T031 [US2] Review queue ordering (projects waiting, then age) with summaries in `services/datahub/src/pingala_datahub/review.py`
- [X] T032 [US2] Claims/leases, items listing flagged-first with evidence, actions (accept/correct/reject with before/after + reason), layer complete in `services/datahub/src/pingala_datahub/review.py` _(items are grouped per source feature across cells and paged (`limit` ≤ 2000); only warn/high flags block "Mark layer reviewed"; code pack and area type are two area-level items suggested from the site service's coarse outlines)_
- [X] T033 [P] [US2] Training examples from corrections (task, features, label, previous_estimate) in `services/datahub/src/pingala_datahub/training.py`
- [X] T034 [US2] Review routes per `contracts/datahub-api.md` in `services/datahub/src/pingala_datahub/app.py`; gateway pass-through under `/v1/validate/*` with capability checks in `services/gateway/src/pingala_gateway/routes/validate.py`
- [X] T035 [P] [US2] Vector tiles / GeoJSON for review map from resolved layers; Sentinel-2 true-colour overlay render (open STAC) in `services/datahub/src/pingala_datahub/tiles.py` _(GeoJSON per layer and an imagery descriptor; Sentinel-2 true-colour renders are served when cached as `raw/sentinel2/<cell>/truecolour-*.png`, otherwise `url: null` with a plain reason: the greenery stage keeps derived measurements only, so no render exists yet)_
- [X] T036 [US2] Web `/validate` queue screen (budget 5 + chrome, primary "Start review") in `apps/web/src/validate/QueuePage.tsx`
- [X] T037 [US2] Web area review screen: MapLibre map, layer stepper, flagged list, item card, Accept/Correct/Reject, Accept all unflagged, evidence one click, keyboard A/C/R/J/K in `apps/web/src/validate/AreaReview.tsx`
- [X] T038 [US2] Budget, primary-action and axe tests for `/validate` in `apps/web/tests/e2e/validate.spec.ts`

---

## Phase 5: User Story 6 - Second reviews, audit, versions, rollback (P2)

**Goal**: Merge only after required distinct approvals (default 2, 2–5), max 5 reviewers, flags return to review; immutable versions; one-step rollback.

**Independent Test**: quickstart V2 (second review), V3, V5.

### Tests
- [X] T039 [P] [US6] Property tests: merge iff distinct approvals ≥ required_reviews; same reviewer never counts twice; 6th reviewer refused; any flag ⇒ `returned` in `services/datahub/tests/unit/test_review_quorum.py`
- [X] T040 [P] [US6] Rollback test: pointer moves in one call < 1 min, audited, notices emitted; later versions kept in `services/datahub/tests/integration/test_rollback.py`

### Implementation
- [X] T041 [US6] Reviews: `POST /reviews` outcomes approved|flagged, quorum evaluation, merge trigger, `max_reviewers` = 5 in `services/datahub/src/pingala_datahub/review.py` _(a flag returns the version and opens a new round, number + 1, keeping item decisions)_
- [X] T042 [US6] Merge: immutable LibraryVersion per cell (resolved snapshot + provenance incl. reviewers), current pointer update, analysed-library refresh for precedents in `services/datahub/src/pingala_datahub/library.py` _(snapshot file names carry the version id; precedent refresh wired 2026-09-18: `pingala_datahub.precedents` rebuilds the analysed precedent sample of every background area touching the merged cells from its library versions (official heights, validator corrections), reverts or removes it on rollback; backfill with `pingala library build [--include-provisional]`)_
- [X] T043 [US6] Rollback route (senior_validator) and history route in `services/datahub/src/pingala_datahub/app.py` _(rollback also accepts `provisional`; `GET /library/cells/{key}/versions` added)_
- [X] T044 [P] [US6] Settings route (data_admin): `required_reviews` 2..5 (audited, applies to unmerged area versions) in `services/datahub/src/pingala_datahub/app.py`
- [X] T045 [US6] Web: second-review mode ("Confirm" / "Flag a problem"), reviews n/required indicator, "review panel is full" state, history drawer, admin settings (one click from avatar menu) in `apps/web/src/validate/` _(settings drawer covers required reviews 2–5; source switches and queue priorities wait for T052 routes)_

---

## Phase 6: User Story 3 - Designer notices and refresh (P2)

**Goal**: One-time plain notices on status/version change; refresh re-evaluates constraints; old designs unchanged.

**Independent Test**: quickstart V4.

- [X] T046 [P] [US3] Test: merge with corrected road width ⇒ one DataNotice listing change and new FSI limit; existing variant data_versions unchanged in `services/datahub/tests/integration/test_notices.py`
- [X] T047 [US3] Notice generation (verified, verified_with_changes, returned_to_review, rolled_back) with site-relevant diffs (road width, zone, limits) in `services/datahub/src/pingala_datahub/notices.py`
- [X] T048 [US3] Gateway: `GET /v1/projects/{id}/data-status`, `POST .../data-notices/{id}/seen`, `POST /v1/sites/{id}/refresh-local-data`, events `local_data.*` in `services/gateway/src/pingala_gateway/routes/design.py` _(Data Hub routes `GET /projects/{id}/data-status`, `POST /projects/{id}/notices/{id}/seen`, `POST /sites/{id}/refresh-local-data`, `POST /usage`; gateway `local_data.*` events are emitted on the project stream in `routes/projects.py` via `routes/local_data.py`; the site service passes the project's organisation through)_
- [X] T049 [US3] Web one-time notice with primary "Refresh with verified data", quiet "Later", "What changed" one click in `apps/web/src/features/notices/DataNotice.tsx`

---

## Phase 7: User Story 4 - Continuous background collection (P2)

**Goal**: Prioritised, resumable queue with quotas; on-demand always first.

**Independent Test**: quickstart V6.

- [X] T050 [P] [US4] Test: 20 queued areas, interrupt + resume ⇒ each collected once; on-demand request starts within 30 s in `services/datahub/tests/integration/test_background_queue.py`
- [X] T051 [US4] Worker loop with lane preemption, per-source rate limiters and backoff, pause/resume in `services/datahub/src/pingala_datahub/worker.py` _(one worker process per database: a second process started while another runs would take over its running work)_
- [X] T052 [US4] Queue routes + regional quota coverage in `services/datahub/src/pingala_datahub/app.py` _(plus `PATCH /queue/lanes/{lane}`)_
- [X] T053 [US4] CLI `pingala data queue add|list|pause`, `pingala data run --lane`, `pingala data status` in `libs/common/src/pingala_common/cli.py` _(also `pingala data queue seed [--limit N]`)_
- [X] T054 [US4] Seed priority queue file (Mumbai wards, Pune peths, Ahmedabad pols, 31 precedent cities by region) in `services/datahub/queue/priority-areas.yaml`

---

## Phase 8: User Story 5 - Progressive heavy layers (P3)

**Goal**: Heavy layers added independently with licence records; missing layers stated.

**Independent Test**: quickstart V7.

- [X] T055 [P] [US5] Stage tests with recorded fixtures for each heavy stage in `services/datahub/tests/unit/test_heavy_stages.py`
- [X] T056 [P] [US5] Microsoft Global ML Building Footprints stage (quadkey tiles) in `services/datahub/src/pingala_datahub/stages/footprints_ms.py`
- [X] T057 [P] [US5] Google Open Buildings v3 stage (S2 cell files, confidence threshold) in `services/datahub/src/pingala_datahub/stages/footprints_google.py`
- [X] T058 [P] [US5] GHSL built-height stage (COG window read) feeding height estimates in `services/datahub/src/pingala_datahub/stages/ghsl_height.py`
- [X] T059 [P] [US5] Copernicus DEM GLO-30 stage (slope, elevation) in `services/datahub/src/pingala_datahub/stages/dem.py`
- [X] T060 [P] [US5] Sentinel-2 L2A stage via open STAC (NDVI, green cover, impervious proxy) in `services/datahub/src/pingala_datahub/stages/sentinel2_green.py`
- [X] T061 [P] [US5] Climate stage (Climate.OneBuilding EPW nearest station; Open-Meteo historical wind) in `services/datahub/src/pingala_datahub/stages/climate.py`
- [X] T062 [P] [US5] Population stage (WorldPop / GHSL-POP window read) in `services/datahub/src/pingala_datahub/stages/population.py` — GHS-POP range read is the default; WorldPop reads an operator-placed mirror file only (server ignores range requests, national file 742 MB)
- [X] T063 [P] [US5] Mapillary measurements stage (official API; derived-only; no image or personal data stored) in `services/datahub/src/pingala_datahub/stages/mapillary_measures.py` — coverage measurements only; unit-tested with recorded fixtures, live run pending a `MAPILLARY_TOKEN`
- [X] T064 [US5] Heavy-layer quality flags (height disagreement ≥ 3 floors OSM vs GHSL/Google) and analyses refresh in `services/datahub/src/pingala_datahub/quality/heights.py` _(flags raised when Overture / Microsoft / GHSL heights are stored; analyses refresh: precedent samples are re-analysed on merge / rollback and by `pingala library build`, which matches official measured heights onto footprints)_
- [X] T065 [P] [US5] Registries: IGR ready-reckoner rates import (official document; VERIFY terms) and DP zone layer import + validator digitisation hooks in `services/datahub/src/pingala_datahub/stages/{igr_rates,dp_zones}.py` — backend import + `save_digitised_feature` hook; validation-window UI wiring not included

---

## Phase 9: Polish & Cross-Cutting

- [X] T066 [P] Update `docs/data-sources.md` with every new source, licence, terms, attribution, access mode
- [ ] T067 [P] Update `specs/001-urban-fabric-engine/contracts/module-interfaces.md` and `public-api.openapi.yaml` with Data Hub and gateway additions
- [ ] T068 Estimator retrain job skeleton (height, street width) from TrainingExample; report correction-rate trend for SC-009 in `services/datahub/src/pingala_datahub/training.py`
- [ ] T069 Performance check SC-001 (fast layers ≤ 2 min p95 on 20 recorded + 5 live sites) and SC-008 in `services/datahub/tests/live/test_performance.py`
- [ ] T070 Run quickstart V1–V9 and record results in `specs/002-city-data-validation/quickstart.md`
- [ ] T071 Update `STATUS.md` with feature 002 progress
- [X] T072 Isolate raster (rasterio/GDAL) tests from Shapely/GEOS tests in separate processes (Windows native crash when both DLL sets load in one pytest run); add a runner that runs suites per package _(done: `scripts/test_all.py`; documented in CLAUDE.md)_

---

## Dependencies & Execution Order

- Setup (T001–T004) → Foundational (T005–T014) → stories.
- **US1** (T015–T028) first: provides collection, quality flags and resolved layers used by everyone.
- **US2** (T029–T038) depends on US1 data (items + flags).
- **US6** (T039–T045) depends on US2 review actions.
- **US3** (T046–T049) depends on US6 merge/rollback events.
- **US4** (T050–T054) depends on US1 queue; can run in parallel with US2/US6.
- **US5** (T055–T065) depends on US1 stages framework; all heavy stages parallel with each other and with US2–US4.

### Parallel Opportunities
- Foundational: T007, T008, T011, T012, T013 in parallel after T010 starts.
- US1: T019 + T020 (fast stages), T015–T017 tests in parallel.
- US5: T056–T063 all parallel (independent stage files).
- Across stories after US1: US2 (web + review), US4 (worker/CLI), US5 (heavy stages) run as three parallel streams.

## Parallel Example: User Story 5

```bash
Task: "Microsoft footprints stage in services/datahub/src/pingala_datahub/stages/footprints_ms.py"
Task: "GHSL built-height stage in services/datahub/src/pingala_datahub/stages/ghsl_height.py"
Task: "Sentinel-2 green stage in services/datahub/src/pingala_datahub/stages/sentinel2_green.py"
Task: "Climate stage in services/datahub/src/pingala_datahub/stages/climate.py"
```

## Implementation Strategy

1. **MVP**: Setup + Foundational + US1 → any city designable with honest provisional labels.
2. **Trust**: US2 + US6 → professional validation with mandatory second review and rollback.
3. **Loop closed**: US3 → designers learn about verified changes.
4. **Always-on data**: US4 background queue runs continuously; US5 heavy layers fill in progressively.
5. Polish, docs, performance, STATUS update.
