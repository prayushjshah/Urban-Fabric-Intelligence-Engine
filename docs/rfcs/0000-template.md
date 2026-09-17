# RFC NNNN: <short title>

<!--
Copy to docs/rfcs/NNNN-short-title.md (next free number). Required for ANY change to the Urban
Parameter Schema (packages/schema) after the Gate 0 freeze — constitution II. Keep it short and
concrete; link to the PR that implements it.
-->

| Field | Value |
|---|---|
| Status | Draft / In review / Approved / Rejected / Implemented |
| Author(s) | |
| Schema owner reviewer | |
| Created | YYYY-MM-DD |
| Target UPS version | e.g. 1.1.0 |
| Implementation PR | |

## 1. Motivation

What problem does this solve? Which module (M1–M8) or user story needs it, and why can it not be
done without a schema change? Include the evidence (failing benchmark, designer feedback, new
analysis in the catalogue, code-pack requirement).

## 2. Proposed change

Describe the change precisely:

- Objects and files touched (e.g. `design-intent.schema.json` → `DesignIntent.massing`)
- New / changed / removed fields with type, unit, range, required-ness and default
- Provenance: how the new values carry `Provenance` (constitution III)
- JSON Schema diff (paste the relevant fragment)

```json
{
}
```

## 3. Semver impact

Tick one and justify (see `specs/001-urban-fabric-engine/contracts/urban-parameter-schema.md`):

- [ ] **PATCH** — description / docs only
- [ ] **MINOR** — new optional field, or new enum value behind a feature flag
- [ ] **MAJOR** — new required field, removed field, changed unit or meaning

## 4. Migration

- Data migration for stored objects (variants, intents, fingerprints, vector store rows)
- Dual-read window (MAJOR: one release) and how receivers reject unsupported versions
  (`UNSUPPORTED_SCHEMA_VERSION`)
- Re-index / back-fill needs (e.g. FormVector `feature_index_version` bump)
- Rollback plan

## 5. Fixtures

- New valid fixtures (≥ 3) and invalid fixtures (≥ 5) added to `packages/schema/fixtures/`
- `pingala_schema.factories` updates
- Regenerated bindings: Pydantic, Protobuf, TypeScript

## 6. Consumers affected

| Consumer | Impact | Owner | Contract tests updated |
|---|---|---|---|
| M1 ingest | | | [ ] |
| M2 fabric / `libs/analysis` | | | [ ] |
| M3 perception | | | [ ] |
| M4 knowledge | | | [ ] |
| M5 intent | | | [ ] |
| M6 site / `libs/codepacks` | | | [ ] |
| M7 generator / `libs/kernel` | | | [ ] |
| M8 gateway / `apps/web` | | | [ ] |
| Public API (OpenAPI) / exports | | | [ ] |

UX impact: does the change surface in the UI? If so, state its disclosure level (default / one click /
advanced) per `contracts/ui-disclosure.md` (constitution I).

## 7. Alternatives considered

## 8. Approval

- [ ] Schema owner approval
- [ ] Owners of every affected consumer acknowledged
- [ ] Product owner approval (@Prayush) for MAJOR changes
- [ ] Golden-site suite and all contract tests green on the implementation PR

| Role | Name | Decision | Date |
|---|---|---|---|
| Schema owner | | | |
| Product owner | | | |
