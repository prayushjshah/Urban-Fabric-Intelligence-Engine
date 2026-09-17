# Pingala 1 — Urban Fabric Intelligence Engine

Spec-driven project (GitHub Spec Kit). Read before working:

- Constitution (non-negotiable rules): `.specify/memory/constitution.md`
- PRD: `docs/PRD.md`
- Active feature: `specs/001-urban-fabric-engine/` (spec, plan, research, data-model, contracts, quickstart, tasks)

## Rules that matter most

- **Clutter-free UX (Principle I)**: one primary action per screen, progressive disclosure, default
  views ≤ 9 controls, chat edits before sliders. Every UI change must follow
  `specs/001-urban-fabric-engine/contracts/ui-disclosure.md`.
- **Contract first**: modules talk only via the Urban Parameter Schema in `packages/schema`; changes need an RFC.
- **Own geometry kernel** in `libs/kernel` — never Rhino.Compute. Output must be deterministic per seed.
- **Hard constraints win**: UDCPR / GDCR code packs only in v1; conflicts are surfaced, never silent.
- **Responsible data**: every dataset records source, licence, terms and date.

## Workflow

`/speckit-specify` → `/speckit-clarify` → `/speckit-plan` → `/speckit-tasks` → `/speckit-analyze` → `/speckit-implement`

## Environment

Windows 11; Python via `uv` (target 3.12); Node 22 + pnpm required for `apps/web` (not yet installed);
Docker for PostGIS/pgvector, Temporal, MinIO, Redis.
