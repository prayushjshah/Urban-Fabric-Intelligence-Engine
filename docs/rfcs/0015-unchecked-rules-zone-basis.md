# RFC 0015: Unchecked rules are not broken rules; where the zone came from; merged plots

| Field | Value |
|---|---|
| Status | Draft, implemented behind additive fields (needs schema owner approval before merge) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-22 |
| Target UPS version | 1.7.0 (MINOR; RFC-0014 took 1.6.0) |
| Implementation PR | `fix(w2a): unchecked≠broken, data-driven zone, no empty plots, brief-faithful typologies` |

## 1. Motivation

The live journey on the Mumbai demo site (DCPR 2034, web flow) showed "Rules: Breaks 1 rule" on
every design. The only "violation" was *"5 DCPR rules could not be checked because the site's
'zone' is not set"*. Kernel 0.6.0 reported rules a missing site input kept from running (audit
row #3: never silent), but it could only say so as a `constraint_report.violations` entry with
`outcome: no_matching_case`, so `passed` became `false` and every client counted it as a broken
rule. A rule that was not checked is neither passed nor broken; the report has to be able to say
that honestly.

The same run showed why the rules were unchecked: the web journey never sets the DCPR `zone`.
W2a derives it from data (the land use mapped around the site) or, where there is none, from the
brief's uses. `SiteContext.code_pack` can carry the zone but not where it came from, and every
value must record its provenance (`docs/integration/data-driven-plan.md`, rule 2).

Finally, plots too small for any typology down the fallback chain are now joined to a
neighbouring plot of their block instead of being left empty; `metrics.buildable` needs to count
them next to `plots_open` and `plots_fallback`.

## 2. Proposed change

`design-variant.schema.json`:

- `constraint_report.unchecked` (optional array): one entry per missing site input, with
  `constraint_id`, `message`, `needs` (input names, at least one), `rule_count`, and the RFC-0006
  fields `kind`, `source`, `code_ref`, `review_status`. The `passed` / `violations` invariant is
  unchanged: `passed` means no violation; unchecked rules never make a design fail, and clients
  show them separately as "not checked".
- `BuildableMetrics.plots_merged` (optional integer >= 0).

`site-context.schema.json`:

- `code_pack.zone_basis` (optional): `{source: data | brief | user, note, shares?, datasets?}`.
  `data` = the share of each zone in the land use mapped within the context band (Data Hub,
  OpenStreetMap `landuse=*`), `brief` = the brief's uses where no land use is mapped, `user` = the
  designer chose it. The note is the plain sentence the site rules chip shows.

## 3. Semver impact

- [ ] PATCH
- [x] **MINOR**: three optional fields. Old variants and sites validate unchanged. Old readers
  ignore `unchecked`; they keep reading older variants, whose unchecked rules are still in
  `violations` with `outcome: no_matching_case` and a message that says "could not be checked".
- [ ] MAJOR

## 4. Migration

- Stored variants: none. New variants carry `unchecked`; the web and exports also recognise the
  old form (a `no_matching_case` violation with no `actual`/`limit` and a "could not be checked"
  message) and show it as not checked.
- Envelope version 1.7.0.
- Rollback: revert the kernel's report split; the fields are additive and can stay.

## 5. Fixtures

- Valid: `DesignVariant/passed-with-unchecked-rules`, `DesignVariant/with-plots-merged`,
  `SiteContext/zone-from-land-use-data`, `SiteContext/zone-from-brief`.
- Invalid: `DesignVariant/unchecked-without-needs`, `unchecked-empty-message`,
  `negative-plots-merged`; `SiteContext/zone-basis-unknown-source`, `zone-basis-without-note`.
