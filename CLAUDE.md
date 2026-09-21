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
- **Hard constraints win**: code packs DCPR 2034 (Mumbai, first), UDCPR, GDCR; conflicts are surfaced, never silent.
- **AI provider**: brief/edit reading uses the Google Gemini API (constitution 2.1.0). For local/internal use
  only, the Claude Code CLI on the owner's own account may read briefs and chat edits instead (`LLM_PROVIDER=claude_code`,
  `services/intent/src/pingala_intent/claude_code_llm.py`); production/SaaS still needs an approved paid
  provider. Only brief and edit text may be sent (constitution 2.1.1: chat edits also send the editable-parameter
  catalogue, i.e. parameter names, current values, ranges and flags; `services/intent/.../edits.py`); never ids,
  site files, client documents, brief text with an edit, or code clause text. Key
  only in `.env` (`GEMINI_API_KEY`), never in the repo; Pingala never handles Claude credentials. Self-hosted
  Gemma is on hold.
- **Responsible data**: every dataset records source, licence, terms and date.
- **Edit feedback pool** (constitution 2.1.2): anonymised chat-edit feedback (edit text, options, choices,
  outcomes) from all organisations goes into one training dataset, on by default, with a per-organisation
  opt-out (`Organisation.training_opt_in`). Restricted projects contribute choices and outcomes only, never
  text; salted hashes replace ids; deleting a project strips its pooled text. Client uploads are never used
  for training without explicit opt-in. `pingala edits export|stats`; code in
  `services/gateway/src/pingala_gateway/edit_feedback.py`.

## Workflow

`/speckit-specify` → `/speckit-clarify` → `/speckit-plan` → `/speckit-tasks` → `/speckit-analyze` → `/speckit-implement`

## Environment

Windows 11; Python via `uv` (3.12); Node 24 + npm installed per-user via `uv tool install nodejs-wheel`
(`~/.local/bin`); GPU RTX 5070 12 GB; Docker not installed (dev runs on SQLite + in-process jobs).
DCPR source text: `docs/codes/DCPR-2034-clean.md`. Gemma files under `D:\P1_QWIT\`.

## Testing

Run `uv run python scripts/test_all.py` (one package per process). Don't run all Python suites in a
single pytest process on Windows: rasterio's GDAL/GEOS and Shapely's GEOS can crash together.
Sync with `uv sync --all-packages --all-extras` so heavy data extras stay installed.
