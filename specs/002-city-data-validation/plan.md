# Implementation Plan: On-demand City Data with Professional Validation

**Branch**: `002-city-data-validation` | **Date**: 2026-09-17 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/002-city-data-validation/spec.md`

## Summary

A **Data Hub** service turns the feature-001 ingestion code into a continuous, prioritised, resumable
pipeline over a fixed geographic cell grid. It has two lanes: **on-demand** (a designer's site plus a
context band) and **background** (prioritised queue).

- **Staged delivery:** fast layers (OSM + Overture) arrive in under 2 minutes; heavy layers (extra
  footprints, heights, terrain, Sentinel-2 greenery, climate, population, Mapillary measurements, official
  land rates, DP zones) arrive later.
- **Raw data stays immutable.** Automatic quality checks raise explainable flags.
- **Validators** work in a role-gated validation window, layer by layer, recording corrections as
  overlays. Corrections double as training examples.
- **Merging** needs approvals from at least `required_reviews` distinct validators (default 2, max 5
  reviewers). It writes immutable library versions per cell; rollback moves a pointer.
- **Designers** see only a data status chip and one-time notices. Projects, variants and exports pin data
  versions and carry the provisional notice.

## Technical Context

**Language/Version**: Python 3.12 (Data Hub, workers); TypeScript 5 (web)

**Primary Dependencies**: FastAPI, SQLAlchemy 2 + Alembic, Shapely 2/pyproj, DuckDB (Overture GeoParquet
bbox reads), rasterio (GHSL, DEM, Sentinel-2 COGs), pystac-client (open STAC), httpx; existing
`pingala_ingest` adapters/normaliser, `pingala_analysis`, `pingala_knowledge`; web: MapLibre GL, React
Query

**Storage**: PostgreSQL/PostGIS (prod), SQLite + JSON snapshots (dev); object storage for raw datasets
(`D:` volume in dev, ~900 GB free)

**Testing**: pytest (recorded source fixtures, no network by default; live tests behind
`PINGALA_NETWORK_TESTS=1`), contract tests for Data Hub routes, Playwright + axe for UI, property tests
for idempotency and review rules

**Target Platform**: Linux containers (prod); Windows dev host (preview via `pingala preview`)

**Project Type**: Internal service + web UI extension + gateway extension

**Performance Goals**: fast layers ≤ 2 min for 95% of on-demand requests (SC-001); on-demand never waits
> 30 s behind background work (SC-008); ≥ 50 background areas/day within source limits; rollback < 1 min

**Constraints**: open sources only; internal use only (no bulk export route); no personal data from
imagery; no external AI; polite rate limits per source; audit every action

**Scale/Scope**: thousands of cells per city; review queue of hundreds of areas; up to 5 reviewers per
area; ≥ 500 corrections for the first estimator retrain

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| # | Principle | How this plan complies | Status |
|---|---|---|---|
| I | Clutter-free | Designers get one status chip plus one-time notices; the validation window has its own disclosure contract with budgets and tests ([ui-validation.md](./contracts/ui-validation.md)) | PASS |
| II | Contract-first | RFC-0002 (additive, UPS 1.2.0) for `SiteContext.local_data`, `VersionStamp.data_versions`, `ExportBundle.data_notice`; Data Hub contract ([datahub-api.md](./contracts/datahub-api.md)) with a stand-in and contract tests | PASS (RFC required before implementation) |
| III | Traceable | Every value keeps source dataset and corrections; library versions record reviewers; append-only audit | PASS |
| IV | Deterministic kernel | Kernel reads pinned data versions; same versions and seed give the same design | PASS |
| V | Hard constraints win | Corrections to road width and zone flow into code-pack inputs; designers are notified of changed limits and refresh explicitly | PASS |
| VI | Designer in control | Existing designs never change; refresh is the designer's choice | PASS |
| VII | Gate-driven quality | SC-001..SC-010 measured by automated tests or benchmarks; SC-009 tracked after 500 corrections | PASS |
| VIII | Responsible data | Open sources only, licence register check before enabling a source, derived-only imagery, internal-only access, no external AI | PASS |

**Post-design re-check**: PASS. Only new risk: open imagery is too coarse for building-level review in
India (documented in research D3; mitigated by street photos, footprint overlays and validator expertise).

## Project Structure

### Documentation (this feature)

```text
specs/002-city-data-validation/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── datahub-api.md
│   └── ui-validation.md
├── checklists/requirements.md
└── tasks.md                # /speckit-tasks
```

### Source Code (repository root)

```text
services/datahub/                         # NEW: Data Hub service
├── src/pingala_datahub/
│   ├── cells.py                          # grid keys, bbox→cells, context band
│   ├── models.py, migrations/            # SQLAlchemy models (data-model.md)
│   ├── queue.py                          # lanes, priorities, idempotency, resume
│   ├── stages/                           # fast: osm, overture; heavy: footprints_ms, footprints_google,
│   │                                     # ghsl_height, dem, sentinel2_green, climate, population,
│   │                                     # mapillary_measures, igr_rates, dp_zones
│   ├── quality/                          # deterministic flag rules per layer
│   ├── review.py                         # leases, actions, reviews, merge rules (2..5)
│   ├── library.py                        # resolved layers, immutable versions, rollback
│   ├── notices.py                        # designer notices on status/version change
│   ├── training.py                       # correction → training examples
│   ├── audit.py
│   ├── app.py, mock.py                   # real service + stand-in
│   └── cli.py hooks                      # pingala data queue/run/status
└── tests/{contract,unit,integration,live}

services/ingest/          # reuse adapters/normaliser; add Overture + future source adapters
services/site/            # coverage lookup, on-demand trigger, SiteContext.local_data
services/gateway/         # capabilities (validator, senior_validator, data_admin), routes, events, notices
libs/kernel/              # pin data versions in VersionStamp; provisional note in rules
services/gateway/exports + book   # provisional notice in every export (FR-022)
packages/schema/          # RFC-0002 → UPS 1.2.0
apps/web/src/
├── steps/describe/LocalDataStatus.tsx    # chip + one-click details
├── features/notices/                     # one-time data notices
└── validate/                             # queue, area review (map, layer stepper, evidence)
```

**Structure Decision**: A new `services/datahub` owns areas, staging, review, versions and audit. Existing
services gain thin integrations. The web app hosts the validation window under a role-gated route, so
there is one design system and one auth.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| New service (Data Hub) beyond the 8 modules | Review state, versions, leases and audit have different load and persistence than M1 ingestion | Folding into `services/ingest` would mix a long-running human workflow with stateless collection workers |
| Per-cell immutable versions + correction overlays | Needed for one-step rollback, exact audit and clean training data | In-place edits cannot satisfy FR-041/042/037 |
