# Context-continuity benchmark (RFC-0012)

- Generated: 2026-09-21T07:27:39Z | kernel 0.5.0 | seeds 1, 7, 42
- Before = same site without `context.streets` (rotated grid + access points only); after = context-connected network (methodology v1 step 1).
- `street_continuity` = share of context street ends at the boundary that a street of the design continues (vector form of the RFC-0010 spike metric).

| Site | Stubs | | Continuity (mean / min) | FSI | DCPR/limits pass | Blocks | Mean block m² | Walkability | s/variant |
|---|---|---|---|---|---|---|---|---|---|
| amsterdam-jordaan | 15 | before | 0.24 / 0.13 | 1.39 | 100% | 13 | 3114 | 0.93 | 0.2 |
|  |  | after | 0.84 / 0.80 | 1.15 | 100% | 18 | 2070 | 1.00 | 0.3 |
| mumbai-demo | 12 | before | 0.25 / 0.08 | 1.37 | 100% | 29 | 3142 | 0.98 | 0.5 |
|  |  | after | 0.69 / 0.67 | 1.17 | 100% | 28 | 3054 | 0.98 | 0.5 |
| nyc-greenwich-village | 11 | before | 0.33 / 0.27 | 1.34 | 100% | 13 | 3057 | 0.94 | 0.3 |
|  |  | after | 1.00 / 1.00 | 0.85 | 100% | 19 | 1607 | 1.00 | 0.2 |
