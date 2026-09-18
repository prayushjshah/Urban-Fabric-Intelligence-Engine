# DCPR 2034 yield: plot amalgamation and tower on podium

Kernel 0.2.0. Measured on the Mumbai demo (`libs/kernel/tests/fixtures/mumbai_demo_*.json`: 11.6 ha,
suburbs, residential zone, 18 m access road, brief "Siena-like fine grain", intent FSI target 2.34,
heights 8 to 28.3 m, mean 16.1 m ± 3.7 m, 25% open space).

## Result

Same site, same intent, same 10 seeds (1, 2, 3, 5, 7, 11, 42, 99, 2024, 122801817285787). Median
generation time of 3 runs per seed, one Windows 11 laptop, same session.

| Kernel options | Achieved FSI, mean (min–max) | Permissible FSI | Share of permissible | DCPR pass rate | Generation time (median) | Buildings | Mean height |
|---|---|---|---|---|---|---|---|
| **Before** (amalgamation and podium off = kernel 0.1.0) | 0.81 (0.73–0.92) | 2.4 | 34% | 100% | 0.24 s | 61 | 19.6 m |
| Amalgamation only | 1.31 (1.20–1.49) | 2.4 | 55% | 100% | 0.35 s | 38 | 19.7 m |
| **After** (amalgamation + podium, the default) | **1.31 (1.20–1.49)** | 2.4 | **55%** | **100%** | 0.35 s | 38 | 19.7 m |

- Achieved FSI rises by 62% on average (every seed by at least 50%), with no DCPR violation on any
  seed and the independent re-measurement in `test_codecheck.py` still passing.
- Permissible FSI is Reg. 30(A) Table 12 for suburbs on an 18–27 m road (2.4). Per-plot FSI by the
  width of each internal street is not applied (the layout is one plot on the 18 m road).
- Generation time grows by about 0.11 s per design (the amalgamation compares layouts with the
  same code checks massing uses). The performance guard (< 5 s) is far away.
- "Before" is reproducible: with the intent's massing switches `plot_amalgamation: off` and
  `podium: off` (UPS 1.3.0, RFC-0007; the benchmark passes the same through the internal
  `KernelOptions(amalgamate=False, podium=False)` adapter) the kernel output is byte-identical to
  kernel 0.1.0 apart from the version stamp (checked on three seeds). Every variant records the
  switches it was made with in `version_stamp.kernel_options`.

Reproduce: `uv run python -m benchmarks.runner.dcpr_yield --lengths 30,60,0` (writes nothing
unless `--json` is given; the numbers above are in `benchmarks/reports/dcpr-yield-latest.json`).

Locked by tests: `libs/kernel/tests/test_yield.py` (FSI ≥ 1.2 and ≥ 1.4 × before on seeds 1, 42,
122801817285787, no violations, heights within the mean-height allowance, valid non-overlapping
plots of at least the Reg. 26 minimum size, determinism) and `test_codecheck.py`
(`test_yield_never_exceeds_fsi_limit`, now ≥ 1.2).

## What changed

### 1. Plot amalgamation (`libs/kernel/src/pingala_kernel/stages/amalgamate.py`)

Stage 3 still cuts each block into rows of 8 m plots. In stage 4, with a code pack, each block piece
gets one alternative to the existing row plots, kept only if the code permits at least 2% more
floor area on it (same plot plans as massing: front set-back, Table A open spaces, Reg. 19 street
width, coverage and building depth, compared at the character's mean-height allowance):

- **Through plots** where the front, middle and rear rows touch: strips across the whole depth, so
  a plot fronts streets on both sides and has no rear boundary (no rear open space lost between
  back-to-back rows).
- **Deepened rows** where a courtyard separates the rows: each row takes the courtyard land behind
  it up to the midline and is re-cut, so rear open spaces fall in the courtyard. The courtyard stays
  open because footprints keep to the intent's building depth behind the street.

Street-wall continuity is unchanged: strip widths follow the same continuity target as the row
plots (`combine_plots`), and no building on an amalgamated plot may be longer along the street than
`MAX_AMALGAMATED_BUILDING_LENGTH_M` (45 m). Plots below DCPR Reg. 26 Table No 10 (125 sq m, no side
under 9 m, detached) are never created. Deterministic: no randomness, sorted processing.

Where the floor area was lost before (seed 1): blocks 78% of the site, open space 26%, plots only
42% (courtyards between rows took 9–12% of the site), and footprints covered 32% of their plots.
After: plots 51% of the site, footprints 40% of their plots.

### 2. Tower on podium (`s4_massing.add_podiums`)

A one-level parking podium goes under a building only when Reg. 37(31) is met (plot ≥ 1000 sq m,
podium ≤ 32 m), the tower keeps every floor and its footprint and still passes every check at its
new height, the building is not a high-rise, the mean height stays within the character allowance,
and the podium adds at least 100 sq m of parking floor. Podium floors are not counted in FSI
(Reg. 31(1)(iii)); their area is reported under `built_area_by_use.parking`.

**On the demo no podium is chosen, and that is the honest answer.** Across seeds 1, 7, 11, 42 and
122801817285787: 128 candidate towers would break Table A once lifted by the podium (DCPR Reg. 2(73)
counts the podium in building height, and Table A open spaces grow with height), 34 plots are under
1000 sq m and 23 buildings are already at the height cap. None could take a podium without losing
FSI floor area. A parking podium adds parking, not FSI, under DCPR as encoded. See RFC-0007 §7 for
the two readings that could change this (both need a planner).

### 3. Character knob: longest building on an amalgamated plot

| `MAX_AMALGAMATED_BUILDING_LENGTH_M` | Achieved FSI, mean (min–max) | Buildings |
|---|---|---|
| 30 m (same as row plots) | 1.18 (1.04–1.32) | 49 |
| **45 m (default)** | **1.31 (1.20–1.49)** | 38 |
| 60 m | 1.31 (1.20–1.49) | 38 |
| no limit | 1.31 (1.20–1.49) | 38 |

Like `MEAN_HEIGHT_ALLOWANCE` (unchanged, 1.0), this is a character decision for the owner: 45 m
gets all the gain the continuity target allows; 30 m keeps shorter buildings at about 10% less FSI.

### Why not 2.0–2.4

With the brief's mean-height allowance (19.8 m, about 6 floors), 25% open space, ~22% roads and
63% ground coverage, even a plot with no set-backs at all would reach about
0.52 × 0.63 × 6.2 ≈ 2.0. Table A side/rear open spaces, the 4.5 m front set-back and the 13.7 m
building depth take the rest. Reaching 2.4 needs taller buildings than this brief allows, or the
podium readings in RFC-0007 §7.

## Rules added to the DCPR pack (`libs/codepacks/rules/dcpr/37-podium.yaml`)

All `needs_expert_review`; the citation guard (`test_packs.py`) passes.

| Rule | Kind | Value | Clause | Source line (`docs/codes/DCPR-2034-clean.md`) |
|---|---|---|---|---|
| `dcpr.37.31.podium_min_plot_area` | plot_area_min | 1000 sq m | Reg. 37(31) | 6412 |
| `dcpr.37.31.podium_max_height` | height_max | 32 m | Reg. 37(31) | 6414 |
| `dcpr.37.31.podium_front_clearance` | advisory | 3.0 m | Reg. 37(31) | 6423 |

New design input `structure` (`building` / `podium`) in `pack.yaml`; the rules match only a podium,
so buildings and the site check are unaffected, and the site's `unchecked_limits` lists the podium
height limit as design-dependent (it is checked on the generated design). Also relied on, not
encoded as rules: Reg. 2(98) podium definition (line 310), Reg. 2(73) height of a building (line
268), Reg. 31(1)(iii) parking floors free of FSI (line 1897), Reg. 26 Table No 10 minimum plot
(lines 1612–1613, already in the pack).

## For expert review

1. Podium side and rear margins: the text lets a podium extend beyond the building line but gives no
   distance for buildings up to 32 m; the kernel keeps the Table A open space for the podium's own
   height (≥ 3.6 m residential), and the full Table 18A front set-back (not the 3.0 m relaxation).
2. Whether Table A for a tower above a podium is measured from ground (assumed, Reg. 2(73)) or from
   the podium top.
3. LOS on a podium (Reg. 27 Note 2, up to 40% of required LOS) is not used to free ground.
4. Podiums with car lifts only (no stated height limit) and high-rise podiums (Reg. 47(1)(B)) are
   not modelled; the kernel gives high-rise buildings no podium.
5. Amalgamated plots are assumed to be one plot for Table A (one owner / one proposal), and a
   courtyard split at its midline is assumed to belong to the plots on either side.
6. Per-plot FSI by internal street width (Table 12) is not applied; the site's 18 m road is used.
