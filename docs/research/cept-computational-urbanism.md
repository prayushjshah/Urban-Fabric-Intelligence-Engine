# How cities are built up computationally: lessons from CEPT studios for Pingala

Date: 2026-09-21. Status: complete (v1).
Source: CEPT University public student portfolio (portfolio.cept.ac.in), Faculty of Planning, UG BUD.
The studios run in Grasshopper (Galapagos, Octopus, Wallacei, Ladybug, Kangaroo, depthmap). This note
and its dataset give the methods in our own words and turn them into a pipeline for our kernel.
Queryable records: `libs/methods/data/methods.jsonl` (ids in brackets below), citations in
`libs/methods/data/sources.json`. Query with `uv run pingala methods query --stage network --context "..."`.

Copyright: all projects belong to the students and CEPT. No text or pseudocode was copied. Methods are
paraphrased and only numeric ranges are kept. Access: pages are public. The site runs a JavaScript
browser check (Sucuri), so it was read in an ordinary browser. No login or paywall was involved.
Content is mostly image panels. 23 projects were read panel by panel and the other 63 from their
descriptions and panel captions.

## 1. Coverage

| Studio | Term | Projects | Read at panel level | Offering URL |
|---|---|---|---|---|
| UR2001 Generative Techniques for Urban Place Making | S2020 | 14 | 4 | https://portfolio.cept.ac.in/2020/S/fp/generative-techniques-for-urban-place-making-ur2001-spring-2020 |
| UR2001 | M2022 | 12 | 0 (old-city infill; captions) | https://portfolio.cept.ac.in/2022/M/fp/generative-techniques-for-urban-place-making-ur2001-monsoon-2022 |
| UR2001 | S2023 | 12 | 0 (old-city infill; captions) | https://portfolio.cept.ac.in/2023/S/fp/generative-techniques-for-urban-place-making-ur2001-spring-2023 |
| UR2001 | S2024 | 12 | 0 (old-city infill; captions) | https://portfolio.cept.ac.in/2024/S/fp/generative-techniques-for-urban-place-making-ur2001-spring-2024 |
| UR2001 | M2024 | 9 | 8 | https://portfolio.cept.ac.in/2024/M/fp/generative-techniques-for-urban-place-making-ur2001-monsoon-2024 |
| UR2001 | M2025 | 7 | 5 | https://portfolio.cept.ac.in/2025/M/fp/generative-techniques-for-urban-place-making-ur2001-monsoon-2025 |
| UR3008 (Computation Design:) Emergence - Cities of the Future | S2022 | 9 | 1 | https://portfolio.cept.ac.in/2022/S/fp/emergence-cities-of-the-future-ur3008-spring-2022 |
| UR3008 | M2023 | 11 | 5 | https://portfolio.cept.ac.in/2023/M/fp/computation-design-emergence-cities-of-the-future-ur3008-monsoon-2023 |
| **Total** | | **86** | **23** | |

Not found or not available: UR2001 did not run in 2021 and S2026 is published but neither studio ran in it; M2026 not yet published. S2019 is
before the requested window. UR3008 appears only in S2022 and M2023. Faculty shown: Radhika Amin
(both studios), with Arpi Maheshwari (UR3008; UR2001 S2020, M2022) and Manan Singal (UR2001
S2023, S2024). A related
studio, UR3011 "Deciphering the Morphology of Traditional Indian Towns: form-based guidelines"
(M2024, S2025), is out of scope but worth a later look. Two UR2001 M2022 and two UR3008 M2023
projects are by Shah Prayush Jigneshbhai (Pursuit of Urban Happiness; Aqueous Urbania).

**How the studios work.** UR2001 runs the same pipeline every term: a GA warm-up on a precedent
block (Brasilia superquadra or Barcelona superblock, 5 generations x 10 individuals in Wallacei),
then network, density distribution, typology "body plan" with bounded genes, iterations and
Pareto/fittest selection. Greenfield and brownfield terms (S2020, M2024, M2025) generate whole
neighbourhoods. The old-city terms (M2022, S2023, S2024) do minimal-removal retrofits. UR3008 does
the same at city-patch scale for 2070 climate scenarios (flood, heat, cold, migration).

## 2. Projects → methods (read at panel level)

| Project (student), term | Method ids |
|---|---|
| A Pedestrian Neighbourhood (Denisah Johl), M2025 | net.stub-voronoi, plots.typology-by-frontage, os.network-nodes, eval.isovist-gradient, opt.ga-precedent |
| A Hierarchy of Everyday Public Life (Shriya Kakar), M2025 | net.hex-promenade, plots.cell-grid, os.courtyard-hierarchy, eval.network-stats |
| Linking Commons (Rajvi Tarun Patel), M2025 | net.connector-junctions, plots.tertiary-connectors, plots.cell-grid |
| Porous Neighbourhood (Asmi Akash Agrawal), M2025 | net.service-catchments, os.catchment-voids |
| Watershaped Neighborhood (Unnati Priya Gaur), M2025 | net.topo-ridge-flow, use.topo-density, plots.cell-grid |
| AquaForm (Priyanshi V. Bhadreshwara), M2024 | net.steiner-minimal-paths, use.dot-grid-rules, os.water-first |
| BEHNA (Niharika O T), M2024 | eval.network-stats, mass.gene-ranges, os.water-first |
| Bridging Gaps (Kavneer Kaur), M2024 | net.perimeter-division, eval.space-syntax, eval.sun-hours |
| Green Threads (Khandagale Sanika Manish), M2024 | os.grid-setcover |
| Haven: Verde (Kashvi Jain), M2024 | use.radius-of-pull, os.coverage-hierarchy |
| VARSHA (Shambhavi Raghavendra), M2024 | net.steiner-minimal-paths, net.topo-ridge-flow, use.precedent-density, mass.height-bands, eval.sun-hours |
| EcoWalk (Amin Aahna Hardik) / Pedestrian Neighbourhoods (Desai Piya Harsh), M2024 | use.dot-grid-rules, use.precedent-density |
| DENcity (Hetanshu D. Pandya), S2020 | net.edge-bundling, use.force-field-heights, mass.voxel-body-plan, eval.space-syntax |
| Economy Based Neighborhood (Vyas Prachi Nitin), S2020 | mass.courtyard-body-plan, eval.reach-coverage, eval.transit-proximity, opt.ga-precedent |
| Economy Based Neighbourhood (Hariyali Gajera) / Energy Sustainable (Tanmay Kapoor), S2020 | net.attractor-links, os.retain-green-patches |
| Aqueous Urbania (Shah Prayush J.), M2023 | net.bio-basin-hierarchy |
| Aqua Resilience City (Navonil Maji), M2023 | use.adjacency-zoning, mass.floorplate-stack, opt.ga-precedent |
| LEGO CITY (Manas Binoy) / Migrate Matrix (Thakkar Prachi Ritesh), M2023 | net.hex-facility-location, eval.reach-coverage |
| Uncongesting a High Dense City (Shah Udit D.), M2023 | net.transit-first |
| Den-Sanity (Shloka D. Sanghavi), S2022 | net.rotated-grid-genes, net.transit-first, eval.transit-proximity |
| Old-city set (Safety Allure, Walking Experience, Heritage Viewing Points, A Stroll through Heritage, Rethinking Bazaars, Streets for People), S2023/M2022/S2024 | opt.minimal-removal, opt.heritage-route, eval.isovist-gradient, eval.space-syntax |

The dataset has the rest: inputs → outputs, parameter ranges, our-words steps, metrics,
pitfalls and the kernel hook for each id. Captions of the other 63 projects show the same families,
so they add frequency rather than new techniques.

## 3. Technique catalogue (ranked by frequency × fit)

Frequency is the number of the 86 projects where the technique is visible (panels or captions).
Fit is how well it suits Pingala (5 = high). Stage is where it plugs into the kernel.

| # | Technique (ids) | Freq. | Fit | Stage / kernel | Data needed | Determinism | Cost |
|---|---|---|---|---|---|---|---|
| 1 | Bounded genes + seeded GA, Pareto/fittest pick (opt.ga-precedent, gen.nsga2) | ~70 | 5 | generator loop around kernel | kernel metrics | fixed seed, stable sort, cached runs | pop×gen×run |
| 2 | Context-anchored primaries: stubs/junctions as connectors, gap fill every 250 m (net.connector-junctions, net.stub-voronoi, gen.stub-extension) | ~25 | 5 | s1 `_connect_stubs` (new) | context streets + widths | sort stubs along boundary | O(s²) |
| 3 | Dot/cell-grid use and density by rule overlays and radii of pull (use.dot-grid-rules, use.radius-of-pull, plots.cell-grid) | ~30 | 5 | s2 attractors → s4 `_height_field` | streets by class, parks | explicit rule priority | O(cells×rules) |
| 4 | Walk-radius coverage for parks/services, set-cover (os.coverage-hierarchy, os.grid-setcover, net.service-catchments, eval.reach-coverage) | ~20 | 5 | s3 `_reserve_open_space`, evaluate | homes, parks, network distance | greedy tie-break by index | O(cells×parks) |
| 5 | Minimal-path / Steiner (120°) primaries between entries and attractors (net.steiner-minimal-paths, net.hex-promenade) | ~12 | 4 | s1 `_steiner_primary` (new) | entries, attractors | order-stable heuristic | O(t² log t) |
| 6 | Terrain and water first: ridges for arterials, flow lines for locals, parks at low points (net.topo-ridge-flow, os.water-first, use.topo-density, net.bio-basin-hierarchy) | ~15 | 3 (needs DEM) | s1, s3, s7 | DEM, rainfall | grid-based, stable | O(cells) |
| 7 | Candidate network scoring: length, junctions, block-area equality, attractor reach, integration (eval.network-stats, eval.space-syntax) | ~25 | 5 | evaluate `scores` | network, context | pure functions | O(E)…O(VE) |
| 8 | Typology by frontage and gene-range massing (plots.typology-by-frontage, mass.gene-ranges, mass.height-bands) | ~40 | 4 | s4 `PlotPlan`, `Params` | street class per edge, code | seed per plot | O(plots) |
| 9 | Parcel connectors and tertiary rules with constants vs variables (plots.tertiary-connectors) | ~8 | 5 | s3 `_subdivide` | blocks, commons | rule order fixed | O(edges) |
| 10 | Sun hours / isovist / sky view on open space (eval.sun-hours, eval.isovist-gradient) | ~30 | 4 | evaluate | massing | fixed rays and vectors | high |
| 11 | Transit-first spines and stop catchments (net.transit-first, eval.transit-proximity) | ~8 | 3 | s2, evaluate | stops | stable | O(r²) |
| 12 | Minimal-removal retrofit for dense or heritage fabric (opt.minimal-removal, opt.heritage-route) | ~20 | 2 (later) | new retrofit mode | buildings with grade | stable | O(k×eval) |

The CEPT set rarely uses tensor fields, L-systems, WFC or CA. Those are added as `general`
records (gen.tensor-field, gen.l-system-growth, gen.wfc-tiles, gen.ca-landuse, plus
gen.obb-subdivision, gen.skeleton-strips, gen.cvt-lloyd, gen.space-syntax-angular) and marked as
not CEPT.

**Main takeaway.** The studios never start from a blank grid. They start from what touches the
site: context junctions and stubs, attractors, trees, water and terrain. They lock those first,
then connect them with the least street length that still makes even blocks. Everything after
that is rule overlays with explicit numeric ranges (radii, spacings, widths, floors), scored and
selected. Our kernel has the ranges and code checks. It lacks that context-first order: s1 lays
a rotated grid and uses only `access_points`, and context streets never reach the kernel.

## 4. Pingala city-building methodology v1

Ordered pipeline. Each step names the dataset ids it draws on, then a short sketch in our words.

**Step 0: read the context and set budgets** (use.precedent-density, os.retain-green-patches)
```
stubs   <- context streets whose ends lie within 25 m of the boundary (point, bearing, class, width)
locks   <- existing roads to keep, graded buildings, trees, water, retained greens by size class
targets <- median pph / FSI / land shares of 2+ matching precedents, clamped by the code pack
```

**Step 1: context-connected network growth** (gen.stub-extension, net.connector-junctions, net.stub-voronoi, net.steiner-minimal-paths)
```
sort stubs along the boundary; pair stubs whose bearings align (<= 20 deg) across the site
paired   -> through street (straight, or bent by organicness), inherit class and width
unpaired -> extend along bearing until it meets a street or the far side
boundary gap between connectors > 250 m -> add a connector mid-gap
primary  <- approximate Steiner tree over connectors + attractors, plus loops (no dead ends)
secondary <- per organicness: site grid clipped around locked lines, or a CVT (Lloyd) whose
             boundary points are the connectors
drop edges < 60 m; merge junctions < 30 m apart; classify by through-ness and connector class
score (eval.network-stats + stub continuation share + integration with context)
```
**Step 2: block formation.** Blocks are the site minus street ROW (as now). Merge blocks below
the minimum area into a neighbour and split blocks over the maximum along the OBB. Score block-area CV.

**Step 3: plot subdivision** (plots.tertiary-connectors, gen.obb-subdivision, gen.skeleton-strips, plots.cell-grid)
```
per block: tertiary connectors 40 m from corners, <= 90 m apart, <= 2 per edge
tertiary streets perpendicular (<= 150 m); regular blocks -> OBB split, irregular -> skeleton strips
plots > 1 ha split in two; each court opens to a street or common
```
**Step 4: use and density allocation** (use.radius-of-pull, use.dot-grid-rules, use.force-field-heights)
```
field(plot) = sum of attractor influences (+ transit, junctions, primary edge; - heritage, water, parks)
class = band(field) with fixed rule priority; commerce on primary edges and junctions
scale class FSI so total population meets target; cap each plot by code FSI
```
**Step 5: massing with code envelopes** (plots.typology-by-frontage, mass.height-bands, mass.gene-ranges)
```
typology from street-frontage pattern; floors from band ranges; then the existing s4 envelope
(setbacks, coverage, FSI, podium, height) is the hard clamp; report the clauses that bind
```
**Step 6: open-space system** (os.coverage-hierarchy, os.grid-setcover, os.water-first, os.network-nodes)
```
retained greens + water-first parks are fixed; greedily add parks until every home is within
300 m (neighbourhood) and 100 m (pocket); plazas at primary junctions; every park fronts a street
```
**Step 7: evaluate and optimise** (opt.ga-precedent, gen.nsga2, eval.*)
```
genes: spacing, organicness, pairing angle, gap threshold, park radius, band floors
objectives: stub continuation, block CV, FSI gap, park coverage, sun hours, integration
seeded NSGA-II, small population (16-32) x 10-20 generations, cached kernel runs
return Pareto set; the UI shows 3 labelled options (Principle I: one primary action)
```

## 5. Kernel changes, in priority order for the investor demo

Status 2026-09-21: items 1-3 are implemented (RFC-0012, UPS 1.4.0 `context.streets`, kernel 0.5.0
`stages/context_net.py`); Mumbai demo continuity 0.25 -> 0.69, see
`benchmarks/reports/context-continuity-latest.md`.

1. **Pass context streets into the kernel.** Today `ctx.site["context"]` carries only
   `access_points` (`stages/s1_network.py::run`). The site service must also supply the
   surrounding street segments with class and width from the data hub. This needs an Urban
   Parameter Schema RFC for `site.context.streets`, per the contract-first rule.
2. **`s1_network.py`: add `context_stubs()` and `_connect_stubs()`**, and lock the continuation
   edges before grid generation. `run()` already suppresses grid lines near locked roads
   (`locked_zone`), so continuations can reuse that path. Add mid-gap connectors (250 m rule) and
   inherit width and class. This is the direct fix for 17% vs 76% stub continuation.
3. **`evaluate.py`: add `stub_continuation_share`** (the same definition as
   `services/opengen/src/pingala_opengen/metrics.py::street_continuity`, computed on vectors) to
   `metrics()` and `scores()`. Add it to the golden benchmark so progress is measurable.
4. **`s1_network.py`: `_voronoi_network()` (CVT with fixed boundary connectors) and
   `_steiner_primary()`** as options chosen by intent (`network.method`). Seeded, fixed iteration
   counts.
5. **`s3_parcels.py`: `_reserve_open_space()` by walk-radius coverage** (300 m and 100 m greedy
   set-cover, ties broken by index). Extend `_subdivide()` with connector rules, an OBB split
   fallback and skeleton strips for irregular blocks.
6. **`s2_attractors.py` / `s4_massing.py::_height_field`: radius-of-pull use and density field**
   with fixed rule priority, scaled to the precedent population target and clamped by code.
7. **`evaluate.py`: network-distance reach coverage, angular integration/choice (networkx), and
   coarse sun hours and isovists** for the option cards.
8. **`services/generator/.../optimiser.py`: extend the existing gene/`realise` loop into a seeded
   NSGA-II search** over the genes above, caching kernel runs; it returns 3 labelled options.

Each option should carry its method id (for example `network.method = "gen.stub-extension"`) so
that provenance and explanations can cite `libs/methods` records.
