# RFC 0011: `claude-code:` reader prefix in `BriefReading.reader`

| Field | Value |
|---|---|
| Status | In review (implemented on the feature branch; needs schema owner approval before merge) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-21 |
| Target UPS version | 1.4.0 — folded into the 1.4.0 bump with RFC-0012 (`UPS_VERSION = "1.4.0"`); it was first implemented without a bump |
| Implementation PR | `feat(intent): Claude Code CLI as local brief reader (constitution 2.1.0)` |

## 1. Motivation

Owner decision (2026-09-21), constitution 2.1.0 VIII: while Pingala runs only on the owner's machine,
briefs are read by the locally installed Claude Code CLI (owner's own account) until Gemini billing is
sorted (`services/intent/src/pingala_intent/claude_code_llm.py`, `LLM_PROVIDER=claude_code`).

Every reading records its reader chain (RFC-0003): `BriefReading.reader` and
`DesignIntent.version_stamp.intent_model`. The pattern only allows `gemini:` and `local:` model
prefixes, so an intent read by the CLI (`claude-code:default+rules:brief-reader-v1`) fails validation
(`VALIDATION_FAILED`) and the brief cannot be read at all.

## 2. Proposed change

`brief.schema.json` → `BriefReading.reader`: add `claude-code` to the allowed model prefixes.
The model part is `default` when the CLI chooses its own model, else the `--model` value
(e.g. `claude-code:sonnet+rules:brief-reader-v1`).

```json
"reader": {
  "type": "string",
  "pattern": "^((gemini|claude-code|local):[A-Za-z0-9._-]+\\+)?rules:[a-z0-9-]+$"
}
```

No other field changes. Provenance is unchanged: the reader chain is the provenance of the reading.

## 3. Semver impact

- [ ] **PATCH**
- [x] **MINOR**: the pattern accepts one more value (like a new enum value); every stored document
  stays valid. Older receivers that validate a new `claude-code:` reading would reject it, which is
  acceptable because the provider is local-only and never leaves the owner's machine.
- [ ] **MAJOR**

## 4. Migration

Nothing to migrate. Rollback: switch `LLM_PROVIDER` back to `gemini`/`rules`; stored readings with
the `claude-code:` prefix stay valid under this schema.

## 5. Fixtures

- New valid fixture `BriefReading/valid/claude-code-and-rules.json`
  (`pingala_schema.factories.CLAUDE_CODE_READER`). The existing invalid fixture `bad-reader`
  (`gpt-4+rules`) still fails.
- Regenerated bindings: Pydantic and TypeScript (description only in TS); Protobuf unchanged.

## 6. Consumers affected

| Consumer | Impact | Owner | Contract tests updated |
|---|---|---|---|
| M5 intent | Writes `claude-code:` readings when `LLM_PROVIDER=claude_code` | intent | [x] `tests/unit/test_claude_code.py` |
| M8 gateway / `apps/web` | None (reader shown as stored; no prefix logic) | gateway | [x] unchanged |
| Others | None | | |

UX impact: none. The Review step's reading notice uses the existing fallback reasons.

## 7. Alternatives considered

- Record the CLI reading as `local:claude-code`: rejected; `local:` means a self-hosted model on this
  machine or a private network, and the CLI calls Anthropic's service.
- Record it as `gemini:`: rejected; false provenance.

## 8. Approval

- [ ] Schema owner approval
- [x] Owners of every affected consumer acknowledged
- [ ] Golden-site suite and all contract tests green on the implementation PR

| Role | Name | Decision | Date |
|---|---|---|---|
| Schema owner | @Prayush | | |
| Product owner | @Prayush | Provider approved (constitution 2.1.0) | 2026-09-21 |
