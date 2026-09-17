# RFC 0001: Add DCPR 2034 (Greater Mumbai) as a code pack

| Field | Value |
|---|---|
| Status | Implemented |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-17 |
| Target UPS version | 1.1.0 |

## 1. Motivation

The product owner chose DCPR 2034 (Development Control & Promotion Regulations for Greater Mumbai)
as the first code pack. Greater Mumbai is governed by DCPR 2034, not UDCPR, so provenance and site
contexts must be able to name it. Without the enum value, code-derived constraints cannot carry a
valid `code_ref` (constitution III) and are rejected by schema validation.

## 2. Proposed change

- `common.schema.json` → `Provenance.code_ref.pack` enum: add `"dcpr"`.
- `site-context.schema.json` → `SiteContext.code_pack.id` enum: add `"dcpr"`.
- Public API `/sites/{id}/constraints` `code_pack` enum: add `dcpr`.

## 3. Semver impact

- [x] MINOR — new enum value; every existing document stays valid. 1.0.0 → 1.1.0.

## 4. Migration

None. Consumers that switch on the enum must treat unknown packs as "generic" until updated.

## 5. Fixtures and tests

- UPS fixtures unchanged (still valid). `libs/codepacks/tests` asserts DCPR hard constraints are UPS-valid.

## 6. Consumers affected

M6 site processor (code pack selection), M5 intent (conflict messages), M8 gateway/web (pack picker).
