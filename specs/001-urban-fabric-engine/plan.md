# Implementation Plan: Pingala 1 — Urban Fabric Intelligence Engine

**Branch**: `001-urban-fabric-engine` | **Date**: 2026-09-17 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/001-urban-fabric-engine/spec.md`; source PRD `docs/PRD.md`

## Summary

Build a production SaaS that turns a natural-language brief and a site boundary into a compliant,
traceable urban design (street network → parcels → massing → facade rules) with 3D exports and a
guideline book. The system is eight services (M1–M8) communicating only through a frozen, versioned
**Urban Parameter Schema (UPS)**. Knowledge is built offline by acquiring public city data, running an
extensible analysis catalogue (form, feel, environmental, socio-economic) and storing fingerprints in
a vector store. Online, a self-hosted LLM intent engine (fine-tuned Gemma 4 12B, schema-constrained output; no external APIs) matches precedents and
emits a `DesignIntent`; a site processor applies DCPR 2034 / UDCPR / GDCR as hard constraints; our own deterministic
geometry kernel (no Rhino.Compute) generates scored variants; a clutter-free, progressive-disclosure
web app lets designers review, refine by chat and export.

Delivery follows the PRD's parallel build: Gate 0 freezes UPS + mocks for every module; eight
workstreams then build to production gates independently.

## Technical Context

**Language/Version**: Python 3.12 (services, analysis, kernel); C++20 via nanobind for kernel hot
paths; TypeScript 5.x (web app)

**Primary Dependencies**: FastAPI, Pydantic v2, Temporal (workflows), GeoPandas/Shapely 2/pyproj,
momepy, OSMnx, networkx/igraph, OCP (OpenCascade bindings), CGAL (straight skeleton, via C++ ext),
trimesh + embreex (ray casting), pvlib (sun positions), PyTorch + open_clip/SigLIP 2, pgvector,
llama.cpp server / vLLM (local Gemma 4 inference, JSON-schema constrained), PEFT/TRL QLoRA (fine-tuning), IfcOpenShell, rhino3dm (file I/O only), ezdxf,
pygltflib, WeasyPrint, openpyxl; React 19, Vite, react-three-fiber/three.js, deck.gl, MapLibre GL,
Radix UI primitives, TanStack Query, Zustand

**Storage**: PostgreSQL 16 + PostGIS + pgvector; S3-compatible object storage (datasets, imagery-derived
features, exports); Redis (cache, rate limiting)

**Testing**: pytest + hypothesis (property tests for kernel determinism) + schemathesis (API
contract); Vitest + Testing Library; Playwright (E2E core journey) + axe-core (accessibility);
golden-site regression harness

**Target Platform**: Linux containers on Kubernetes (CPU + GPU node pools); evergreen desktop browsers

**Project Type**: Web service (multi-service backend) + web application + public API

**Performance Goals**: brief → first variant < 2 min (25 ha); chat edit < 30 s; intent card < 30 s;
precedent query p95 < 150 ms at 100k vectors; 25 ha analysis < 60 s; guideline book < 30 s; viewer
60 fps at 5,000 buildings

**Constraints**: byte-identical geometry per seed; 100% hard-constraint compliance; WCAG 2.2 AA; ≤ 9
controls in any default view; licence record on every dataset; client data encrypted and isolated;
no Rhino.Compute

**Scale/Scope**: 0.5–50 ha sites; ≥ 300 fabrics at launch (vector store sized for 100k); 200
concurrent generation jobs; 99.5% availability; 3 code packs (DCPR 2034, UDCPR, GDCR); ~150 base form features,
analysis catalogue designed for ~1,500

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| # | Principle | How this plan complies | Status |
|---|---|---|---|
| I | Calm, clutter-free experience | Journey is a 5-step stepper, one primary action per step; [ui-disclosure contract](./contracts/ui-disclosure.md) assigns every feature to default / one-click / advanced; control-count lint + Playwright check enforces ≤ 9 default controls; chat-first editing | PASS |
| II | Contract-first schema | `packages/schema` holds UPS (JSON Schema source of truth → Protobuf + Pydantic + TS types generated); every service has a mock in `services/*/mock`; contract tests per boundary | PASS |
| III | Traceable, not magic | `Provenance` object required on every rule/parameter in UPS; "Why?" drawer in UI; LLM calls use strict tool schemas | PASS |
| IV | Deterministic own kernel | `libs/kernel` (Shapely/OCP/CGAL), seeded PCG64 RNG passed explicitly, no wall-clock or set-ordering dependence; hypothesis determinism tests; no Rhino.Compute anywhere | PASS |
| V | Hard constraints win | `libs/codepacks` declarative rules with clause refs; generator treats them as feasibility filters, never objectives; `ConstraintReport` mandatory on variants | PASS |
| VI | Designer in control | Mandatory intent review state in workflow; `Lock` objects in UPS honoured by every stage; export validation in Rhino 8/Revit/AutoCAD/QGIS | PASS |
| VII | Gate-driven quality | Per-module gate benchmarks in `benchmarks/`; golden-site suite (10 → 50) in CI; contract tests first | PASS |
| VIII | Responsible data | `DatasetRecord` (source, licence, terms, date) required by ingestion; source adapters declare `allowed_access` (api / bulk / excluded); derived-features-only store for imagery | PASS |

**Post-design re-check (after Phase 1)**: PASS — data model, contracts and quickstart introduce no
violations. One justified complexity item below.

## Project Structure

### Documentation (this feature)

```text
specs/001-urban-fabric-engine/
├── plan.md              # This file
├── research.md          # Phase 0 decisions
├── data-model.md        # Phase 1 entities (UPS v1 objects)
├── quickstart.md        # Phase 1 validation guide
├── contracts/
│   ├── urban-parameter-schema.md   # UPS v1 contract (groups, objects, rules)
│   ├── module-interfaces.md        # M1–M8 service boundaries + events
│   ├── public-api.openapi.yaml     # Public REST API v1
│   └── ui-disclosure.md            # UX contract: journey, disclosure levels, control budgets
├── checklists/requirements.md
└── tasks.md             # Phase 2 (/speckit-tasks)
```

### Source Code (repository root)

```text
packages/
└── schema/                    # UPS v1: JSON Schema (source), generated protobuf / pydantic / TS
    ├── jsonschema/
    ├── proto/
    ├── python/pingala_schema/
    ├── ts/
    └── fixtures/              # canonical valid/invalid fixtures per object

libs/
├── kernel/                    # M7 geometry kernel (own): network, parcels, massing, facade params
│   ├── pingala_kernel/
│   ├── cpp/                   # nanobind extensions (CGAL skeleton, fast height fields)
│   └── tests/
├── analysis/                  # shared analysis catalogue (used by M2 and M7 re-analysis)
│   ├── pingala_analysis/{form,environment,spatial,access,socioeconomic}/
│   └── tests/
├── codepacks/                 # DCPR 2034, UDCPR, GDCR declarative rules + evaluator
│   ├── rules/{udcpr,gdcr}/
│   ├── pingala_codepacks/
│   └── tests/
└── common/                    # config, logging, tracing, storage, auth helpers

services/
├── ingest/        # M1 data acquisition (source adapters, DatasetRecord, tiling)
├── fabric/        # M2 form + environmental analysis workers
├── perception/    # M3 imagery embeddings + perception heads (GPU)
├── knowledge/     # M4 vector store, hybrid search, blending, form↔feel mapping
├── intent/        # M5 brief parsing, retrieval, conflict resolution, intent diffs (local Gemma 4 + rule-based fallback)
├── site/          # M6 boundary ingest/repair, georeference, context, code-pack application
├── generator/     # M7 Temporal workflows over libs/kernel, optimiser, variant scoring
└── gateway/       # M8 public API, auth/RBAC, projects, exports, guideline book
    each service: src/, mock/, tests/{contract,integration,unit}/, Dockerfile

apps/
└── web/           # M8 web app (React + TS)
    ├── src/{app,journey,features,components,design-system,viewer,state,api}/
    └── tests/{unit,e2e,a11y}/

benchmarks/        # gate benchmarks: golden-sites/, briefs-300/, queries-200/, perception-500/, codepack-20/
infra/             # k8s manifests/helm, terraform, CI pipelines, observability dashboards
docs/              # PRD, ADRs, RFCs for schema changes
```

**Structure Decision**: Monorepo with a Python `uv` workspace (packages, libs, services) and a `pnpm`
workspace (apps/web, packages/schema/ts). Services map 1:1 to PRD modules so the eight workstreams
own separate directories; shared logic that two modules need (analysis catalogue used by M2 and by M7
re-analysis; schema) lives in `libs/` and `packages/` to avoid duplication.

## Delivery Phasing (maps to PRD §9)

| Phase | Weeks | Output | Exit criterion |
|---|---|---|---|
| Gate 0 — Contract freeze | 0–4 | UPS v1 frozen, OpenAPI v1, mocks for M1–M8, UI disclosure contract + clickable journey on mocks, 10 golden sites, benchmarks agreed, legal review of sources | Full journey runs end-to-end on mocks |
| Parallel streams A–H | 4–28 | Each module to its "ready when" gate; mocks swapped behind feature flags | Gate 1: all module gates pass |
| Hardening + pilot | 28–36 | Load tests, security review, 3–5 client pilots, golden suite 50 | Gate 2: §10 launch targets pass |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| 8 services + 3 shared libs (beyond a simple web app) | PRD mandates parallel production build by 8 independent teams with separate gates and scaling profiles (GPU perception, CPU generation, API) | A monolith would couple release gates and block independent scaling to 200 concurrent jobs |
| C++ extensions in kernel | 25 ha generation < 90 s and CGAL straight-skeleton roofs are not achievable in pure Python | Pure Shapely/Python measured too slow for height fields and skeletons at 5,000 buildings |
