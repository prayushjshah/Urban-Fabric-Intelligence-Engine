# RFC 0021: Evidence weighting recorded in provenance

| Field | Value |
|---|---|
| Status | Proposed (2026-09-25, for sign-off by the schema owner @Prayush; implemented) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-25 |
| Target UPS version | 1.12.0 (MINOR, additive; RFC-0020 took 1.11.0) |
| Implementation PR | `fix: weight and retrieve the measured places properly` |

## 1. Motivation

The conformance run of 2026-09-23 showed the hard checks (what the user states) at 99.9% and
agreement with an informed urbanist at ~50%. The traced causes were statistical, not architectural:

- **A missing measurement counted as a zero.** The pedestrian-street share was a quantile over all
  105 library places, 44 of which have no way tagged `highway=pedestrian`. In about a sixth of
  those the walking network is barely mapped at all (the Ahmedabad pols, Mumbai's Fort and
  Kalbadevi, Pune's peths, Hanoi's Old Quarter), so their "0%" was a blank being read as a
  measurement, and it dragged every quantile down.
- **Every place counted the same.** A modelled height from a 40-building tile counted as much as a
  measured one from 900 buildings. The engine already knew which was which (`estimated`,
  `confidence`, `analysis_version`, the building count in the entry's description) and threw the
  information away at the point of use.
- **The weighting was in several places.** `precedents_metric`, `library_metric`, `place_metric`
  and the layer-statistic pools each decided their own weights, so no single rule could be reviewed
  and none of them was visible to a reader of the result.

The owner's attestation of 2026-09-25 (`docs/data/validation-attestation.md`) adds a second
requirement: trust is now a **dataset-level** fact, and it must be carried as provenance without
fabricating per-item reviewer records, while *measured versus modelled* stays untouched.

## 2. Proposed change (additive)

`common.schema.json`:

- **`$defs.EvidenceWeighting`** (new object): `rule` (where the rule is documented), `factors`
  (the factors that multiply, in order), `attestation` (`source`, `date`, `record` — the
  dataset-level trust the weighting rests on), `n_weighted`, `weight_total`, `not_mapped` (how many
  comparable places had no measurement to contribute), and `places` (the leading places with their
  weights). `additionalProperties: false`.
- **`$defs.DataRef.weighting`** (optional, `EvidenceWeighting`): added **after** `datasets` so the
  protobuf field numbers of every existing field are unchanged (`weighting = 10`).

No field is removed, renamed or made required. A producer that does not weight place by place (a
typology profile, the methods dataset) leaves `weighting` out, and every existing consumer keeps
reading the `DataRef` it already read.

## 3. Behaviour it records (not part of the schema change)

The rule itself lives in one module, `services/intent/src/pingala_intent/evidence.py`, and is
documented for readers in `docs/research/data-weighting/README.md`:

```
weight = trust x measure x size x currency
```

- `trust` — 1.0 for the attested datasets, `PROVISIONAL_TRUST` for data ingested after the
  attestation's date and not yet attested or reviewed.
- `measure` — the analysis confidence, discounted by `MODELLED` when the value is `estimated`.
  Trust and precision stay separate: an attestation does not turn a modelled height into a survey.
- `size` — `log1p(buildings) / log1p(FULL_SAMPLE)`, floored at `THIN`.
- `currency` — `STALE` while a metric records an analysis version the registry has moved past.

Alongside it, `layer_stats.py` (format 0.3) separates a **measured zero** from **not mapped**, and
`retrieval.py` picks the *comparable* places for a brief and site — context first (city, region,
climate group), then the brief's own form — and takes the statistics from those, re-ranked by
evidence weight, instead of from a global quantile. Both are behaviour, reported through the
`weighting` object this RFC adds; neither needs a further schema change.

The place a brief names also hands the design its **block type**, read off that place's own labelled
blocks (`place_form.py`, the typology dataset's per-block labels). That needs no new field either:
it is written to the existing `blocks.typology` (RFC-0013, UPS 1.5.0) with `source: "data"`
provenance naming the place and the share, and the kernel already honours a preference there. Two
guards keep the stated values in charge: a place whose blocks carry no clear leading type sets
nothing and says so, and a type that needs more height than the design allows (a stated cap or a
user limit) is not forced — the height binds and the kernel chooses per block, with the reason in
`assumptions`.

## 4. Compatibility and versioning

Additive MINOR: UPS 1.12.0. Bindings regenerated (`packages/schema/scripts/generate.py`); the
protobuf change adds field 10 to `DataRef` and three new messages.

## 5. What this RFC does not do

- It does not weight by anything we have not measured. Population, sale rates, climate, terrain,
  sun and wind stay "not considered: no data" (the attestation cannot validate uncollected data).
- It does not add per-item reviewer records. `attestation` is one dated dataset-level statement.
- It does not change safety floors, determinism per seed, or Comply binding.
