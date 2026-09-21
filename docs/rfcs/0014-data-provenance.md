# RFC 0014: Data provenance on every value (`Provenance.data_ref`, `source: "data"`)

| Field | Value |
|---|---|
| Status | Draft, implemented behind additive fields (needs schema owner approval before merge) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-21 |
| Target UPS version | 1.6.0 (MINOR; RFC-0013 took 1.5.0) |
| Implementation PR | `feat(intent): parameters from data with local→region→global provenance (W1)` |

## 1. Motivation

The decision-provenance audit (`docs/audit/decision-provenance.md` §B1, rows #2-#9, #12, #13) found
that almost every number in a `DesignIntent` came from five typed-in archetype presets, recorded as
`source: "precedent"` with the precedents' blend weights. That label was misleading: the
precedents' measured metrics were thrown away. The owner directive and the integration plan
(`docs/integration/data-driven-plan.md`, wave W1) require every value to come from data, with the
hierarchy local → same climate / region → global, and the provenance to say so: the level, the
dataset, the statistic and how many observations it rests on.

`Provenance` today can say `precedent | code | user | default` and carry precedent weights. It
cannot say "the median of 1,225 measured informal-organic plots in South Asia (typology dataset)",
"the median of 90 measured local streets in the precedents" or "the 75th percentile of the
library's measured open space". Modules talk only through the UPS (constitution II), and the "Why?"
explanation, the edit catalogue and the export report all read `Provenance`, so this needs a schema
change.

## 2. Proposed change

`common.schema.json`:

- `Provenance.source` gains the enum value **`"data"`**: the value was estimated from our datasets.
- `Provenance` gains an optional **`data_ref`** (`$ref DataRef`), **required when `source` is
  `"data"`**. It may also appear on other sources: on `user` when a brief cue ("green", "strict
  grid", "car-free") is measured as a quantile of the library, and on `code` when a code cap
  overrides a data value (the record keeps what the data suggested).
- New `$defs/DataRef` (exported as a top-level binding):

```json
"DataRef": {
  "type": "object", "additionalProperties": false, "required": ["level", "statistic", "n", "datasets"],
  "properties": {
    "level": { "type": "string", "enum": ["local", "region", "global"] },
    "statistic": { "type": "string", "enum": ["median", "weighted_median", "quantile", "share", "derived"] },
    "quantile": { "type": "number", "minimum": 0, "maximum": 1 },
    "n": { "type": "integer", "minimum": 0 },
    "median": { "type": "number" },
    "q25": { "type": "number" },
    "q75": { "type": "number" },
    "measured_share": { "$ref": "#/$defs/UnitScore" },
    "datasets": {
      "type": "array", "minItems": 1,
      "items": {
        "type": "object", "additionalProperties": false, "required": ["kind", "id"],
        "properties": {
          "kind": { "type": "string", "enum": ["precedent", "library", "typology_profile", "layer_stats"] },
          "id": { "type": "string", "pattern": "^[A-Za-z0-9_.:-]{1,128}$" },
          "weight": { "$ref": "#/$defs/UnitScore" }
        }
      }
    }
  }
}
```

Meaning:

- `level`: where in the hierarchy the evidence came from. `local` = the site's own city (library
  places or measured streets there), `region` = the site's region or climate group (typology
  profiles of that group, library places there), `global` = all our data. Evidence from ranked
  precedents is `local` only when every contributing precedent is in the site's city, `region`
  when all share its region or climate group, otherwise `global`.
- `statistic`: `weighted_median` (precedents: weight = rank weight x reliability; library:
  weight = reliability), `median`, `quantile` (with `quantile`, for brief cues), `share` (e.g.
  share of blocks with a courtyard) or `derived` (a documented formula of other estimates, e.g.
  block perimeter from area and compactness; the note gives the formula).
- `n`: observations behind the statistic (precedents, library places, plots, blocks or street
  segments).
- `median`, `q25`, `q75`: the distribution the value was drawn from (the value itself is varied
  deterministically by seed inside the IQR).
- `measured_share`: share of the evidence that was measured rather than modelled (heights).
- `datasets`: what was read. `precedent` ids are library sample ids (with the rank weight);
  `library` ids name a group of the precedent library (`library:global`,
  `library:local:mumbai`); `typology_profile` ids are profile ids (`typ:courtyard_house:region:
  south_asia`); `layer_stats` ids name a group of the library's layer statistics.
- `note` (existing) carries the plain-language sentence "Why?" shows, e.g. "Mean building height:
  weighted median of the measured values of Upper West Side grid, Lower East Side tenements and
  CBD laneways (3 precedents, 99% of heights measured)."

`precedent_refs` may accompany `source: "data"` when the ranked precedents set the value (the Why
drawer lists them with their weights); invariant 1 (weights sum to 1) applies to them as before.

**Brief values** keep RFC-0003's convention: `source: "user"`, `user_ref` = the brief author,
note starting "The brief …". `default` is kept for values no dataset covers at any level, always
with the note "Not considered: no data. …" (facade, feel, parking supply, attractor reach).

**Provenance of the datasets** (constitution III): every id resolves to a record that carries its
source, licence and date: library samples (`DatasetRecord` licences, Data Hub attributions),
typology profiles (`licence_refs`, `source_mix`, extraction version), layer statistics
(`layer_stats.json`, derived from the library's OSM layers, ODbL, derived statistics only).

## 3. Semver impact

- [ ] PATCH
- [x] **MINOR**: one new enum value and one new optional field (required only with the new enum
  value). Old intents validate unchanged. Old readers that switch on `source` see an unknown
  value; the web "Why?" drawer and the export report treat unknown sources as "default" today and
  are updated to name measured data.
- [ ] MAJOR

## 4. Migration

- Stored intents: none. New intents carry `source: "data"`; stored ones keep their `precedent`
  provenance until regenerated (W4 re-runs the scenarios and rebuilds design memory).
- Envelope version 1.6.0 (after RFC-0013's 1.5.0); same major, so older 1.x readers
  negotiate as before.
- Rollback: revert the builder; the schema change is additive and can stay.

## 5. Fixtures

- Valid: `DesignIntent/valid/with-data-provenance.json` (precedent, typology, local streets, a
  brief cue with `data_ref`, a code cap keeping the data ref, a "not considered" default),
  `data-provenance-global-only.json`, `code-cap-keeps-data-ref.json`.
- Invalid: `data-without-data-ref`, `data-ref-unknown-level`, `data-ref-no-datasets`,
  `data-ref-negative-n`, `data-ref-unknown-dataset-kind`, `data-ref-bad-dataset-id`.
- `pingala_schema.factories.prov_data`, `intent_with_data_provenance`.
- Regenerated bindings: Pydantic, Protobuf (`Provenance.data_ref = 6`, messages `DataRef`,
  `DataRefDatasets`), TypeScript.

## 6. Consumers affected

- `services/intent`: `estimate.py` (writes it), `builder.py`, `conflicts.py` (a cap keeps the data
  ref and says what the data suggested), `mock.explain` ("Why?" rationale = the note + level +
  typical range), `edits.py` (catalogue flag "from data").
- `services/gateway/exports/report.py`: source label "Measured data (local | region | all places)".
- `apps/web` `WhyDrawer`: lists the precedents for `data` values and names the level.
- `services/generator`: none (genes move `data` values like any non-user value).
