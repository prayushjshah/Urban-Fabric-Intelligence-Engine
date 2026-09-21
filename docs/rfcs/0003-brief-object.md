# RFC 0003: `Brief` object and the recorded brief reading

| Field | Value |
|---|---|
| Status | Accepted (2026-09-18, owner) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-17 |
| Target UPS version | 1.3.0 (MINOR; one bump for RFC-0003..0008) |
| Implementation PR | Phase 1 (schema, UPS 1.3.0): `packages/schema` (JSON Schema, bindings, fixtures, invariants). Phase 2: producers and consumers (see section 2a) |

## 1. Motivation

A brief is the designer's first input and the start of every provenance chain. It still has no
UPS shape, even though three modules pass it around:

- **Gateway (M8)** stores it in a private table and returns it in its own format:
  `services/gateway/src/pingala_gateway/db/models.py` (`class Brief`),
  `routes/projects.py` (`brief_out`) and `schemas.py` (`BriefCreate`). The web app has its own copy
  of the shape in `apps/web/src/api/types.ts` (`interface Brief`). `specs/001-urban-fabric-engine/data-model.md`
  lists `Brief`, but `packages/schema` does not define it.
- **Intent (M5)** gets the brief as loose fields (`brief_id`, `brief_text`) in
  `services/intent/src/pingala_intent/mock.py` (`CreateIntentRequest`). It then turns the text into
  `BriefSignals`, a Pydantic model that lives only in the service
  (`services/intent/src/pingala_intent/signals.py`).
- **The reading is lost.** `app.py` `read_brief` runs the Gemini reader (`gemini_llm.py`). Then
  `merge_signals` fills in any fields the model left empty from `read_brief_rules`. The only trace
  of this is `version_stamp.intent_model`, e.g. `gemini:gemini-flash-latest+rules:brief-reader-v1`
  (`builder.py`), plus `assumptions` copied from `signals.notes`. The signals themselves are thrown
  away. So nobody can check what the model understood, compare Gemini with the rule reader on a
  real brief (`ml/intent/eval_signals.py`, Gate 1 benchmark T193), or use real readings for label
  review (STATUS §9 A).

`BriefSignals` is also the output schema Gemini is held to (`gemini_llm.py` builds
`to_gemini_schema(BriefSignals.model_json_schema())`). That is a model-facing contract that lives
outside the schema package, which goes against constitution II.

**Data boundary (constitution 2.0.0, VIII).** A `Brief` object also holds the project id, user
limits and pinned precedents. Only `Brief.text` (and edit text) may ever be sent to Gemini. The
object as a whole must never be. This RFC changes what is *stored*, not what is *sent*.

## 2. Proposed change (additive)

### 2.1 New file `brief.schema.json` (title `Brief`)

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://schema.pingala.dev/ups/v1/brief.schema.json",
  "title": "Brief",
  "type": "object", "additionalProperties": false,
  "required": ["id", "project_id", "text", "language"],
  "properties": {
    "id": { "$ref": "common.schema.json#/$defs/Id" },
    "project_id": { "$ref": "common.schema.json#/$defs/Id" },
    "text": {
      "type": "string", "minLength": 1, "maxLength": 20000,
      "description": "The designer's words. The ONLY brief field that may be sent to the external brief reader (constitution VIII)."
    },
    "language": { "type": "string", "pattern": "^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$", "default": "en" },
    "reference_sample_ids": { "type": "array", "maxItems": 20, "uniqueItems": true, "items": { "$ref": "common.schema.json#/$defs/Id" } },
    "user_limits": { "$ref": "site-context.schema.json#/$defs/UserLimits" },
    "created_at": { "type": "string", "format": "date-time" }
  },
  "$defs": {
    "BriefSignals": {
      "type": "object", "additionalProperties": false,
      "description": "Structured reading of a brief. An omitted field means 'the brief did not say'.",
      "properties": {
        "style_keywords": { "type": "array", "items": { "type": "string", "minLength": 1 } },
        "precedent_places": { "type": "array", "items": { "type": "string", "minLength": 1 } },
        "car_access": { "enum": ["none", "limited", "full"] },
        "through_traffic": { "type": "boolean" },
        "pedestrian_priority": { "type": "boolean" },
        "cycling": { "type": "boolean" },
        "transit": { "type": "boolean" },
        "density": { "enum": ["low", "medium", "high"] },
        "height": { "enum": ["low", "medium", "high"] },
        "storeys_max": { "type": "integer", "minimum": 1, "maximum": 100 },
        "fsi_target": { "type": "number", "exclusiveMinimum": 0, "maximum": 10 },
        "open_space_share": { "$ref": "common.schema.json#/$defs/UnitScore" },
        "green": { "type": "boolean" },
        "modern_twist": { "type": "boolean" },
        "uses": { "type": "array", "uniqueItems": true, "items": { "enum": ["residential", "commercial", "civic", "mixed", "industrial"] } },
        "attractors": { "type": "array", "uniqueItems": true, "items": { "enum": ["plaza", "landmark", "transit", "water", "view_axis"] } },
        "arcades": { "type": "boolean" },
        "courtyards": { "type": "boolean" },
        "language": { "type": "string" },
        "notes": { "type": "array", "items": { "type": "string", "minLength": 1 } }
      }
    },
    "BriefReading": {
      "type": "object", "additionalProperties": false,
      "required": ["brief_id", "signals", "reader"],
      "properties": {
        "brief_id": { "$ref": "common.schema.json#/$defs/Id" },
        "signals": { "$ref": "#/$defs/BriefSignals" },
        "reader": {
          "type": "string",
          "pattern": "^((gemini|claude-code|local):[A-Za-z0-9._-]+\\+)?rules:[a-z0-9-]+$",
          "description": "Reader chain, model first, e.g. gemini:gemini-flash-latest+rules:brief-reader-v1; rules-only when the model was unavailable"
        },
        "filled_by_rules": {
          "type": "array", "uniqueItems": true, "items": { "type": "string" },
          "description": "BriefSignals fields the model left empty and the rule reader filled (merge_signals)"
        },
        "read_at": { "type": "string", "format": "date-time" }
      }
    }
  }
}
```

- `BriefSignals` copies `signals.py` field for field, with one difference: "not said" is written
  by **leaving the field out**, not as `null`. `scripts/generate.py` (`ProtoWriter.field_type`)
  cannot handle `"type": [..., "null"]`. Omitted fields also keep the Pydantic, TypeScript and
  Protobuf bindings simple. The intent service would write the signals with `exclude_none=True`.
- `reader` uses the same string the service already puts in `version_stamp.intent_model`
  (`app.py`: `f"{model.model_id}+{RULES_MODEL_ID}"`; `local:` is kept for the paused Gemma path).
- Signals carry no `Provenance`. They are inputs, and `reader` is their provenance. The DesignIntent
  values that come from them already carry `user` provenance (`builder.py` `user_prov`).

### 2.2 `DesignIntent.brief_reading` (optional)

```json
"brief_reading": { "$ref": "brief.schema.json#/$defs/BriefReading" }
```

This adds a snapshot of the reading behind this intent. The intent tree (`parent_intent_id`) is
already the record we can audit, and the same brief can be read differently later (Gemini
unavailable → rules only). New semantic invariant in `pingala_schema.invariants`: when both are
present, `brief_reading.reader == version_stamp.intent_model` and `brief_reading.brief_id == brief_id`.

### 2.3 Registration

- `common.schema.json` → `ObjectType` enum: add `"Brief"` (for the `Envelope`).
- `pingala_schema/validate.py` `OBJECT_SCHEMAS`: `Brief`, `BriefSignals`, `BriefReading`.
- `scripts/generate.py` `TOP_LEVEL`: `Brief`, `BriefSignals`, `BriefReading`.

## 2a. As implemented in UPS 1.3.0 (owner decisions applied)

Source of truth: `packages/schema/jsonschema/brief.schema.json` and `design-intent.schema.json`.
Differences from section 2:

- **Reading on both objects** (decision 1): `Brief.reading` (the latest reading of the text) and
  `DesignIntent.brief_reading` (snapshot of the reading the intent was built from, appended last:
  proto field 26). Invariants: `check_brief` (`reading.brief_id == id`, same confidentiality) and
  `check_intent_brief_reading` (`reader == version_stamp.intent_model`, same `brief_id`).
- **`style_keywords` stays free text** (decision 2): `string[]`, no vocabulary.
- **`Brief.reference_images[]` reserved** (decision 3): optional, default `[]`, items
  `ReferenceImage {uri (StorageUri, RFC-0005), caption?, licence?}`. Documented as "reserved; not
  produced yet".
- **Confidentiality** (decision 4): `Confidentiality` enum `standard | restricted` (default
  `standard`) on `Brief.confidentiality` and `BriefReading.confidentiality`. `BriefReading` has a
  root `if/then`: a `restricted` reading must not contain `signals.notes`. See 2b.
- Enum fields of `BriefSignals` are named definitions (`CarAccess`, `SignalLevel`, `SignalUse`,
  `SignalAttractor`), so the generated bindings get stable names instead of shifting numbered ones.
- `BriefReading.filled_by_rules[]` items match `^[a-z_]+$` (BriefSignals field names).
- `ObjectType` gains `Brief`; `OBJECT_SCHEMAS`/`TOP_LEVEL` gain `Brief`, `BriefSignals`, `BriefReading`.
- `EditReading` is **not** defined (decision 5).

### 2b. Retention policy for restricted briefs (constitution VIII)

A project or brief whose client agreement restricts retention is marked
`confidentiality: "restricted"`. For such a brief:

1. The reading is still stored (on the brief and as the intent snapshot), because the designer's
   review and the provenance chain need it.
2. Free-text fields are omitted from the stored reading: `signals.notes` today, and any future
   field that quotes or paraphrases the brief (quoted phrases). The schema rejects `notes` on a
   restricted reading; new free-text fields must be added to the same rule when they are defined.
3. Restricted readings are never used for training or evaluation (`ml/intent` dataset builders and
   evaluators must filter on `confidentiality`).
4. Readings are deleted with the project (gateway cascade; no copy outside the project store).
5. The data boundary is unchanged for both levels: only `Brief.text` (and edit text) is ever sent
   to the Gemini reader.

## 3. Semver impact

- [x] **MINOR**: a new object, a new optional `DesignIntent` property and a new `ObjectType` enum
  value. Every 1.2.0 document stays valid. 1.2.0 → 1.3.0.

## 4. Migration

- There is nothing to migrate. Stored intents have no `brief_reading`, and existing gateway brief
  rows already fit `Brief`.
- Producers: the gateway validates `brief_out` as UPS `Brief` (`require_ups`). The intent service
  imports the generated `BriefSignals` in place of its hand-written model and fills
  `brief_reading`. `read_brief` must also return `filled_by_rules`, which `merge_signals` already
  works out.
- Gemini: `gemini_llm.py` keeps sending only the brief text. Its response schema now comes from
  the generated model. Add a contract test that the request body holds only
  `systemInstruction` plus the brief text, with no ids, limits or other `Brief` fields.
- Rollback: the fields are optional, so older producers keep working.

## 5. Fixtures and generated bindings

- As built: `Brief/valid/{with-reading,minimal,restricted,reserved-reference-image}.json`;
  `BriefReading/valid/{gemini-and-rules,rules-only,restricted}.json`;
  `DesignIntent/valid/with-brief-reading-{gemini,rules-only}.json`.
- Invalid: `Brief/invalid/{empty-text,bad-language,unknown-confidentiality,reference-image-local-path,null-signal-value,restricted-reading-with-notes}.json`;
  `BriefReading/invalid/{bad-reader,storeys-zero,unknown-car-access,null-signal-value,restricted-with-notes,missing-signals}.json`;
  `DesignIntent/invalid/brief-reading-bad-reader.json`. Invariant tests (`test_invariants.py`): reader
  differs from `intent_model`, reading of another brief, restricted brief with a standard reading.
- **Pydantic**: new `Brief`, `BriefSignals`, `BriefReading` classes, plus an optional
  `DesignIntent.brief_reading`.
- **TypeScript**: new interfaces. `apps/web/src/api/types.ts` `Brief` can re-export the generated one.
- **Protobuf**: new messages. `brief_reading` must be **appended last** in
  `DesignIntent.properties`, because `generate.py` numbers proto fields by property order and
  inserting it anywhere else would renumber existing fields. Enum-typed fields are proto `string`,
  so the `ObjectType` addition does not affect the wire format.

## 6. Consumers affected

| Consumer | Impact |
|---|---|
| M5 intent | Uses the generated `BriefSignals`; writes `brief_reading` |
| M8 gateway / `apps/web` | Validates briefs as UPS; the web type comes from the generated binding |
| `ml/intent` (`build_dataset.py`, `eval_signals.py`) | Can read stored readings for label review and evaluation |
| Public API (OpenAPI) | `Brief` response references `ups:Brief` |

UX: nothing new is shown by default. A later "What Pingala understood" view is one click away
(`contracts/ui-disclosure.md`), and it is out of scope here.

## 7. Alternatives considered

1. **Keep `BriefSignals` private to M5.** This would break constitution II (the model-facing
   contract would live outside UPS) and would leave readings unauditable.
2. **Store the reading on `Brief`, not on `DesignIntent`.** A brief can be read many times, with
   different results, so only the intent snapshot ties a reading to the design it produced.
3. **Use `null` for "not said".** This matches Pydantic today, but the Protobuf generator does not
   support type unions, and it gives two ways to say the same thing.

## 8. Open questions: owner decisions (2026-09-18)

1. Where should the reading be stored: on `DesignIntent` (proposed), on `Brief`, or both?
   **Decision: both** (`Brief.reading` and `DesignIntent.brief_reading`). This supersedes
   alternative 2 in section 7: the brief keeps its latest reading, the intent keeps the snapshot it
   was built from.
2. Should `style_keywords` be a closed vocabulary (`STYLE_WORDS` in `signals.py`) or stay free
   text, given that Gemini can return words the rule reader doesn't know?
   **Decision: free text.**
3. Should `reference_images[]` (listed in data-model.md, not built yet) be reserved now or left
   for its own RFC?
   **Decision: reserve now**: optional, empty by default, items `{uri, caption?, licence?}`,
   documented as "reserved; not produced yet".
4. Should readings be stored at all for client briefs with a restrictive agreement, or only for
   internal and demo projects? This is a retention question under VIII.
   **Decision (lead's recommendation; the owner may revise):** a per-brief/project flag
   `confidentiality: "standard" | "restricted"` (default `standard`). Restricted: the reading is
   still stored, but free-text fields (notes, quoted phrases) are omitted, it is never used for
   training or evaluation, and it is deleted with the project (section 2b).
5. Should edit readings (chat edits, US3) reuse `BriefReading`, or get their own `EditReading` later?
   **Decision: their own `EditReading`, in a later RFC.** Not defined in 1.3.0 (future work).

## 9. Approval

| Role | Name | Decision | Date |
|---|---|---|---|
| Schema owner | @Prayush | Accepted with the decisions in section 8 | 2026-09-18 |
| Product owner | @Prayush | Accepted | 2026-09-18 |
