# Conformance iteration, 2026-09-25: weighting and retrieving the data we already have

**What this is.** The second fix-and-measure pass against the conformance harness
([spec](conformance-spec.md)). The [first pass](conformance-iteration-2026-09-23.md) took the
**hard** checks — what the brief or the edit states, plus the safety floors — to 99.9% and
deliberately left the **oracle** clusters alone, because they are data and weighting questions.
This pass is those questions: agreement with what an informed urbanist expects, which sat at 50.7%.

**Where:** `D:/pingala-data/rnd/conformance-2026-09-22/`, label `wt-r1` against the baseline label
`final`. The scenario file and the oracle answers (prompt digest `cc7738ba8b5b`) are untouched, so
every number is on the same scenarios and the same expectations, and checks stay at version
**1.1.0** on both sides: the delta is the engine's.

**Rules kept.** No scenario id, brief string, place-name list or site is special-cased. Every
threshold is either read off the library itself (the walking-coverage floor is the library's own
25th percentile) or a documented rule with unit tests. Safety floors, determinism per seed,
provenance on every value and Comply-mode code binding are unchanged. No new data was collected:
this is re-indexing and re-weighting what we already hold. One schema change, additive, with
[RFC-0021](../rfcs/0021-evidence-weighting-comparable-places.md).

## What was wrong, in one sentence each

1. **A missing measurement counted as a zero.** 44 of 105 library places have no way tagged
   `highway=pedestrian`; in 18 of them the walking network is barely mapped at all, so their "0%"
   was a blank dragging every quantile down.
2. **Every place counted the same.** A modelled height from a 40-building tile weighed as much as a
   measured one from 900 buildings, though the engine records which is which.
3. **The statistic was a world average.** A quantile over all 105 places answers "what do cities
   look like on average", not "what do places comparable with *this* brief on *this* site look
   like".
4. **A scale mismatch.** A 2–5 ha site builds local streets, lanes and walkways; the statistic it
   was compared against was a whole 1 km tile, arterials included.
5. **A named place did not carry its own blocks.** "Like the Eixample" took the Eixample's FSI and
   heights but re-derived its *block type* from climate and coverage and its *block size* from a
   global median. The typology dataset's 4,805 per-block labels were never read.
6. **The kernel did not deliver what the intent stated.** A stated pedestrian share was rounded to
   a whole number of streets and then halved again by the street hierarchy; the block grid was
   spaced correctly and then cut in half by the streets that continue the city.

## The changes

| # | Cluster | Root cause | What changed |
|---|---|---|---|
| 1 | `oracle:original:pedestrian_share:intent_low` (heldout 75) | `builder.py:519` took a quantile over `layer_stats:global`, where 44 of 105 places report 0% and 18 of those never mapped a footway | `layer_stats.py` format **0.3** separates a measured zero from a blank: a place counts as measured when it has *some* pedestrian street, or when its walking network (`footway`, `path`, `steps`, `corridor`, `pedestrian`) reaches the library's own 25th-percentile walk-to-car ratio (**0.173** here). Blanks are left out and counted in provenance. The share is read off each place's **fine network** (local + lane + pedestrian), the scale a site is comparable with. The quantile comes from the *comparable* places (`retrieval.py`), not the world. |
| 2 | `oracle:original:car_access:full_not_limited` (heldout 52) | `signals.py:493` read "deliveries by van" as full car access; `builder.py` called a district "limited" only above the library's **75th** percentile pedestrian share | "limited" means some streets inside are not car streets, so the split is the **typical** pedestrian share of comparable measured places, not their upper quartile. The brief's wording is separated: carrying traffic is `full`, deliveries / fire / a car to the door is `limited`. |
| 3 | `oracle:original:fsi:intent_low` (heldout 33) | `density.py` context tier went straight from the site's city to a region-wide or global quantile | the comparable places come between them (`density.context`). |
| 4 | `oracle:original:block_area_m2:kernel_low` (heldout 31) | `s1_network.spacing` sizes the grid for the intent's block size correctly, then the streets that continue the city (RFC-0012) cut every block in half | a stage-1 pass removes **our own** grid lines, one at a time and only while each removal brings the mean block area closer to the intent's, never touching a locked road, a street that continues the city, a collector at an access point or the last interior street, and stopping before a block passes the intent's largest or its longest perimeter. What stopped it is recorded in `state["block_size_cap"]`. |
| 5 | `oracle:original:typology:detached_pavilion` (heldout 41) | the kernel re-chose the type from climate and coverage; a named place's own blocks were never read | `place_form.py` reads the typology dataset's per-block labels per place (105 of 141 areas are library places, slivers excluded) and the intent writes the leading type as `blocks.typology` (RFC-0021). The kernel treats it as a type the brief named, so a code adapts it rather than replacing it, and a stated FSI no longer pushes it to towers. The chat-edit path's hand-written place→type list is now the fallback behind the measurement. |
| 6 | `oracle:original:block_area_m2` / `height` on the place tier (heldout 9 + 52 block/size) | `builder._blocks` used a global median even for a named place | the named place's measured block area sets `blocks.size_min`/`size_max`, centred on its median so the kernel's grid spacing lands on it. |
| 7 | kernel delivery | `s1_network` took `round(share x count)` streets and then turned every other one into a lane with a four-level hierarchy | pedestrian streets are chosen by **length**, and the hierarchy's lanes come from the streets that were *not* chosen. |
| 8 | a hard FSI cap could be crossed | whole-floor placement rounded the total a fraction of a floor over the cap (a 12 ha site capped at 0.8 came out at 0.801, constraint report failing) | `s4_massing._enforce_fsi_cap` trims the tallest buildings until a code or user FSI cap holds. Latent before this pass; bigger blocks made it show. |
| 9 | the option ranking had the same blank-as-zero bug | `generator/scoring/reference.py` derived the pedestrian reference straight from `length_m` | a place with no pedestrian street and no walking network mapped carries no pedestrian measurement there either. |

Evidence weighting is now in **one** module, `services/intent/src/pingala_intent/evidence.py`:
`trust x measure x size x currency`, documented in
[`docs/research/data-weighting/README.md`](../research/data-weighting/README.md) and written into
every `data_ref` as `weighting` (RFC-0021), with the number of comparable places that had no
measurement to contribute. The owner's attestation of 2026-09-25 is the dataset-level `trust`
factor, carried as `source: owner_attestation` with its date; *measured versus modelled* is
untouched, because it says how sharp a number is, not whether it is believed.

## The measurement

<!-- FILLED IN FROM reports/iterate-wt-r1.json -->

## Data gaps, not bugs

Three clusters are limited by what our data measures, not by how it is weighted. Each is stated
with the numbers rather than closed by raising a value to meet an expectation.

### Pedestrian-only streets in a new district

Our library measures `highway=pedestrian` in existing cities. On the 87 places where the walking
network was surveyed, the pedestrian share of the fine network is: q25 **0.000**, median **0.046**,
q75 **0.160**, q90 **0.349**. An informed urbanist's expectation for a *new* district, on the same
scenarios and even where the brief says nothing about mobility, is median **0.28** (q25 0.20,
q75 0.35). No weighting of this library reaches that median: it is a design norm for new
development, and the closest measured thing we hold — the upper decile of existing fabric — is
0.35. Closing the rest would need a dataset of *designed* districts, which we do not have.

**And the 18 not-mapped places are all South and East Asian dense fabric** — the five Ahmedabad
pols, Mumbai's Fort, Girgaon, Kalbadevi, Bandra West, Andheri West and two OpenGen tiles, three
Pune peths, Hanoi's Old Quarter, Beijing's Nanluoguxiang hutongs, San Telmo. These are exactly the
places whose lanes *are* pedestrian in reality. A South Asian site can therefore no longer read
this share from its own city, and the engine says so instead of reporting a zero. That is a gap in
the open data we hold, not a modelling choice.

### Open space

The library's measured `form.open_space.ratio` is mapped **public** open space inside a tile: q25
0.023, median **0.057**, q75 0.121, q90 0.221. What the harness measures on a design is the
kernel's `open_space_ratio`, which counts reserved open space **and** the courtyards and communal
greens inside blocks — things OSM does not map as open space. The expectation is median **0.25**,
roughly the library's 92nd percentile. The two numbers are not the same quantity, so raising the
intent to meet the expectation would be fitting, not measuring. The typology dataset does hold a
measured `interior_open_share` per block, which is the missing half of the comparison; wiring it in
is the honest fix and is left as the next step rather than guessed at here.

### Street pattern

The expectation asks for `mixed` (orientation entropy 0.881–0.968) or `organic` (≥ 0.968) in 35 of
100 held-out designs. At `organicness` 1.0 — the top of the intent's range — the kernel produces
entropy **0.798**: it deforms a grid, it does not generate a non-gridded network. This is a kernel
capability gap, not a statistics or weighting one, and it needs a different network generator
rather than a stronger wiggle; a stronger wiggle would move the number without producing the thing.
Left alone deliberately.

### The stale library entries

The earlier report's warning that `barcelona-eixample`, `mumbai-fort` and `pune-kasba` rest on older
analysis versions **does not reproduce**: all 105 analysed entries record the versions the analysis
registry runs today, so the `currency` factor is 1.0 for every place and no re-index is needed. The
three keys named are *seed* entries, which carry no metrics and so never enter a statistic. The
weighting still discounts a stale metric by `STALE` when one appears, and the check is now part of
the documented rule.

## Datasets: what is now used, and what was judged too noisy

| Dataset | Before | Now |
|---|---|---|
| Precedent library (105 analysed places) | measured metrics, flat reliability weights | evidence-weighted (measured before modelled, sample size, currency), blanks separated from zeros |
| Layer statistics | pedestrian / one-way / cycleway / green shares, zeros and blanks mixed | format 0.3: walking-network coverage, fine-network share, measured-vs-not-mapped, green share `None` where no open space was surveyed |
| Typology dataset — **per-place block labels** | unused (only the aggregate `typ:*` profiles) | **used**: a named place's leading block type and its block-size range (`place_form.py`) |
| Typology dataset — `interior_open_share`, `courtyard_share` | unused | **not used yet**: it is the missing half of the open-space comparison above, and wiring it in changes what `open_space_ratio` means, which needs its own pass |
| Urban OpenGen rasters (42,272 blocks, `opengen_by_typology`) | typology profiles only | **not used** for the intent: 17,133 of its blocks are `open_or_undeveloped` and 8,170 are `mixed`, so its per-block labels are too coarse to name a place's type; licence is non-commercial and internal either way |
| Methods dataset | walking catchment only | unchanged (no further measured quantity it holds fits a parameter here) |
| CEPT studio records | typology profiles | unchanged |

## Reproducing

```
uv run pingala rnd conformance iterate --label wt-r1 --baseline final --split heldout --limit 100
```

Tests: `uv run python scripts/test_all.py`. New suites:
`services/intent/tests/unit/test_evidence_weighting.py` (20 tests: blanks, the four weight factors,
retrieval, per-place block form) and `libs/kernel/tests/test_delivers_intent_grain.py` (8 tests: the
length-based pedestrian pick and the block-size pass).
