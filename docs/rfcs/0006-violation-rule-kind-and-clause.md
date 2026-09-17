# RFC 0006: Rule kind, clause and outcome on constraint violations

| Field | Value |
|---|---|
| Status | Draft (awaiting owner review) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-17 |
| Target UPS version | 1.3.0 (MINOR) |
| Implementation PR | none yet |

## 1. Motivation

`DesignVariant.constraint_report.violations[]` (`design-variant.schema.json`) carries only
`constraint_id, message, actual, limit, element_ids`. The clause, the rule kind and the direction
of the breach exist when the violation is produced, but they are dropped:

- **Code checks per building** (`libs/kernel/src/pingala_kernel/codecheck.py`): each `Finding` has
  `rule_id`, `clause`, `kind` (`setback_front | setback_side | setback_rear | road_width_min`, or
  `"unmatched"` when a table has no case for the plot), `actual` and `limit`. `_violation()` only
  writes the clause into the English `message`.
- **Site-wide limits** (`libs/kernel/src/pingala_kernel/evaluate.py` `constraint_report`):
  `fsi_max, height_max_m, coverage_max, road_width_min_m, parking_min_per_100m2, open_space_min`.
  None of these says whether the limit came from the code pack or from the designer.
- **`constraint_id` can't be resolved.** `evaluate.py` falls back to a made-up
  `fid("constraint:<site>:<attr>")` when `Limits.ids` has no entry. That happens for the
  `buildable_envelope.height_cap_m` cap, and `core.py` `Limits.from_site` also files
  `setback_rear` under `setback_side_m`. Code-check ids `fid("hc:<site>:<pack>:<rule>")` point to
  rules that depend on the design, and those rules are *not* in `SiteContext.hard_constraints`
  (they are "waiting for design" unchecked limits). So a client can't reliably look up
  `constraint_id` → `HardConstraint.provenance.code_ref`.
- **What users see**: `apps/web/src/steps/RefineStep.tsx` shows only "N broken", and
  `ExportStep.tsx` only "This design breaks N local rules". The gateway's export refusal
  (`services/gateway/src/pingala_gateway/exports.py` `violation_message`) joins the first three
  English messages. Nothing can group violations by clause, link to the DCPR text, or tell code
  rules from the designer's own limits. Constitution V says conflicts must be surfaced with their
  source, so today the English text is the only carrier.

## 2. Proposed change (additive)

### 2.1 `common.schema.json`: new `CodeRef`

This is the same shape as `Provenance.code_ref`, which stays inline (see §8 Q3):

```json
"CodeRef": {
  "type": "object", "additionalProperties": false, "required": ["pack", "clause"],
  "properties": {
    "pack": { "type": "string", "enum": ["dcpr", "udcpr", "gdcr", "generic"] },
    "clause": { "type": "string", "minLength": 1 },
    "rule_id": { "type": "string", "pattern": "^[a-z]+\\.[0-9a-z_.()-]+$", "description": "Pack rule id, e.g. dcpr.19.table6.min_road_width" }
  }
}
```

### 2.2 `design-variant.schema.json`: violation item, append

```json
"kind": { "enum": ["fsi_max", "coverage_max", "height_max", "setback_front", "setback_side", "setback_rear", "road_width_min", "parking_min", "use_restriction", "open_space_min"] },
"outcome": { "enum": ["above_max", "below_min", "no_matching_case"] },
"unit": { "enum": ["ratio", "share", "m", "spaces_per_100m2", "none"] },
"source": { "enum": ["code", "user", "site"] },
"code_ref": { "$ref": "common.schema.json#/$defs/CodeRef" }
```

- `kind` reuses the `HardConstraint.kind` enum values. The kernel attributes map as follows:
  `height_max_m → height_max`, `road_width_min_m → road_width_min`,
  `parking_min_per_100m2 → parking_min`; the others map by the same name.
- `outcome` replaces the codecheck's `"unmatched"` pseudo-kind. With `no_matching_case`, `limit`
  is the largest value the rule covers and `actual` is the design value (the current message
  already works this way).
- `source` says where the limit came from: `code` (pack rule), `user` (UserLimits) or `site`
  (buildable envelope or site geometry, which currently gets the made-up id).
- Invariant (in `pingala_schema.invariants`, not `if/then`; RFC-0002 found that `if/then` under
  `allOf` removes properties from the generated TS type): `source == "code"` ⇒ `code_ref` present.
  If `code_ref` is present, `code_ref.pack` must equal `SiteContext.code_pack.id`.

## 3. Semver impact

- [x] **MINOR**: optional properties and one new definition. 1.2.0 → 1.3.0.

## 4. Migration

- **Kernel**: `codecheck._violation` copies `rule_id`, `clause`, `kind` and the outcome from the
  worst `Finding`. `evaluate.constraint_report` sets `kind`, `outcome` (the `over` flag), `unit` and
  `source`/`code_ref`, taken from the `HardConstraint` that won strictest-wins
  (`Limits.from_site` keeps the provenance next to `ids`). `content_hash` covers geometry fields
  only (`pingala_schema.factories.content_hash`), so the hashes and determinism goldens stay the
  same. The serialised variant changes, though, so the kernel gets a patch bump and any
  whole-variant snapshot fixtures (e.g. `benchmarks/reports`) need regenerating.
- **Stored variants** keep validating. Clients treat missing fields as "unknown" and fall back to
  `message`.
- **Gateway**: `violation_message` can cite clauses ("Reg. 41 Table A: 2 buildings …"), and
  `violation_label` in exports stays unchanged.
- **Web**: see §6. Rollback: the fields are optional.

## 5. Fixtures and generated bindings

- Valid fixtures: `DesignVariant/valid/code-violation.json` (setback, `code_ref` with `rule_id`),
  `user-limit-violation.json` (`fsi_max`, `source: user`) and `no-matching-case.json`.
- Invalid fixtures: an unknown `kind`, an unknown `outcome`, `code_ref` without `clause`, a bad
  `rule_id` pattern, and `source: code` without `code_ref` (invariant test).
- Existing `DesignVariant` fixtures (`seed-1/7/42`, `failed-without-violations`,
  `passed-with-violations`) stay as they are.
- **Pydantic / TypeScript**: optional fields plus a new `CodeRef` class/interface.
- **Protobuf**: new fields 6–10 on `DesignVariantConstraintReportViolations`, **appended after
  `element_ids`**. `generate.py` numbers fields by position, so they must not be inserted anywhere else.

## 6. Consumers affected

| Consumer | Impact |
|---|---|
| M7 kernel / generator | Producer; kernel version and content-hash goldens bumped |
| M6 site / `libs/codepacks` | None (it already emits `clause` and `rule_id`); may share the `CodeRef` binding |
| M8 gateway exports / guideline book | Clause-cited refusal text |
| `apps/web` Refine and Export | Group by clause |

UX (`contracts/ui-disclosure.md`): **default** stays the single "N broken" chip. **One click** on
the chip opens a list grouped by clause ("Reg. 41 Table A · side open space · 2 buildings"), with
the affected buildings highlighted. **Advanced**: `rule_id`, actual/limit numbers and units. No new
controls appear in the default view.

## 7. Alternatives considered

1. **Resolve `constraint_id` against `SiteContext.hard_constraints` on the client.** This fails for
   rules that depend on the design and for the made-up ids (§1), and every client would need the
   site context.
2. **Embed a full `Provenance` object in each violation.** A `user` provenance requires
   `user_ref.user_id`, which the kernel doesn't have, and `precedent`/`default` never apply here.
3. **Add a `"unmatched"` value to `kind`.** That mixes "what rule" with "how it failed".

## 8. Open questions for the owner

1. Should the same fields (`kind`, `code_ref`) be added to `DesignIntent.Conflict` for
   brief-vs-code conflicts, in this RFC or a separate one?
2. Should `constraint_id` for the envelope height cap and for design-dependent rules become real
   `HardConstraint` ids (a site-service change), rather than just labelling them `source: site`?
3. Should `Provenance.code_ref` switch to `$ref: CodeRef` in the 2.0 cleanup? That would rename a
   generated class.
4. Should violations also carry the rule's `review.status` (all 80 DCPR rules are
   `needs_expert_review`), so the web can say "rule not yet verified by a planner"?

## 9. Approval

| Role | Name | Decision | Date |
|---|---|---|---|
| Schema owner | @Prayush | pending | |
| Product owner | @Prayush | pending | |
