# hand-measured-20 — M2 fabric analysis benchmark

**Gate (PRD §5, M2 "ready when")**: form metrics **validated against 20 hand-measured samples within
±5%** (relative error, per metric), and **one 25 ha sample analysed in < 60 s**. Values computed
from estimated inputs must carry `MetricValue.estimated = true`.

## Files

| File | Content |
|---|---|
| `measurements.csv` | One row per (sample, analysis): hand-measured value and method. Header only for now |

## Protocol

- 20 samples from the seed library (at least 8 Indian fabrics, at least 6 from other non-Western
  regions), each a 500 m × 500 m tile acquired by M1 with full licence records.
- Two surveyors measure each metric independently in GIS from the same source layers used by M2
  (not from imagery M2 cannot see), following the definitions in `libs/analysis` docstrings — e.g.
  median street width is length-weighted, height statistics are footprint-area-weighted,
  intersections are nodes with degree ≥ 3. Where they differ by > 5%, a third measurement resolves it.
- Metrics covered first: every id in `pingala_analysis.catalogue()` with `category = form`.
- Pass rule: `abs(computed - measured) / measured ≤ 0.05` for every (sample, metric) with
  `measured > 0`; for zero-valued measurements the computed value must be ≤ 0.01 in the metric's unit.
- Timing: `form_vector` + all form analyses on the largest 25 ha tile on the reference CPU node.
