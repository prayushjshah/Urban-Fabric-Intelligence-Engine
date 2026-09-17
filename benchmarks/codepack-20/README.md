# codepack-20 — M6 code-pack verification benchmark

**Gate (PRD §5, M6 "ready when")**: the code pack **matches manual checks on 20 sites** — every
computed hard constraint (FSI incl. premium/TDR where applicable, setbacks, height, ground
coverage, parking) equals the value verified by a licensed planner for that site. Also part of the
M6 gate: 95% of 100 real client boundary files processed without manual fixes (tracked separately).

## Files

| File | Content |
|---|---|
| `sites.csv` | One row per (site, constraint): inputs and the planner-verified value. Header only for now |

## Protocol

- 10 UDCPR sites (Maharashtra, excluding Mumbai) and 10 GDCR sites (Gujarat), covering residential,
  commercial, mixed and institutional zones, road widths from 9 m to 30 m, plot areas from 500 m²
  to 50 ha, and at least 3 special cases (TOD zone, heritage/congested area, hill station).
- A licensed planner computes each value by hand from the notified regulations, citing the clause
  (`clause_ref`), and signs off (`verified_by`, `verified_at`).
- Match rule: numeric values equal within ±0.01 for ratios and ±0.05 m for lengths; the clause
  reference must match the `HardConstraint.provenance.code_ref.clause` produced by the pack.
- Any mismatch is a gate failure until the pack or the manual check is corrected, with the
  correction recorded in the pack changelog.
