# pingala-typology

One unified, auto-updating **urban block typology dataset**: the difference between the *plot*
and the *buildable area* (setbacks per side, gaps between buildings, coverage, building depth,
courtyards) and the block typologies that vary by place. Built from:

| Source | What it gives | Precision | Provenance |
|---|---|---|---|
| Data Hub areas (`services/datahub`, read-only) | street-bounded blocks, buildings with heights (official measured where available), inferred plots | vector | `source=datahub:<area id>`, `licence_refs` = the sources.yaml ids used |
| Official lots in those areas | NYC PLUTO lots (+ BBL-tagged NYC footprints), Singapore URA MP2019 parcels | vector | `plot_origin=official_lot_points` / `official_parcels`, `lot_source` |
| Urban OpenGen dataset v2 city rasters | block size, coverage, footprint size, gaps, coarse continuity and height | **coarse** (3.125 m px) | `source=opengen:v2:<city>`, `urban_opengen_dataset_v2` |
| CEPT case studies (`data/cept_casestudies.jsonl`) | published ranges per case | as published | `source=cept:<id>`, `cept_portfolio` |

Every record carries `data_status` (the true Data Hub status: `provisional` or `validated`),
`treated_as_validated` (R&D working mode), `extraction_version` and `licence_refs`.

## Dataset (`<data_root>/typology`, or `PINGALA_TYPOLOGY_DIR`)

`blocks.parquet`, `plots.parquet`, `buildings.parquet` (local UTM metres, WKB geometry),
`opengen_blocks.parquet`, `cept_casestudies.parquet`, `profiles.jsonl`, `clusters.json`,
`manifest.json`; per-area units in `areas/<key>/` (the incremental unit).

Plots: official lots where available; otherwise a nearest-footprint (Voronoi) partition of the
block (`plots_inferred: true`, side setbacks are then half the gap to the neighbour). Setbacks are
the minimum distance from the plot's buildings to each edge class: front (the street line; on a
corner plot the shorter street line), side A / side B, rear, street side (corner plots). See
`extract.py` and `geometry.py` for every rule.

Typologies (`classify.py`, rule-based, thresholds documented there, confidence + reasons on every
label): closed / open perimeter block, terrace / row, detached / pavilion, semi-detached,
courtyard house, tower in park, slab, point block on podium, informal / organic fine grain, mixed
(and open / undeveloped). k-means sub-types are reported in `clusters.json`, never used as labels.

Profiles: per typology x (all | climate group | region): median and IQR of setbacks, gaps,
coverage, plot size, depth, height, FAR, frontage continuity, courtyard presence, sample counts,
source mix, example blocks, and a <= 60-token card for prompts.

## CLI

```
pingala typology build --all --include-provisional [--db D:/pingala-data/rnd/datahub-ro-copy.db]
pingala typology build --area "<area id | key | name>"         # incremental, one area
pingala typology profiles [--typology terrace_row] [--group climate] [--json]
pingala typology query --context "hot humid, dense, residential" --k 3 [--budget 200]
pingala typology render --block <block_id>                       # PNG to docs/research/typology
pingala typology export-kernel                                   # snapshot the kernel designs with
```

## Used by the geometry kernel (RFC-0013)

The kernel (`libs/kernel`, 0.6.0) chooses a block typology per block and draws each plot's buildable
area from these profiles. Because the kernel is pure, it reads a committed snapshot instead of the
dataset: `libs/kernel/src/pingala_kernel/data/typology_profiles.json`, holding `[q25, median, q75]`
per typology × (all | climate group), with the build date, extraction version, data-status mix and
licences. Re-export it with `pingala typology export-kernel` after a rebuild and commit it with the
kernel change it causes. The kernel also classifies the site's surrounding buildings with
`pingala_typology.classify.classify_block` (optional extra `pingala-kernel[typology]`).

## Auto-update

`pingala_datahub.app` wires `pingala_typology.hooks` next to the precedent-library refresh: after a
review merge or rollback the touched background areas are re-extracted (validated data; provisional
too in the R&D working mode) and the profiles recomputed; after a background collection finishes,
the area is extracted when `PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED=true`. Off with
`DATAHUB_TYPOLOGY_REFRESH=false`. Hooks only read the Data Hub and never fail the Data Hub event.

## CEPT case-study records (`data/cept_casestudies.jsonl`)

One JSON object per line, validated against `src/pingala_typology/cept.schema.json` (extra fields
are allowed and kept, e.g. `subtype`, `observations`, `confidence`); invalid records are skipped
and reported by `pingala typology build`. The file is optional.

| Field | Type | Notes |
|---|---|---|
| `id` | `cept.<slug>` | required, unique |
| `typology` | CEPT vocabulary | required: `perimeter_closed`, `perimeter_open`, `row_terrace`, `detached`, `semi_detached`, `courtyard_house`, `tower_in_park`, `slab`, `point_on_podium`, `informal_fine_grain`, `mixed`, `other` (mapped by `cept.TYPOLOGY_MAP`; `other` is kept but not profiled) |
| `subtype` | string | kept as written |
| `place` | `{city, neighbourhood, country, lat, lon}` | required (`city` may be null for a generic precedent) |
| `climate` | Koppen class or null | else taken from the city table |
| `era` | string | optional |
| `metrics` | object | published facts, a number or `[lo, hi]`: `coverage`, `fsi`, `floors`, `plot_area_m2`, `block_size_m2`, `setback_front_m`, `setback_side_m`, `setback_rear_m`, `frontage_m`, `plot_depth_m`, `building_depth_m`, `gap_between_buildings_m`, `footprint_m2`, `frontage_continuity` (a string is kept, not profiled); `courtyard` bool or a short description; other keys kept |
| `card` | 10..400 chars | required; our own paraphrase |
| `observations` | list of strings | our own paraphrase |
| `source` | `{url, studio, term, project_title, student}` | `url` required, `https://…cept.ac.in/…` |
| `data_status` | `provisional` / `validated` | default `provisional` |

Normalised records carry our typology name, `[lo, hi]` ranges under our field names (`far`,
`block_area_m2`, `plot_frontage_m`, `spacing_m`, ...), `climate_group`, `region`, `source=<id>`
and `licence_refs=["cept_portfolio"]` (defined in `data/sources.json`). Profiles show them in a
separate `cept` section (count, ids, cities, min-max ranges); they never enter the measured
distributions.
