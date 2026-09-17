# Quickstart & Validation Guide: Pingala 1

How to prove the feature works end-to-end. Implementation details live in `tasks.md`.

## Prerequisites

- Python 3.12 (`uv python install 3.12`), uv ≥ 0.11
- Node.js ≥ 22 + npm (dev host: Node 24 installed per-user via `uv tool install nodejs-wheel`)
- Docker Desktop (PostGIS + pgvector, Temporal, MinIO, Redis)
- Optional: local Gemma 4 server (`LOCAL_LLM_URL`, see `docs/ml/gemma-intent-model.md`); without it the intent engine uses rule-based brief reading. ODA File Converter (DWG) for site tests
- Seed data: `benchmarks/golden-sites/` (10 sites), seed library (≈ 30 fabrics)

## Setup

```bash
uv sync --all-packages
npm install
docker compose -f infra/dev/docker-compose.yml up -d
uv run pingala db migrate
uv run pingala seed --library seed --golden-sites
```

## Validation scenarios

### V0 — Contract & mocks (Gate 0)

```bash
uv run pytest packages/schema services/*/tests/contract
PINGALA_MOCKS=all npm run -w apps/web e2e -- journey.spec.ts
```

Expected: all fixtures validate; every mock passes its module's contract tests; the full UI journey
(Describe → Export) completes on mocks. Refs: [UPS contract](./contracts/urban-parameter-schema.md),
[module interfaces](./contracts/module-interfaces.md).

### V1 — Core journey (User Story 1)

```bash
npm run -w apps/web e2e -- first-time-journey.spec.ts
```

Steps the test performs as a first-time user: enter golden brief GS-01, drop `GS-01/boundary.dxf`,
accept the intent, wait for the first variant, download "For Rhino".
Expected: intent card < 30 s with 3 headline numbers + top-3 precedents; first variant < 2 min
(25 ha); no settings/parameter panel opened; downloaded 3DM + PDF valid.

### V2 — Clutter-free budgets (Principle I)

```bash
npm run -w apps/web test:ux-budget
npm run -w apps/web test:a11y
```

Expected: every route ≤ its control budget in [ui-disclosure.md](./contracts/ui-disclosure.md), exactly
one primary action per route, zero serious/critical axe violations.

### V3 — Compliance (User Story 2)

```bash
uv run pytest libs/codepacks/tests benchmarks/codepack-20
```

Expected: FSI, setbacks, heights, coverage, parking match planner-verified values on 20 sites; every
brief/code conflict appears in `DesignIntent.conflicts`; no non-compliant variant has `passed = true`.

### V4 — Determinism & generation gate (M7)

```bash
uv run pytest libs/kernel/tests -m determinism
uv run pingala bench generate --site GS-05 --runs 3
```

Expected: identical `content_hash` for same seed across runs; 25 ha < 90 s; character match ≥ 0.8.

### V5 — Refine (User Story 3)

```bash
npm run -w apps/web e2e -- refine.spec.ts
```

Expected: 5 chat edits each < 30 s with one-line change summary; locked road unchanged after
regeneration; undo restores prior state; constraint-breaking edit is explained and not applied silently.

### V6 — Variants (User Story 4)

```bash
uv run pingala bench variants --site GS-02 --n 20
```

Expected: 20 compliant, scored variants streamed progressively; compare view shows 2–3 synced views.

### V7 — Precedents & fingerprint (User Stories 5–6)

```bash
uv run pingala bench search --suite benchmarks/queries-200
uv run pingala bench fingerprint --suite benchmarks/hand-measured-20
```

Expected: p95 < 150 ms at 100k vectors; expert top-5 relevance ≥ 80%; metrics within ±5%; estimated values flagged.

### V8 — Library build (User Story 7)

```bash
uv run pingala ingest --tile benchmarks/tiles/pune-kasba.geojson
uv run pingala ingest --tile benchmarks/tiles/pune-kasba.geojson   # re-run
uv run pingala analyses backfill --analysis env.solar.annual_radiation
```

Expected: every dataset has a licence record; excluded sources logged as skipped; re-run adds no
duplicates; back-fill adds the metric to all samples without re-acquisition.

### V9 — Exports (M8 gate)

Run the nightly Windows validation job (`infra/ci/export-validation`) which opens exports in Rhino 8,
Revit, AutoCAD and QGIS. Expected: ≥ 98% open without repair; guideline book < 30 s; OSM attribution present.

### V10 — Golden-site regression

```bash
uv run pingala golden run --suite benchmarks/golden-sites
```

Expected: scores vs. expert reference designs do not regress versus the previous release.
