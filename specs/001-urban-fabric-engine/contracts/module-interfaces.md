# Module Interfaces (M1–M8)

Internal service contracts. All payloads are UPS `Envelope`s. Sync calls are internal HTTP/JSON
(gRPC optional later from the same Protobuf); long-running work is a Temporal workflow. Every module
ships `mock/` returning schema-valid fixtures and passes the same contract tests as the real service.

## M1 Ingest (`services/ingest`)

| Interface | Kind | Input | Output |
|---|---|---|---|
| `IngestSampleWorkflow` | Temporal | `{tile: Polygon, name, tags}` | `CitySample` (status `acquired`) |
| `GET /sources` | HTTP | — | source adapters with `access_mode`, licence, attribution |
| `GET /samples/{id}` | HTTP | — | `CitySample` |
| Event `sample.acquired` | queue | — | `{sample_id}` |

Adapter interface (`SourceAdapter`): `id`, `access_mode`, `licence`, `attribution`, `fetch(tile) -> list[DatasetRecord]`, `rate_limit`. `access_mode = excluded` adapters are registered only for audit.

## M2 Fabric analysis (`services/fabric` + `libs/analysis`)

| Interface | Kind | Input | Output |
|---|---|---|---|
| `AnalyseSampleWorkflow` | Temporal | `{sample_id \| variant_id, analyses?: [ids]}` | `MetricValue[]`, `FormVector` |
| `BackfillAnalysisWorkflow` | Temporal | `{analysis_id, version}` | progress + `MetricValue[]` |
| `GET /analyses` | HTTP | — | `Analysis[]` catalogue |
| `POST /fingerprint` | HTTP (async job) | `{geometry: Polygon}` (existing area) | job → `FabricFingerprint` |
| Event `sample.analysed` | queue | — | `{sample_id, form_vector_id}` |

Analysis plugin interface: `id`, `version`, `category`, `inputs`, `output_kind`, `unit`, `run(ctx) -> MetricValue`.

## M3 Perception (`services/perception`)

| Interface | Kind | Input | Output |
|---|---|---|---|
| `PerceiveSampleWorkflow` | Temporal (GPU queue) | `{sample_id}` | `FeelVector` |
| `POST /perceive/variant` | HTTP (async) | `{variant_id}` (rendered street views) | `FeelVector` |
| Event `sample.perceived` | queue | — | `{sample_id, feel_vector_id}` |

## M4 Knowledge (`services/knowledge`)

| Interface | Kind | Input | Output |
|---|---|---|---|
| `POST /search` | HTTP | `{text?, feel?, form?, filters{region, climate, style, era}, k}` | `PrecedentMatch[] {sample_id, similarity, headline_metrics}` (p95 < 150 ms) |
| `POST /blend` | HTTP | `{matches[{sample_id, weight}]}` | blended target `{form, feel}` |
| `POST /map/feel-to-form` | HTTP | `{feel_targets}` | predicted form parameter distributions |
| `GET /samples/{id}/fingerprint` | HTTP | — | `FabricFingerprint` |
| Consumer of `sample.analysed`, `sample.perceived` | queue | — | indexes vectors |

## M5 Intent (`services/intent`)

| Interface | Kind | Input | Output |
|---|---|---|---|
| `POST /intents` | HTTP | `{brief_id, site_context_id}` | `DesignIntent` (status `awaiting_review`, with conflicts, assumptions) — < 30 s |
| `POST /intents/{id}/edits` | HTTP | `{text}` or `{patch}` | new `DesignIntent` (child) with `diff`, `affected_stages[]`, one-line change summary |
| `POST /intents/{id}/confirm` | HTTP | — | status `confirmed` |
| `GET /intents/{id}/explain?path=` | HTTP | UPS JSON pointer | plain-language explanation + provenance |

LLM tools: `search_precedents` (→ M4), `get_site_limits` (→ M6), `propose_intent` (strict UPS schema). Conflict detection runs deterministically after proposal.

## M6 Site (`services/site` + `libs/codepacks`)

| Interface | Kind | Input | Output |
|---|---|---|---|
| `POST /sites` | HTTP multipart | file (DXF/DWG/3DM/KML/GeoJSON) or `{geometry}` | `SiteContext` (`awaiting_confirmation`, repairs listed) |
| `POST /sites/{id}/confirm` | HTTP | `{adjustments?}` | `SiteContext` (`confirmed`) |
| `POST /sites/{id}/constraints` | HTTP | `{code_pack, zone?, user_limits}` | `SiteContext` (`constrained`, `hard_constraints`, `buildable_envelope`) |
| `GET /codepacks` | HTTP | — | available packs + required inputs |

## M7 Generator (`services/generator` + `libs/kernel`)

| Interface | Kind | Input | Output |
|---|---|---|---|
| `GenerateWorkflow` | Temporal | `{intent_id (confirmed), site_context_id, seed?, n_variants 1–50, locks[]}` | `DesignVariant[]` streamed as ready |
| `RegenerateWorkflow` | Temporal | `{variant_id, intent_id (child), affected_stages[]}` | `DesignVariant` (< 30 s) |
| Stage activities | Temporal activity | previous stage output | `access_network`, `attractors`, `blocks_parcels`, `massing`, `street_edge`, `facade`, `open_space_nmt`, `parking` |
| `ScoreVariant` | activity | `DesignVariant` | scores + re-analysis via M2/M3 |
| Events `variant.stage_completed`, `variant.ready`, `variant.failed` | queue | — | progress for UI (plain-language stage names) |

Kernel API (`libs/kernel`): pure functions `stage(input, intent, site, locks, rng) -> output`; no I/O, no clock.

## M8 Gateway + Web (`services/gateway`, `apps/web`)

- Public REST API: [public-api.openapi.yaml](./public-api.openapi.yaml).
- Realtime: Server-Sent Events `GET /v1/projects/{id}/events` relaying stage progress, variant ready, export ready.
- Exports: `ExportWorkflow` (Temporal) → `ExportBundle`; guideline book < 30 s.
- UI contract: [ui-disclosure.md](./ui-disclosure.md).

## Cross-cutting

- Auth: gateway validates user/org and passes signed `actor` context; internal services enforce `org_id` isolation.
- Tracing: `trace_id` from Envelope propagated through workflows.
- Errors: `{code, message (plain language), detail?, retryable}`; codes are enumerated in `packages/schema/jsonschema/errors.schema.json`.
