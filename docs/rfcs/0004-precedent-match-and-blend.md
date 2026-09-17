# RFC 0004: `PrecedentMatch` and `BlendResult`

| Field | Value |
|---|---|
| Status | Draft (awaiting owner review) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-17 |
| Target UPS version | 1.3.0 (MINOR) |
| Depends on | RFC-0005 (`VectorOrigin`) |
| Implementation PR | none yet |

## 1. Motivation

M4's `/search` and `/blend` are module boundaries (`specs/001-urban-fabric-engine/contracts/module-interfaces.md`
names the return type `PrecedentMatch[]`), but neither has a UPS shape. Today there are four
different versions of it:

| Where | Shape of one match |
|---|---|
| Real search, `services/knowledge/src/pingala_knowledge/search.py` `search()` | `sample_id, key, name, region, climate_zone, similarity, components{text,feel,form}, vectors_provenance` |
| Mock, `services/knowledge/src/pingala_knowledge/mock.py` `/search` | `sample_id, name, similarity, headline_metrics{analysis_id: {label, value, unit, estimated}}` |
| Web, `apps/web/src/api/types.ts` `PrecedentMatch` | `headline_metrics?: Record<string, number>` (does not match the mock) |
| OpenAPI `contracts/public-api.openapi.yaml` `PrecedentMatch` | `headline_metrics: object` (untyped) |

The blend results disagree in the same way. The real `blend()` returns
`{form{features, feature_index_version, estimated_mask}, feel{scores}, provenance, vectors_provenance[]}`.
The mock returns `{precedent_refs, form: FormVector, feel: FeelVector}`, and it has to invent
subject ids to do so.

There is also an honesty problem. An analysed sample reports `vectors_provenance: "analysed"`
while its feel vector is still the synthetic placeholder: `analysed.py` sets
`feel_provenance = "synthetic-seed"`, but `search.py` only passes on the record-level value. So a
search result can present placeholder feel scores as measured ones (constitution III and VIII).
The gateway sends `/search` output straight to the web app
(`services/gateway/src/pingala_gateway/routes/library.py`) without checking it.

## 2. Proposed change (additive)

### 2.1 New file `precedent.schema.json` (definitions only, like `common.schema.json`)

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://schema.pingala.dev/ups/v1/precedent.schema.json",
  "title": "UPS precedent objects",
  "$defs": {
    "HeadlineMetric": {
      "type": "object", "additionalProperties": false,
      "required": ["analysis_id", "label", "value", "unit", "estimated"],
      "properties": {
        "analysis_id": { "type": "string", "minLength": 1 },
        "label": { "type": "string", "minLength": 1 },
        "value": { "type": "number" },
        "unit": { "type": "string" },
        "estimated": { "type": "boolean" },
        "confidence": { "$ref": "common.schema.json#/$defs/UnitScore" }
      }
    },
    "PrecedentMatch": {
      "type": "object", "additionalProperties": false,
      "required": ["sample_id", "name", "similarity"],
      "properties": {
        "sample_id": { "$ref": "common.schema.json#/$defs/Id" },
        "name": { "type": "string", "minLength": 1 },
        "similarity": { "$ref": "common.schema.json#/$defs/UnitScore" },
        "key": { "type": "string", "pattern": "^[a-z0-9]+(-[a-z0-9]+)*$" },
        "region": { "type": "string", "description": "CitySample.region" },
        "climate_zone": { "type": "string", "pattern": "^[A-E][a-zA-Z]{0,2}$" },
        "components": {
          "type": "object", "additionalProperties": false,
          "description": "Per-modality similarity, only for the modalities in the query",
          "properties": {
            "text": { "$ref": "common.schema.json#/$defs/UnitScore" },
            "feel": { "$ref": "common.schema.json#/$defs/UnitScore" },
            "form": { "$ref": "common.schema.json#/$defs/UnitScore" }
          }
        },
        "vector_origins": {
          "type": "object", "additionalProperties": false, "required": ["form", "feel"],
          "properties": {
            "form": { "$ref": "common.schema.json#/$defs/VectorOrigin" },
            "feel": { "$ref": "common.schema.json#/$defs/VectorOrigin" }
          }
        },
        "headline_metrics": { "type": "array", "maxItems": 8, "items": { "$ref": "#/$defs/HeadlineMetric" } }
      }
    },
    "BlendResult": {
      "type": "object", "additionalProperties": false,
      "required": ["form", "feel", "provenance"],
      "properties": {
        "form": {
          "type": "object", "additionalProperties": false, "required": ["features", "feature_index_version"],
          "properties": {
            "features": { "type": "array", "minItems": 1, "items": { "$ref": "common.schema.json#/$defs/UnitScore" } },
            "feature_index_version": { "$ref": "common.schema.json#/$defs/SemVer" },
            "estimated_mask": { "type": "array", "items": { "type": "boolean" } }
          }
        },
        "feel": {
          "type": "object", "additionalProperties": false, "required": ["scores"],
          "properties": { "scores": { "$ref": "common.schema.json#/$defs/FeelScores" } }
        },
        "provenance": { "$ref": "common.schema.json#/$defs/Provenance" },
        "vector_origins": {
          "type": "object", "additionalProperties": false,
          "properties": {
            "form": { "type": "array", "uniqueItems": true, "items": { "$ref": "common.schema.json#/$defs/VectorOrigin" } },
            "feel": { "type": "array", "uniqueItems": true, "items": { "$ref": "common.schema.json#/$defs/VectorOrigin" } }
          }
        }
      }
    }
  }
}
```

### 2.2 `common.schema.json`: new `FeelScores`

This has the same eight required `UnitScore` keys as `FeelVector.scores` (enclosure … liveliness).
`FeelVector.scores` stays inline for now (see §8 Q3).

### 2.3 Rules that JSON Schema cannot express (added to `pingala_schema.invariants`)

- `BlendResult.provenance.source == "precedent"`. The weights must sum to 1 ± 0.001; the existing
  `check_provenance_weights` already covers this, and `search.validate_weights` enforces the same rule.
- `PrecedentMatch.components` has keys only for the modalities that were queried.
- If any blended vector is `synthetic-seed`, then `vector_origins` must include it (never
  silently dropped).

### 2.4 Registration

`OBJECT_SCHEMAS` and `TOP_LEVEL` get `PrecedentMatch`, `BlendResult`, `HeadlineMetric` and `FeelScores`.
They are **not** added to `ObjectType`, because these results are not stored or enveloped (§8 Q2).

## 3. Semver impact

- [x] **MINOR**: new definitions only. No existing object changes. 1.2.0 → 1.3.0.

## 4. Migration

- Knowledge (real): `search()` sends `vector_origins` (built from the record metadata
  `form_provenance` and `feel_provenance`) in place of `vectors_provenance`. For one release it
  sends both, then drops `vectors_provenance`. `blend()` renames `vectors_provenance` to
  `vector_origins`. Both validate their output with `validate("PrecedentMatch" | "BlendResult", …)`.
- Knowledge (mock): `/search` switches `headline_metrics` to a list, and `/blend` returns the
  partial `form` and `feel` shapes in place of full vectors with invented subject ids.
- Gateway: `routes/library.py` validates each match. The web `PrecedentMatch` type comes from the
  generated binding, which fixes the `Record<string, number>` mismatch.
- `DesignIntent.precedents` is **unchanged**. It is a separate "chosen precedent" record
  (`similarity`, `weight`, `locked`).
- No stored data. Rollback: stop validating.

## 5. Fixtures and generated bindings

- Valid fixtures: a text-only match, a match with `components` for all three modalities plus
  `headline_metrics`, and a blend of a synthetic and an analysed sample.
- Invalid fixtures: similarity above 1, feel scores missing a key, a blend without `provenance`,
  a `vector_origins` value that isn't in the enum, and weights that don't sum to 1 (invariant).
- **Pydantic / TypeScript**: new classes and interfaces.
- **Protobuf**: new messages. `components` and `vector_origins` become typed sub-messages, not
  `Struct`, because they declare their properties. This is the main reason `headline_metrics` is a
  list and not a map keyed by analysis id.

## 6. Consumers affected

| Consumer | Impact |
|---|---|
| M4 knowledge (`search.py`, `mock.py`) | Output renamed and validated |
| M5 intent (`app.py` `retrieve`) | Reads `similarity` and `name` only, so no change |
| M8 gateway `/precedents/search`, `apps/web` precedent cards | Typed binding; can label placeholder feel |
| Public API (OpenAPI) | `PrecedentMatch` → `ups:PrecedentMatch` |

UX: a match whose feel is `synthetic-seed` could show a quiet "feel estimated" note, one click away
(inside the precedent card detail), never by default.

## 7. Alternatives considered

1. **Return full `FormVector` / `FeelVector` from `/blend`** (what the mock does). A blend has no
   subject, and inventing ids breaks the rule that ids mean real things.
2. **Keep a single `vectors_provenance` string.** This is the source of the mislabelling described
   in §1.
3. **Extract `HeadlineMetric` from `FabricFingerprint.headline_metrics` now.** That would rename the
   generated inline class (a binding break for Python and TS callers), so it is deferred.

## 8. Open questions for the owner

1. Should `headline_metrics` be part of every match? It costs a record lookup per result
   (p95 < 150 ms target), so it could be an opt-in `include` flag instead.
2. Should search and blend results ever be enveloped or stored (for example, to replay how
   precedents were picked)? If so, add them to `ObjectType`.
3. Should the duplicated definitions (`FeelScores`, `HeadlineMetric`, region enum) be unified in
   the 2.0 cleanup, with `FeelVector.scores` and `FabricFingerprint.headline_metrics` switched to `$ref`?
4. Should RFC-0004 and RFC-0005 ship together as one 1.3.0, given that `VectorOrigin` is defined in 0005?

## 9. Approval

| Role | Name | Decision | Date |
|---|---|---|---|
| Schema owner | @Prayush | pending | |
| Product owner | @Prayush | pending | |
