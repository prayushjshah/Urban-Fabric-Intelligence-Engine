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
| `GET /samples/{id}/fingerprint` | HTTP | — | `FabricFingerprint` (404 for unmeasured seed descriptions) |
| `GET /samples` | HTTP | — | `{version, samples: PrecedentPlace[]}` — every sample's place, `data_status` (`validated` \| `provisional`) and `measured` (Explore cities map) |
| `GET /samples/{id}` | HTTP | — | `{match: PrecedentMatch (with metrics), place: PrecedentPlace, preview: PlanPreview \| null}` (preview ≤ 300 KB) |
| Consumer of `sample.analysed`, `sample.perceived` | queue | — | indexes vectors |

The real service (`pingala_knowledge.app`) serves the seed library merged with the analysed library
in `LIBRARY_DIR` and reloads it when `index.json` changes. `data_status` travels beside the UPS match
(UPS 1.3.0 `PrecedentMatch` is closed); moving it onto the match needs an RFC. Until then a
provisional sample's match name ends in "(provisional data)".

## M5 Intent (`services/intent`)

| Interface | Kind | Input | Output |
|---|---|---|---|
| `POST /intents` | HTTP | `{brief_id, site_context_id}` | `DesignIntent` (status `awaiting_review`, with conflicts, assumptions) — < 30 s |
| `POST /intents/{id}/edits` | HTTP | `{text, follow_up?: {request, question}}` or `{patch}` | `201` new `DesignIntent` (child) with `diff`, `affected_stages[]`, one-line change summary (`"<understood> Can't do yet: <why>"`); or `200` `{question}` / `{understood?, unsupported?, notes?}` with no child (chat edit read by the language model, constitution 2.1.1) |
| `POST /intents/{id}/confirm` | HTTP | — | status `confirmed` |
| `GET /intents/{id}/explain?path=` | HTTP | UPS JSON pointer | plain-language explanation + provenance |

Brief reading: self-hosted Gemma 4 via a local OpenAI-compatible server (`LOCAL_LLM_URL`, loopback/private hosts only) producing `BriefSignals` JSON, with a deterministic rule reader as fallback — no external AI APIs. Precedents come from M4; the DesignIntent is built deterministically from precedent archetypes + signals; conflict detection (incl. code-pack limits) is deterministic.

## M6 Site (`services/site` + `libs/codepacks`)

| Interface | Kind | Input | Output |
|---|---|---|---|
| `POST /sites` | HTTP multipart or JSON | file (DXF/DWG/3DM/KML/KMZ/GeoJSON) or `{geometry, crs?, units?, adjacent_roads?}` | `SiteContext` (`awaiting_confirmation`, repairs listed) |
| `POST /sites/{id}/confirm` | HTTP | `{adjustments?: {geometry?, crs?, units?, map_pin?: {lon, lat, rotation_deg?, reference_point?}, adjacent_roads?}}` | `SiteContext` (`confirmed`) |
| `POST /sites/{id}/constraints` | HTTP | `{code_pack: dcpr\|generic (\|udcpr\|gdcr when rule files exist), zone?, inputs?, user_limits?, actor_user_id?}` | `SiteContext` (`constrained`, `hard_constraints` with `strictest_of`, `buildable_envelope`); header `X-Pingala-Missing-Inputs` |
| `GET /sites/{id}/code-check?code_pack=&zone=` | HTTP | — | `{site_id, pack, title, version, applied, complete, inputs_used, derived_inputs, missing_inputs[{name, description, rule_ids, type?, enum?, labels?, derived_from_site?}], advisories[{rule_id, clause, kind, value, unit, message}], needs_review[], unmatched[], unchecked_limits[{rule_id, clause, kind, needs[]}], notice?}` |
| `GET /sites/{id}/suggestions` | HTTP | — | `{site_id, location\|null, needs_map_pin, code_pack{id, title, available, reason}, inputs{area_type?}, reading_notes[], message}` (suggestions only; user confirms) |
| `GET /codepacks` | HTTP | — | `[{id, title, version, jurisdiction, required_inputs, inputs[], authority?, disclaimer?, label?}]` (`generic` = "No local code applied") |

Code packs are declarative decision tables (`libs/codepacks/src/pingala_codepacks/pack.schema.json`);
every value cites its clause and source lines, and unverified rules are reported in `needs_review`.

## M7 Generator (`services/generator` + `libs/kernel`)

| Interface | Kind | Input | Output |
|---|---|---|---|
| `GenerateWorkflow` | Temporal | `{intent_id (confirmed), site_context_id, seed?, n_variants 1–50, locks[]}` | `DesignVariant[]` streamed as ready |
| `GenerateWorkflow` with `strategy: "options"` (US4) | Temporal (HTTP stand-in: `POST /generations`) | same, plus `strategy` | scored options streamed as ready, then ranked best first (compliant first); `GET /generations/{job_id}/options` lists `OptionSummary[]` (no geometry). Option provenance in `metrics.block_metrics.option` until RFC-0008 |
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
