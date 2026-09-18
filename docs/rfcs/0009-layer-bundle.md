# RFC 0009: `LayerBundle`, the normalised layers M1 hands to M2

| Field | Value |
|---|---|
| Status | Draft (follow-up to RFC-0005, owner decision 1 of 2026-09-18) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-18 |
| Target UPS version | 1.4.0 (MINOR), or with the next schema bump |
| Implementation PR | none (not implemented) |

## 1. Motivation

RFC-0005 gave `CitySample` a manifest of its layer bundle (`CitySample.layers`: format, URI,
checksum, CRS, counts, dataset ids). The bundle itself (`layers.json`, `format: pingala-layers/0.1`)
is still a private format between ingest (M1, `services/ingest/src/pingala_ingest/pipeline.py`) and
the fabric analyses (M2, `libs/analysis` `analyse_layers(bundle, …)`), and the Data Hub writes
layer data of the same kind. That is a module boundary without a UPS contract (constitution II),
and it is where the honesty flags that the analyses rely on live (`width_estimated`,
`height_estimated`, `*_source`). The owner decided (RFC-0005, Q1) that it becomes a full UPS object
in its own RFC.

## 2. Proposed change (sketch; to be completed before review)

New file `layer-bundle.schema.json`, title `LayerBundle`, mirroring `pingala-layers/0.1` as it is
written today (measured on `data/cache/library/samples/pune-kasba/layers.json`):

| Field | Today | Proposed UPS shape |
|---|---|---|
| `format` | `pingala-layers/0.1` | `const`/pattern `^pingala-layers/[0-9]+\.[0-9]+$`; bumps to `1.0` when it becomes UPS |
| `tile_key`, `bbox_wgs84`, `crs`, `tile`, `area_ha` | yes | `key` pattern as `PrecedentMatch.key`; `crs` `EPSG:\d+` (local UTM); `tile` `Polygon` |
| `streets[]` | `geometry, class, width_m, width_estimated, width_source, analysis, osm_id, name, lanes, oneway` | `LayerStreet`: `LineString`; `class` enum (OSM highway classes mapped); `width_source` enum (`tag:width`, `geometry:separate_sidewalks`, `lanes`, `class_default`, …) |
| `buildings[]` | `geometry, height_m, height_estimated, height_source, floors, use, osm_id` | `LayerBuilding`: `Polygon`/`MultiPolygon`; `floors` omitted when unknown (no `null`); `height_source` enum |
| `blocks[]` | `geometry, edge, sliver, area_m2` | `LayerBlock` |
| `open_space[]`, `land_use[]`, `trees[]`, `pois[]` | `geometry, kind, osm_id?, name?` | one `LayerFeature` shape each, `kind` free text with an OSM-tag pattern |
| `coverage` | `buildings, height_pct, height_area_pct, height_sources{}, streets, street_length_m, width_measured_length_pct` | `LayerCoverage` (shares as `UnitScore`) |
| `repairs` | integer | `repaired_geometries` (matches `LayerCounts`) |

Rules to settle in review:

- **No `null`**: unknown values are omitted (the generator has no type unions; RFC-0003 precedent).
- **Size**: bundles are 0.2–0.7 MB per 0.25 km² tile today. The object is exchanged by URI
  (`CitySample.layers.uri`, a `StorageUri`), never embedded in `CitySample`, and is not an
  `Envelope` payload unless small.
- **Provenance**: each feature keeps its source id (`osm_id` or an official-dataset id) and the
  bundle lists the `DatasetRecord` ids it was built from (same as the manifest's `dataset_ids`).
- **Checksum**: `CitySample.layers.checksum` is the sha256 of the canonical JSON of the bundle.

## 3. Semver impact

- [x] **MINOR**: a new object; `CitySample.layers` unchanged. Moving `format` to `pingala-layers/1.0`
  is a producer change.

## 4. Migration

Ingest writes the UPS bundle and validates it; `libs/analysis` validates on read. The three cached
tiles are rebuilt from the Overpass cache (no network). The Data Hub's layer outputs adopt the same
feature shapes.

## 5. Fixtures

Three valid bundles (small cut-outs of the cached tiles) and at least five invalid ones (null floors,
unknown width source, estimated flag missing, wrong CRS, geometry of the wrong type).

## 6. Consumers affected

M1 ingest and Data Hub (producers), M2 `libs/analysis` (reader), M4 knowledge (checksums only).
No UI impact.

## 7. Open questions

1. Should `land_use` and `open_space` merge into one layer with a `kind` enum?
2. Should the bundle carry per-feature `DataVersionId` (RFC-0002) for Data Hub layers?
3. GeoParquet instead of JSON for large tiles, with the JSON Schema describing the row shape?

## 8. Approval

| Role | Name | Decision | Date |
|---|---|---|---|
| Schema owner | @Prayush | pending | |
| Product owner | @Prayush | pending | |
