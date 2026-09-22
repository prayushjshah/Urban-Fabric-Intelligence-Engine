<!--
Sync Impact Report (2026-09-22, amendment 6)
- Version change: 2.1.2 → 2.2.0 (MINOR: material expansion of V, which is now scoped to a design
  mode; no principle removed)
- Modified: V. Hard Constraints Win → "V. Hard Constraints Win (Comply Mode) and Honest Baselines".
  Owner direction (2026-09-22): the tool is for people who design AND people who write new policy;
  a statutory code (DCPR) must not silently cap designs by default. Two modes: Explore (default
  for new projects: the code is a baseline, every result is reported against it as a delta and
  never labelled compliant when it is not) and Comply (the code binds, violations fail; today's
  behaviour). Honesty guarantees hold in both modes (specs/003-policy-lab FR-001..FR-003, FR-011,
  FR-024): conflicts always surfaced, nothing shown as compliant with a code it breaks, switching
  modes never relabels an existing design, user limits and Pingala's safety floors always bind,
  and the code's values come only from the code pack's own evaluation, with what it does not
  evaluate said.
- Follow-ups: RFC-0018 (UPS 1.9.0: `DesignMode`, `DesignIntent.mode`, `massing.fsi_basis`,
  `DesignVariant.mode`, `constraint_report.baseline`, `BriefSignals.quantities` / `feel`,
  `ExportBundle.mode` / `baseline_note`); gateway migration 0008 (`projects.mode`, existing projects
  set to comply); kernel `binding_site` + `evaluate.baseline_report`; intent `conflicts.py`
  (`reported_as_baseline`), `density.py`; `pingala_codepacks.baseline.baseline_fsi` (the FSI
  seam); web mode badge and switch (site-rules chip); CLAUDE.md "Hard constraints win".
- Templates: no changes required (plan Constitution Check reads this file at runtime)
- Approval: approved by the owner on 2026-09-22 ("Approve all": constitution 2.2.0, RFC-0016,
  RFC-0018, RFC-0019).

Previous report (amendment 5, 2026-09-21)
- Version change: 2.1.1 → 2.1.2 (PATCH: clarification of VIII; nothing new is sent to any model)
- Modified: VIII. Responsible Data. Owner decision, confirmed by the owner (verbatim): "Pool
  anonymised edit feedback (edit text, options, choices, outcomes) from all organisations into one
  training dataset, on by default, with a per-organisation opt-out. Restricted projects contribute
  choices and outcomes only, never text." Salted hashes replace ids; the pool is disclosed in the
  terms; deleting a project keeps its anonymised records and strips any remaining free text.
  Unchanged: client uploads (site files, documents) are never used for training without explicit
  opt-in.
- Follow-ups: gateway migration 0007 (`edit_turns`, `edit_feedback`; `organisations.
  training_opt_in` default true and set true for existing organisations: the per-organisation
  opt-out); `services/gateway/src/pingala_gateway/edit_feedback.py`; `pingala edits export|stats`;
  public API `POST /edit-turns/{turnId}/feedback`; CLAUDE.md "Responsible data"; the terms of
  service must disclose the pool (owner action).
- Templates: no changes required (plan Constitution Check reads this file at runtime)

Previous report (amendment 4, 2026-09-21)
- Version change: 2.1.0 → 2.1.1 (PATCH: clarification of VIII, no new permission)
- Modified: VIII. Responsible Data. Reading a chat edit needs to know what can be edited, so the
  edit reader may also receive the editable-parameter catalogue: design parameter names (JSON
  path and plain label), current values, units, allowed ranges or options, and flags (locked; who
  set the value; "limited by the building rules" with the cap as a range bound). Still never sent:
  ids, geometry, site files or site data, client documents, brief text, provenance notes, and
  code-pack clause, pack or rule text. Values the code packs decide are still never decided by the
  model: every edit is clamped to the caps and locks deterministically after the reading.
- Owner policy (2026-09-21): chat edits are allowed for restricted-confidentiality projects; their
  edit readings are never cached and the request is not quoted on stored values.
- Follow-ups: `services/intent/src/pingala_intent/edits.py` (catalogue, prompt, apply);
  `claude_code_llm.py` / `gemini_llm.py` / `local_llm.py` (`read_edit`); contract test
  `services/intent/tests/unit/test_edit_llm.py::test_only_the_catalogue_and_edit_text_reach_the_cli`;
  public API `POST /intents/{id}/edits` (200 clarifying question); CLAUDE.md "AI provider".
- Templates: no changes required (plan Constitution Check reads this file at runtime)

Previous report (amendment 3, 2026-09-21)
- Version change: 2.0.0 → 2.1.0 (MINOR: material expansion of VIII for local/internal use only)
- Modified: VIII. Responsible Data (the Claude Code CLI on the owner's own account may read briefs
  and edits on the owner's machine, alongside Gemini; same data boundary); Technology & Platform
  Constraints (Intent: `LLM_PROVIDER=claude_code` for local runs)
- Unchanged: production/SaaS still requires an approved paid provider (Gemini on a paid tier).
- Owner decision (2026-09-21): while Pingala runs on the local machine only, use Claude via the
  locally installed Claude Code CLI instead of Gemini until Gemini billing is sorted.
- Follow-ups: CLAUDE.md "AI provider"; docs/PRD.md; research R6; RFC-0011 (reader id prefix
  `claude-code:` in `BriefReading.reader`); `services/intent/.../claude_code_llm.py`.
- Templates: no changes required (plan Constitution Check reads this file at runtime)

Previous report (amendment 2, 2026-09-17)
- Version change: 1.1.0 → 2.0.0 (MAJOR: redefines VIII's 'no external AI APIs' rule)
- Modified: VIII. Responsible Data (external LLM API allowed for brief/edit reading only, with data
  boundaries); Technology & Platform Constraints (Intent: Google Gemini API; self-hosted Gemma on hold)
- Owner decision: 'hold on Gemma … we will use API only' (Gemini).

Previous report (amendment 1):
- Version change: 1.0.0 → 1.1.0 (MINOR: new data-sovereignty rule; code-pack scope expanded)
- Modified: V. Hard Constraints Win (DCPR 2034 added as first pack); VIII. Responsible Data (no external AI
  APIs; self-hosted models); Technology & Platform Constraints (Intent: self-hosted Gemma 4, not Claude API)
- Templates: no changes required (plan Constitution Check reads this file at runtime)

Previous report:
- Version change: template (unversioned) → 1.0.0
- Principles defined (new):
  I. Calm, Clutter-Free Experience (NON-NEGOTIABLE)
  II. Contract-First Urban Parameter Schema
  III. Traceable, Not Magic
  IV. Deterministic Geometry Core (Own Kernel)
  V. Hard Constraints Win
  VI. Designer Stays in Control
  VII. Gate-Driven Quality
  VIII. Responsible Data
- Added sections: Technology & Platform Constraints; Development Workflow & Quality Gates; Governance
- Removed sections: none
- Templates reviewed: plan-template.md (Constitution Check reads this file at runtime — no edit needed),
  spec-template.md, tasks-template.md (no principle-specific task types required beyond runtime read)
- Deferred TODOs: none
-->

# Pingala 1 (Urban Fabric Intelligence Engine) Constitution

## Core Principles

### I. Calm, Clutter-Free Experience (NON-NEGOTIABLE)

The end user's experience is the primary design constraint for every user-facing surface.

- Every screen MUST have exactly one primary action. Secondary actions are visually subordinate;
  tertiary actions live behind an overflow ("More") or contextual menu.
- Progressive disclosure is mandatory: the default view shows only what the current step of the
  user's journey needs (brief → site → review intent → variants → refine → export). Advanced
  parameters, raw schema values, metrics and debug data MUST be hidden until asked for.
- A first-time user MUST be able to go from brief + site to a first 3D result without opening any
  settings panel, reading documentation, or touching a parameter.
- No screen may show more than 7 (±2) interactive controls in its default state. Parameter groups are
  collapsed by default and expose at most 3 "headline" controls each (e.g. density, height, street
  character) before "Show all".
- Language over knobs: where a change can be expressed in plain language (chat edit), that path is
  offered first; sliders are the refinement path.
- Sensible defaults everywhere; empty states explain the single next step.
- Accessibility: WCAG 2.2 AA, full keyboard operation, visible focus, reduced-motion support.
- Every new UI feature spec MUST state where it lives in the disclosure hierarchy
  (default / one click / advanced) and justify anything placed in the default view.

Rationale: urban design tooling fails users by exposing its entire parameter space at once. The
product's value is speed from intent to defensible massing; clutter destroys that.

### II. Contract-First Urban Parameter Schema

- One canonical, versioned Urban Parameter Schema (JSON Schema + Protobuf) defines CitySample,
  FormVector, FeelVector, DesignIntent, SiteContext, DesignVariant and ExportBundle.
- Every module (M1–M8) reads and writes only schema objects across its boundary. No private
  cross-module formats.
- Schema v1 is frozen at Gate 0; changes go through a written RFC, a version bump and updated
  fixtures. Breaking changes require a MAJOR version and a migration.
- Every module MUST ship a mock that returns schema-valid fixtures, so any module can be built and
  tested before its dependencies exist.

### III. Traceable, Not Magic

- Every generated rule, parameter value and guideline MUST carry provenance: source
  (precedent / code pack / user), precedent IDs and blend weights.
- The user-facing explanation is available on demand ("Why?") but never forced into the default view
  (see Principle I).
- LLM output MUST be structured (schema-validated JSON) and its reasoning summarised for the user.

### IV. Deterministic Geometry Core (Own Kernel)

- The LLM interprets intent; all geometry is generated by our own deterministic kernel
  (open-source foundations such as OCCT/CGAL/Shapely). Rhino.Compute MUST NOT be used.
- Same DesignIntent + SiteContext + seed + versions MUST produce byte-identical geometry.
- Every DesignVariant stores schema version, model versions, kernel version, seed and precedent IDs.

### V. Hard Constraints Win (Comply Mode) and Honest Baselines

- Every project, intent and variant is in one of two design modes, always visible and recorded on
  each object: **Explore** (the default for new projects) or **Comply**.
- **Comply mode:** local code packs (v1, in order: Greater Mumbai DCPR 2034, Maharashtra UDCPR,
  Gujarat GDCR) and user limits are hard constraints that override any stylistic match. No variant
  that violates a hard constraint may be shown as valid or exported without an explicit violation
  label.
- **Explore mode:** statutory code packs are not binding. Designs are made without them and every
  result is reported against the code as a baseline delta (e.g. "FSI 7.1 · DCPR allows 2.4 here ·
  +196%"). Going beyond the code is information ("exceeds DCPR"), not a violation that fails the
  design, and such a design is never labelled compliant with that code.
- In both modes (honesty guarantees, non-negotiable):
  - user limits and Pingala's safety floors (spacing that scales with height, workable streets,
    every building has a height) are hard constraints;
  - conflicts with the code MUST be surfaced in plain language with the affected rules — never
    silently resolved or silently applied;
  - nothing is ever presented as compliant with a code it breaks, on any screen, export or share;
  - switching modes never changes the compliance label of an existing design;
  - the code's values come only from the code pack's own evaluation, never typed in, and what the
    pack does not evaluate yet is said next to the value.

### VI. Designer Stays in Control

- Every generated parameter is editable; user locks (roads, attractors, height zones) persist across
  regenerations.
- Intent review before generation is mandatory (the user confirms the interpreted brief).
- Exports MUST be clean, layered and open without repair in Rhino 8, Revit (IFC), AutoCAD and QGIS.

### VII. Gate-Driven Quality

- Each module has a measurable "ready when" gate (PRD §5); a module is not production-ready until it
  passes its gate on the agreed benchmark.
- Contract tests are required for every schema object and module boundary. Tests for a contract are
  written before its implementation.
- A golden-site regression suite (10 sites at Gate 0, 50 at launch) runs on every release; regressions
  block release.
- UI changes require an end-user flow test for the core journey and an accessibility check.

### VIII. Responsible Data

- Every acquired dataset (street imagery, satellite, 3D models, footprints, pricing, etc.) records its
  source, licence, terms and acquisition date. Sources whose terms forbid automated collection are
  used only via official APIs or excluded.
- Imagery is used for derived features only; OSM attribution is carried into exports.
- Client uploads are encrypted at rest, isolated per project and never used for training without
  explicit opt-in.
- External AI use is limited to ONE approved provider (Google Gemini API) and ONE purpose: reading
  design briefs and chat edits into structured signals (and plain-language explanations). Only brief
  and edit text may be sent. Site files, boundaries, client documents, code-pack decisions and
  geometry are never sent, and no hard limit is ever decided by the model.
- The API key lives only in environment secrets (never in the repository), the account must be on a
  paid tier whose terms exclude training on our prompts, and every call records model and version.
- Local/internal exception (2.1.0): on the owner's own machine only, the locally installed Claude
  Code CLI, signed in with the owner's own account, may be used as the brief/edit reader alongside
  Gemini. The same boundary applies: only brief and edit text (with the fixed prompt and output
  schema) is sent; the CLI runs without tools, MCP servers or project files, and Pingala never
  handles its credentials. Production and SaaS deployments still require an approved paid provider.
- Chat edits (2.1.1 clarification): to read an edit, the reader may also receive the
  editable-parameter catalogue: design parameter names, current values, units, allowed ranges or
  options and flags (locked; who set it; "limited by the building rules" with the cap as a range
  bound). Nothing else: no ids, geometry, site data, client documents, brief text, provenance notes
  or code clause text. Every proposed change is clamped to locks and hard limits deterministically
  afterwards; the model never decides a limit.
- Edit feedback pool (2.1.2 clarification, owner decision 2026-09-21): "Pool anonymised edit
  feedback (edit text, options, choices, outcomes) from all organisations into one training
  dataset, on by default, with a per-organisation opt-out. Restricted projects contribute choices
  and outcomes only, never text." The pool keeps salted hashes instead of ids (organisation,
  project, user), is disclosed in the terms, and keeps its anonymised records when a project is
  deleted, with any remaining free text stripped. The opt-out is `Organisation.training_opt_in`
  (default on). Client uploads (site files, documents) are still never used for training without
  explicit opt-in. Nothing new is sent to any model.
- All other models (perception, embeddings, estimators) stay self-hosted. Adding any other external AI
  service requires a constitution amendment.

## Technology & Platform Constraints

- Backend: Python (FastAPI) services, job queue (Temporal or Celery), PostGIS, object storage.
- Geo & analysis: GeoPandas, Shapely, momepy, OSMnx; analyses are plugins in an extensible metric
  registry (solar, isovist, wind proxy, tree cover, permeability, density, access, pricing, …).
- Vector store: pgvector or Qdrant with metadata filters.
- Intent: Google Gemini API (`gemini-flash-latest`, schema-constrained JSON output) for brief and edit
  reading, with the deterministic rule-based reader as fallback when the API is unavailable. For
  local runs on the owner's machine only, `LLM_PROVIDER=claude_code` uses the Claude Code CLI
  instead (VIII, 2.1.0). The self-hosted Gemma 4 path is on hold (code kept, not used).
- Geometry: own kernel (Python/C++ on OCCT/CGAL). No Rhino.Compute.
- Frontend: React + TypeScript, three.js / deck.gl viewer, MapLibre for site picking; a single design
  system with tokens, light and dark themes.
- Exports: rhino3dm, IfcOpenShell, ezdxf, glTF writer, PDF renderer, XLSX.
- Scope: 0.5–50 ha sites; code packs DCPR 2034 (Greater Mumbai), UDCPR and GDCR in v1; metric units
  default, imperial toggle.
- Delivery target: production-ready commercial SaaS (SSO, RBAC, 99.5% availability, tracing).

## Development Workflow & Quality Gates

- Spec-driven: every feature flows constitution → `/speckit-specify` → `/speckit-clarify` (when
  ambiguous) → `/speckit-plan` → `/speckit-tasks` → `/speckit-implement`.
- Every plan MUST pass the Constitution Check, with explicit answers for Principle I (disclosure
  placement) and Principle II (schema objects touched).
- Parallel build: modules are developed in independent workstreams against mocks; real services
  replace mocks behind feature flags once their gate passes.
- Weekly end-to-end run on the golden sites; results published to the quality dashboard.
- Code review verifies: schema compliance, provenance, determinism, constraint handling, UX
  disclosure placement, accessibility and data licence records.

## Governance

- This constitution supersedes other practices. Where a spec or plan conflicts with it, the
  constitution wins until amended.
- Amendments require a written proposal, owner approval (@Prayush), a version bump and a Sync Impact
  Report. Versioning: MAJOR for principle removal/redefinition, MINOR for new principles or material
  expansion, PATCH for clarifications.
- Any complexity or deviation from a principle MUST be justified in the plan's Complexity Tracking
  table.
- Compliance is reviewed at every Gate (0, 1, 2) and at each release.
- Source requirements: `docs/PRD.md`.

**Version**: 2.2.0 | **Ratified**: 2026-09-17 | **Last Amended**: 2026-09-22
