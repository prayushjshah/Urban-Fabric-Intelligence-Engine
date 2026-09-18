---

description: "Task list for Pingala 1 — Urban Fabric Intelligence Engine"
---

# Tasks: Pingala 1 — Urban Fabric Intelligence Engine

**Input**: Design documents from `/specs/001-urban-fabric-engine/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md

**Tests**: INCLUDED — Constitution VII requires contract tests before implementation, determinism
tests for the kernel, golden-site regression, and UX budget + accessibility checks for UI.

**Organization**: Grouped by user story. Workstream tags from PRD §9 are shown in brackets after the
story label for team routing: {A} Data M1 · {B} Morphology M2 · {C} Perception M3 · {D} Knowledge M4 ·
{E} Intent M5 · {F} Site M6 · {G} Generation M7 · {H} Product M8.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: US1–US8 (user story); Setup/Foundational/Polish tasks carry no story label

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Monorepo, toolchains, local environment

- [X] T001 Create monorepo layout per plan.md (packages/, libs/, services/, apps/, benchmarks/, infra/, docs/rfcs/, docs/adr/)
- [X] T002 Create root `pyproject.toml` uv workspace (Python 3.12) listing packages/schema, libs/*, services/*
- [X] T003 [P] Create root `package.json` npm workspaces for apps/web and packages/schema/ts (deviation: npm instead of pnpm; Node 24 via nodejs-wheel on dev host)
- [X] T004 [P] Configure ruff, mypy (strict) and pre-commit in `pyproject.toml` and `.pre-commit-config.yaml`
- [X] T005 [P] Configure ESLint, Prettier, TypeScript strict config in `apps/web/`
- [X] T006 [P] Create local stack `infra/dev/docker-compose.yml` (PostGIS 16 + pgvector, Temporal + UI, MinIO, Redis)
- [X] T007 [P] Create `.env.example` (ANTHROPIC_API_KEY, DB, S3, Temporal, OIDC) and `libs/common/pingala_common/config.py` settings loader
- [X] T008 [P] Create CI pipeline `infra/ci/pipeline.yml` (lint, type-check, unit, contract, UX budget, a11y, golden-site stages)
- [X] T009 [P] Create CLI entrypoint `libs/common/pingala_common/cli.py` (`pingala db|seed|ingest|analyses|bench|golden`)
- [X] T010 [P] Add ADR-0001 own geometry kernel (no Rhino.Compute) and ADR-0002 UPS source of truth in `docs/adr/`

---

## Phase 2: Foundational — Gate 0 Contract Freeze (Blocking)

**Purpose**: Frozen schema, mocks for all modules, shared platform, journey shell on mocks, benchmarks.

**⚠️ CRITICAL**: No user story work begins until this phase passes quickstart V0.

### Schema (UPS v1)

- [X] T011 Author `packages/schema/jsonschema/common.schema.json` (Envelope, Provenance, Param, VersionStamp, DatasetRecord, geometry refs)
- [X] T012 [P] Author `packages/schema/jsonschema/city-sample.schema.json`, `analysis.schema.json`, `form-vector.schema.json`, `feel-vector.schema.json`
- [X] T013 [P] Author `packages/schema/jsonschema/site-context.schema.json` (SiteContext, HardConstraint, UserLimits)
- [X] T014 [P] Author `packages/schema/jsonschema/design-intent.schema.json` (all parameter groups, Conflict, Lock)
- [X] T015 [P] Author `packages/schema/jsonschema/design-variant.schema.json`, `export-bundle.schema.json`, `errors.schema.json`
- [X] T016 Create codegen `packages/schema/scripts/generate.py` → Pydantic (`python/pingala_schema/`), Protobuf (`proto/`), TS (`ts/`)
- [X] T017 [P] Create fixtures (≥3 valid, ≥5 invalid per object) in `packages/schema/fixtures/`
- [X] T018 Write invariant contract tests (UPS contract §Invariants 1–8) in `packages/schema/tests/test_invariants.py`
- [X] T019 Write schema-version negotiation tests (`UNSUPPORTED_SCHEMA_VERSION`) in `packages/schema/tests/test_versioning.py`

### Shared platform

- [X] T020 [P] Tracing/logging (OpenTelemetry, trace_id from Envelope) in `libs/common/pingala_common/telemetry.py`
- [X] T021 [P] Object storage client + checksum helpers in `libs/common/pingala_common/storage.py`
- [X] T022 [P] Temporal client/worker bootstrap in `libs/common/pingala_common/workflows.py`
- [X] T023 [P] Plain-language error model (`Problem`) in `libs/common/pingala_common/errors.py`
- [X] T024 Database migrations framework (Alembic) + base tables (organisations, users, memberships, projects) with row-level security in `services/gateway/migrations/`
- [X] T025 Auth: OIDC/SAML SSO, org RBAC (owner/editor/viewer), signed actor context in `services/gateway/src/auth/` _(OIDC + dev tokens done; SAML deferred)_
- [X] T026 [P] Contract test base harness (runs same suite against mock and real) in `libs/common/pingala_common/testing/contract.py`

### Module mocks (one per module, schema-valid fixtures)

- [X] T027 [P] {A} Mock ingest service in `services/ingest/mock/` + contract tests `services/ingest/tests/contract/`
- [X] T028 [P] {B} Mock fabric service in `services/fabric/mock/` + contract tests `services/fabric/tests/contract/`
- [X] T029 [P] {C} Mock perception service in `services/perception/mock/` + contract tests `services/perception/tests/contract/`
- [X] T030 [P] {D} Mock knowledge service in `services/knowledge/mock/` + contract tests `services/knowledge/tests/contract/`
- [X] T031 [P] {E} Mock intent service in `services/intent/mock/` + contract tests `services/intent/tests/contract/`
- [X] T032 [P] {F} Mock site service in `services/site/mock/` + contract tests `services/site/tests/contract/`
- [X] T033 [P] {G} Mock generator (streams fixture variants + stage events) in `services/generator/mock/` + contract tests
- [X] T034 {H} Gateway skeleton implementing `contracts/public-api.openapi.yaml` routed to mocks via feature flags in `services/gateway/src/api/`
- [X] T035 {H} Schemathesis API contract test against OpenAPI in `services/gateway/tests/contract/test_openapi.py` _(deviation: journey-driven OpenAPI contract test instead of Schemathesis)_

### Web foundation (clutter-free by construction)

- [X] T036 {H} Design system tokens (light/dark, type scale, spacing, motion ≤200 ms, reduced-motion) in `apps/web/src/design-system/tokens.ts`
- [X] T037 [P] {H} Core components (PrimaryButton with `data-primary`, Drawer, Disclosure/"Show all", Chip, Card, Stepper, EmptyState, ErrorNotice) in `apps/web/src/design-system/components/`
- [X] T038 {H} Journey state machine (Describe → Review → Generate → Refine → Export) controlling which surfaces mount in `apps/web/src/journey/machine.ts`
- [X] T039 {H} App shell with global chrome (budget 3) and projects home (budget 2 + chrome) in `apps/web/src/app/`
- [X] T040 [P] {H} UX budget test: count visible focusable controls per route in default state vs `contracts/ui-disclosure.md` in `apps/web/tests/e2e/ux-budget.spec.ts`
- [X] T041 [P] {H} One-primary-action test per route in `apps/web/tests/e2e/primary-action.spec.ts`
- [X] T042 [P] {H} axe-core accessibility suite in `apps/web/tests/a11y/a11y.spec.ts`
- [ ] T043 {H} Disclosure memory (per-user expanded state) in `apps/web/src/state/disclosure.ts` + gateway `User.preferences` _(web localStorage done; gateway `User.preferences` sync pending)_
- [X] T044 {H} Clickable journey on mocks end-to-end test in `apps/web/tests/e2e/journey.spec.ts`

### Shared analysis core & seed knowledge

- [X] T045 {B} Analysis plugin registry (id, version, category, inputs, output_kind, unit, cost_class) in `libs/analysis/pingala_analysis/registry.py`
- [X] T046 [P] {B} Base form metrics (block size/shape, street widths, intersection density, coverage, FSI, height stats, open-space ratio, H:W, orientation entropy) in `libs/analysis/pingala_analysis/form/`
- [X] T047 [P] {B} Unit tests for base form metrics against hand-computed fixtures in `libs/analysis/tests/form/`
- [X] T048 {D} pgvector schema (samples, vectors, metadata, HNSW indexes) in `services/knowledge/migrations/`
- [X] T049 {D} Seed library loader (≈30 curated fabrics with precomputed vectors and licence records) `pingala seed --library seed` in `services/knowledge/src/seed.py`

### Benchmarks & governance (Gate 0 deliverables)

- [X] T050 [P] 10 golden sites (brief, boundary, expert reference design, expected metrics) in `benchmarks/golden-sites/GS-01..GS-10/` _(expert reference designs still to be hand-built)_
- [X] T051 [P] Golden-site regression runner `pingala golden run` in `benchmarks/runner/golden.py`
- [X] T052 [P] Benchmark skeletons: `benchmarks/briefs-300/`, `queries-200/`, `perception-500/`, `codepack-20/`, `hand-measured-20/`
- [X] T053 [P] Source licence review register (per source: access_mode, licence, terms, attribution) in `docs/data-sources.md`
- [ ] T054 Schema freeze: tag UPS v1.0.0, RFC template in `docs/rfcs/0000-template.md` _(RFC template done; freeze tag pending schema RFCs: Brief, PrecedentMatch, CitySample.layers, synthetic-vector flag)_

**Checkpoint**: Quickstart V0 passes — full journey on mocks; streams A–H start in parallel.

---

## Phase 3: User Story 1 — Brief + site to a first 3D district (P1) 🎯 MVP

**Goal**: First-time user goes brief + boundary → reviewed intent → 3D massing → download, with no settings touched.

**Independent Test**: Quickstart V1 on golden site GS-01 with the seed library.

### Tests (write first, must fail)

- [X] T055 [P] [US1] {F} Contract tests `POST /sites`, `/confirm` (repair list, CRS, area bounds) in `services/site/tests/contract/test_sites.py`
- [X] T056 [P] [US1] {E} Contract tests `POST /intents`, `/confirm`, `/explain` in `services/intent/tests/contract/test_intents.py`
- [X] T057 [P] [US1] {G} Kernel determinism property tests (same seed ⇒ same content_hash) in `libs/kernel/tests/test_determinism.py`
- [X] T058 [P] [US1] {G} Stage invariants (valid geometry inside boundary, locks honoured) in `libs/kernel/tests/test_invariants.py`
- [X] T059 [P] [US1] {H} First-time journey E2E (no panel opened, <2 min to first variant) in `apps/web/tests/e2e/first-time-journey.spec.ts` _(journey.spec.ts on mocks + e2e-live/journey-live.spec.ts on real engines)_
- [X] T060 [P] [US1] {H} Export validity tests (3DM/IFC/DXF/glTF/OBJ/GeoJSON parse + layer names) in `services/gateway/tests/integration/test_exports.py` _(every format re-opened with an independent reader: rhino3dm, ezdxf + audit, pygltflib + trimesh, trimesh OBJ, ifcopenshell open + EXPRESS validate (child process), openpyxl, pypdf; layer names, per-layer ids, building attributes, georeference, violation label, provisional notice, repeat-export determinism, restart survival)_

### Site processor (M6)

- [X] T061 [P] [US1] {F} Readers: DXF (ezdxf), 3DM (rhino3dm), KML/GeoJSON (Fiona) in `services/site/src/readers/`
- [X] T062 [P] [US1] {F} DWG via ODA File Converter wrapper in `services/site/src/readers/dwg.py` _(via ODA_CONVERTER_PATH)_
- [X] T063 [US1] {F} Boundary repair (snap, close, make-valid, multipart, unit detection) with repair log in `services/site/src/repair.py`
- [X] T064 [US1] {F} Georeferencing (embedded CRS → map pin + two-point alignment) in `services/site/src/georef.py` _(map-pin confirm; two-point alignment pending)_
- [ ] T065 [US1] {F} Site context fetch (adjacent roads with widths, access points, neighbours) from seed OSM/Overture extracts in `services/site/src/context.py`
- [X] T066 [US1] {F} Sites API + SiteContext state machine in `services/site/src/api.py`

### Knowledge search (M4, minimum for US1)

- [X] T067 [US1] {D} Hybrid search (metadata filters + ANN + re-rank) `POST /search` in `services/knowledge/src/search.py` _(in-process `pingala_knowledge.search`; HTTP service still mock)_
- [X] T068 [US1] {D} Precedent blending `POST /blend` in `services/knowledge/src/blend.py` _(in-process `blend`)_

### Intent engine (M5)

- [X] T069 [US1] {E} Claude client with tools (`search_precedents`, `get_site_limits`, `propose_intent` strict schema) in `services/intent/src/llm.py` _(done as self-hosted Gemma 4 client `local_llm.py` — no external APIs per constitution 1.1.0; rule-based fallback)_
- [X] T070 [US1] {E} Brief → DesignIntent pipeline (extract, retrieve, blend, headline values, summary, assumptions, schema-validation retry) in `services/intent/src/interpret.py` _(done: rules/Gemma brief reader + seed-library retrieval + archetype blend in `builder.py`)_
- [X] T071 [US1] {E} Deterministic conflict detector (brief vs site/user limits) in `services/intent/src/conflicts.py` _(done: `conflicts.py`, incl. code-pack limits)_
- [X] T072 [US1] {E} Explain endpoint (JSON pointer → plain language + provenance) in `services/intent/src/explain.py`
- [X] T073 [US1] {E} Intents API + state machine (draft → awaiting_review → confirmed) in `services/intent/src/api.py`

### Geometry kernel & generator (M7)

- [X] T074 [US1] {G} Kernel core: seeded RNG, canonical ordering, rounding, content hashing in `libs/kernel/pingala_kernel/core.py`
- [X] T075 [US1] {G} Stage 1 access points + road hierarchy in `libs/kernel/pingala_kernel/stages/s1_network.py`
- [X] T076 [US1] {G} Stage 2 attractors (location rules, influence fields) in `libs/kernel/pingala_kernel/stages/s2_attractors.py`
- [X] T077 [US1] {G} Stage 3 blocks + parcel subdivision (offset/skeleton based) in `libs/kernel/pingala_kernel/stages/s3_parcels.py`
- [ ] T078 [US1] {G} CGAL straight-skeleton + height-field nanobind extension in `libs/kernel/cpp/` _(not needed yet: pure-Python kernel runs 12 ha in ~0.6 s; revisit for CGAL roofs)_
- [X] T079 [US1] {G} Stage 4 massing with attractor height fields + stepbacks in `libs/kernel/pingala_kernel/stages/s4_massing.py`
- [X] T080 [US1] {G} Stage 5 street edge (build-to, setbacks, arcades, wall continuity) in `libs/kernel/pingala_kernel/stages/s5_street_edge.py`
- [X] T081 [US1] {G} Stage 6 facade parameters (WWR by level, bays, base-middle-top) in `libs/kernel/pingala_kernel/stages/s6_facade.py`
- [X] T082 [US1] {G} Stage 7 open space + NMT network in `libs/kernel/pingala_kernel/stages/s7_open_space.py`
- [X] T083 [US1] {G} Stage 8 parking allocation in `libs/kernel/pingala_kernel/stages/s8_parking.py`
- [X] T084 [US1] {G} GuidelineRule emission with provenance per stage in `libs/kernel/pingala_kernel/rules.py`
- [X] T085 [US1] {G} `GenerateWorkflow` (stages as activities, stage events with plain-language labels) in `services/generator/src/workflows/generate.py` _(HTTP job API + in-process runner; Temporal activities pending infra)_
- [X] T086 [US1] {G} Variant metrics (FSI achieved, areas by use, open-space %) in `services/generator/src/metrics.py`

### Outputs (M8 backend)

- [X] T087 [P] [US1] {H} Exporters 3DM, IFC4, DXF, glTF, OBJ, GeoJSON with named layers + attributions in `services/gateway/src/exports/` _(`pingala_gateway/exports/`: shared layers Site/Blocks/Plots/Buildings/Streets/Open space/Context; local origin + CRS in every file; glTF is GLB, OBJ ships as model_obj.zip with MTL, IFC4 via an own STEP serializer (IfcOpenShell validates it in tests); 3DM content-stable, all others byte-stable; buildings are full-height prisms, stepbacks as attributes)_
- [X] T088 [P] [US1] {H} Guideline book (HTML templates + SVG rule diagrams → PDF, <30 s) in `services/gateway/src/book/` _(`pingala_gateway/book/`: own dependency-free PDF writer + vector site plan instead of WeasyPrint (needs GTK, not installable on Windows); summary, code checks incl. unchecked limits and violations, guidelines, per-plot areas, provenance; well under 1 s)_
- [X] T089 [P] [US1] {H} Parameter/area sheet XLSX in `services/gateway/src/exports/xlsx.py` _(`pingala_gateway/exports/xlsx.py`: Summary, Areas by use, Plots, Buildings, Streets, Open space, Constraints, About)_
- [X] T090 [US1] {H} `ExportWorkflow` + `/variants/{id}/exports`, `/exports/{id}` in `services/gateway/src/api/exports.py` _(routes in `pingala_gateway/routes/design.py`, in-process job; export fetches the site + code check, writes files and `bundle.json` to object storage so bundles and downloads survive a restart; Temporal workflow pending infra)_
- [X] T091 [US1] {H} SSE project event stream in `services/gateway/src/api/events.py` _(SSE route exists; web polls jobs because EventSource can't send auth headers)_

### Web app — US1 surfaces (per ui-disclosure.md)

- [X] T092 [US1] {H} Step 1 Describe: brief box with example placeholders, site drop zone, "or draw on map" (MapLibre) — budget 4 in `apps/web/src/features/describe/`
- [X] T093 [US1] {H} Inline site confirmation preview (only when repairs/uncertain location) in `apps/web/src/features/describe/SiteConfirm.tsx`
- [X] T094 [US1] {H} Step 2 Review: summary sentence, 3 headline controls, top-3 precedent cards, "Edit by typing", Generate — budget 6 in `apps/web/src/features/review/`
- [X] T095 [US1] {H} 3D viewer (react-three-fiber, instanced meshes, LOD, text-summary alternative) in `apps/web/src/viewer/` _(react-three-fiber viewer with plan fallback)_
- [X] T096 [US1] {H} Step 3 Generate: progressive build + plain-language stage progress, leave-and-return safe in `apps/web/src/features/generate/`
- [X] T097 [US1] {H} "Why?" drawer (rule, source, precedents, weights) — one click in `apps/web/src/features/why/`
- [X] T098 [US1] {H} Step 5 Export: 3 presets (Rhino / Revit-BIM / GIS), Download primary — budget 4 in `apps/web/src/features/export/`
- [X] T099 [US1] {H} Empty states + plain-language error notices for all US1 failure modes (bad file, timeout, generation failure) in `apps/web/src/features/*/states.tsx`
- [X] T100 [US1] Swap mocks → real M4/M5/M6/M7 behind flags; run quickstart V1 and golden GS-01..GS-03 _(intent, site, generator real in-process via `pingala preview`)_

**Checkpoint**: MVP — US1 fully functional and demo-able.

---

## Phase 4: User Story 2 — Hard compliance with local code (P2)

**Goal**: UDCPR/GDCR + user limits as hard constraints; conflicts surfaced; no non-compliant variant presented as valid.

**Independent Test**: Quickstart V3 (20 planner-verified sites).

### Tests

- [X] T101 [P] [US2] {F} Golden code-pack tests (20 sites: FSI incl. road-width-linked, setbacks, heights, coverage, parking) in `benchmarks/codepack-20/test_codepacks.py` _(DCPR citation/example tests in `libs/codepacks/tests`; 20 planner-verified sites still needed)_
- [ ] T102 [P] [US2] {G} Test: no variant with violations has `passed=true`; export 409 without `allow_violations` in `services/generator/tests/integration/test_compliance.py`

### Implementation

- [X] T103 [US2] {F} Rule DSL + evaluator (conditions: zone, plot area, road width, use → HardConstraint with clause refs) in `libs/codepacks/pingala_codepacks/evaluator.py` _(done: `libs/codepacks` evaluator + pack.schema.json + citation tests)_
- [ ] T104 [P] [US2] {F} Maharashtra UDCPR rule files in `libs/codepacks/rules/udcpr/` _(re-scoped 2026-09-17: DCPR 2034 Greater Mumbai first — `libs/codepacks/rules/dcpr/`; UDCPR follows)_
- [ ] T105 [P] [US2] {F} Gujarat GDCR rule files in `libs/codepacks/rules/gdcr/`
- [X] T106 [P] [US2] {F} Generic pack (user FSI/setback/height only, "no local code applied" label) in `libs/codepacks/rules/generic/` _(generic = user limits only)_
- [X] T107 [US2] {F} Constraint merge (stricter wins, `strictest_of`) + buildable envelope in `services/site/src/constraints.py` _(uniform inset envelope; per-edge setbacks pending)_
- [X] T108 [US2] {F} `/sites/{id}/constraints` + `/codepacks` endpoints in `services/site/src/api.py`
- [X] T109 [US2] {F} Jurisdiction auto-suggest from site location in `services/site/src/jurisdiction.py` _(coarse bboxes; Island City/Suburbs split at lat 19.04)_
- [X] T110 [US2] {E} Code-aware conflicts (brief vs code) with max achievable values in `services/intent/src/conflicts.py` _(done in `services/intent/src/pingala_intent/conflicts.py`)_
- [X] T111 [US2] {G} Constraint enforcement as feasibility filter in every kernel stage + ConstraintReport in `libs/kernel/pingala_kernel/constraints.py` _(per-building DCPR checks + code-aware massing, `libs/kernel/.../codecheck.py`)_
- [X] T112 [US2] {H} Describe step: one-click limits + quiet code-pack chip in `apps/web/src/features/describe/Limits.tsx`
- [X] T113 [US2] {H} Review step: conflicts banner (only when present) → choices list in `apps/web/src/features/review/Conflicts.tsx` _(Rules that apply drawer incl. not-checked limits)_
- [X] T114 [US2] {H} Violation label + "Export with violation label" (one click) in `apps/web/src/features/export/Violations.tsx`

**Checkpoint**: US1 + US2 work independently.

---

## Phase 5: User Story 3 — Refine by conversation and direct edits (P3)

**Goal**: Chat edits and direct manipulation update only affected stages in <30 s; locks persist; undo/redo.

**Independent Test**: Quickstart V5.

### Tests

- [ ] T115 [P] [US3] {E} Contract tests `POST /intents/{id}/edits` (text + patch, affected_stages, summary) in `services/intent/tests/contract/test_edits.py`
- [ ] T116 [P] [US3] {G} Partial regeneration equivalence (partial == full regen for same intent/seed) in `services/generator/tests/integration/test_regenerate.py`
- [ ] T117 [P] [US3] {H} Refine E2E (5 chat edits, lock, undo, constraint-breaking edit) in `apps/web/tests/e2e/refine.spec.ts`

### Implementation

- [X] T118 [US3] {E} NL edit → JSON Patch on intent with one-line change summary in `services/intent/src/edits.py` _(rule-based phrases; open-ended edits need the Gemma model)_
- [X] T119 [US3] {E} Stage-impact mapper (UPS path → earliest affected stage) in `services/intent/src/impact.py`
- [ ] T120 [US3] {G} `RegenerateWorkflow` with cached upstream stage outputs in `services/generator/src/workflows/regenerate.py`
- [ ] T121 [US3] {G} Lock handling (road, attractor, height_zone, parcel) across all stages in `libs/kernel/pingala_kernel/locks.py` _(PARTIAL: road and attractor locks in kernel; height-zone/parcel locks and UI pending)_
- [ ] T122 [US3] {H} Edit history, undo/redo stack, versions on each edit in `services/gateway/src/api/edits.py` _(PARTIAL: undo in web session; persisted versions pending)_
- [X] T123 [US3] {H} Step 4 Refine surface: full-bleed viewer, chat box, collapsed headline pill, 3-number summary, Undo, Export — budget 7 in `apps/web/src/features/refine/`
- [ ] T124 [US3] {H} Contextual element mini-menu (Why?, Lock, Move, Paint height; ≤4 actions) in `apps/web/src/viewer/ContextMenu.tsx` _(PARTIAL: building menu with Why?; Lock/Move/Paint actions pending)_
- [ ] T125 [US3] {H} Direct manipulation: drag attractor, paint height zone tools in `apps/web/src/viewer/tools/`
- [X] T126 [US3] {H} "Show all parameters" panel (UPS groups collapsed, ≤3 headline params each) — one click in `apps/web/src/features/parameters/` _(Show all parameters on Review)_

**Checkpoint**: US1–US3 work independently.

---

## Phase 6: User Story 4 — Compare variants (P4)

**Goal**: 10–50 scored, compliant, reproducible variants; gallery and side-by-side compare.

**Independent Test**: Quickstart V6.

### Tests

- [X] T127 [P] [US4] {G} Optimiser tests (N variants, all compliant, Pareto ordering, seed reproducibility) in `services/generator/tests/integration/test_optimiser.py` _(plus the shared mock/real contract test for `strategy: options` and gateway `tests/integration/test_variants.py`)_
- [X] T128 [P] [US4] {H} Gallery + compare E2E in `apps/web/tests/e2e/variants.spec.ts` _(mock; incl. control budgets and axe light/dark; real engines: `tests/e2e-live/variants-live.spec.ts`)_

### Implementation

- [X] T129 [US4] {G} Multi-objective optimiser (NSGA-II over intent-bounded parameter ranges, seeded) in `services/generator/src/optimiser.py` _(`pingala_generator/optimiser.py`: (mu+lambda) NSGA-II, Latin-hypercube exploration streamed as it runs + one improvement round of up to 10 children; constraint-domination puts compliant options first; option provenance carried in `metrics.block_metrics.option` until RFC-0008)_
- [X] T130 [P] [US4] {G} Scores: yield, walkability (network access), daylight proxy in `services/generator/src/scoring/` _(`pingala_generator/scoring/`: yield = achieved vs permissible FSI, kernel walkability/daylight measures, open-space score; compliance is a gate, never a weight)_
- [ ] T131 [US4] {G} Character-match via re-analysis (libs/analysis form + M3 feel on rendered street views) in `services/generator/src/scoring/character.py` _(partial: `scoring/character.py` scores options against the original intent with the kernel's parameter-adherence measure (`evaluate.py`); re-analysis with form + feel vectors still open, needs T132)_
- [ ] T132 [US4] {C} Variant street-view renderer for perception re-analysis in `services/perception/src/render_variant.py`
- [X] T133 [US4] {H} "Make more options" + progressive variant gallery (overall + 3 sub-scores) in `apps/web/src/features/variants/` _(Refine "Options" drawer: make 10/20/50, cards stream in, best 3 first with plan thumbnails, "Show all" for the rest)_
- [X] T134 [US4] {H} Compare view (2–3 synced viewers + difference summary) in `apps/web/src/features/compare/`
- [X] T135 [US4] {H} Promote variant to working design in `services/gateway/src/api/variants.py` _(`pingala_gateway/routes/variants.py`: `POST /variants/{id}/promote` makes the working intent's parameters equal to the option's via a normal intent edit; also `GET /generations/{jobId}/options`)_

**Checkpoint**: US1–US4 work independently.

---

## Phase 7: User Story 5 — Explore precedents (P5)

**Goal**: Natural-language precedent search, filters, fingerprints, pin to brief.

**Independent Test**: Quickstart V7 (search part).

### Tests

- [ ] T136 [P] [US5] {D} Search latency benchmark (p95 <150 ms at 100k synthetic vectors) in `benchmarks/queries-200/test_latency.py`
- [ ] T137 [P] [US5] {D} Relevance benchmark harness (expert top-5 ≥80%) in `benchmarks/queries-200/test_relevance.py`

### Implementation

- [ ] T138 [US5] {D} Text query → feel/form embedding + constraint parsing ("with 6-storey blocks") in `services/knowledge/src/query.py`
- [ ] T139 [US5] {D} Feel↔form mapping model training + `POST /map/feel-to-form` in `services/knowledge/src/mapping/`
- [ ] T140 [US5] {D} Fingerprint read model (headline 4–6 metrics + collapsed groups) in `services/knowledge/src/fingerprint.py`
- [ ] T141 [US5] {H} Precedent explorer (search, 3 filter chips, grid, "Use in a brief") — budget 5 in `apps/web/src/features/explore/`
- [ ] T142 [US5] {H} Fingerprint detail (headline metrics, grouped collapsed sections; advanced: compare, raw table, licences) in `apps/web/src/features/explore/Fingerprint.tsx`
- [ ] T143 [US5] {E} Pinned precedents with editable weights feeding intent in `services/intent/src/interpret.py`

**Checkpoint**: US1–US5 work independently.

---

## Phase 8: User Story 6 — Fingerprint an existing area (P6)

**Goal**: Analyse an existing 0.5–50 ha area and design with its character.

**Independent Test**: Quickstart V7 (fingerprint part) on hand-measured-20.

### Tests

- [ ] T144 [P] [US6] {B} Hand-measured accuracy tests (±5%) in `benchmarks/hand-measured-20/test_accuracy.py`

### Implementation

- [ ] T145 [US6] {B} `POST /fingerprint` async job (acquire context → analyse → FormVector) in `services/fabric/src/fingerprint.py`
- [ ] T146 [US6] {B} Estimated-value flagging propagated to fingerprints in `libs/analysis/pingala_analysis/estimation.py`
- [ ] T147 [US6] {H} "Or analyse an existing area" quiet link → fingerprint view → "Design with this character" in `apps/web/src/features/analyse/`

**Checkpoint**: US1–US6 work independently.

---

## Phase 9: User Story 7 — Build and grow the precedent library (P7)

**Goal**: Lawful acquisition of public data, full analysis catalogue, perception, indexing; 300+ fabrics.

**Independent Test**: Quickstart V8 (10 new samples end-to-end, idempotent re-run, back-fill).

### Tests

- [X] T148 [P] [US7] {A} Idempotency + licence-record tests for `IngestSampleWorkflow` in `services/ingest/tests/integration/test_ingest.py`
- [ ] T149 [P] [US7] {A} Excluded-source audit test (terms forbid automated access ⇒ skipped + logged) in `services/ingest/tests/unit/test_access_modes.py`
- [ ] T150 [P] [US7] {C} Perception correlation benchmark (≥0.7 vs 500-image panel) and WWR ±10% in `benchmarks/perception-500/`

### Data acquisition (M1)

- [X] T151 [US7] {A} SourceAdapter framework (access_mode, licence, attribution, rate limits, DatasetRecord) in `services/ingest/src/adapters/base.py`
- [ ] T152 [P] [US7] {A} OSM + Overture adapters (streets, POIs, land use, footprints) in `services/ingest/src/adapters/osm.py`, `overture.py` _(PARTIAL: OSM via Overpass done; Overture/Microsoft/Google footprints pending)_
- [ ] T153 [P] [US7] {A} Footprints/heights adapters (Microsoft, Google Open Buildings, GHSL, open LiDAR/3D city models e.g. 3D BAG, PLATEAU, CityGML portals) in `services/ingest/src/adapters/buildings/`
- [ ] T154 [P] [US7] {A} Street imagery adapters (Mapillary API, KartaView API; derived-features-only) in `services/ingest/src/adapters/imagery/`
- [ ] T155 [P] [US7] {A} Satellite adapters (Sentinel-2, Landsat) in `services/ingest/src/adapters/satellite/`
- [ ] T156 [P] [US7] {A} Climate (EPW/TMY, ERA5 wind) and population (WorldPop, GHSL) adapters in `services/ingest/src/adapters/climate.py`, `population.py`
- [ ] T157 [P] [US7] {A} Real-estate pricing adapters (licensed feeds, official registries e.g. Maharashtra IGR ready-reckoner) in `services/ingest/src/adapters/pricing/`
- [X] T158 [US7] {A} Tiling, CRS normalisation, height estimation model + estimated flags in `services/ingest/src/normalise.py` _(OSM tags + class/median estimates, flagged)_
- [ ] T159 [US7] {A} `IngestSampleWorkflow` + regional quota tracker in `services/ingest/src/workflows/ingest.py` _(PARTIAL: synchronous `pingala ingest` pipeline; Temporal workflow + quotas pending)_

### Analysis catalogue (M2)

- [ ] T160 [P] [US7] {B} Space syntax (angular integration/choice), parcel grain, street-wall continuity, setback profile in `libs/analysis/pingala_analysis/form/advanced/`
- [ ] T161 [P] [US7] {B} Solar radiation + sunlight hours (pvlib + embree ray casting, EPW sky) in `libs/analysis/pingala_analysis/environment/solar.py`
- [ ] T162 [P] [US7] {B} Sky-view factor, isovists, visibility graph in `libs/analysis/pingala_analysis/spatial/`
- [ ] T163 [P] [US7] {B} Wind proxy (frontal area index, roughness, canyon orientation vs ERA5) + CFD hook in `libs/analysis/pingala_analysis/environment/wind.py`
- [ ] T164 [P] [US7] {B} Tree cover + permeable surface from satellite land-cover in `libs/analysis/pingala_analysis/environment/landcover.py`
- [ ] T165 [P] [US7] {B} Access (distance to public/open space, public place area, transit, walk-sheds) in `libs/analysis/pingala_analysis/access/`
- [ ] T166 [P] [US7] {B} Socio-economic (human density, pricing per m² commercial/residential, POI mix) in `libs/analysis/pingala_analysis/socioeconomic/`
- [ ] T167 [US7] {B} `AnalyseSampleWorkflow` + `BackfillAnalysisWorkflow` in `services/fabric/src/workflows/` _(PARTIAL: `pingala_fabric.analyse` form metrics on real tiles; back-fill workflow pending)_
- [ ] T168 [US7] {B} Performance: 25 ha sample analysis <60 s (profiling + parallel activities) in `services/fabric/src/workflows/analyse.py`

### Perception (M3)

- [ ] T169 [US7] {C} Imagery preprocessing (dedupe, quality filter, facade rectification) in `services/perception/src/preprocess.py`
- [ ] T170 [US7] {C} SigLIP 2 embedding pipeline (GPU worker) in `services/perception/src/embed.py`
- [ ] T171 [US7] {C} Perception heads training/eval (8 dimensions) in `services/perception/src/heads/`
- [ ] T172 [US7] {C} Facade traits (WWR segmentation, rhythm, materials, ground-floor activity) in `services/perception/src/facade.py`
- [ ] T173 [US7] {C} FeelVector + retrieval text description generation in `services/perception/src/feel_vector.py`

### Indexing (M4)

- [ ] T174 [US7] {D} Event consumers (`sample.analysed`, `sample.perceived`) → index vectors + style/climate/region/era tags in `services/knowledge/src/indexer.py` _(PARTIAL: analysed samples in JSON library merged into in-process store; pgvector pending)_
- [ ] T175 [US7] Library growth run to ≥300 fabrics with regional quotas; coverage report in `benchmarks/library/coverage.md` _(PARTIAL: 31 seed (synthetic vectors) + 3 analysed OSM tiles; target 300)_

**Checkpoint**: Library pipeline production-ready; US1–US6 now run on the real library.

---

## Phase 10: User Story 8 — Projects, versions and sharing (P8)

**Goal**: Team collaboration with versions, share links, comments, export history, RBAC.

**Independent Test**: Two org users + one external share-link viewer scenario; version restore reproduces exactly.

### Tests

- [ ] T176 [P] [US8] {H} RBAC + tenant isolation tests (denied access reveals nothing) in `services/gateway/tests/integration/test_rbac.py`
- [ ] T177 [P] [US8] {H} Version restore reproducibility test in `services/gateway/tests/integration/test_versions.py`

### Implementation

- [ ] T178 [US8] {H} Versions API (snapshot intent, variant, locks; restore) in `services/gateway/src/api/versions.py`
- [ ] T179 [US8] {H} Share links (hashed tokens, view/view_comment/view_export, expiry) in `services/gateway/src/api/share.py`
- [ ] T180 [US8] {H} Comments anchored to 3D elements in `services/gateway/src/api/comments.py`
- [ ] T181 [US8] {H} Encryption at rest with per-project keys + training opt-in enforcement in `libs/common/pingala_common/crypto.py`
- [ ] T182 [US8] {H} Web: version history, comments and share (all one click from Refine/Export) in `apps/web/src/features/collab/`
- [ ] T183 [US8] {H} Read-only shared view (viewer + comments only) in `apps/web/src/features/shared-view/`

**Checkpoint**: All user stories independently functional.

---

## Phase 11: Polish, Hardening & Launch Gates (Gate 1 → Gate 2)

- [ ] T184 [P] Analysis overlays (one at a time) under Refine → More → Analysis layers in `apps/web/src/features/overlays/`
- [ ] T185 [P] Imperial units toggle end-to-end in `apps/web/src/state/units.ts` and gateway serializers
- [ ] T186 [P] Public API docs + API keys management in `services/gateway/src/api/keys.py` and `docs/api/`
- [ ] T187 Viewer performance: 60 fps at 5,000 buildings (instancing, LOD, worker decoding) in `apps/web/src/viewer/`
- [ ] T188 Load test: 200 concurrent generation jobs; autoscaling policies in `infra/k8s/` and `benchmarks/load/`
- [ ] T189 [P] Observability dashboards per gate metric and per-stage timings in `infra/observability/`
- [ ] T190 [P] Nightly export validation job (Rhino 8, Revit, AutoCAD, QGIS on Windows runner) in `infra/ci/export-validation/`
- [ ] T191 Security review: SSO, RLS, secrets, encryption, share-link abuse, OWASP ASVS L2 in `docs/security/review.md`
- [ ] T192 Expand golden-site suite from 10 to 50 in `benchmarks/golden-sites/`
- [ ] T193 Intent benchmark: 300 briefs ≥90% valid schema; designer fidelity rating ≥4/5 in `benchmarks/briefs-300/`
- [ ] T194 Moderated usability test (5 first-time users per RC): ≥90% complete brief→download unaided, clarity ≥4.5/5 in `docs/ux/usability-rc1.md`
- [ ] T195 Production infra (Kubernetes CPU/GPU pools, managed Postgres, object storage, backups, 99.5% SLO) in `infra/terraform/`
- [ ] T196 Pilot with 3–5 client projects; capture outcomes vs PRD §10 metrics in `docs/pilot/`
- [ ] T197 Run full quickstart.md validation (V0–V10) and publish Gate 2 report in `docs/gates/gate-2.md`

---

### Added 2026-09-17 (owner decisions: DCPR first, self-hosted model)

- [X] T198 [US2] {F} RFC-0001: add `dcpr` code pack to UPS (v1.1.0) in `docs/rfcs/0001-dcpr-code-pack.md`
- [ ] T199 [US2] {F} Planner verification of every DCPR rule (`review.status: verified`) in `libs/codepacks/rules/dcpr/`
- [X] T200 [US1] {E} ML scaffolding for self-hosted Gemma 4 intent model: dataset builder, QLoRA script, evaluator in `ml/intent/`, plan in `docs/ml/gemma-intent-model.md`
- [ ] T201 [US1] {E} Obtain `gemma-4-12b-it` weights (transformers + GGUF) and run local llama.cpp server; record in `models/MODELS.md`
- [ ] T202 [US1] {E} Designer review of 300 brief labels; first QLoRA run; beat rule-reader baseline on verified val set
- [X] T205 [US2] {F}{G} Check design-dependent code limits (DCPR Reg. 19, 41, 44: building height, use, flat sizes) against each generated variant and report them in its constraint report
- [X] T204 [US2] {G} Kernel: apply side/rear setbacks (DCPR Reg. 41 Table A, height-dependent) and tower/podium massing when setbacks preclude perimeter blocks in `libs/kernel/pingala_kernel/stages/s4_massing.py` _(done; FSI trade-off documented in STATUS.md)_
- [X] T203 {H} In-process real modules for single-machine preview (`<MODULE>_URL=inprocess`) in `services/gateway/src/pingala_gateway/modules.py`

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)** → **Foundational / Gate 0 (Phase 2)** → all user stories.
- **US1 (P1)** is the MVP and the integration spine; start first.
- **US2–US8** start after Gate 0 against mocks and stay independently testable; they integrate with US1 surfaces.
- **Polish (Phase 11)** after desired stories reach their gates.

### User Story Dependencies

| Story | Hard dependency | Soft integration |
|---|---|---|
| US1 | Phase 2 (seed library T049, analysis core T045–T047) | — |
| US2 | Phase 2 | US1 site + generator surfaces |
| US3 | Phase 2; kernel core T074 | US1 Refine entry |
| US4 | Phase 2; kernel stages T075–T083 | US3 regeneration; M3 renderer |
| US5 | Phase 2 (T048–T049) | US1 intent pinning |
| US6 | Phase 2 analysis core | US5 fingerprint view, US1 brief start |
| US7 | Phase 2 | Replaces seed library for US1/US5/US6 |
| US8 | Phase 2 auth (T025) | US1/US3 versions |

### Within Each Story

- Contract/integration tests first (must fail) → models/libs → services → API → UI → mock swap.
- Every UI task must pass T040–T042 (budget, primary action, a11y) before merge.

### Parallel Opportunities (by workstream)

- After Gate 0, streams A–H run concurrently: A (T151–T159), B (T045–T047, T144–T146, T160–T168), C (T132, T169–T173), D (T067–T068, T136–T140, T174), E (T069–T073, T110, T118–T119), F (T061–T066, T101–T109), G (T074–T086, T111, T120–T121, T127–T131), H (web + gateway tasks).
- All tasks marked [P] inside a phase touch different files and can run together.

---

## Parallel Example: User Story 1

```bash
# Tests first (parallel):
Task: "Contract tests POST /sites in services/site/tests/contract/test_sites.py"
Task: "Contract tests POST /intents in services/intent/tests/contract/test_intents.py"
Task: "Kernel determinism property tests in libs/kernel/tests/test_determinism.py"
Task: "First-time journey E2E in apps/web/tests/e2e/first-time-journey.spec.ts"

# Independent implementation (parallel):
Task: "Readers DXF/3DM/KML/GeoJSON in services/site/src/readers/"
Task: "Exporters in services/gateway/src/exports/"
Task: "Guideline book in services/gateway/src/book/"
```

---

## Implementation Strategy

### Gate 0 first (weeks 0–4)

1. Phase 1 + Phase 2 → quickstart V0: whole journey clickable on mocks, UX budgets green.

### MVP spine (US1)

2. Phase 3 → quickstart V1 on GS-01..GS-03 with the seed library. Demo.

### Parallel production build (weeks 4–28)

3. Streams A–H take US2–US8 tasks in parallel, each swapping its mock behind a flag when its module gate passes. Weekly golden-site E2E.

### Hardening & launch (weeks 28–36)

4. Phase 11 → Gate 2 report; launch when PRD §10 targets pass.

---

## Notes

- [P] = different files, no dependencies. Story labels map to spec user stories.
- Constitution I: any task adding a control to a default view must reference its disclosure level in `contracts/ui-disclosure.md`.
- Constitution II: any change to `packages/schema` requires an RFC.
- Commit after each task or logical group; stop at checkpoints to validate stories independently.
