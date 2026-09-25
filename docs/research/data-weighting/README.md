# Weighting the data, and telling a measured zero from a blank

**Date:** 2026-09-25 · **Code:** `services/intent/src/pingala_intent/evidence.py`,
`layer_stats.py`, `retrieval.py` · **Schema:** RFC-0021 (`DataRef.weighting`)

Every number Pingala writes into a design comes from a measured place. This note says how much each
place counts, when a place counts for nothing, and which places are asked at all.

## 1. Why this exists

The conformance run of 2026-09-23 put the hard checks — what the user states — at 99.9%, and
agreement with what an informed urbanist expects at about 50%. The causes were statistical:

| Problem | What it did |
|---|---|
| A missing measurement counted as a zero | 44 of 105 places have no way tagged `highway=pedestrian`. Every pedestrian-share quantile was taken over all 105, so blanks pulled it to a median of 1.6%. |
| Every place counted the same | A modelled height from a 40-building tile weighed as much as a measured one from 900 buildings, even though the engine records which is which. |
| The weighting lived in four functions | `precedents_metric`, `library_metric`, `place_metric` and the layer-statistic pools each decided their own weights. No single rule could be reviewed, and none of them reached the reader. |
| The pool was the world | A site in Mumbai took its street statistics from a global quantile over Savannah, Punggol and Prenzlauer Berg alike. |

## 2. The weight

One rule, in one module. The four factors multiply, each in `(0, 1]`:

```
weight = trust x measure x size x currency
```

**`trust` — is the dataset validated?**
Since the owner's attestation of 2026-09-25 (`docs/data/validation-attestation.md`) the collected
datasets — Data Hub areas and items, the precedent library, the typology dataset, the studio
records, the methods dataset, the external open datasets — are **validated** and carry full trust
(1.0). It is carried as provenance, `source: owner_attestation` with its date, as one dataset-level
statement; Pingala does not write per-item reviewer records for reviews that did not happen in its
own workflow. Data ingested *after* that date is provisional again until attested or reviewed and
counts at `PROVISIONAL_TRUST` (0.6).

**`measure` — measured, or modelled?**
The analysis records both `estimated` and a `confidence` per metric. A measured value keeps its
confidence; a modelled one is discounted by `MODELLED` (0.6). This is deliberately *not* touched by
the attestation: trust says whether a number is believed, precision says how sharp it is. Measured
building heights (26,738 buildings across 29 places) stay measured; the modelled heights of most
South Asian places (about 1% measured) stay modelled and are weighted accordingly, which is what
lets the engine say honestly which values are sharp.

**`size` — how much was measured?**
`log1p(buildings) / log1p(FULL_SAMPLE)`, with `FULL_SAMPLE = 300` and a floor of `THIN` (0.25). A
thin sample is still evidence, just less of it. Logarithmic, not linear: the step from 30 to 100
buildings matters more than the step from 600 to 700.

**`currency` — is the analysis current?**
`STALE` (0.7) while a metric records an analysis version the registry has moved past, until the
library is re-indexed (`pingala_ingest.pipeline.reindex_library`).

**Checked on this library, 2026-09-25.** All 105 analysed entries record the analysis versions the
registry runs today, so `currency` is 1.0 for every place and no re-index is needed. (The earlier
report's warnings about `barcelona-eixample`, `mumbai-fort` and `pune-kasba` do not reproduce: the
seed entries those keys name carry no metrics, so they never enter a statistic.)

## 3. A measured zero is not a blank

A share is a measurement only where the layer it counts was surveyed. `layer_stats.py` (format 0.3)
separates the two, on the library's own evidence and no typed-in threshold:

- a place that has **some** pedestrian street length has measured one — a positive measurement is
  evidence in itself;
- a place with none is measured only if its **walking network** (ways carrying no cars:
  `footway`, `path`, `steps`, `corridor`, `pedestrian`) reaches the `WALK_COVERAGE_Q` (0.25)
  quantile of the library's own walk-to-car length ratios. On this library that floor is **0.173**;
- below it, the share is reported as **not mapped**, left out of the statistic, and counted in
  provenance as `weighting.not_mapped`.

Effect on this library: 105 places, 44 with no pedestrian street, of which **18 are not mapped**
and 87 are measured. Green share is treated the same way: a tile with no open-space polygon of any
kind reports `None`, not 0 (96 of 105 measured).

| pedestrian-street share | n | q25 | median | q75 | q90 |
|---|---|---|---|---|---|
| all 105 places, whole tile (the old statistic) | 105 | 0.000 | 0.016 | 0.092 | 0.247 |
| measured places only, whole tile | 87 | 0.000 | 0.028 | 0.102 | 0.261 |
| measured places, fine network (see §4) | 87 | 0.000 | 0.046 | 0.160 | 0.349 |

**The 18 not-mapped places are all South and East Asian dense fabric** — the five Ahmedabad pols,
Mumbai's Fort, Girgaon, Kalbadevi, Bandra West, Andheri West and two OpenGen tiles, three Pune
peths, Hanoi's Old Quarter, Beijing's Nanluoguxiang hutongs, and San Telmo in Buenos Aires. These
are exactly the places whose lanes *are* pedestrian in reality. This is a real gap in the open data
we hold, not a modelling choice, and it is why a South Asian site can no longer read its
pedestrian-street share from its own city: the engine says so rather than reporting a zero.

## 4. Scale: the fine network

A 2–5 ha site builds local streets, lanes and walkways. It has no arterials and at most one
collector at an access point. Comparing its street mix with a whole 1 km tile — arterials included —
is a scale mismatch, so the pedestrian share is read off each place's **fine network** (local +
lane + pedestrian), the part of a measured city a site-sized design is comparable with.

## 5. Which places are asked: retrieval, not a global quantile

`retrieval.py` picks the comparable places for one brief and site, in two stages, context before
intent:

1. **Context** — the same city (1.0), else the same region (0.7), else the same climate group
   (0.55), else anywhere (0.3). This stage never looks at the brief, so a brief that says nothing
   still lands on places near the site rather than on a world average.
2. **Intent** — the form fit `precedents.score_components` already computes (height, FSI, street
   pattern, junction spacing, brief cues, named place, region words, local text overlap). A brief
   that says nothing about form leaves this stage neutral.

A place the brief **names** is different: it is the ask, not a comparable, so its own measured blocks
set the design's block type and grain (`place_form.py`, from the typology dataset's per-block
labels). On this dataset 133 of the 141 analysed areas carry enough labelled blocks (median 25 per
place, slivers excluded) and 121 of those have one type holding at least 35% of their built block
area: 39 closed perimeter blocks, 37 detached, 25 terraces, 12 fine-grain organic, 8 open perimeter
blocks, and single figures for the rest. A place below that share is called mixed and sets nothing.

Pool weight is `context x intent-pull x evidence weight`, the best `POOL_K` (20) places are kept,
and a statistic is taken from the pool only when at least `MIN_POOL` (5) of them measured the thing
asked for. Otherwise the caller falls back to the wider city → region → global hierarchy, or says
"not considered: no data". Everything is local and deterministic: the text vectors are
`pingala_knowledge`'s hashed embedding, no site data is sent anywhere, and the ranking is a pure
function of the brief, the site and the library (score, then key).

## 6. What the reader sees

Every data-derived value carries `provenance.data_ref.weighting` (RFC-0021):

```json
{
  "rule": "docs/research/data-weighting/README.md",
  "factors": ["trust", "measure", "size", "currency"],
  "attestation": {"source": "owner_attestation", "date": "2026-09-25",
                  "record": "docs/data/validation-attestation.md"},
  "n_weighted": 14, "weight_total": 8.6, "not_mapped": 4,
  "places": [{"sample_id": "...", "weight": 0.83}, ...]
}
```

and the note says it in words: *"Pedestrian-street share: evidence-weighted median of 14 comparable
measured places (Gamla Stan, El Born, Covent Garden, Indre By and 10 more); 4 comparable places did
not measure it."*

## 7. What this does not do

- It does not weight by anything we have not measured. Population, sale rates, climate, terrain,
  sun and wind stay "not considered: no data": an attestation cannot validate uncollected data.
- It does not raise a number because an expectation is higher. Where the measured places cannot
  support a value, the engine reports the gap.
- It does not touch safety floors, determinism per seed, or what binds in Comply mode.
