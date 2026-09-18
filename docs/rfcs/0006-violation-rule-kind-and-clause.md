# RFC 0006: Rule kind, clause and outcome on constraint violations

| Field | Value |
|---|---|
| Status | Accepted (2026-09-18, owner) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-17 |
| Target UPS version | 1.3.0 (MINOR; one bump for RFC-0003..0008) |
| Implementation PR | Phase 1 (schema, UPS 1.3.0): `packages/schema` (JSON Schema, bindings, fixtures, invariants). Phase 2: producers and consumers (see section 2a) |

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

## 2a. As implemented in UPS 1.3.0 (owner decisions applied)

Source of truth: `common.schema.json`, `design-variant.schema.json`, `design-intent.schema.json`,
`site-context.schema.json`. Differences from section 2:

- New common definitions (named, so bindings get stable names): `CodeRef {pack, clause, rule_id?}`,
  `RuleId` (pattern `^[a-z]+\.[0-9a-z_.()-]+$`; all 83 rule ids in `libs/codepacks/rules` match),
  `ConstraintKind`, `ConstraintUnit`, `ConstraintSource` (`code | user | site`),
  `ViolationOutcome` (`above_max | below_min | no_matching_case`), `ReviewStatus`
  (`extracted | needs_expert_review | verified`).
- **Violation item** appends `kind`, `outcome`, `unit`, `source`, `code_ref` and **`review_status`**
  (decision 4): proto fields 6–11 of `DesignVariantConstraintReportViolations`, after `element_ids`.
- **`DesignIntent.Conflict`** appends `rule_kind` (`ConstraintKind`) and `code_ref` (`CodeRef`)
  (decision 1): proto fields 8 and 9.
- **Real ids for design-dependent rules and the envelope cap** (decision 2): `HardConstraint`
  appends `depends_on_design` (bool, default false: the rule is resolved per building once the design
  exists, `value` is the base-case limit and the violation reports the resolved one) and
  `review_status`. `Provenance.code_ref` appends an optional `rule_id` (same shape as `CodeRef`), so
  the kernel can copy clause, rule id and review status from the `HardConstraint` that won.
- Invariant `check_violation_sources(variant, site?)`: `source == "code"` ⇒ `code_ref`; `code_ref.pack`
  equals the site's pack. Added to `check_all`.

### Phase 2 (producers and consumers, kernel 0.2.1)

- `libs/codepacks`: code `HardConstraint`s carry `provenance.code_ref.rule_id` and `review_status`;
  hard limits that wait only for the design become `Evaluation.design_constraints`
  (`depends_on_design: true`, value = the least demanding case still possible on the site, e.g.
  Table A's 3.6 m), with the same id scheme the kernel cites (`hc:<site>:<pack>:<rule>`).
- Site service: lists those rules (never merged with user limits, never shaping the envelope) and,
  when no code or user limit caps height, the envelope's default cap as its own constraint
  (`provenance.source: default`).
- Kernel: every violation carries `kind`, `outcome`, `unit`, `source`, `code_ref` and
  `review_status`. Pack kinds UPS has no value for (`plot_area_min`, unit m2: podium plot size) are
  left without `kind`/`unit`. Parking violations report numbers of spaces, so `unit` is `none`.
  `Limits.from_site` keeps `setback_rear` apart from `setback_side` and skips design-dependent rules.
- Intent `conflicts.py`: `rule_kind` and `code_ref` on conflicts; design-dependent rules are not
  applied to the brief; the envelope cap conflicts as `brief_vs_site`.
- Gateway exports cite clauses (refusal text, XLSX Constraints, PDF book) and add "not yet verified
  by a planner"; the web groups violations by clause one click from the "Breaks N rules" chip.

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
- As built, also: `DesignVariant/invalid/unknown-review-status.json`,
  `DesignIntent/valid/typology-off-and-code-conflict.json`,
  `DesignIntent/invalid/{conflict-unknown-rule-kind,conflict-code-ref-without-clause}.json`,
  `SiteContext/valid/design-dependent-rules.json`,
  `SiteContext/invalid/{unknown-review-status,depends-on-design-not-boolean}.json`; invariant tests for
  a missing `code_ref` and a `code_ref` from another pack.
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

## 8. Open questions: owner decisions (2026-09-18)

1. Should the same fields (`kind`, `code_ref`) be added to `DesignIntent.Conflict` for
   brief-vs-code conflicts, in this RFC or a separate one?
   **Decision: yes, in this RFC.** Implemented as `Conflict.rule_kind` and `Conflict.code_ref`
   (`Conflict.kind` already exists with another meaning, so the rule kind is `rule_kind`).
2. Should `constraint_id` for the envelope height cap and for design-dependent rules become real
   `HardConstraint` ids (a site-service change), rather than just labelling them `source: site`?
   **Decision: yes.** The schema allows it (`HardConstraint.depends_on_design`, `review_status`,
   `Provenance.code_ref.rule_id`); the site service emits them in phase 2.
3. Should `Provenance.code_ref` switch to `$ref: CodeRef` in the 2.0 cleanup? That would rename a
   generated class.
   **Decision: yes, in 2.0** ([cleanup list](ups-2.0-cleanup.md)). 1.3.0 gives the inline object
   the same optional `rule_id`, so the switch will be a pure rename.
4. Should violations also carry the rule's `review.status` (all 80 DCPR rules are
   `needs_expert_review`), so the web can say "rule not yet verified by a planner"?
   **Decision: yes.** `violations[].review_status` (`ReviewStatus`: `extracted |
   needs_expert_review | verified`, the codepack's own values).

## 9. Approval

| Role | Name | Decision | Date |
|---|---|---|---|
| Schema owner | @Prayush | Accepted with the decisions in section 8 | 2026-09-18 |
| Product owner | @Prayush | Accepted | 2026-09-18 |
