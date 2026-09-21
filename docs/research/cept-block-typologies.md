# Urban block typologies from CEPT case studies: plot vs buildable area

Date: 2026-09-21. Status: v1.
Source: CEPT University public student portfolio (portfolio.cept.ac.in), Faculty of Planning. This note
follows `cept-computational-urbanism.md`. That note covered methods. This one covers the existing
blocks and housing precedents that students measured.
Dataset: `libs/typology/data/cept_casestudies.jsonl` (53 records). Places to collect data for:
`services/datahub/queue/cept-casestudy-places.json` (33 places).

Copyright: the projects belong to the students and CEPT. Records keep numbers and our own short
paraphrase only, with no quotes. Access: public pages only, read in the built-in browser after
its normal JavaScript check. No login, paywall or CAPTCHA was involved.

## 1. Coverage

| Studio | Terms | Projects indexed | Panels read |
|---|---|---|---|
| UR2001 Generative Techniques for Urban Place Making | S2020, M2022, S2023, S2024, M2024, M2025 | 66 | 3 studio slides + 17 project panels |
| UR3008 Computation Design: Emergence | S2022, M2023 | 20 | 2 |
| UR3011 Deciphering the Morphology of Traditional Indian Towns | M2024 (S2025 titles only) | 17 | 2 studio slides + 13 |
| UR2005 / UR3014 From Utopias to Heterotopia: Migrant Housing | M2022, S2023, M2023, S2024, M2025 | 62 | 10 |
| **Total** | | **165** | **~47** |

I collected the panel titles for all 165 projects. I then read only the panels whose titles named a case
study, existing typology, grain or documentation. Most panels are drawings, so the numbers come from the
panels that print tables or labels.

Not read, or unreadable:
- Studio slides are only 1400 px wide, so small text on them could not be read. I used the student
  panels (1600 px) instead.
- UH4001 Housing Project Studio and UH4000/4002 Housing Strategy: not scanned. They are planning studios.
- UR3011 S2025: titles only. Its case studies are form-based codes in US cities (Cleveland, Salt Lake
  City, Benicia), not blocks.
- Not opened: Robin Hood Gardens, Sheikh Sarai, Aranya (UR2005 versions), the Bhalswa and Kumbharwada
  unit documentation, and the Tietgen case studies.
- One Ghatlodia group panel repeats the text boxes of other types for the stilt, podium and commercial
  types. For those three I used only the built/open pie charts.

## 2. Records per typology

| Typology | n | Examples |
|---|---|---|
| courtyard_house | 12 | Ahmedabad pols (Khadia III, Devji Sarayji, Dhal ni Pol), Jodhpur pols and Brahmapuri, Jaipur havelis, Isfahan Jubareh, Belapur, Patan, Madurai |
| row_terrace | 8 | LIC Bimanagar, Aranya, Tara, tenements, Ghatlodia rows, Chandigarh S23, Madurai agraharam, PREVI |
| slab | 7 | Brasilia superquadra, Alexandra Road, Yamuna Apts, Vashi Naka R&R, Maan Darwaja tenements, Ahmedabad slab and stilt |
| mixed | 5 | Ahmedabad 100 m and 200x300 m blocks, row + apartments, Chandigarh sector, Asian Games Village |
| detached | 4 | Ahmedabad walk-up societies (x3), Gondal town extension |
| point_on_podium | 4 | Ahmedabad high-rise + podium, podium, Ghatlodia podium, unnamed precedents |
| informal_fine_grain | 4 | Dharavi Koliwada, Kumbharwada, Maan Darwaja informal, Varanasi mohalla |
| perimeter_closed | 3 | Eixample (x2), Gondal old grid |
| other | 3 | Ahmedabad old-city walk-up infill (x2), Habitat 67 |
| perimeter_open, semi_detached, tower_in_park | 1 each | Darshan Apts, Ghatlodia twin bungalows, unnamed tower precedent |

Confidence: 22 high (the panel printed the values), 17 medium (read from drawings or labels), 14 low
(described only).

## 3. Typical ranges per typology

Coverage is ground cover over the plot or estate. Where a block value is given, it says so.

| Typology | Coverage | FSI | Front / side setback | Gap between buildings | Plot / depth | Floors |
|---|---|---|---|---|---|---|
| courtyard_house (pol, haveli) | 0.62-0.80 cluster; 0.75-0.80 Isfahan | ~1.5-3 (not given) | 0 / 0 (shared walls) | none; light from a 3-6 m chowk per house, shared courts 8-20 m | frontage 4-15 m, depth 15-25 m, plots 99-1031 m² | G+1 to G+4 |
| row_terrace | 0.33-0.51 estate; 0.49 per plot | 0.7-1.0 | small front yard / 0 | row spacing forms lanes or greens | 3-5 m wide x 15 m deep; 100 m² plots | G+1 to G+3 |
| semi_detached | 0.39 | 0.77 | front yard / one side open | side gap between pairs | ~78 m² footprint | G+1 |
| detached (walk-up, bungalow) | 0.37-0.60 | 1.1-1.8 | all sides | narrow gaps in 2x2 clusters | 10x20 m plots (Gondal) | G+1 to G+4 |
| slab | 0.28-0.37 | up to 5.5 | set back | 4-8 m in R&R (too tight); 24 m green belt in the superquadra | depth ~10-15 m | G+3 to G+10 |
| point_on_podium | 0.44-0.82 | 5.1-5.4 | podium to edge | tower gaps above podium | 0.5-1.2 ha plots | podium + 10-15 |
| tower_in_park | ~0.21 | n/a | large | large | 1.2 ha | high-rise |
| perimeter_closed | 0.68-0.75 | n/a | 0 on street | inner court only | blocks 25x35 m (Gondal), 113x113 m (Eixample) | G to G+6 |
| perimeter_open | 0.49 | 1.47 | small | gaps between walk-ups around courts | 3 ha estate | G+3 |
| informal_fine_grain | ~0.8-1.0 | n/a | 0 / 0 | lanes of 1.5-3.5 m | units 16-25 m², about 7 people each | G to G+3 |
| old-city walk-up infill (other) | 0.93-1.00 | 3.6-4.7 | 0 / 0 | light wells of 1-5% of the plot | 157-412 m² plots | G+3 / G+4 |

Other figures: Jodhpur streets measure 5.5-7 m (market), 2-3.5 m (second tier) and 1.5-2.5 m (third
tier). Jaipur mohalla lanes are 3-4.5 m. Jaipur bazaar is about 15.5 m, with 2.5 m colonnades. Gondal
streets are 5-6 m in the old grid and 15 m in the planned grid. Typical Ahmedabad blocks are 100x100 m
(63% built) and 200x300 m (72% built).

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

Left out because they cannot be located with confidence: Darshan Apartments, the UR2001 M2024 study
area, PREVI Lima, and the unnamed tower precedents.
