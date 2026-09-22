# What the user states binds; a named place drives the form

Date: 2026-09-22. Kernel 0.9.0, UPS 1.11.0 (RFC-0020, pending sign-off).

The owner tested the live app and reported four failures:

1. A stated FSI was not built.
2. A stated maximum height capped lower.
3. "Like Barcelona" did not give the Barcelona block.
4. The Review screen could not be edited.

The owner's rule: **what the user states is the top of the hierarchy.** Data fills in only what
the user did not say. In Explore mode only these limit a stated value:

- the safety floors:
  - the spacing floor: max(3 m, 0.25 H) up to 15 m, max(6 m, 0.3 H) above, and max(12 m, 0.3 H)
    next to a building above 24 m;
  - workable streets;
  - every building has a height;
- the user's own limits.

In Comply mode the code pack binds as well. A shortfall is always explained.

## How to reproduce

The rule reader is used; no model is called. The intent is built by the intent service's own
app (`POST /intents`). The chat-edit rows go through `POST /intents/{id}/edits`, as the web
does. The DCPR zone comes from a read-only copy of the Data Hub.

```
LIBRARY_DIR=<library> uv run python -m benchmarks.runner.user_values_bind \
  --images docs/research/user-values-bind --tag after --out docs/research/user-values-bind/after.json
# the same runner on the sources of 670e2ab (extracted with git archive), for --tag before
uv run python -m benchmarks.runner.user_values_table \
  docs/research/user-values-bind/before.json docs/research/user-values-bind/after.json
```

- **Sites:**
  - `mumbai-demo`: the Mumbai demo site, 11.6 ha, with DCPR 2034 (suburbs, residential zone
    from the mapped land use);
  - `generic`: a 500 m × 500 m site (25 ha) with no code pack and no limits. It is big enough
    for a 3 × 3 superblock.
- **Seed:** 1.
- **Modes:** Explore and Comply. On the generic site the two are the same, because there is no
  code.
- **Plans:** `<site>--<row>-<mode>-<before|after>.png`. Pedestrian and calmed superblock streets
  are drawn in a warm tint.
- **Data:** the full numbers are in `before.json` and `after.json`: stated vs achieved, tallest
  building, block size, typology mix, the caps that bind and the shortfall text.

## Before / after

"What binds" counts the plots at their cap. "Plot size (safety gaps)" means the spacing floor
leaves no larger plate there. "Gaps grow with height" is the typology's k × H, which yields only
to a stated value. A **(user)** FSI is stated; **(data)** comes from the density hierarchy;
**(code)** is capped by DCPR in Comply mode.

| Site | Row | Mode | FSI target (source) before -> after | FSI achieved before -> after | Height cap -> tallest (m), before / after | Block side (m) before -> after | Typology mix after | Form after | What binds after |
|---|---|---|---|---|---|---|---|---|---|
| mumbai-demo | fsi7-towers | explore | 7 (user) -> 7 (user) | 1.87 -> **6.81** | 74.1 -> 57.6 / 74.1 -> 160 | 76 -> 76 | tower 67%, open perimeter 33% | - | plot size (safety gaps) 10, gaps grow with height 1 |
| mumbai-demo | fsi7-towers | comply | 2.4 (code) -> 2.4 (code) | 1.56 -> **2.39** | 74.1 -> 54.4 / 74.1 -> 188.8 | 76 -> 76 | tower 92%, slab 8% | - | plot size (safety gaps) 3, code rules 1 |
| mumbai-demo | h200-fsi5 | explore | 5 (user) -> 5 (user) | 2.44 -> **4.93** | 33 -> 32 / 200 -> 105.6 | 79 -> 80 | point block 53%, tower 37%, slab 11% | - | gaps grow with height 5, plot size (safety gaps) 4 |
| mumbai-demo | h200-fsi5 | comply | 2.4 (code) -> 2.4 (code) | 1.23 -> **2.40** | 33 -> 32 / 200 -> 163.2 | 79 -> 78 | tower 85%, open perimeter 8%, slab 8% | - | none |
| mumbai-demo | barcelona | explore | 3.18 (data) -> 4.32 (data) | 2.66 -> **2.22** | 31.4 -> 28.8 / 31.9 -> 28.8 | 45 -> 82 | closed perimeter 100% | chamfer 19.7 m | precedents' upper height 110, street envelope 37, gaps grow with height 1, plot size (safety gaps) 1 |
| mumbai-demo | barcelona | comply | 2.4 (code) -> 2.4 (code) | 1.25 -> **1.18** | 31.4 -> 28.8 / 31.9 -> 28.8 | 44 -> 82 | closed perimeter 61%, slab 39% | chamfer 19.7 m | precedents' upper height 14, gaps grow with height 13 |
| mumbai-demo | barcelona-superblocks | explore | 2.94 (data) -> 4.32 (data) | 1.56 -> **2.06** | 25.9 -> 25.6 / 31.9 -> 28.8 | 82 -> 81 | closed perimeter 100% | chamfer 19.7 m; superblocks 3x3 | precedents' upper height 102, street envelope 45, plot size (safety gaps) 1 |
| mumbai-demo | barcelona-superblocks | comply | 2.4 (code) -> 2.4 (code) | 0.99 -> **1.25** | 25.9 -> 25.6 / 31.9 -> 28.8 | 82 -> 81 | closed perimeter 63%, slab 37% | chamfer 19.7 m; superblocks 3x3 | precedents' upper height 19, gaps grow with height 6 |
| mumbai-demo | paris-haussmann | explore | 1.27 (data) -> 3.48 (data) | 1.27 -> **2.32** | 26.6 -> 25.6 / 54.6 -> 54.4 | 85 -> 56 | closed perimeter 65%, courtyard house 33%, terrace 3% | chamfer 4.7 m | street envelope 47, precedents' upper height 18, gaps grow with height 7, plot size (safety gaps) 7 |
| mumbai-demo | paris-haussmann | comply | 1.27 (data) -> 2.4 (code) | 0.94 -> **0.89** | 26.6 -> 25.6 / 54.6 -> 54.4 | 85 -> 57 | closed perimeter 93%, courtyard house 7% | chamfer 4.7 m | gaps grow with height 18, plot size (safety gaps) 10, precedents' upper height 1 |
| mumbai-demo | manhattan-grid-towers | explore | 4.09 (data) -> 3.69 (data) | 1.89 -> **1.46** | 76.9 -> 57.6 / 61.9 -> 57.6 | 75 -> 84 | tower 85%, slab 15% | - | gaps grow with height 20, plot size (safety gaps) 5 |
| mumbai-demo | manhattan-grid-towers | comply | 2.4 (code) -> 2.4 (code) | 1.75 -> **1.35** | 76.9 -> 67.2 / 61.9 -> 57.6 | 75 -> 84 | tower 89%, slab 11% | - | gaps grow with height 16, plot size (safety gaps) 3 |
| mumbai-demo | edit-fsi7-medieval | explore | 2.25 (data) -> 7 (user) | 2.18 -> **6.99** | 46.1 -> 44.8 / 46.1 -> 160 | 52 -> 73 | point block 100% | - | plot size (safety gaps) 2, gaps grow with height 1 |
| mumbai-demo | edit-fsi7-medieval | comply | 2.25 (data) -> 2.4 (user) | 1.61 -> **2.40** | 46.1 -> 41.6 / 46.1 -> 67.2 | 52 -> 54 | organic 100% | - | code rules 5, plot size (safety gaps) 5 |
| mumbai-demo | edit-h200-towers | explore | 3.85 (data) -> 3.85 (data) | 1.62 -> **3.84** | 96 -> 48 / 200 -> 153.6 | 75 -> 75 | tower 88%, slab 12% | - | plot size (safety gaps) 5 |
| mumbai-demo | edit-h200-towers | comply | 2.4 (code) -> 2.4 (code) | 2.04 -> **2.40** | 96 -> 67.2 / 200 -> 166.4 | 75 -> 73 | tower 88%, slab 12% | - | plot size (safety gaps) 3 |
| generic | fsi7-towers | explore / comply | 7 (user) -> 7 (user) | 2.87 -> **6.98** | 74.1 -> 64 / 74.1 -> 265.6 | 98 -> 98 | tower 96%, slab 4% | - | plot size (safety gaps) 6 |
| generic | h200-fsi5 | explore / comply | 5 (user) -> 5 (user) | 2.82 -> **4.99** | 33 -> 32 / 200 -> 124.8 | 90 -> 100 | point block 85%, tower 15% | - | plot size (safety gaps) 8 |
| generic | barcelona | explore / comply | 3.18 (data) -> 4.32 (data) | 2.85 -> **2.58** | 31.4 -> 28.8 / 31.9 -> 28.8 | 48 -> 103 | closed perimeter 100% | chamfer 19.7 m | street envelope 204, precedents' upper height 123 |
| generic | barcelona-superblocks | explore / comply | 2.94 (data) -> 4.32 (data) | 2.01 -> **2.42** | 25.9 -> 25.6 / 31.9 -> 28.8 | 103 -> 103 | closed perimeter 100% | chamfer 19.7 m; superblocks 3x3 | street envelope 205, precedents' upper height 117 |
| generic | paris-haussmann | explore / comply | 1.27 (data) -> 3.48 (data) | 1.27 -> **2.50** | 26.6 -> 25.6 / 54.6 -> 54.4 | 101 -> 65 | closed perimeter 61%, courtyard house 38%, terrace 1% | chamfer 4.7 m | street envelope 155, gaps grow with height 28, precedents' upper height 13, plot size (safety gaps) 12 |
| generic | manhattan-grid-towers | explore / comply | 4.09 (data) -> 3.69 (data) | 2.37 -> **2.95** | 76.9 -> 73.6 / 61.9 -> 48 | 77 -> 130 | tower 96%, slab 4% | - | gaps grow with height 79, plot size (safety gaps) 3 |
| generic | edit-fsi7-medieval | explore / comply | 2.25 (data) -> 7 (user) | 2.26 -> **6.99** | 46.1 -> 44.8 / 46.1 -> 166.4 | 56 -> 81 | point block 100% | - | plot size (safety gaps) 2 |
| generic | edit-h200-towers | explore / comply | 3.85 (data) -> 3.85 (data) | 1.99 -> **3.84** | 96 -> 76.8 / 200 -> 163.2 | 80 -> 80 | tower 80%, open perimeter 16%, slab 2%, detached 2% | - | plot size (safety gaps) 10, gaps grow with height 1 |

The rows:

- `fsi7-towers`: "FSI 7 residential towers".
- `h200-fsi5`: "max height 200 m, FSI 5".
- `barcelona`: "like Barcelona".
- `barcelona-superblocks`: "Barcelona superblocks".
- `paris-haussmann`: "Paris Haussmann blocks".
- `manhattan-grid-towers`: "Manhattan grid towers".
- `edit-fsi7-medieval`: the medieval demo brief ("A medieval European city with a modern twist
  that supports car traffic"), then the chat edit "make it FSI 7".
- `edit-h200-towers`: the towers demo brief ("Slender residential towers of 20 to 30 storeys …"),
  then the chat edit "max height 200 m".

Block side is the square root of the design's mean block area. It includes edge and chamfered
blocks, so the Eixample's 113 m block reads as about 103 m on the generic site.

### What the table shows

1. **A stated FSI is built.** In Explore, FSI 7 reaches:
   - 6.81 (97%) on the Mumbai demo site and 6.98 on the generic site for the brief;
   - 6.99 on both sites for the edit "make it FSI 7" on the medieval design.

   Before, these were 1.87, 2.87, 2.18 and 2.26. FSI 5 reaches 4.93 and 4.99 (before: 2.44 and
   2.82). The shortfall that remains names the safety floor that binds: "plot size (the safety
   gaps a taller building needs leave no floor plate)". In Comply mode, DCPR's base Table 12 caps
   the target at 2.4, and the designs now reach 2.39-2.40 (before: 1.23-1.61).
2. **A stated maximum height is the cap.**
   - "max height 200 m" is read. Before, it was dropped, and the precedents' 33 m capped the
     design.
   - The cap is 200 m (user provenance), and buildings rise to 106-163 m where the built-up area
     needs it.
   - The edit "max height 200 m" on the 30-storey towers brief lifts the cap from 96 m to 200 m.
     The towers then reach the data's FSI 3.85: 3.84, against 1.62 before, where "plot size"
     bound on 33 plots.
3. **"Like Barcelona" builds the Eixample block.** Before, the named place set only the FSI. The
   precedents were El Born, Gràcia and Kampong Glam, so blocks were about 45 m across with
   winding streets. Now:
   - the lead place is the Eixample, the library's curated signature fabric for Barcelona;
   - blocks are 82-103 m across (the measured Eixample block is 13,258 m²), on a regular grid;
   - every block is a closed perimeter block around a central court;
   - street corners are chamfered 19.7 m, measured on the Eixample's buildings.

   "Barcelona superblocks" adds 3 × 3 superblocks with calmed interior streets. Paris
   Haussmann: 56-65 m blocks, perimeter blocks and 4.7 m cut corners (the measured pan coupé).
   The Manhattan grid: the Upper West Side grid's long blocks (12,580 m²) with the towers the
   brief names.
4. **Data targets are unchanged in kind.** These rows do not state an FSI: Barcelona, Paris,
   Manhattan. The data's own caps still bind them, and they are named:
   - the precedents' upper height;
   - the street envelope;
   - the typology's k × H.

   Barcelona reaches 2.1-2.6 of the Eixample's measured 4.32. The Eixample's heights in the
   library are mostly estimated, and its upper height (31.9 m) holds.

## What changed, and where

- **Brief reading** (`services/intent/src/pingala_intent/signals.py`):
  - `read_height_max_m` reads "max height 200 m", "height limit of 60 metres", "no taller than
    90 m" and "150 ft";
  - `stated_height_max` combines metres and storeys; the lower of the two binds;
  - "superilla" and "superblocks" are read as the superblock keyword.
- **Intent** (`builder.py`): a stated height is `massing.height_max` with user provenance. A
  stated FSI stays the target with user provenance; it is clamped only to the schema's 0.1-10.
- **Named places** (`places.py`, new): names come from the reader or the brief text. The
  sources are city names, district aliases (Manhattan, Brooklyn), neighbourhood names, and words
  that start a neighbourhood name within a named city ("Paris Haussmann").

  The name resolves to one lead place, in this order:
  1. the named neighbourhood;
  2. the best fit of the brief's form;
  3. the city's curated signature fabric (the seed library's entry, `supersedes_seed_key`).

  The precedents (`precedents.rank_precedents`) and the named-place FSI tier (`density.py`) use
  that place. A name the library does not have is said: "not in the measured library yet" or
  "not in our data".
- **Block corners** (`layer_stats.py`, format 0.2):
  - chamfers are measured on each library place's buildings (the share of convex block corners
    cut at 45°, and the median cut);
  - the builder writes `blocks.corner_chamfer_m` from the precedents (`estimate.chamfer_of`: at
    least 40% of at least 20 corners cut) with a `layer_stats` data reference;
  - the layer statistics rebuild themselves when the format changes (a re-index, no new data).
- **Kernel** (`libs/kernel/src/pingala_kernel/stated.py`, new; kernel 0.9.0):
  - With a stated FSI, the precedents' upper height stops being a cap. Heights are capped at
    300 m, the UPS maximum, or by a stated height or the code.
  - The street envelope and the context gradient cap nothing (`heightpolicy.Policy.explicit`).
  - The typology's climate gap-to-height gives way to the safety floor, including slabs.
  - Plots are sized for the height the built-up area needs (`typology.design_for`).
  - Free-standing lots are sized to hold 1.25 × the net FSI needed, and blocks grow to hold such
    a lot.
  - Rows get rear yards and street step-backs that follow the safety floor (`s4_massing`).
  - A typology that the data suggests, and that could hold the stated FSI only above
    1.5 × its character height, yields (`typology.evidence_scores`). A typology the brief names
    never yields. Character words like "medieval" do not count as naming a typology.
  - A stated height sizes plots the same way, up to the stated height.
  - Block size is face to face: `s1_network.spacing` adds a local street's width.
  - `s3_parcels.chamfered` cuts street corners. `s1_network.superblock_lines` groups the grid:
    every third line bounds a superblock, and the lines between are calmed pedestrian streets.
  - The last centimetres of the spacing floor are trimmed after reshaping (`_trim_close`).
  - The shortfall starts with "You stated FSI …". It names the binding safety floor with its
    numbers and the plots left open.
- **Chat edits** (`stated_edits.py`, new):
  - Stated values are read the same way, and so is a typology asked for with a verb ("make
    these perimeter blocks with courtyards").
  - For a named place ("give me Barcelona superblocks"), the edit applies the lead place's
    measured block size, grid regularity, chamfer and typology.
  - These values go through the catalogue, with caps, locks and user provenance, whichever
    reader reads the rest. The model never sees the library.
  - The catalogue (`edits.py`) now lists `/blocks/typology`, `/blocks/corner_chamfer_m`,
    `/network/superblock` and the use shares.
- **Review** (`apps/web/src/steps/review/ReadValues.tsx`, `valueRows.ts`):
  - The qualitative Density/Height/Street character controls are replaced by the read values:
    FSI, tallest, blocks, open space, car access and uses.
  - The values form one roving list, one control. Clicking a value edits it inline.
  - An edit sends `replace <param>/value`. The server (`edits.value_patch`) turns it into a
    clamped user change, "Changed on Review.". A locked value gets 409, and a value out of
    range gets 422, as before.
  - `ui-disclosure.md` (Step 2) is updated.
- **Schema** (RFC-0020, UPS 1.11.0, additive): `BriefSignals.height_max_m`,
  `blocks.corner_chamfer_m` and `network.superblock`.

## Gaps found

- **FSI-7 "towers" are plates, not slender towers.** To hold FSI 7 at the safety floor, a
  free-standing lot needs a plate of about 50 m across; the height stops at about 50 floors.
  The plans show fat towers or slabs. More, slimmer towers per lot (a second plate on one lot)
  are not modelled.
- **Reaching a stated FSI depends on the lot layout.** An uploaded site read with the seed
  library alone reaches 6.4-7.0 for "make it FSI 7" (gateway test). Whatever is missing is
  named, with the safety gaps.
- **Block aspect is not reproduced.** Every grid is 1.3:1:
  - the Eixample's measured interior blocks are merged faces (4 blocks, 1.6:1), so no square
    block is measurable;
  - Manhattan's 3.8:1 is measurable (Upper West Side, 5 blocks), but it is not used yet.

  Grid orientation follows the site and its streets; a place's compass bearing is not moved to
  another site.
- **Radial Paris reads as winding.** The Haussmann 9th's orientation entropy (0.78) becomes
  organicness 0.72. Straight radial boulevards read as winding streets.
- **Typology per place still comes from the name, not the data.** The typology dataset's labels
  for the Eixample are 37% terraces and 35% closed perimeter blocks, which is noise. So the
  kernel's place evidence (`typology.PLACES`) and the measured form choose the typology.
- **Superblocks are a design rule, not a measurement.** The 3 × 3 rule is the superilla model;
  it is not measured in the Poblenou tile.
- **Named places without the name in the library** fall back to the global ranking, with the
  note. District aliases cover only Manhattan and Brooklyn.
- **The seed copy of the Eixample** (`barcelona-eixample`) carries a `form.fsi` from an older
  analysis version. The freshly analysed Data Hub copy is always preferred. Re-running
  `pingala library build` on the main checkout would refresh the seed copy; it was not needed.
