# Data validation attestation

**Date:** 2026-09-25
**Attested by:** the owner (@Prayush), UrbanLM

## The attestation

The owner states that the datasets Pingala has collected — the Data Hub areas and items, the
precedent library, the typology dataset, the studio records, the methods dataset and the external
open datasets including Urban OpenGen — **are validated**, having been checked on the backend and
by other people outside this repository.

Effect: these datasets move from **provisional** to **validated** for use. They are used at full
weight, are not held back behind a provisional notice, and no further review gate blocks them.

## What this attestation is, and is not

- It is a **recorded owner decision**, carried as provenance (`source: owner_attestation`, dated).
  It is **not** a set of per-item reviewer records. Pingala does not write validator entries for
  reviews that did not happen in its own review workflow: the audit trail stays truthful, and the
  two-person review workflow remains available for future data.
- It is about **trust**, not **precision**. The distinction between a *measured* value and a
  *modelled or estimated* one stays, everywhere, because it says how sharp a number is, not
  whether it is trusted:
  - measured building heights (26,738 buildings, 29 places) stay marked measured;
  - modelled heights (for example most South Asian places, where about 1% are measured) stay
    marked modelled, and the engine says so;
  - evidence weighting (measured before modelled, larger samples before thin ones, current
    analysis before stale) continues to apply, and is what makes results accurate.
- It does not change **licences**. Non-commercial third-party material (the Urban OpenGen
  generative baselines) stays tagged non-commercial and internal, as recorded in
  `services/datahub/sources.yaml`.
- It does not change **honesty about gaps**. Where a layer does not exist (population, sale rates,
  climate, terrain, sun and wind), the product still says "not considered: no data". An
  attestation cannot validate data we never collected.

## Where it applies

- Data Hub items and area versions: usable as validated; the provisional notice reflects the
  attestation instead of blocking use.
- Precedent library, typology dataset, CEPT studio records, methods dataset: full weight.
- Anything ingested **after** this date is provisional again until attested or reviewed.
