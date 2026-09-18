# RFC 0004: `PrecedentMatch` and `BlendResult`

| Field | Value |
|---|---|
| Status | Accepted (2026-09-18, owner) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-17 |
| Target UPS version | 1.3.0 (MINOR; one bump for RFC-0003..0008) |
| Depends on | RFC-0005 (`VectorOrigin`) |
| Implementation PR | Phase 1 (schema, UPS 1.3.0): `packages/schema` (JSON Schema, bindings, fixtures, invariants). Phase 2: producers and consumers (see section 2a) |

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
*(Superseded by decision 2: see 2a.)*

## 2a. As implemented in UPS 1.3.0 (owner decisions applied)

Source of truth: `packages/schema/jsonschema/precedent.schema.json` (definitions only) and
`common.schema.json`. Differences from section 2:

- **Compact headline on every match, full metrics on request** (decision 1).
  `PrecedentMatch.headline_metrics` is replaced by:
  - `headline` (**required**) `PrecedentHeadline {metrics: HeadlineMetric[≤ 4], analysis_versions:
    AnalysisVersions, indexed_at?}`. It is precomputed and stored in the search index at
    library-index time. `analysis_versions` records which version of each analysis produced the
    values, so the index rebuilds a headline whenever the registry version of any of them differs.
    Invariant `check_precedent_headline`: every `metrics[].analysis_id` is a key of `analysis_versions`.
  - `metrics` (optional) `MetricValue[]` (the existing `analysis.schema.json` object, with
    `analysis_version`, `estimated`, `confidence`): the full metric set, sent only when the request
    asks for `include: ["metrics"]`.
- **Search and blend results can be stored/enveloped** (decision 2). `ObjectType` gains
  `PrecedentSearchResult` and `BlendResult` (and `Brief` from RFC-0003). Because an envelope payload
  is an object, a search answer is wrapped in `PrecedentSearchResult {modalities[], include?[],
  matches: PrecedentMatch[≤ 100], searched_at?}`. It carries no brief text (a `query` field is
  rejected), so storing it never stores client words. Invariant `check_search_result`: `components`
  only for queried `modalities`; `metrics` only when `include` has `"metrics"`.
- Sub-objects are named definitions (`MatchComponents`, `MatchVectorOrigins`, `BlendForm`,
  `BlendFeel`, `BlendVectorOrigins`, `SearchModality`) so bindings get stable names.
- `FeelScores` (common) and `HeadlineMetric` (precedent) are new definitions. They duplicate
  `FeelVector.scores` and the `FabricFingerprint.headline_metrics` item; switching those to `$ref`
  is on the [UPS 2.0 cleanup list](ups-2.0-cleanup.md) (decision 3). `PrecedentMatch.region` stays
  a plain string for the same reason.
- `VectorOrigin` comes from RFC-0005, shipped in the same 1.3.0 (decision 4).
- Invariant `check_blend`: `provenance.source == "precedent"` and weights sum to 1 ± 0.001. The
  "synthetic-seed input never dropped" rule needs the inputs, so it is tested in the knowledge
  service (phase 2), not in UPS.
- Registration: `OBJECT_SCHEMAS`/`TOP_LEVEL` get `PrecedentMatch`, `PrecedentSearchResult`,
  `BlendResult`, `HeadlineMetric`, `FeelScores`.
- Generated Python class names: because `HeadlineMetric` and `CodeRef` are now explicit definitions,
  datamodel-code-generator renamed the *inline* Python classes `FabricFingerprint.headline_metrics`
  item → `HeadlineMetric1` and `Provenance.code_ref` → `CodeRef1` (same fields). No code imports
  `pingala_schema.models`; TypeScript and Protobuf names are unchanged.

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

- As built: `PrecedentMatch/valid/{text-only,all-modalities-with-metrics,analysed-feel}.json`,
  `PrecedentSearchResult/valid/{text,all-modalities-with-metrics,no-matches}.json`,
  `BlendResult/valid/{two-samples,three-samples,analysed-only}.json`.
- Invalid: `PrecedentMatch/invalid/{similarity-over-1,missing-headline,headline-over-4-metrics,headline-without-analysis-versions,unknown-vector-origin,unknown-component}.json`,
  `PrecedentSearchResult/invalid/{no-modalities,unknown-modality,invalid-match,unknown-include,carries-brief-text}.json`,
  `BlendResult/invalid/{feel-missing-key,no-provenance,unknown-origin,empty-features,invented-subject-id}.json`.
  Invariant tests: weights not summing to 1, non-precedent provenance, components for a modality
  not queried, metrics sent without `include`, headline metric without an analysis version.
  Envelope round-trip test for `PrecedentSearchResult`, `BlendResult` and `Brief`.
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

## 8. Open questions: owner decisions (2026-09-18)

1. Should `headline_metrics` be part of every match? It costs a record lookup per result
   (p95 < 150 ms target), so it could be an opt-in `include` flag instead.
   **Decision (lead's design):** every match ALWAYS carries a compact `headline` (≤ 4 precomputed
   values, stored in the search index at library-index time, keyed by analysis version so it is
   rebuilt when analyses change), so there is no per-result lookup. The full metric set comes only
   on request (`include: ["metrics"]`).
2. Should search and blend results ever be enveloped or stored (for example, to replay how
   precedents were picked)? If so, add them to `ObjectType`.
   **Decision: yes.** `PrecedentSearchResult` and `BlendResult` are in `ObjectType`.
3. Should the duplicated definitions (`FeelScores`, `HeadlineMetric`, region enum) be unified in
   the 2.0 cleanup, with `FeelVector.scores` and `FabricFingerprint.headline_metrics` switched to `$ref`?
   **Decision: yes, but it is breaking**, so it goes on the
   [UPS 2.0 cleanup list](ups-2.0-cleanup.md), not into 1.3.0.
4. Should RFC-0004 and RFC-0005 ship together as one 1.3.0, given that `VectorOrigin` is defined in 0005?
   **Decision: yes**, together (with 0003, 0006, 0007 and 0008) in one MINOR bump, 1.3.0.

## 9. Approval

| Role | Name | Decision | Date |
|---|---|---|---|
| Schema owner | @Prayush | Accepted with the decisions in section 8 | 2026-09-18 |
| Product owner | @Prayush | Accepted | 2026-09-18 |
