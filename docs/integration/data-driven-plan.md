# Data-driven integration plan

**Date:** 2026-09-22
**Owner directive:** integrate everything we have built, end to end, so the output is data-driven and shippable to investors. No new features, UI or data creation until this is done. Where data exists, nothing may fall back to typed-in scripts. Where data does not exist, say so.
**Source:** `docs/audit/decision-provenance.md`. Row numbers `#1`–`#28` below refer to its summary table.

## Rules for every decision

1. **Where numbers come from, in order.** A number always comes from real data, never from a preset:
   1. local data (the site's city or area);
   2. same climate zone or region;
   3. the global distribution of all our data.

   Each level uses medians and interquartile ranges, varied deterministically by seed within the IQR.
2. **Provenance on every value.** Each value records its source:
   - `data` (with `level: local | region | global`, the dataset id and the statistic);
   - `brief`, `user` or `code` (hard limit).

   `default` is only allowed for the rows marked NO DATA below, and it must be shown to the user as "not considered: no data".
3. **The code stays a hard limit** in Comply mode. Data never overrides it.
4. **Safety floors are global** and are never silent: spacing between buildings scales with height, streets must be workable, and every building has a height.
5. **Archetype presets are removed as a numeric source.** Their names may survive only as labels for typologies that are backed by data.
6. **A guard test fails the build** if any generated value that has data available carries `default` or preset provenance.

## Waves: sequential, each verified on real sites before the next

| Wave | Scope (audit rows) | Main datasets | Done when |
|---|---|---|---|
| **W0** (running) | #14 footprint in plot, #15 spacing, #22 compliance, part of #13, #16, #28; safety floors; workable streets (#10, #11, part of #7); plots sized to height | typology profiles, CEPT case studies | No building pair below the spacing floor on the study sites. The compliance report checks spacing and setbacks. Several typologies are visible. |
| **W1** | #2–#9, #12, #13, #20: brief + precedents → parameters | precedent library (measured metrics), typology profiles, Data Hub street widths per class and region | No preset numbers remain. Every intent value carries data, brief, user or code provenance. Three different precedents give measurably different parameters. |
| **W2** | #16 height field, #17 and #24 use per building (from brief use shares plus land-use and POI statistics), #18 open-space location (catchment method from `libs/methods` + typology open-space share), #19 trees, #20 parking tied to podiums, #26 water removed from buildable blocks (`context.features`), dead parameters wired or hidden | Data Hub land use and POIs, methods dataset, typology | Use, open space and height all trace to data. Each dead parameter either changes the design or is hidden. |
| **W3** | #23 option ranking, judge v2 (brief fidelity checked on the measured form: organicness, block size, height distribution), realism against the data distributions | precedent library, typology | The judge penalises an "organic" brief that produces a grid, and ranking objectives are measured against real distributions. |
| **W4** | Re-run the 500 scenarios; rebuild design memory (data era); re-run the audit (v2); live end-to-end in the preview; update STATUS; investor-ready checklist; write the consolidated gap list (`docs/roadmap/next-package.md`) | all | Audit v2 shows no HARD-CODED rows where data exists. Before/after scores against the archived preset-era baseline. The live journey and exports work. |

## Status

| Wave | Status |
|---|---|
| W0 | Done |
| W1 | Done (`2437ff8`): every intent value carries data, brief, user or code provenance |
| W2a | Done (`53b3c61`, `docs/research/w2a/README.md`): unchecked is not broken, zone from data, no empty plots, brief-faithful typologies |
| W2b | Done (kernel 0.7.0, UPS 1.8.0 / RFC-0016, `docs/research/w2b/README.md`): use per building from brief + use statistics (#17, #24); parks by walking catchment from the methods dataset, block courts instead of bare land (#18); tree density from the measured green share, canopy said to be unmapped (#19); parking in the podiums built, the rest underground, car-free = none on the street (#20); mapped water out of the blocks (#26); unwired parameters hidden (B9); FSI recovered within DCPR by courtyard blocks and data-backed character heights. Still partial: #16 height field (attractor Gaussian), civic uses under DCPR (Table A has no civic row up to 32 m: reported, not placed), DCPR Table 21 parking (flat sizes not designed: a no-data stand-in) |
| W3 | Done (`docs/research/w3/README.md`, judge 0.2.0, no schema change): option ranking (#23) positions each design among comparable real places from the analysed library (city -> region / climate -> all; FSI, junction density, block size, open share, typicality), character match = brief fidelity on the measured form, weights from the brief with `brief` / `default` provenance in `block_metrics.ranking`; judge v2 checks fidelity on the measured form (organic -> grid scores ~0, towers without towers 0), typology-matched realism, unchecked rules cost a little. Demo briefs: the new best option is more brief-faithful on courtyard (0.74 -> 0.83) and medieval (0.88 -> 0.93), the same on towers. Still partial: light and air has no measured distribution (kernel breathability used as is); Mumbai junction density sits far above the kernel's, so walkability positions are near 0 on the demo site |
| Density + modes | Done (UPS 1.9.0 / RFC-0018, constitution 2.2.0, `docs/research/density-hierarchy/README.md`): FSI target from the data-driven hierarchy (stated amounts converted with CEPT floor-area factors → named place / character → feel words, numbers from matching measured places → surroundings and local data → the code last), the chain in `massing.fsi_basis` and "Why?"; Explore (default for new projects: DCPR reported as a baseline delta, never compliant when beyond it) vs Comply (today's behaviour), recorded on project, intent and variant; the code's FSI only through `pingala_codepacks.baseline.baseline_fsi` (base Table 12; schemes not evaluated, said); option yield = closeness to the target. Still partial: in Explore the kernel's typology character heights and code-gated FSI moves (courtyard rings, amalgamation, podiums) keep achieved FSI far below the targets (volume conservation / height policy, items 2-4 below); sale rates and population layers have no data |
| W4 | Done (`docs/rnd/results-data-era.md`, `docs/audit/decision-provenance-v2.md`, `docs/roadmap/investor-readiness.md`, `STATUS.md` §00, final `docs/roadmap/next-package.md`). 500 scenarios re-run: 900/900 runs in Explore, 0 native crashes; 2 GEOS failures fixed in the kernel (`core.overlay`) and rerun once. The R&D pipeline was fixed to call the data-driven builder (it passed no store, brief text or site, and ran in Comply). Design memory rebuilt: 7,200 rows. Held-out results against the archived preset era: like-for-like brief fidelity 0.745 → 0.666; realism (nearest neighbour) 0.464 → 0.503; 0 spacing violations; FSI within 15% of a brief FSI ask 37% → 9%; judge totals not comparable; priors show no effect. Audit v2: DATA 21, BRIEF 1, CODE 2, SAFETY-FLOOR 1, NO-DATA 3, HARD-CODED 0 at row level. The "done when" is met for rows, **not for constants**: 7 typed constants remain where data exists (listed as gaps). The live journey and exports pass (Playwright live 2/2, after the merges) |
| Volume + height + previews | Done (kernel 0.8.0, UPS 1.10.0 / RFC-0019, `docs/research/volume-height/README.md`): items 2-4 below. Built-up area is conserved (plate x floors = the plot's allocation, spacing resolved by reshaping, never by removing floors); heights follow a model-suggested policy measured on official heights (water, parks, squares, transit, street H/W envelope); three previews of the same BUA in Refine. Replaces the attractor Gaussian (#16) |

## Added to this package (owner, 2026-09-22)

1. **DCPR interpreted fully.** Encode Reg. 30 Table 12, Reg. 31(3) fungible compensatory FSI, TDR, and every Reg. 33 scheme (incl. 33(13) IT/ITES) from `docs/codes/DCPR-2034-clean.md`, with citations. The achievable FSI per scheme becomes:
   - the Explore-mode baseline;
   - the Comply-mode cap, using the selected or best applicable scheme.

   Status: **stopped by the owner (2026-09-22).** The owner has already codified a DCPR engine and will share its git repo, which will be integrated directly. Pingala must not build its own DCPR FSI logic meanwhile.
2. **Volume conservation (closed loop).** Built-up area = FSI × plot area is always consumed:
   - smaller footprint → taller building;
   - lower height → larger footprint, or more buildings.

   FSI is lost only when a height cap binds, and that loss is reported. This replaces W0's "remove floors" fix for spacing.

   Status: **done** (kernel 0.8.0, `libs/kernel/src/pingala_kernel/volume.py`). The goal
   BUA = min(FSI target, FSI cap) x site area is water-filled over the plots by the height
   policy's suggested floors x the typology's plate, each plot consumes its allocation (plate x
   floors, within 1%), what a plot cannot hold moves to plots with room, and the shortfall names
   the caps that bind (`block_metrics.volume`, rule R-MAS-VOLUME). Spacing is resolved by
   reshaping; floor area lost to spacing is 0 on every study run (0.7.0: up to 23,168 m2).
   Typology character heights are now what the design suggests, not a cap; the party-wall
   height (24 m) is a safety cap for attached typologies. Explore mode also amalgamates plots
   without a code pack.
3. **Model-suggested height policy from data.** A maximum-height field per block or plot responds to context: water and parks (step up away from them), daylight to the street (a height-to-width envelope measured from real places), terrain (once there is data). Gradients are measured from our library, not assumed. It can be uniform or vary within a block.

   Status: **done** (`heightpolicy.py`, snapshot `data/height_context.json` from
   `pingala typology export-height-context`, 26,738 official measured buildings in 29 places).
   The measured places do NOT step down at water or parks: Amsterdam is 1.11x taller within
   25 m of water (6 places) and 1.40x next to parks (5 places); globally parks and transit are
   inconsistent (not applied), squares 1.06x. The policy follows the data and says so. The
   street envelope (upper quartile of measured H/W by typology, region and street class)
   binds on row typologies; `hw_ratio` is wired. Terrain: "not considered, no terrain data".
4. **Three previews of the same built-up area:**
   - **As designed**;
   - **Max height** (smallest footprints, tallest within the caps);
   - **Max footprint** (full buildable area, lowest heights).

   Status: **done** (`variant.previews`, RFC-0019 for sign-off; Refine: one "Massing preview"
   radio group over the model, counted as 1 control). The previews hold the design's BUA within
   1%; where every plot is at its cap (most demo briefs: their FSI targets exceed the caps) the
   three coincide and the UI says so.

## Package model (owner, 2026-09-22)

Development runs in packages.

1. **Integrate** everything already built into the engine, end to end (this package: W0–W4 plus the density hierarchy and Explore/Comply modes).
2. **Collect** every gap the integration reveals into ONE consolidated list, `docs/roadmap/next-package.md`, grouped by: data, interface, system behaviour, architecture, UI, and logical flow across layers.
3. **Plan** the next package from that list: new data collection, features and fixes, together.
4. **Integrate** that package as a whole.

No new data collection or features start before the current package is integrated and the consolidated list is agreed. Every wave report ends with a **"Gaps found"** section, which feeds the consolidated list.

## NO DATA yet (flagged, not faked)

These rows stay honest gaps until the owner approves collecting the data:

| Row | What | Shown to the user as |
|---|---|---|
| #25 | Terrain and slope | "not considered: no terrain data". A DEM stage exists but is not collected by default. |
| #27 | Sun path and wind | Sun position can be computed from the location, but shadow and daylight analysis is a new feature, so it stays out of scope. |
| #26 | Flood and drainage | Beyond mapped water bodies |
| — | Climate | Its sources were paused for licence reasons |

## User-stated values bind (owner, 2026-09-22)

Done (kernel 0.9.0, UPS 1.11.0 / RFC-0020, `docs/research/user-values-bind/README.md`). A stated FSI
or maximum height binds: the data's suggested caps yield and only the safety floors, the user's
limits and (Comply) the code bind. A named place leads the form: block size, grid, chamfered
corners, typology; superblocks. The Review screen's read values are editable in place.
