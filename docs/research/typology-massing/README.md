# Plot vs buildable area: before and after block typologies (kernel 0.6.0, RFC-0013)

Date: 2026-09-21. How to reproduce:

```
uv run python -m benchmarks.runner.typology_sites --db D:/pingala-data/rnd/datahub-ro-copy.db   # a COPY, read-only
uv run python -m benchmarks.runner.typology_massing --images docs/research/typology-massing
```

**Before** means `blocks.typology: off`, which is the kernel 0.5.0 massing. There, buildings fill
their plots to the intent's coverage and depth. Its spacing and setback shortfalls are now
reported, not repaired. **After** is the kernel 0.6.0 default: each block gets a typology, and
each plot gets a buildable area with light and air. The validation pass then repairs spacing.

Sites (`benchmarks/typology-sites`):

- `mumbai-demo`: DCPR 2034, the real Andheri West surroundings, and 300 neighbouring buildings.
- `jakarta-centre`: hot-humid, no code pack, a 240 m square from the Data Hub copy.

Briefs: the confirmed Mumbai demo intent (a Siena-like brief), plus three briefs applied to it
(medieval / organic, towers in a park, dense low-rise courtyard houses). The rule reader reads
each brief; no model is used. Colours: brown = perimeter, informal and courtyard fabric; blue =
detached, towers and point blocks; green-grey = slabs; grey = podiums. Holes are courts and light
wells. The table below gives means over seeds 1, 7 and 42; the images use seed 1.

| Site / brief | | Typologies | FSI | Coverage | Gap m | Attached | Wall | Court | Gap/H ok | Wells missing | Too close | Repaired | Streets | Open / fallback plots | Breathability | Pass |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| jakarta-centre/demo | before | plot = building | 0.80 | 0.63 | 0.1 | 0.69 | 0.88 | 0.000 | 0.01 | 13 | 89 | 0 | 0 | 0 / 0 | 0.21 | 0% |
|  | after | perimeter 100% | 0.64 | 0.58 | 0.1 | 0.85 | 0.84 | 0.021 | 0.18 | 7 | 0 | 45 | 0 | 4 / 0 | 0.56 | 100% |
| jakarta-centre/medieval-organic | before | plot = building | 0.52 | 0.61 | 0.1 | 0.69 | 0.93 | 0.000 | 0.15 | 3 | 44 | 0 | 0 | 0 / 0 | 0.32 | 0% |
|  | after | informal fine grain 100% | 0.36 | 0.46 | 0.1 | 0.65 | 0.79 | 0.005 | 0.36 | 5 | 0 | 19 | 0 | 5 / 0 | 0.50 | 100% |
| jakarta-centre/towers-park | before | plot = building | 0.74 | 0.25 | 1.1 | 0.51 | 0.74 | 0.000 | 0.00 | 2 | 163 | 0 | 0 | 0 / 0 | 0.15 | 0% |
|  | after | tower in park 71%, slab 17%, open perimeter 12% | 0.41 | 0.21 | 7.3 | 0.23 | 0.34 | 0.000 | 0.91 | 0 | 0 | 1 | 0 | 0 / 1 | 0.88 | 100% |
| jakarta-centre/courtyard-lowrise | before | plot = building | 0.42 | 0.65 | 0.1 | 0.75 | 0.86 | 0.000 | 0.62 | 13 | 11 | 0 | 0 | 0 / 0 | 0.54 | 0% |
|  | after | courtyard house 100% | 0.43 | 0.50 | 0.1 | 0.72 | 0.85 | 0.100 | 0.47 | 16 | 0 | 13 | 0 | 2 / 1 | 0.69 | 100% |
| mumbai-demo/demo | before | plot = building | 1.17 | 0.41 | 9.7 | 0.00 | 0.96 | 0.000 | 0.38 | 0 | 0 | 0 | 0 | 0 / 0 | 0.75 | 100% |
|  | after | detached 100% | 1.08 | 0.40 | 9.7 | 0.00 | 0.94 | 0.000 | 0.97 | 0 | 0 | 0 | 0 | 3 / 0 | 0.99 | 100% |
| mumbai-demo/medieval-organic | before | plot = building | 0.74 | 0.42 | 8.2 | 0.00 | 0.92 | 0.000 | 1.00 | 0 | 0 | 0 | 0 | 3 / 0 | 1.00 | 100% |
|  | after | informal fine grain 100% | 0.64 | 0.35 | 8.2 | 0.00 | 0.96 | 0.000 | 1.00 | 0 | 0 | 0 | 0 | 3 / 0 | 1.00 | 100% |
| mumbai-demo/towers-park | before | plot = building | 1.24 | 0.21 | 16.8 | 0.00 | 0.78 | 0.000 | 0.04 | 0 | 9 | 0 | 0 | 7 / 0 | 0.53 | 0% |
|  | after | tower in park 82%, slab 18% | 1.14 | 0.23 | 28.7 | 0.00 | 0.40 | 0.007 | 0.66 | 0 | 0 | 0 | 0 | 0 / 0 | 0.86 | 100% |
| mumbai-demo/courtyard-lowrise | before | plot = building | 0.67 | 0.38 | 8.2 | 0.00 | 0.96 | 0.000 | 1.00 | 0 | 0 | 0 | 0 | 0 / 0 | 1.00 | 100% |
|  | after | courtyard house 100% | 0.71 | 0.42 | 8.5 | 0.00 | 0.97 | 0.065 | 1.00 | 8 | 0 | 0 | 0 | 1 / 0 | 0.95 | 100% |

What the columns mean:

- **Coverage** is footprints over the plots they stand on.
- **Gap** is the median distance to the nearest building; 0.1 m means a party wall.
- **Attached** is the share of buildings that share a wall.
- **Wall** is frontage continuity.
- **Gap/H ok** is the share of floor area whose clear distance to the next building is at least
  0.5 × height (hot-humid).
- **Too close** counts pairs under the global spacing floor after massing: `max(3 m, 0.25 H)` up
  to 15 m and `max(6 m, 0.3 H)` above, with party walls up to 24 m exempt.
- **Pass** means no violation of any kind: code, user limits, the spacing floor or streets.

Full numbers are in `benchmarks/reports/typology-massing-latest.{md,json}`.

## Reading the table

- Every *after* design keeps the spacing floor. Before, 9-163 pairs per design fell below it.
  Floor area meeting the climate's gap-to-height ratio rises on every site where buildings stand
  apart. The one exception is Jakarta courtyard houses (0.62 → 0.47): their courts are carved
  into the buildings, and their narrow lanes are what the typology is.
- Light wells: every attached building deeper than 15 m, and every courtyard house, needs a court.
  Where none fits (narrow DCPR-detached courtyard houses), the kernel reports it and does not
  hide it.
- FSI falls where the old massing packed buildings edge to edge (Jakarta −20 to −46%). It rises
  where typologies fit the brief (courtyard low-rise +2 to +6%). On the Mumbai demo it falls
  8% (towers 8%): DCPR already opened gaps, and the detached typology keeps 0.5 × height. What the
  typologies leave short of the FSI target is reported in `block_metrics.fsi_shortfall` and in
  the asked-vs-delivered report.
- DCPR (Comply mode) still wins: all Mumbai *after* designs pass with zero code violations. DCPR's
  Table A rules out party walls, so the rows / courts / informal typologies score half, and the
  reason is in `R-BLK-TYPOLOGY`.

## Audit checks (`docs/audit/decision-provenance.md`), before → after

| # | Finding | Before (kernel 0.5.0 massing) | After (0.6.0) |
|---|---|---|---|
| 1 | Spacing only with DCPR + `zone` | Generic site (GS-01), 60 m brief: tall buildings **0.1 m** apart (32 m high), **631** pairs under the floor | closest tall pair **11.2 m**, **0** pairs |
| 2 | No side / rear / pair checks without a pack; user setbacks ignored | no spacing or side / rear check ran without a pack, so the design above read `passed`; now its **631** pairs are flagged. User rear setback 6 m: **216** buildings short, unreported | **0** short, `passed` |
| 3 | Missing code inputs dropped silently | DCPR without `zone`: only the street-width rule ran, nothing said | **5** Table A / 18A rules reported as unchecked (`no_matching_case`, `source: code`); spacing floor still holds |
| 4 | Plots ignore height; DCPR plots left empty | DCPR 60 m brief: median plot 1,292 m², towers to 58 m on plots sized for the intent, not for the height; the spacing floor is broken (flagged) | plots sized for height (median **2,228 m²**, 44 m frontage), point blocks up to 48 m (FSI 1.50 vs 2.34: the shortfall is reported), **0** violations; plots that can't take a typology get its fallback or are counted (`plots_open`, `plots_fallback`) |
| 5 | Street width from the LOWEST height; pedestrian streets as access | 150 m brief on 9 m streets: narrowest street **9 m**, towers capped at 67 m, spacing violations | narrowest street **18 m** (Reg. 19 for the tallest), towers 99 m, `passed`; pedestrian streets are no longer plot access |
| 6 | Uniform height field text claimed "rising towards the square" | "…rising towards the main square." | "…about even across the site." (the field actually used) |

The owner's checks, counted on the study sites (before → after): building pairs too close
**0-163 → 0**; streets under the class minimums **0 in both** (stage 1 now builds every street to them: with the 0.5.0 carriageway splits the demo's local streets had 4.5 m against 5.5 m and lanes 1.5 m against 3 m); buildings
without a height **0 → 0**. Every kernel building has floors × 3.2 m, and neighbours without a
height now get one, marked as estimated.

## Images

Before and after for each run: `mumbai-demo--{demo,medieval-organic,towers-park,courtyard-lowrise}-{before,after}.png`,
`jakarta-centre--{demo,medieval-organic}-{before,after}.png`.
