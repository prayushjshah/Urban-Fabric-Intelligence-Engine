# RFC 0005: `CitySample.layers`, source versions, vector origins and analysis versions

| Field | Value |
|---|---|
| Status | Draft (awaiting owner review) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-17 |
| Target UPS version | 1.3.0 (MINOR) |
| Implementation PR | none yet |

## 1. Motivation

The ingest pipeline (`services/ingest/src/pingala_ingest/pipeline.py`) writes a UPS `CitySample`,
but the information needed to reproduce or trust that sample sits in files outside UPS
(`data/cache/library/samples/<key>/`):

1. **Layers have no contract.** `data-model.md` lists `CitySample.layers`, but
   `city-sample.schema.json` has no such field. The pipeline writes `layers.json`
   (`format: pingala-layers/0.1`, local UTM; 0.23–0.72 MB for the three current tiles) and passes
   it straight to M2 (`analyse_layers(bundle, …)`). That is a module boundary with no UPS object
   (constitution II). Only `run.json` records the counts and coverage basis.
2. **Source version is missing from `DatasetRecord`.** The OSM adapter builds
   `source_version = "osm@0.1.0/osm-overpass-q1/osm_base=2026-09-17T10:03:12Z"`
   (`adapters/osm.py`). It lands in `run.json` and `index.json`, but not in the sample's
   `datasets[]`. The Data Hub stores `SourceDataset.source_version` (non-null, `String(200)`,
   `services/datahub/src/pingala_datahub/models.py`), uses it in its idempotency key
   (`collect.py` `idempotency_key`) and copies it into library-version provenance (`library.py`).
   `DatasetRecord` can't carry it. `data-model.md` defines re-runs as "keyed on tile hash + source
   versions", which can't be rebuilt from a `CitySample`.
3. **Vector origin is hidden.** Seed vectors are placeholders (`synthetic.py`,
   `vectors_provenance = "synthetic-seed"`). Analysed tiles have measured form vectors but still
   synthetic feel vectors (`analysed.py`: `feel_provenance = "synthetic-seed"`). In UPS, the only
   sign of this is a misuse of `FeelVector.version_stamp.perception_model = "synthetic-seed"`.
   `FormVector` has nothing at all. RFC-0004 needs one enum for both.
4. **Analysis versions go missing.** `form.network.orientation_entropy` is now `0.2.0`
   (`libs/analysis/src/pingala_analysis/form/network.py`, commit 7bd27c9), but `CATALOGUE_VERSION`
   is still `0.1.0` (`registry.py`). A `FormVector` stamps only `analysis_catalogue`
   (`form/vector.py`, which also hard-codes `SCHEMA_VERSION = "1.0.0"`). `MetricValue.analysis_version`
   exists, but vectors built before and after the entropy fix can't be told apart, so nobody can
   decide what needs re-indexing.

## 2. Proposed change (additive)

### 2.1 `common.schema.json`

```json
"VectorOrigin": {
  "enum": ["synthetic-seed", "analysed"],
  "description": "synthetic-seed = placeholder derived from curated tags; analysed = measured from real data"
},
"AnalysisVersions": {
  "type": "object",
  "propertyNames": { "pattern": "^[a-z]+(\\.[a-z0-9_]+)+$" },
  "additionalProperties": { "$ref": "#/$defs/SemVer" },
  "description": "Analysis id -> version actually run, e.g. {\"form.network.orientation_entropy\": \"0.2.0\"}"
}
```

`DatasetRecord`, append:

```json
"source_version": {
  "type": "string", "minLength": 1, "maxLength": 200,
  "description": "Source release, query and snapshot, e.g. osm@0.1.0/osm-overpass-q1/osm_base=2026-09-17T10:03:12Z"
}
```

`VersionStamp`, append:

```json
"analysis_versions": { "$ref": "#/$defs/AnalysisVersions" }
```

### 2.2 `city-sample.schema.json`: `CitySample.layers` (a manifest, not inline geometry)

```json
"layers": {
  "type": "object", "additionalProperties": false,
  "required": ["format", "uri", "checksum", "crs"],
  "properties": {
    "format": { "type": "string", "pattern": "^pingala-layers/[0-9]+\\.[0-9]+$" },
    "uri": { "type": "string", "minLength": 1, "description": "Library-relative or object-store URI of the layer bundle" },
    "checksum": { "type": "string", "pattern": "^sha256:[0-9a-f]{64}$" },
    "crs": { "type": "string", "pattern": "^EPSG:\\d+$" },
    "pipeline_version": { "$ref": "common.schema.json#/$defs/SemVer" },
    "counts": {
      "type": "object", "additionalProperties": false,
      "properties": {
        "streets_all": { "type": "integer", "minimum": 0 }, "streets_analysis": { "type": "integer", "minimum": 0 },
        "buildings": { "type": "integer", "minimum": 0 }, "blocks": { "type": "integer", "minimum": 0 },
        "blocks_interior": { "type": "integer", "minimum": 0 }, "open_space": { "type": "integer", "minimum": 0 },
        "land_use": { "type": "integer", "minimum": 0 }, "trees": { "type": "integer", "minimum": 0 },
        "pois": { "type": "integer", "minimum": 0 }, "repaired_geometries": { "type": "integer", "minimum": 0 }
      }
    },
    "dataset_ids": { "type": "array", "uniqueItems": true, "items": { "$ref": "common.schema.json#/$defs/Id" } }
  }
}
```

The counts match `run.json` `counts`. `dataset_ids` must refer to entries in `CitySample.datasets`
(checked by an invariant).

### 2.3 `form-vector.schema.json` and `feel-vector.schema.json`: `origin`

Append to both:

```json
"origin": { "$ref": "common.schema.json#/$defs/VectorOrigin" }
```

The origin goes on the vector, not the sample, because vectors travel on their own
(`knowledge.json`, `/blend`). New invariant: `origin == "synthetic-seed"` ⇒ `FeelVector.confidence ≤ 0.3`
(the value `synthetic.py` emits today). This invariant is optional; see §8.

## 3. Semver impact

- [x] **MINOR**: optional properties and new definitions only. 1.2.0 → 1.3.0.

## 4. Migration

- **Ingest**: `adapters/base.py` copies `FetchResult.source_version` into each `DatasetRecord`.
  `pipeline.py` fills `layers` (URI relative to `LIBRARY_DIR`, with the checksum of `layers.json`)
  and stamps `origin` and `analysis_versions`. Re-running the three cached tiles rebuilds all of
  this with no network, because the Overpass cache is keyed by query.
- **Analysis**: `form_vector()` records `analysis_versions` for every feature analysis (read from
  the registry) and uses `pingala_schema.UPS_VERSION` in place of the hard-coded `"1.0.0"`.
- **Knowledge**: the seed loader sets `origin: synthetic-seed`. `perception_model = "synthetic-seed"`
  stays for one release, then stops being used as a flag. The pgvector `vectors_provenance` column
  becomes derived data.
- **Data Hub**: `DatasetRecord`-shaped outputs include `source_version`.
- **Stored objects**: older vectors without `origin` are treated as `synthetic-seed` when their
  `perception_model` says so, and `analysed` otherwise. Vectors without `analysis_versions` count as
  "unknown", so a re-index is recommended (it takes seconds for three tiles).
- Rollback: the fields are optional.

## 5. Fixtures and generated bindings

- Valid fixtures: a `CitySample` with `layers` and `source_version` on every dataset; a `FormVector`
  with `origin: analysed` and `analysis_versions`; a `FeelVector` with `origin: synthetic-seed`.
- Invalid fixtures: a `layers` without `checksum`, a bad `format`, a `source_version` longer than
  200, an `analysis_versions` value that isn't SemVer, an unknown `origin`, and a `dataset_ids`
  entry not in `datasets` (invariant).
- **Pydantic / TypeScript**: optional fields. `AnalysisVersions` becomes `dict[str, str]` /
  `Record<string, string>`.
- **Protobuf**: `layers` and `counts` become typed messages. `AnalysisVersions` (no `properties`)
  becomes `google.protobuf.Struct`. Every new property must be **appended last** in its
  `properties` object, because `generate.py` numbers fields by position.

## 6. Consumers affected

| Consumer | Impact |
|---|---|
| M1 ingest, Data Hub | Producers of `source_version`, `layers`, `origin` |
| M2 fabric / `libs/analysis` | Stamps `analysis_versions`; still reads the layer bundle by URI |
| M4 knowledge | Reads `origin`; basis for RFC-0004 `vector_origins` |
| M8 gateway / `apps/web` | Can show "feel estimated" (one click) and data release in the licence panel |
| Exports | Attribution lines can cite the source snapshot |

## 7. Alternatives considered

1. **Put the full layer geometry inline in `CitySample`.** It is up to 0.7 MB per tile today and
   grows with larger tiles, so every sample read would carry geometry. Deferred to a separate
   `LayerBundle` schema (Q1).
2. **Rely only on bumping `CATALOGUE_VERSION` for every analysis change.** This needs no schema
   change and should happen anyway. It cannot describe libraries with mixed versions, or which
   single feature changed, and that decides which vectors need re-indexing.
3. **Put `vector_origins` on `CitySample`** in place of the vectors. That duplicates the value and
   lets the two disagree.
4. **Make `source_version` required.** That is a MAJOR change. It can be enforced with producer
   tests now and made required in 2.0.

## 8. Open questions for the owner

1. Should the layer bundle itself (`pingala-layers/0.1`: streets with `width_source`, buildings with
   `height_source`, blocks with `edge`/`sliver`) become a full UPS `LayerBundle` in a follow-up RFC,
   so the M1→M2 boundary is fully contract-first?
2. `DatasetRecord.storage_uri` currently holds absolute local paths that include the Windows user
   name (`file:///C:/Users/…`). Should UPS require library-relative or object-store URIs?
3. Should `VectorOrigin` reserve `perceived` now (M3 output), or add it when M3 ships (a later MINOR)?
4. Should `analysis_versions` replace `analysis_catalogue` eventually, or live alongside it?
5. Is the `confidence ≤ 0.3` invariant for synthetic feel wanted, or too tied to the current generator?

## 9. Approval

| Role | Name | Decision | Date |
|---|---|---|---|
| Schema owner | @Prayush | pending | |
| Product owner | @Prayush | pending | |
