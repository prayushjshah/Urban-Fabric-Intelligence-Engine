# Typology-massing benchmark (RFC-0013)

- Generated: 2026-09-21T15:19:35Z | kernel 0.6.0 | seeds 1, 7, 42 (means)
- Before = `blocks.typology: off` (buildings fill their plots to the intent's coverage and depth, kernel 0.5.0); after = block typologies and a buildable area per plot.
- Coverage = footprints over their plots; gap = median distance to the nearest building (0.1 = party wall); attached = share sharing a wall; wall = frontage continuity; gap/H ok = floor-area share whose clear distance to the next building is >= k x height (k = 0.5, hot-humid); wells missing = deep / courtyard buildings without a court.

- Too close = building pairs under the global spacing floor after massing (3 m / 0.25 x H up to 15 m, 6 m / 0.3 x H above; party walls up to 24 m exempt); repaired = pairs massing brought up to it; streets = streets under the class minimums; open / fallback plots = plots left open / given a lower typology. Pass = no violation at all (code, user limits, spacing floor, streets).

| Site / brief | | Typologies | FSI | Coverage | Gap m | Attached | Wall | Court | Gap/H ok | Wells missing | Too close | Repaired | Streets | Open / fallback plots | Breathability | Pass |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| jakarta-centre/demo | before | plot = building | 0.80 | 0.63 | 0.1 | 0.69 | 0.88 | 0.000 | 0.01 | 13 | 89 | 0 | 0 | 0 / 0 | 0.21 | 0% |
|  | after | perimeter 100% | 0.64 | 0.58 | 0.1 | 0.85 | 0.84 | 0.021 | 0.18 | 7 | 0 | 45 | 0 | 4 / 0 | 0.56 | 100% |
| jakarta-centre/medieval-organic | before | plot = building | 0.52 | 0.61 | 0.1 | 0.69 | 0.93 | 0.000 | 0.15 | 3 | 44 | 0 | 0 | 0 / 0 | 0.32 | 0% |
|  | after | informal fine grain 100% | 0.34 | 0.46 | 0.1 | 0.64 | 0.70 | 0.005 | 0.40 | 4 | 0 | 14 | 0 | 13 / 0 | 0.52 | 100% |
| jakarta-centre/towers-park | before | plot = building | 0.74 | 0.25 | 1.1 | 0.51 | 0.74 | 0.000 | 0.00 | 2 | 163 | 0 | 0 | 0 / 0 | 0.15 | 0% |
|  | after | tower in park 71%, slab 17%, open perimeter 12% | 0.40 | 0.20 | 7.3 | 0.23 | 0.33 | 0.000 | 0.91 | 0 | 0 | 1 | 0 | 0 / 0 | 0.88 | 100% |
| jakarta-centre/courtyard-lowrise | before | plot = building | 0.42 | 0.65 | 0.1 | 0.75 | 0.86 | 0.000 | 0.62 | 13 | 11 | 0 | 0 | 0 / 0 | 0.54 | 0% |
|  | after | courtyard house 100% | 0.43 | 0.50 | 0.1 | 0.72 | 0.85 | 0.100 | 0.47 | 16 | 0 | 13 | 0 | 2 / 1 | 0.69 | 100% |
| mumbai-demo/demo | before | plot = building | 1.17 | 0.41 | 9.7 | 0.00 | 0.96 | 0.000 | 0.38 | 0 | 0 | 0 | 0 | 0 / 0 | 0.75 | 100% |
|  | after | detached 100% | 1.08 | 0.40 | 9.7 | 0.00 | 0.94 | 0.000 | 0.97 | 0 | 0 | 0 | 0 | 3 / 0 | 0.99 | 100% |
| mumbai-demo/medieval-organic | before | plot = building | 0.74 | 0.42 | 8.2 | 0.00 | 0.92 | 0.000 | 1.00 | 0 | 0 | 0 | 0 | 3 / 0 | 1.00 | 100% |
|  | after | informal fine grain 100% | 0.64 | 0.35 | 8.2 | 0.00 | 0.96 | 0.000 | 1.00 | 0 | 0 | 0 | 0 | 3 / 0 | 1.00 | 100% |
| mumbai-demo/towers-park | before | plot = building | 1.24 | 0.21 | 16.8 | 0.00 | 0.78 | 0.000 | 0.04 | 0 | 9 | 0 | 0 | 7 / 0 | 0.53 | 0% |
|  | after | tower in park 82%, slab 18% | 1.17 | 0.23 | 30.3 | 0.00 | 0.40 | 0.006 | 0.70 | 0 | 0 | 0 | 0 | 0 / 0 | 0.88 | 100% |
| mumbai-demo/courtyard-lowrise | before | plot = building | 0.67 | 0.38 | 8.2 | 0.00 | 0.96 | 0.000 | 1.00 | 0 | 0 | 0 | 0 | 0 / 0 | 1.00 | 100% |
|  | after | courtyard house 100% | 0.71 | 0.42 | 8.5 | 0.00 | 0.97 | 0.065 | 1.00 | 8 | 0 | 0 | 0 | 1 / 0 | 0.95 | 100% |
