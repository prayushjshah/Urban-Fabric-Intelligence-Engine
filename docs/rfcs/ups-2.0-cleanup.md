# UPS 2.0 cleanup list

Breaking changes the owner has approved in principle but deferred to the next MAJOR version of the
Urban Parameter Schema (constitution II: MAJOR needs a migration and a one-release dual-read window).
Each item names the RFC and decision that put it here. Nothing on this list is implemented in 1.x.

| # | Change | Why it is breaking | Source |
|---|---|---|---|
| 1 | `FeelVector.scores` → `$ref: common.schema.json#/$defs/FeelScores` | Renames the generated inline class/message (`FeelVectorScores` in proto) | RFC-0004, decision 3 |
| 2 | `FabricFingerprint.headline_metrics[]` → `$ref: precedent.schema.json#/$defs/HeadlineMetric` | Renames the generated item class/message; `HeadlineMetric` also adds optional `confidence` and `minLength` on `analysis_id`/`label` | RFC-0004, decision 3 |
| 3 | One shared `Region` enum for `CitySample.region` and `PrecedentMatch.region` (today a plain string) | Renames the generated enum; tightens `PrecedentMatch.region` | RFC-0004, decision 3 |
| 4 | Remove `VersionStamp.analysis_catalogue` (superseded by `analysis_versions`) | Removes a field | RFC-0005, decision 4 |
| 5 | `Provenance.code_ref` → `$ref: common.schema.json#/$defs/CodeRef` | Renames the generated class/message (`ProvenanceCodeRef`); the shape is already identical since 1.3.0 | RFC-0006, decision 3 |
| 6 | `HardConstraint.kind` / `.unit` → `$ref` `ConstraintKind` / `ConstraintUnit` | Renames generated enums (values unchanged) | RFC-0006 (follows from 5) |
| 7 | Consider making `DatasetRecord.source_version` required | New required field | RFC-0005, alternative 4 |

Notes for the 2.0 RFC:

- Generated Python class names already shifted in 1.3.0 for two inline classes
  (`FabricFingerprint.headline_metrics` item → `HeadlineMetric1`, `Provenance.code_ref` →
  `CodeRef1`) because datamodel-code-generator gives explicit definitions priority. No code imports
  `pingala_schema.models`; items 2 and 5 remove the duplicates.
- Remove `perception_model = "synthetic-seed"` as a flag once every producer writes
  `FeelVector.origin` (RFC-0005 migration; a behaviour change, not a schema change).
