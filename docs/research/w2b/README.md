# W2b: uses from data, parks by catchment, parking as built, water, FSI within DCPR

Date: 2026-09-22. Wave W2b of `docs/integration/data-driven-plan.md` (the rest of W2): audit rows
#17, #18, #19, #20, #24 and #26, dead parameters (B9), and FSI recovery for the organic and
courtyard briefs on the Mumbai demo site. Kernel 0.7.0, UPS 1.8.0 (RFC-0016).

How to reproduce (rule reader, no model; the Data Hub copy is opened read-only):

```
LIBRARY_DIR=<main checkout>/data/cache/library \
  uv run python -m benchmarks.runner.w2b_briefs --images docs/research/w2b --tag after
# before: the same runner with PYTHONPATH=<W2a (53b3c61) libs/kernel/src>;<its services/intent/src>;.
```

The runner measures every number from the variant geometry, so before and after mean the same:
homes within reach = floor area of residential and mixed buildings within 300 m of a public open
space that fronts a street; bare land = block area no plot or open space covers (pieces of 40 m²
or more); silent empty plots = plots without a building that are not an open space. Briefs and
sites as in `docs/research/w2a/README.md`: `mumbai-demo` (DCPR 2034, Suburbs, zone residential from
the mapped land use) and `jakarta-centre` (hot-humid, no code pack: the generic site). Means over
seeds 1, 7 and 42; images use seed 1.

## Before / after

| Site / brief | | FSI (target) | Uses (floor area) | Public open / courts | Homes ≤ 300 m | Parking street / podium / underground | Bare land | Silent empty | Typologies (3 seeds) | Broken / not checked |
|---|---|---|---|---|---|---|---|---|---|---|
| mumbai / courtyard | before | 0.42 (1.17) | homes 100% | 29% / 0 | 100% | 0 / 0 / 0 | 18,975 m² | 0 | courtyard house 140 | 0 / 0 |
| | after | **1.15** (1.17) | homes 86%, shops under homes 8%, commercial 6% | 26% / 6% | 100% | 0 / 0 / 1,326 | **0** | 0 | courtyard house (courtyard blocks) 43 | 0 / 0 |
| mumbai / medieval | before | 0.42 (2.25) | homes 49%, mixed 51% (street rule) | 26% / 0 | 100% | 48 / 144 / 290 | 1,663 m² | 0 | organic 128 | 0 / 0 |
| | after | **1.15** (2.25) | homes 50%, mixed 41%, commercial 9% | 25% / 7% | 100% | 133 / 0 / 1,199 | **0** | 0 | organic (courtyard blocks, 6 floors) 56 | 0 / 0 |
| mumbai / towers | before | 1.14 (2.4) | homes 24%, mixed 76% | 26% / 0 | 100% | 132 / 396 / 791 | 0 | 0 | tower 52, slab 7 | 0 / 0 |
| | after | 1.09 (2.4) | homes 57%, mixed 31%, civic 12% | 26% / 0 | 100% | 126 / 0 / 1,136 | 0 | 0 | tower 54, slab 5 | 0 / 0 |
| jakarta / courtyard | before | 0.44 (1.17) | homes 100% | 21% / 0 | 100% | 0 / 0 / 0 | 8,309 m² | 0 | organic 103, courtyard 89, terrace 4 | 0 / 0 |
| | after | 0.44 (1.17) | homes 65%, civic 18%, mixed 14%, commercial 3% | 21% / 15% | 100% | 0 / 0 / 254 | **0** | 0 | organic 103, courtyard 89, terrace 4 | 0 / 0 |
| jakarta / medieval | before | 0.49 (2.25) | homes 27%, mixed 73% | 13% / 0 | 100% | 28 / 84 / 170 | 3,731 m² | 0 | organic 224 | 0 / 0 |
| | after | 0.66 (2.25) | homes 30%, mixed 36%, civic 29%, commercial 5% | 14% / 5% | 100% | 38 / 0 / 343 | **0** | 0 | organic 236 | 0 / 0 |
| jakarta / towers | before | 0.48 (3.85) | homes 1%, mixed 99% | 24% / 0 | 100% | 28 / 82 / 165 | 0 | 0 | tower 17, slab 4 | 0 / 0 |
| | after | 0.46 (3.85) | homes 44%, mixed 39%, civic 18% | 23% / 0 | 100% | 27 / 0 / 238 | 0 | 0 | tower 18, slab 4 | 0 / 0 |

Images: `{mumbai-demo,jakarta-centre}--{courtyard,medieval,towers}-{before,after}.png` (seed 1;
brown = courtyard / organic fabric with courts cut out, blue = towers, green = public open space
and courts, grey = podiums).

## What changed

1. **Use per building (#17, #24).** New `use_stats.json` next to W1's `layer_stats.json`
   (`services/intent/.../use_stats.py`): for every analysed library place, floor area by use
   (building tags, POIs mapped inside a building = active ground floor, commercial land use) and
   the share of buildings with an active ground floor per street class and at junctions. Places
   with fewer than 2 mapped POIs/ha are left out ("shops not mapped" is not "no shops"). The
   intent (RFC-0016) carries `uses.shares` (commercial, civic; residential the rest),
   `uses.active_frontage` per class and `uses.corner_active`, pooled precedents → city → region →
   all; `street_edge.active_frontage_share` (was dead) sets how many street-fronting plots get an
   active ground floor. The brief steers: "residential towers" → commercial 0 (user); "markets on
   every corner" → corners 100% active (user) and commercial at the upper quartile. The kernel
   ranks street-fronting plots by the measured share of their street class (corners by the corner
   share), then attractor pull; civic plots sit next to public open space. Provenance examples:
   - medieval: "Active ground floors on streets: 55% in the precedents Terzo di Città, Altstadt and
     Gamla stan (1,096 buildings; mapped shops, services and building uses)"; per class "52% on
     collectors (n=73)" (local: Mumbai), "61% on pedestrian streets (n=846)"; corners 58%;
     commercial 5%, civic 28% of floor area (3 precedents);
   - R-USE-ALLOC "Why?": "55% of the plots on a street get an active ground floor, the street
     classes and corners where comparable places have most of them first (40% on arterials
     (n=138), 52% on collectors (n=73), … 58% at corners)."
   - **Civic under DCPR is reported, not forced**: DCPR Table A has no row for educational /
     assembly buildings up to 32 m (Reg. 41(6)), so civic plots are only placed where the code has
     rules for them (civic towers above 32 m on the towers brief; none on the low briefs, with the
     note in R-USE-ALLOC). Jakarta (no code) places them.
2. **Open space by walking catchment (#18).** The central-park 60% and "smallest blocks first" are
   gone (kept only for `blocks.typology: off`, the legacy layout): brief squares, then a brief
   central park up to the open-space budget, then parks where homes (buildable land on a 15 m grid)
   are beyond `open_space.catchment_m` of every public open space (the block, or a square carved at
   the block edge nearest the unserved homes, serving the most), then fill to the target (a block
   that fits what is still needed, else a square carved to size, furthest from existing parks).
   Catchment: 300 m = median of the set-cover radii in the methods dataset
   (`os.coverage-hierarchy`, `os.grid-setcover`); people-first briefs take the lower quartile
   (250 m, user). Block land no plot covers (block middles, W2a's bare strip) is a green **court**
   (`os-court-*`), planted, reported apart from the public share. W2a's pocket plots stay public
   open space. The code's LOS minimum still holds (25% public on Mumbai).
3. **Trees (#19).** Planting still densifies to `tree_cover_target`, which W1 already takes from the
   measured green ground share; R-OS-TREES now says canopy itself is not mapped in our data.
4. **Parking (#20).** Podium spaces = the podiums stage 4 actually built ÷ 25 m² per space (a
   documented default basis, flagged in the rule), the rest underground with the basement levels
   that takes; on-street share only when cars are allowed (car-free: 0). Before, podium spaces were
   a fixed share of demand (e.g. 396 "podium" spaces on the towers where no podium was built).
   The car-free courtyard brief had 0 spaces in total although its conflict said "DCPR still
   requires parking … underground": the builder now keeps a no-data stand-in for the code minimum
   (DCPR Table 21 counts spaces per flat and flat sizes are not designed), all underground.
5. **Water (#26).** Water polygons (and streams, 6 m wide) in `context.features` are cut out of the
   blocks and kept as `water` open space (not counted as public open space, drawn blue); neither
   demo site has mapped water, so the report says "Water not considered: no hydrology or
   water-body data for this site. Flood and drainage not considered" (R-OS-WATER).
6. **FSI within the rules.** Where DCPR's side open spaces turn courtyard houses or organic fabric
   into free-standing houses (W2a's code form), each block piece may become one amalgamated plot
   with one building ringed around a shared court: inset from the plot edges by Table A, as deep
   as the typology's measured upper building depth (≤ 24 m), covering at most its measured upper
   block coverage, the court at least max(6 m, k × H) across and at least the typology's measured
   interior open share. It replaces the row plots only when it holds ≥ 2% more floor area (Mumbai
   medieval seed 1: 63,685 → 130,195 m²). Character heights follow data: a typology's cap rises to
   the profile's measured upper quartile of floors, or to the precedents' measured mean height
   when ≥ 25% of it is measured (medieval: 21 m → 6 floors instead of the fixed 4). The brief's
   own caps and the code still win (courtyard: 3 floors). Where the target is still out of reach
   the brief gap says why with numbers, e.g. medieval: "Streets take 34% of the site and public
   open space 25% (the code asks for at least 25%); built plots are 40%, their buildings cover 49%
   of them at 6.0 floors on average (FSI 0.40 x 0.49 x 6.0 = 1.18). The same footprints would
   need 11.4 floors to reach 2.25."
7. **Dead parameters (B9).** `active_frontage_share` is wired (uses). Hidden from the chat-edit
   catalogue (`edits.NOT_WIRED`) and from Review "Show all parameters": dead-end share, street
   connectivity, cycle network, transit stops, grain, height-to-width, build-to line, facade
   rhythm and materials, walking paths, feel targets. They stay in the intent with provenance.

## Honest gaps

- **Towers** lose 4% FSI (1.14 → 1.09): the central park now takes the whole open-space budget
  (the brief's "large central park") instead of 60% of it, and civic towers keep DCPR Reg. 41(6)'s
  6 m all round. Towers stay limited by DCPR spacing and street widths (FSI 1.09 of 2.4).
- **Medieval** reaches 1.15 of 2.25 under DCPR: the arithmetic above; more would need about 11
  floors, which neither the typology data nor the brief supports.
- **Jakarta courtyard** is unchanged in FSI: courtyard blocks only apply where a code rules party
  walls out; without a code the courtyard houses keep their party walls.
- **Catchment** is straight-line, not along streets, and context parks outside the site are not
  counted (no park layer in `SiteContext`). Both demo sites are small enough that every home is
  within 300 m.
- **Use statistics** are OSM-derived: POI mapping varies by city (south Asian samples are mostly
  POI-poor and left out, so Mumbai frontage shares often come from the region or all places).
- **Parking**: 25 m²/space is a default basis; DCPR Table 21 needs flat sizes (not designed yet),
  so the requirement is a no-data stand-in (1 space / 100 m²), flagged as "not considered".
- **Height field (#16)** is still the attractor Gaussian (not part of W2b's list).
