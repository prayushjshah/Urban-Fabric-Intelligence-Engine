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
```

## Auto-update

`pingala_datahub.app` wires `pingala_typology.hooks` next to the precedent-library refresh: after a
review merge or rollback the touched background areas are re-extracted (validated data; provisional
too in the R&D working mode) and the profiles recomputed; after a background collection finishes,
the area is extracted when `PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED=true`. Off with
`DATAHUB_TYPOLOGY_REFRESH=false`. Hooks only read the Data Hub and never fail the Data Hub event.

## CEPT case-study records (`data/cept_casestudies.jsonl`)

One JSON object per line, validated against `src/pingala_typology/cept.schema.json`; invalid
records are skipped and reported by `pingala typology build`. The file is optional.

| Field | Type | Notes |
|---|---|---|
| `id` | `cept:<slug>` | required, unique |
| `name`, `city` | string | required; `country` (ISO-2), `region`, `climate_zone` (Koppen) optional (filled from the city table when known) |
| `typology` | enum | required; one of the typologies above except open / undeveloped |
| `typology_local`, `era`, `use` | string | optional, e.g. "pol house", "chawl" |
| `setback_front_m`, `setback_side_m`, `setback_rear_m`, `building_depth_m`, `spacing_m`, `height_m`, `floors`, `far`, `plot_area_m2`, `plot_frontage_m`, `block_area_m2` | `[lo, hi]` numbers >= 0 | optional ranges |
| `coverage` | `[lo, hi]` in 0..1 | optional |
| `courtyard` | bool / null | optional |
| `source_url` | `https://…cept.ac.in/…` | required |
| `source_title`, `retrieved` (YYYY-MM-DD) | string | optional |
| `notes` | 10..600 chars | required; our own paraphrase, never copied text |
| `licence_ref` | `"cept_portfolio"` | optional (defined in `data/sources.json`) |
| `data_status` | `provisional` / `validated` | required |

Example:

```json
{"id": "cept:ahmedabad-khadia-pol", "name": "Khadia pol cluster", "city": "Ahmedabad", "typology": "courtyard_house", "typology_local": "pol house", "setback_front_m": [0, 0], "setback_side_m": [0, 0], "coverage": [0.7, 0.9], "height_m": [7, 12], "courtyard": true, "source_url": "https://portfolio.cept.ac.in/...", "notes": "Attached courtyard houses on narrow plots along a gated lane; walls shared on both sides.", "data_status": "provisional"}
```
