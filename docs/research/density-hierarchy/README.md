# Density hierarchy and Explore vs Comply modes (RFC-0018)

Date: 2026-09-22.

Owner direction: Pingala serves people who design and people who write policy. Density must come
from data, in a fixed hierarchy, and a statutory code (DCPR) must not cap designs by default.

- The rules are in constitution 2.2.0, principle V: Hard Constraints Win in Comply mode, with
  honest baselines in both modes.
- The contract is RFC-0018 (UPS 1.9.0).

How to reproduce. The run uses the rule reader, with no model. It opens the analysed library of
the main checkout and a read-only copy of the Data Hub:

```
LIBRARY_DIR=<main checkout>/data/cache/library \
  uv run python -m benchmarks.runner.density_modes --images docs/research/density-hierarchy \
  --out docs/research/density-hierarchy/density-modes.json
```

The run has these settings:

- **Site:** the Mumbai demo site: DCPR 2034, Suburbs. The zone is residential, taken from the
  mapped land use.
- **Seed:** 1.
- **Kernel:** 0.7.0.

Explore and Comply use the same brief reading and the same data. Only the mode differs.

- **"Against DCPR" column.**
  - **Explore:** the kernel's `constraint_report.baseline` gives every DCPR rule the design goes
    beyond, with the delta. The deltas of setbacks and road widths are negative: the design keeps
    less than the code asks for.
  - **Comply:** the `constraint_report.violations`.
- **The code's FSI (2.4 here).** It always comes from the code pack's own evaluation through the
  seam `pingala_codepacks.baseline.baseline_fsi`. Only base Table 12 is evaluated: the Reg. 33
  schemes and fungible Reg. 31(3) are not evaluated yet, so 2.4 is not Mumbai's real ceiling.
  Every note says so.

## Results

| Brief | Mode | FSI target (tier > chain) | Achieved | Built heights (m) | Typology mix | Against DCPR 2034 (base Table 12: 2.4) |
|---|---|---|---|---|---|---|
| courtyard (demo) | explore | 1.17 (secondary/character > code baseline) | 0.65 | 9.6-9.6 | informal organic 97, courtyard house 95 | target -51%, design -73% on FSI; exceeds 5: open space -51%, access street -100%, rear setback -99%, side setback -99%, front setback -67% |
|  | comply | 1.17 (secondary/character > code cap) | 1.13 | 9.6-9.6 | courtyard house 15 | passed, 0 violations |
| medieval (demo) | explore | 2.25 (secondary/character > code baseline) | 0.94 | 9.6-19.2 | informal organic 211 | target -6%, design -61% on FSI; exceeds 5: open space -47%, access street -100%, rear setback -99%, side setback -99%, front setback -76% |
|  | comply | 2.25 (secondary/character > code cap) | 1.18 | 19.2-19.2 | informal organic 18 | passed, 0 violations |
| towers (demo) | explore | 3.85 (secondary/character > code baseline) | 0.98 | 9.6-48 | tower in park 25, slab 10, open perimeter block 2 | target +60%, design -59% on FSI; exceeds 4: open space -9%, access street -100%, rear setback -27%, side setback -32% |
|  | comply | 2.40 (secondary/character > code cap) | 1.10 | 16-96 | tower in park 20, slab 4 | target capped to 2.4; passed, 0 violations |
| cozy walkable | explore | 1.66 (tertiary/feel > ~~street width~~ (no data) > code baseline) | 1.00 | 12.8-12.8 | informal organic 199 | target -31%, design -58% on FSI; exceeds 5: open space -75%, access street -100%, rear setback -99%, side setback -99%, front setback -38% |
|  | comply | 1.66 (tertiary/feel > ~~street width~~ (no data) > code cap) | 0.62 | 12.8-19.2 | detached pavilion 47, informal organic 9 | passed, 0 violations |
| luxurious, one of a kind | explore | 1.29 (tertiary/feel > code baseline) | 0.53 | 12.8-16 | informal organic 139 | target -46%, design -78% on FSI; exceeds 5: open space -2%, access street -100%, rear setback -99%, side setback -99%, front setback -49% |
|  | comply | 1.29 (tertiary/feel > code cap) | 0.56 | 12.8-19.2 | detached pavilion 36, informal organic 24 | passed, 0 violations |
| like New York | explore | 3.37 (secondary/named place > code baseline) | 1.49 | 6.4-35.2 | point block on podium 43, detached pavilion 20 | target +40%, design -38% on FSI; exceeds 6: open space -79%, access street -100%, taller than Table A covers -33%, rear setback -54%, side setback -54%, front setback -42% |
|  | comply | 2.40 (secondary/named place > code cap) | 0.88 | 16-48 | point block on podium 13, tower in park 3, detached pavilion 1 | target capped to 2.4; passed, 0 violations |
| housing for 5,000 people | explore | 0.97 (primary: population > floor area per person > FSI > code baseline) | 0.86 | 9.6-16 | informal organic 248 | target -60%, design -64% on FSI; exceeds 5: open space -76%, access street -100%, rear setback -99%, side setback -99%, front setback -73% |
|  | comply | 0.97 (primary: population > floor area per person > FSI > code cap) | 0.97 | 16-19.2 | detached pavilion 45, informal organic 13 | passed, 0 violations |
| FSI 3.5 mixed-use | explore | 3.50 (primary/FSI > code baseline) | 0.98 | 9.6-16 | informal organic 232 | target +46%, design -59% on FSI; exceeds 5: open space -79%, access street -100%, rear setback -99%, side setback -99%, front setback -92% |
|  | comply | 2.40 (primary/FSI > code cap) | 0.75 | 16-19.2 | detached pavilion 23, informal organic 3 | target capped to 2.4; passed, 0 violations |

The plan images are `mumbai-demo--<brief>-<explore|comply>.png` in this folder, at seed 1. The
full numbers and the per-brief conflicts are in `density-modes.json`.

### "Why?" for the FSI target (from the intent's `fsi_basis`)

- **cozy walkable:** the rule reader reads *cozy* as three dimensions: height ↓, block size
  (grain) ↓ and street width ↓.
  - Target FSI: the median among library places in the lower half of measured height, block size
    and street width, matching 2 of the 3 (n=45).
  - Heights: the 25th percentile of the measured heights among places matching the other
    dimensions.
  - Street width: not applied yet (a `no_data` step).
- **luxurious and expensive, feels one of a kind:** *luxurious* is read as space between
  buildings ↑ (coverage in the lower half), open-space share ↑ and green share ↑.
  - Target FSI: the median of the 23 places that match all three (1.38; 1.29 after the seeded
    draw within the IQR).
  - *Expensive* and *one of a kind* have no measurable form in our data. The brief reading says so
    ("not considered"), and no number comes from them.
  - The owner's example (luxury leads to distant towers at FSI about 7) is not what the data
    says. The library's highest measured FSI is 4.86 (Hudson Yards), and places with generous
    spacing and green are around FSI 1.4.
- **like New York:** the city aggregate, a reliability-weighted median of 8 measured New York
  places (Greenwich Village, Harlem, Hudson Yards, the Lower East Side, Park Slope, SoHo, the
  Upper West Side and Williamsburg; heights 99% measured).
  - Heights come from the same places: mean 24.7 m, upper 49.2 m.
- **housing for 5,000 people:** FSI = 5,000 people × 22.4 m² gross floor area per person ÷
  11.58 ha = 0.97 (IQR 0.55-1.48).
  - The factor is the median of 8 CEPT case studies in South Asia, all in Ahmedabad: published
    FSI, plot area and people per hectare or population.
- **FSI 3.5 mixed-use:** stated in the brief.
  - Explore: reported as "FSI 3.5 · DCPR Reg. 30(A), Table 12, column 7 allows 2.4 here (base
    Table 12 only: schemes (Reg. 33, fungible 31(3)) not yet evaluated) · +46%".
  - Comply: capped to 2.4.
- **The demo briefs (medieval, courtyard, towers):** the style words name a character, and its
  ranked precedents' measured FSI sets the target. The numbers are the same as before this
  change: 2.25, 1.17 and 3.85, where 3.85 was capped to 2.4 in Comply.

## What the table shows

1. **Targets now follow the hierarchy, and Explore does not cap them.**
   - FSI 3.5, New York 3.37 and towers 3.85 stay above DCPR's base 2.4 in Explore, with the
     delta stated.
   - In Comply they are capped to 2.4, as before.
2. **Explore designs are never labelled compliant.**
   - Every Explore row lists what goes beyond DCPR: Table A setbacks, the LOS open-space minimum,
     access-street width, and heights above what Table A covers.
   - `passed` covers only the safety floors and the designer's limits. In Explore mode an export
     is `compliant: false`, with the mode and the deltas in the bundle, the PDF, the XLSX and the
     GeoJSON.
3. **The "honest gaps" that were DCPR artefacts are gone in Explore.**
   - No `typology_adapted` (courtyard houses no longer forced free-standing by Table A).
   - No `height_limit_clause`.
   - No LOS-forced 25% open space: public open space follows the data, for example 5% for New
     York.
4. **Achieved FSI is still far below the targets in Explore, and it is not DCPR any more.**
   - The kernel's own massing now binds. Its typology "character heights" cap floors, for example
     "fine-grain organic fabric up to 5 floors (the precedents' measured mean height)".
   - For FSI 3.5 the kernel says the same footprints would need 38 floors.
   - The code-aware FSI moves only run when the site carries a code pack: courtyard-ring blocks,
     plot amalgamation and podiums. So Explore reaches less than Comply on the courtyard (0.65
     against 1.13) and medieval (0.94 against 1.18) briefs.
   - This is the kernel's volume-conservation and height-policy work, which another agent owns
     (`docs/integration/data-driven-plan.md`, "Added to this package", items 2 to 4). This package
     changes only the kernel's mode and compliance labels.
   - The shortfall is reported, never hidden: `block_metrics.fsi_shortfall` and the brief gap
     ("The named place's built intensity (FSI 3.37): the design reaches FSI 1.49 (DCPR 2034 allows
     FSI 2.4 here, base Table 12 only ...; Explore mode: not applied)").
5. **Option ranking** (W3 follow-up): yield is now closeness to this target: 1 - |FSI - target| /
   target.
   - The target always adds one unit of weight, with its tier.
   - A test reproduces W3's medieval case. Two options have FSI 1.09 and 1.44, against a target of
     2.25. The 1.44 option now wins; it lost before.
   - `services/generator/tests/integration/test_density_target_ranking.py`

## Data behind each factor

| Factor | Source | Level used on the Mumbai site | Status |
|---|---|---|---|
| Floor area per home | CEPT case studies: FSI × plot area ÷ homes, else FSI × 10,000 ÷ du/ha | region (South Asia, 7 records) | data |
| Floor area per person | CEPT case studies: FSI × 10,000 ÷ people/ha, else FSI × area ÷ population | region (8 records) | data |
| People per home | CEPT (people/ha ÷ du/ha, people per unit, population ÷ homes) | region | data (a fallback route only) |
| Sale rate per m² (revenue) | Data Hub IGR ready-reckoner stage | none: no rates collected | **not considered: no data** (asked quietly in Review) |
| Population and built floor area of places (GHSL / WorldPop) | Data Hub population stages | none: not collected | **not considered: no data** |
| Named places | Analysed library (105 places), neighbourhood, then city | e.g. New York (8), Jordaan (1) | data |
| Feel dimensions | Library: heights (weighted by the measured share), block size, coverage, open space, FSI, street width, orientation, layer green and pedestrian shares | all places (global) | data; **street width is read but not applied yet** |
| Surroundings | Site context: 300 mapped neighbours (coverage); floors from measured heights, else the library | Mumbai heights 1% measured, so global library heights | data |
| Code FSI | `baseline_fsi(site)`: the code pack's `evaluate` | DCPR base Table 12 = 2.4 | code (schemes not evaluated) |

## Gaps found

The consolidated list is in `docs/roadmap/next-package.md`. The final report groups these by
kind.

## Re-run with kernel 0.8.0 (volume conservation)

Kernel 0.8.0 (`docs/research/volume-height/README.md`, section 5) re-runs this table. The changes
it makes:

- **Built-up area is conserved.**
- **Character heights suggest heights; they no longer cap them.**
- **Explore amalgamates plots** without a code pack.
- **Party walls stop at 24 m** (a safety floor).

Explore now reaches 42-100% of the FSI target, up from 25-89%. Examples: cozy 1.66 (was 1.00),
luxurious 1.29 (0.53), New York 2.23 (1.49), FSI 3.5 1.97 (0.98). Every remaining gap is named
in the design's shortfall with the caps that bind.
