# Urban block typologies from CEPT case studies: plot vs buildable area

Date: 2026-09-21. Status: v2 (focused pass on the two requested studios).
Source: CEPT University public student portfolio (portfolio.cept.ac.in), Faculty of Planning. This note
follows `cept-computational-urbanism.md`. That note covered methods. This one covers the existing
blocks and housing precedents that students measured, plus the block rules they wrote for their own
generative scripts.
Dataset: `libs/typology/data/cept_casestudies.jsonl` (112 records). Places to collect data for:
`services/datahub/queue/cept-casestudy-places.json` (41 places).

**Scope.** The owner asked for case studies from two studios only, every term 2020-2026:
UR2001 "Generative Techniques for Urban Place Making" and UR3008 "Computation Design: Emergence - Cities
of the Future". Every record now has a `scope` field. `requested` (89) means one of those two studios.
`supplementary` (23) means records kept from the first pass (UR3011, UR2005, UR3014). They are kept but
marked, and they come second everywhere below.
Records whose id starts with `cept.prop.` (39) are the students' **proposed** block typologies. They
are the rules the students set in their scripts (plot size, offsets, depth, floors, courts). Their
`subtype` starts with "proposed" and `era` says "proposed <year>". Everything else is an existing place
the students measured.

Copyright: the projects belong to the students and CEPT. Records keep numbers and our own short
paraphrase only, with no quotes. Access: public pages only, read in the built-in browser after
its normal JavaScript check. No login, paywall or CAPTCHA was involved.

## 1. Coverage (requested studios)

Terms checked on every faculty index from S2020 to M2026. UR2001 ran in S2020, M2022, S2023, S2024,
M2024 and M2025. It did **not** run in M2020, S2021, M2021 or S2025 (checked again). UR3008 ran only in
S2022 and M2023. **2026:** S2026 is published, but neither studio is in it. M2026 is not published
(its index lists no studios). The first pass had listed "UR3008 S2022 0 records". The term has 9
projects and now has records.

| Studio | Term | Projects | Projects opened panel by panel | Projects with case-study (existing) records | Existing records | Proposed records | All records |
|---|---|---|---|---|---|---|---|
| UR2001 | S2020 | 14 | 14 | 1 | 1 | 14 | 15 |
| UR2001 | M2022 | 12 | 7 | 3 | 3 | 1 | 4 |
| UR2001 | S2023 | 12 | 5 (+ studio slide) | 3 | 4 | 0 | 4 |
| UR2001 | S2024 | 12 | 8 | 6 | 7 | 1 | 8 |
| UR2001 | M2024 | 9 | 8 (+ studio slides) | 3 (+ studio slides) | 17 | 6 | 23 |
| UR2001 | M2025 | 7 | 7 | 4 | 9 | 6 | 15 |
| UR3008 | S2022 | 9 | 7 | 4 | 4 | 6 | 10 |
| UR3008 | M2023 | 11 | 9 | 3 | 5 | 5 | 10 |
| **Total** | | **86** | **65** | **27** | **50** | **39** | **89** |

"Projects with case-study records" counts projects that measured an existing place: a neighbourhood,
housing estate, block or building. Many projects have no such panel. Their only site study is a land-use
or network map without block numbers. The old-city terms (M2022, S2023, S2024) mostly study open
spaces, walking routes and heritage. S2020 used case studies only as named precedents (Interlace,
Belapur), so its value is in the proposed block rules.

Not opened, or nothing usable:
- UR2001 M2022: A Stroll through Heritage, Enhancing Open Spaces, Heritage Viewing Points, Sustainable
  Neighbourhood and Sustainable Urban Farming. These are open-space or route studies.
- UR2001 S2023: seven route or open-space projects.
- UR2001 S2024: Childhood Unbound, Hajira ni Bagicha, Pause and Reflect, and Sustainable and Resilient.
  None has block data.
- UR2001 M2024: Pedestrian Neighbourhoods. Its panels are untitled.
- UR3008 S2022: Breathing Popsicle, and Resilience: A City in Permafrost.
- UR3008 M2023: Adaptive Havens and Digital Nomads.

Several panels are too small to read, for example the low-resolution M2024 housing-scheme table. Where
values were blurred, the record is `medium` and says "derived" or gives approximate values. Some places
were left without coordinates because they could not be placed with confidence: Akashganga and Rameshwar
Apartments, Balrampur, Nanchang, Khamir (Bhuj), the M2022, S2023 and S2024 old-city patches, and the
2070-scenario sites.

## 2. Records per typology

| Typology | Requested (89) | Supplementary (23) | Requested examples |
|---|---|---|---|
| perimeter_open | 13 | 0 | Darshan Apts, Rameshwar Apts, Municipal Market; proposed ring, L and court blocks |
| mixed | 13 | 1 | Khadia III, Relief Road patch, Balrampur, Chandigarh S22, Ghatlodia parcels (proposed) |
| point_on_podium | 12 | 0 | Rameshwar redevelopment, Mong Kok tower, M2024 podium blocks; proposed eco-towers |
| slab | 11 | 4 | Brasilia, Yakutsk, Nanchang; proposed corridor bars and twin bars |
| courtyard_house | 10 | 8 | Belapur, Khadia pols, Khamir, MP villages; proposed pol plots and chowk clusters |
| perimeter_closed | 7 | 1 | Eixample; proposed court rings (50-60 m), 100 m court block at FSI 10.8 |
| other | 7 | 0 | Old-city walk-ups, Chandni Chowk, Habitat 67; proposed old-city infill, vertical neighbourhood |
| row_terrace | 5 | 4 | Aranya, M2024 tenements, Ghatlodia rows, Sector 23, Akashganga |
| detached | 4 | 1 | Ghatlodia walk-ups, M2024 apartments; proposed live-work cluster |
| tower_in_park | 4 | 0 | Unnamed precedent; proposed 100 m tower block, Versova twin towers, Haven towers |
| informal_fine_grain | 2 | 4 | Versova Koliwada; proposed koliwada platform |
| semi_detached | 1 | 0 | Ghatlodia twin bungalows |

Confidence (requested): 21 high, 52 medium, 16 low. Of the 59 records added in this pass: 7 high,
40 medium, 12 low. 39 are proposed and 20 are existing places.

## 3. Typical ranges per typology

Coverage is ground cover over the plot or estate. Proposed rules are marked (p).

**Requested studios first**

| Typology | Coverage | FSI | Setback / offset | Depth, footprint, gaps | Plot / block | Floors |
|---|---|---|---|---|---|---|
| perimeter_open | 0.40-0.78 (Rameshwar 0.40, Darshan 0.49, 0.78 after extensions) | 0.9-1.5 | 2-5 m (p) | depth 8-14 m (p); gaps between L arms 10-20 m (p) | estates 1.9-3 ha; court blocks 50-80 m (p) | G+2 to G+3 existing; 5-16 (p) |
| perimeter_closed | 0.53-0.84 (p) | ~10.8 at 17-18 floors (p, 100 m test block) | 2-6 m (p) | ring 8-10 m deep; court 10-36 m | 40-60 m blocks (p); Eixample 113 m | 1-11 (p) |
| mixed (patches) | 0.62-0.90 old city; 0.28-0.30 planned | 1.9-2.7 (p, 30% cover) | 7 m parcel edge (p) | - | old-city patches 2-20 ha; parcels 4.3-6.5 ha (p) | G+2 to G+3 old city; 5/9/12 (p) |
| courtyard_house | 0.62-0.80 pols; 0.12-0.17 craft campus | ~1.5-3 | 0 (0-2 m otla) | plots 3-6 m wide x 12-21 m deep (p); court 13-21 m | pol plots 30-170 m2 | G+1 to G+4 |
| slab | 0.28-0.48 | up to 5.5 | 2.5-10 m | depth 10-30 m; 6-10 m streets between bars | bars 40-200 m long | 4-18 |
| point_on_podium | 0.40-0.82 | 4.1-5.4 | tower set back 8 m above floor 2 (p) | footprints 11-42 m | 0.5-2 ha | 13-46 |
| tower_in_park | 0.21-0.36 | ~10.7 (p, 100 m block) | large | twin towers 9-15 m apart (p) | 1 ha test block | 25-37 |
| row_terrace | 0.33-0.57 | 0.7-1.7 | small front yard | 3-5 m wide rows | 100 m2 plots; estates 4.5-13 ha | G+1 to G+2 |
| detached / semi | 0.37-0.60 | 0.76-1.8 | all sides | 2x2 clusters; 25x19 m live-work cluster (p) | - | G+1 to G+4 |
| other (old-city infill) | 0.93-1.0 | 3.6-4.7 | 0-1 m | 1-1.5 m corridors (p) | plots 5x6 to 12x14 m | G+3 to G+4 |
| informal_fine_grain | ~0.8-1.0 | - | 0 | 4.5-8 m streets (p); courts 60-200 m2 per 6-8 houses | - | G to G+3 |

**Supplementary (UR3011, UR2005, UR3014).** The ranges are as in v1: pols and havelis 0.62-0.80 cover
with 3-6 m chowks. R&R slabs have 4-8 m gaps. Tara and LIC terraces are 0.38 cover at FAR 0.7-1.0.
Informal fabric is 0.8-1.0 cover on 1.5-3.5 m lanes.

**New lessons from this pass**
- Same FSI, different ground: on one 100 m block at FSI ~10.8, towers use 29-36% cover and courtyard
  blocks use 60-63%. The towers leave 2-8 times more sunlit open ground (M2023 High Density in 2070).
  The kernel should report sunlit open area next to FSI.
- Redevelopment arithmetic: Rameshwar Apartments go from FAR 0.9 (G+2, 40% cover, 312 units) to FAR 4.1
  (G+13, 51% cover, 714 units), and community open space falls by about 60%.
- Students' proposed blocks cluster around a few rules: plot offsets of 2-5 m (7 m on parcels), plate
  depths of 8-15 m, courts of 10-36 m, and stepping or voiding 10-50% of plates for terraces. These are
  good default gene ranges for `mass.gene-ranges`.
- Old-city grain is narrow and deep: plots 3-6 m wide and 12-21 m deep, with otlas of 0-2 m. The
  patches are 62-90% built, mostly G+2 to G+3.

## 4. Lessons for the kernel (plot vs buildable area)

1. **Typology decides the buildable envelope, not the plot.** The same FSI band (~1) appears as
   38% cover with yards (LIC, Tara) and as 49% cover with front yards (tenements). Coverage runs from
   0.2 to 1.0 across the dataset. The kernel should take a typology first and derive the setbacks and
   cover from it. It should not fill the plot and clip.
2. **Two ways to let a block breathe.** Traditional fabric keeps setbacks at 0 and breathes inward
   through a chowk of 3-6 m per house, courts shared by a cluster (8-20 m), and a street hierarchy
   that ends in cul-de-sacs. Modern fabric breathes outward, through setbacks and gaps. A `courtyard`
   void inside the buildable polygon is a first-class option, not a leftover.
3. **Continuity is a parameter.** Continuous frontage (pol, perimeter, row) versus a broken edge
   (detached, slab, tower). Make `frontage_continuity` and `gap_between_buildings_m` explicit, per
   side, so an edge-to-edge wall is one setting among several.
4. **Density without light is a known failure.** Old-city walk-ups reach FSI 4-4.7 with 93-100% cover
   and light wells of 1-5%. The Vashi Naka R&R slabs are 4-8 m apart. Add light-well share and a
   minimum gap-to-height check to the evaluation, next to FSI.
5. **Low-rise high density is real.** Tara (375 pph at 4 storeys), Darshan (723 pph at FAR 1.47) and
   Alexandra Road (107 DU/ha at 28% cover) show that a high people-per-hectare target does not need
   towers. The optimiser should try row and courtyard typologies before it tries a point-on-podium.
6. **Plots in traditional fabric are small and deep.** Frontages are 3-15 m and depths 15-25 m, on
   plots of 100-400 m². Our subdivision should allow a narrow-frontage mode for heritage and old-city
   sites. Setbacks there come from the code pack's congested-area rules, and conflicts must be shown.
7. **Blocks by typology.** Blocks are 25x35 m for fine grain, about 100x100 m for the gridded Indian
   block, 113 m for Eixample, and 280 m for a superquadra with a 24 m green belt. Block size should
   follow the typology, not only the network spacing.

## 5. Places for the data-collection queue (with coordinates)

Saved in `services/datahub/queue/cept-casestudy-places.json`. Coordinates are at neighbourhood level:
good enough to fetch OSM or footprints, not exact plots.

Ahmedabad: Bimanagar LIC (23.024, 72.526), Ghatlodiya (23.062, 72.543), Khadia III (23.021, 72.591),
Devji Sarayji ni Pol (23.020, 72.590), Dhal ni Pol (23.020, 72.589), walled city (23.022, 72.588).
Jodhpur: Bohro ki Pol / Juni Mandi (26.296, 73.023), Gulab Sagar (26.295, 73.023), Brahmapuri
(26.299, 73.018). Mumbai: Dharavi Koliwada (19.047, 72.858), Kumbharwada (19.041, 72.856), Vashi Naka
(19.034, 72.895). Navi Mumbai: Belapur (19.020, 73.041). Surat: Maan Darwaja (21.193, 72.842).
Delhi: Tara (28.538, 77.255), Yamuna Apts (28.531, 77.252), Asian Games Village (28.553, 77.217).
Others: Aranya Indore (22.772, 75.851), Gondal old town (21.961, 70.794) and its extension
(21.957, 70.800), Chandigarh Sector 23 (30.740, 76.766), Jaipur Ramganj (26.923, 75.833), Varanasi
(25.308, 83.010), Madurai (9.919, 78.119), Patan (27.673, 85.325), Isfahan Jubareh (32.668, 51.688),
Barcelona Eixample (41.391, 2.164 and 41.395, 2.160), Brasilia superquadra (-15.813, -47.899),
Alexandra Road (51.541, -0.183), Habitat 67 (45.4997, -73.5433).

Left out because they cannot be located with confidence: the UR2001 M2024 study
area, PREVI Lima, and the unnamed tower precedents.

**Added in v2 (requested scope, confident coordinates):** Darshan Apartments, Shastrinagar (23.060, 72.556),
Chandni Chowk, Delhi (28.656, 77.230), Municipal Market, Navrangpura (23.034, 72.558), Chandigarh Sector 22
(30.734, 76.773), Versova Koliwada, Mumbai (19.137, 72.813), Mong Kok, Hong Kong (22.319, 114.169),
Yakutsk central district (62.028, 129.732) and Lower Manhattan (40.707, -74.011). Darshan Apartments now
have a location, so they are no longer on the "left out" list.
