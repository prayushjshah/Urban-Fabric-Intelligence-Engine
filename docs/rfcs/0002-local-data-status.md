# RFC 0002: Local data status, pinned data versions and the provisional-data notice

| Field | Value |
|---|---|
| Status | Implemented |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-17 |
| Target UPS version | 1.2.0 |
| Feature | `specs/002-city-data-validation` (FR-020..FR-025, SC-002) |

## 1. Motivation

Feature 002 lets a designer place a site in any city. Local data (streets, buildings, land use) is
collected on the spot by the Data Hub and stays **provisional** until professional validators have
reviewed it. Three things must be expressible in the Urban Parameter Schema:

1. A site must say what local data it is built on and whether that data has been checked
   (`SiteContext`), so the web app can show one status chip and the kernel can pin versions.
2. A design must record exactly which data versions it used (`VersionStamp`), so data changes never
   alter an existing design (FR-024, Constitution IV).
3. Every export made on provisional data must carry a plain notice (FR-022, SC-002), and the schema
   must make a bundle without that notice invalid.

## 2. Proposed change (all additive)

### 2.1 `SiteContext.local_data` (optional)

```json
"local_data": {
  "status": "collecting | provisional | verified | returned_to_review | unavailable",
  "layers": [{ "layer": "streets", "status": "collecting | provisional | verified | returned_to_review | missing", "version_id": "01J..." }],
  "cells": [{ "cell_key": "g5:3999:14758", "version_id": "01J... | provisional:<collection_id>" }],
  "collection_id": "01J...",
  "notice": "Based on provisional local data: not yet checked by a professional."
}
```

- `status` is the weakest status of the cells the site and its surroundings touch.
- `layers[].version_id` is present when the layer comes from a merged library version (or the
  provisional marker `provisional:<collection_id>`).
- `cells` and `collection_id` are optional additions to the shape in `data-model.md`: without the
  cell keys the kernel could not fill `VersionStamp.data_versions`, which is keyed by cell.
- `unavailable` means the Data Hub could not be reached or has no data for the place; the designer
  keeps designing with their own inputs and `notice` says so plainly. It is not in the designer
  status list of the spec (Collecting / Provisional / Verified / Returned to review) because it is
  not a data state but the absence of one; the web app shows it as "Local data unavailable".
- `notice` is required when `status` is anything other than `verified` (JSON Schema `if/then`).

### 2.2 `VersionStamp.data_versions` (optional)

```json
"data_versions": [{ "cell_key": "g5:3999:14758", "version_id": "01J... | provisional:01J..." }]
```

`cell_key` pattern `^g5:-?[0-9]+:-?[0-9]+$`; `version_id` is a ULID or `provisional:<ULID>`.

### 2.3 `ExportBundle.provisional_data` + `ExportBundle.data_notice` (optional)

```json
"provisional_data": true,
"data_notice": "Based on provisional local data (not yet checked by a professional): ..."
```

`provisional_data` is `const: true` (present only when the data is provisional) and `data_notice` is
**required whenever `provisional_data` is present** (JSON Schema `dependentRequired`). An `if/then`
under `allOf` was tried first but made the generated TypeScript type lose its properties, so the
root keeps the single existing `if/then` (`compliant: false` → `violation_label`). JSON Schema
cannot inspect the variant, so a semantic invariant closes the loop:
`pingala_schema.invariants.check_export_data_notice` fails when the variant's
`version_stamp.data_versions` contains any `provisional:` entry and the
bundle does not set `provisional_data: true` with a `data_notice`. The export writer also writes the
notice into every file (GeoJSON top-level `properties.data_notice`, a first line in text formats and
placeholder files).

## 3. Semver impact

- [x] MINOR — new optional properties only; every 1.1.0 document stays valid. 1.1.0 → 1.2.0.

## 4. Migration

None. Consumers ignore unknown optional fields. Producers:

- M6 site processor fills `local_data` when a Data Hub is configured (`DATAHUB_URL`).
- M7 kernel copies `local_data.cells` into `version_stamp.data_versions` and appends a
  provisional note to rule provenance notes.
- M8 gateway exports set `provisional_data` / `data_notice`.

## 5. Fixtures and tests

- `fixtures/SiteContext/valid/with-provisional-local-data.json`,
  `fixtures/SiteContext/invalid/provisional-local-data-without-notice.json`.
- `fixtures/ExportBundle/valid/provisional-data.json`,
  `fixtures/ExportBundle/invalid/provisional-data-without-notice.json`.
- `fixtures/DesignVariant/valid/` unchanged; `test_invariants.py` covers
  `check_export_data_notice`; `test_versioning.py` asserts 1.2.0.

## 6. Consumers affected

M6 site (producer), M7 kernel/generator (pins versions), M8 gateway exports and guideline book,
web app (status chip, export line), Data Hub (source of statuses and version ids).
