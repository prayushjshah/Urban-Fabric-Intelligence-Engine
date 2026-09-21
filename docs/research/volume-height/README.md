# Volume conservation, data-backed height policy, three previews (kernel 0.8.0)

Date: 2026-09-22. This covers items 2-4 of `docs/integration/data-driven-plan.md` ("Added to this
package"). The work is in kernel 0.8.0 and UPS 1.10.0 (RFC-0019, pending sign-off). It is merged
with the density hierarchy and the Explore/Comply modes (RFC-0018).

How to reproduce. The rule reader is used and no model is called. The Data Hub copy is opened
read-only.

```
# the measured height-context snapshot the kernel reads (committed)
uv run pingala typology export-height-context --db D:/pingala-data/rnd/datahub-ro-copy.db \
  --typology-dir D:/pingala-data/typology --measured-only \
  --out libs/kernel/src/pingala_kernel/data/height_context.json
# the two Amsterdam study sites (benchmarks/typology-sites)
uv run python -m benchmarks.runner.typology_sites --db D:/pingala-data/rnd/datahub-ro-copy.db --only amsterdam-canals
uv run python -m benchmarks.runner.typology_sites --db D:/pingala-data/rnd/datahub-ro-copy.db --only amsterdam-de-pijp
# after (0.8.0) and before (0.7.0 sources on PYTHONPATH); the table
LIBRARY_DIR=<main>/data/cache/library uv run python -m benchmarks.runner.volume_height \
  --images docs/research/volume-height --out docs/research/volume-height/after.json
LIBRARY_DIR=... PYTHONPATH=<kernel 0.7.0 src>;. uv run python -m benchmarks.runner.volume_height \
  --tag before --images docs/research/volume-height --out docs/research/volume-height/before.json
uv run python -m benchmarks.runner.volume_height --table docs/research/volume-height/before.json docs/research/volume-height/after.json
```

## 1. Volume conservation: the invariant and the method

The goal built-up area is **BUA = min(FSI target, FSI cap) × site area**. The FSI cap is the
code's cap in Comply mode and the user's limit in both modes. The method (`libs/kernel/src/pingala_kernel/volume.py`):

1. **Allocate.** The goal is water-filled over the plots. Each plot's weight is the height
   policy's suggested floors × the typology's plate at that height. Each plot's share is clamped
   between a least building and the plot's **capacity**, which is the most floor area it can hold
   below its height cap.
   - The goal is filled within each typology's character height first.
   - It goes above the character height only for the part the character heights cannot hold.
2. **Solve each plot** at its allocation, with the global spacing floor to the buildings already
   placed treated as an exclusion zone. Party walls up to 24 m stay attached.
   - **A plate that shrinks makes the building taller.** Plates shrink because of spacing,
     set-backs, courts, a tower plate or the street envelope.
   - **A height that is lowered makes the plate larger.** Plates first fill the typology's
     coverage, then the buildable region after its margins.
   - Tower plates first try to keep k × height of air to other towers (W2a). If that fails, they
     keep only the safety floor.
3. **Close the loop.** Floor area a plot cannot place goes to plots with room: first within the
   character heights, then above them. BUA is lost only when every plot that could take more is
   at its cap. The shortfall names the caps that bind (`block_metrics.volume.plots_at_cap`, rule
   `R-MAS-VOLUME`, `fsi_shortfall.text`).
4. **Spacing is fixed by reshaping.** For each pair of buildings too close, the plot with the
   smaller allocation is solved again around its neighbours at the same allocation: a smaller
   plate and more floors, or a moved plate. A podium is cut back. Floors are never simply
   removed. This replaces W0's `validation.repair`, which lowered buildings; `validation` now
   only checks.

**Invariant:** on every plot, plate × floors = the plot's allocation within 1% (geometric
precision). The site total plus the reported shortfall equals the goal, and the goal never
exceeds the FSI cap. This is tested in `libs/kernel/tests/test_volume_height.py`, generic and
DCPR, and checked by every benchmark run (`max plot dev.` below).

**Caps that bind.** These are the height caps in order:

- the brief's or the user's height;
- the intent's upper height (the precedents' measured upper height);
- the code (Comply mode);
- the model-suggested policy (context gradient, street envelope);
- the safety floors:
  - **party walls** stop at 24 m (fire separation), which caps attached typologies at 7 floors;
  - the **spacing floor**.

**A typology's character height is now the suggested height, not a cap** (the owner's rule:
"never on the table unless a height cap binds"). Buildings rise above it only to hold the BUA,
and the report counts them (`above_character_height`). With a target the character heights can
hold, none do (test `test_floors_follow_the_typology_character`).

**Explore mode also amalgamates plots** without a code pack. It uses through-plots or deepened
rows for free-standing typologies, scored by the floor area at the typology's height
(`amalgamate_free`). Courtyard rings stay a Comply workaround: they recover the floor area a code
takes when it forbids party walls, and Explore keeps party walls.

## 2. Height policy (model-suggested, from measured places)

The data is `data/height_context.json`, produced by `pingala_typology.height_context`. It uses
26,738 buildings with **official measured** heights in 29 places:

| Source | Licence |
|---|---|
| NYC building footprints | NYC Open Data terms |
| 3DBAG | CC BY 4.0 |
| Berlin building heights | dl-de/zero-2.0 |
| IGN BD TOPO, measured records only | Licence Ouverte 2.0 |

Water, parks, squares and transit stops come from OSM (ODbL) in the same Data Hub cells. Sources,
licences and collection dates are listed in the snapshot.

**Gradient.** For each place, the median height 0-25 / 25-50 / 50-100 / 100-150 m from the nearest
feature is divided by the median 150-250 m away. The groups are:

- city (local, at least 2 places within 30 km);
- region (at least 3 places);
- all places (at least 3).

A profile applies only when its ratios differ from 1 and the places' interquartile range next to
the feature stays on one side of 1.

**What the measured places say. None of them step down next to water or parks:**

| Feature | Group | Places | Within 25 m vs 150-250 m | Used? |
|---|---|---|---|---|
| water | Amsterdam (= all) | 6 | 1.11× (IQR 1.09-1.17) | yes, slightly taller along water |
| park | Amsterdam | 5 | 1.40× (IQR 1.26-1.48) | yes |
| park | all | 20 | 1.05× (IQR 0.99-1.29) | no: the places disagree |
| square | all | 12 | 1.06× (IQR 1.05-1.13) | yes |
| transit | all | 14 | 0.97× (IQR 0.92-1.02) | no: the places disagree |

So the policy does **not** make the owner's illustrative "lower near the river, stepping up
behind" gradient, and the "Why?" drawer says why. For example, on Amsterdam canals:

> Near water: heights within 25 m are 1.11x those 150-250 m away, stepping down 0.1 floors per
> 50 m away from it (median of 6 places in Amsterdam, 5,675 official measured buildings).

Where a ratio is below 1, the ratio multiplies the plot's height cap. Above 1, it raises only the
suggested height. Attractor types with no measured profile (landmark, view axis) are "not
considered: no data". The attractor Gaussian (#16) is gone.

**Street envelope (daylight to the street).** For each measured building, H is divided by W, the
face-to-face width across the street it fronts. W is measured by a ray from the building's face
to the first building across the street. The medians are:

| Group | Median H/W | Buildings |
|---|---|---|
| all | 0.73 | 21,945 |
| Europe | 0.83 | |
| North America | 0.67 | |
| terraces | 0.64 | |
| perimeter blocks | 1.10 | |

The envelope is the upper quartile of the plot's typology and region group, per street class.
It is evaluated on each candidate footprint as `ratio × (street width + front set-back across +
the footprint's distance from the street)`, so a plate set further back may rise higher.

- **`hw_ratio` is wired.** A user value is the envelope. A value from the precedents is scaled by
  the measured q75 / median. It is no longer in the chat-edit "not wired" list.
- **Where it applies.** Typologies that stand back in large lots (towers, slabs, point blocks)
  are enveloped only where their own typology has measured ratios; otherwise the envelope is
  "not considered". The envelope never goes below a typology's least floors.
- **Terrain:** "not considered: no terrain data".

An explicit brief or user height overrides the suggestions: they shape heights within it but do
not cap it. In Comply mode the code clamps heights, and the safety floors always apply.

## 3. Three previews of the same BUA

**API.** `variant.previews` holds `as_designed` (totals), `max_height` and `max_footprint`. Each
of the last two has its buildings (id, plot, footprint, floors, height, base) and totals:

- FSI, BUA and goal;
- shortfall;
- heights and floors;
- coverage;
- spacing violations.

They are computed deterministically in stage 4 from the same allocation (RFC-0019). The generator
and gateway return them with the variant (`GET /variants/{id}`); no new route is needed.

- **Max height:** every building at its height cap with the smallest plate that holds the
  allocation. Towers keep plates at least 12 m across.
- **Max footprint:** plates fill the buildable region after its margins, with the fewest floors.
  A plot already at its capacity is the same in every mode.

**Web (Refine).** One quiet segmented control, "Massing preview", sits bottom-right over the 3D
view with the options As designed / Max height / Max footprint.

- It is a roving radio group, so it counts as **1 control** (`ui-disclosure.md`, Refine).
- Refine's counts are unchanged: 8 by default, 9 with Undo. The chat box's send arrow left the
  tab order (Enter sends), which keeps the total within 9.
- It is keyboard accessible, and axe passes in light and dark (e2e `massing-preview.spec.ts`).
- The summary's FSI and built area, the model and its text alternative follow the chosen preview.
- One caption line gives floors and coverage. It adds "… m² not placed (height caps)" when capped,
  or says "Same in all three: every plot is at its height cap".

## 4. Results

The briefs:

- **Towers, medieval, courtyard:** the live-journey briefs.
- **demo:** the confirmed Mumbai demo intent (FSI target 2.34).
- **demo-fsi1:** the same intent after a user edit "FSI 1.0".

The sites:

- **mumbai-demo:** DCPR 2034, Comply.
- **amsterdam-canals:** 28 canal features, 6,041 m² of water in the site.
- **amsterdam-de-pijp:** a 7,543 m² park touching the site, plus water. It has no code pack.

Values are means over seeds 1, 7 and 42. Floors are the range over the seeds. Spacing
violations are recounted from the geometry of the design and both previews.

| Site / brief | FSI target | 0.7.0 FSI | 0.7.0 lost to spacing m2 | 0.8.0 FSI | BUA as designed / max height / max footprint m2 | floors (des. / max H / max FP) | spacing violations | gap/H ok 0.7.0 -> 0.8.0 | shortfall m2 (caps) | max plot dev. |
|---|---|---|---|---|---|---|---|---|---|---|
| mumbai-demo/demo | 2.34 | 1.12 | 0 | 1.19 | 137,391 / 137,373 / 137,391 | 4-8 / 4-8 / 4-8 | 0 | 0.38 -> 0.51 | 133,500 (party wall 71, street envelope 33) | 0.010 |
| mumbai-demo/demo-fsi1 | 1.00 | 1.01 | 0 | 1.00 | 115,755 / 116,370 / 115,753 | 4-8 / 4-8 / 4-8 | 0 | 0.61 -> 0.50 | 0 (street envelope 12, party wall 8) | 0.005 |
| mumbai-demo/courtyard | 1.17 | 1.15 | 0 | 1.15 | 132,528 / 132,528 / 132,528 | 3-3 / 3-3 / 3-3 | 0 | 1.00 -> 1.00 | 2,492 (brief height 43) | 0.000 |
| mumbai-demo/medieval | 2.25 | 1.15 | 0 | 1.64 | 189,625 / 189,474 / 189,625 | 5-14 / 5-14 / 5-14 | 0 | 0.98 -> 0.89 | 70,847 (plate shrinks with height 42, plot size 10) | 0.010 |
| mumbai-demo/towers | 2.40 | 1.09 | 0 | 2.26 | 261,058 / 260,393 / 260,989 | 5-30 / 5-30 / 5-23 | 0 | 0.98 -> 0.28 | 16,582 (plot size 40, plate shrinks with height 15) | 0.010 |
| amsterdam-canals/demo | 2.34 | 0.90 | 17,277 | 1.04 | 60,080 / 60,080 / 58,191 | 2-8 / 2-8 / 2-8 | 0 | 0.25 -> 0.24 | 74,704 (party wall 120, street envelope 120) | 0.008 |
| amsterdam-canals/demo-fsi1 | 1.00 | 0.84 | 9,398 | 0.93 | 53,420 / 53,189 / 53,255 | 2-8 / 2-8 / 2-8 | 0 | 0.27 -> 0.26 | 4,180 (street envelope 123, party wall 94) | 0.008 |
| amsterdam-canals/courtyard | 1.17 | 0.46 | 241 | 0.61 | 35,052 / 35,052 / 35,052 | 2-3 / 2-3 / 2-3 | 0 | 0.20 -> 0.57 | 32,340 (brief height 147) | 0.008 |
| amsterdam-canals/medieval | 2.25 | 0.96 | 23,168 | 1.86 | 107,346 / 107,162 / 107,237 | 5-14 / 5-14 / 5-14 | 0 | 0.12 -> 0.06 | 22,254 (party wall 178, intent height 2) | 0.007 |
| amsterdam-canals/towers | 3.85 | 0.53 | 0 | 1.09 | 62,530 / 62,485 / 62,530 | 4-18 / 4-18 / 4-18 | 0 | 1.00 -> 0.15 | 159,230 (plot size 21, plate shrinks with height 3) | 0.009 |
| amsterdam-de-pijp/demo | 2.34 | 0.83 | 18,776 | 1.02 | 58,768 / 58,762 / 57,662 | 3-8 / 3-8 / 3-8 | 0 | 0.21 -> 0.23 | 76,016 (street envelope 93, party wall 87) | 0.007 |
| amsterdam-de-pijp/demo-fsi1 | 1.00 | 0.82 | 10,652 | 0.98 | 56,437 / 56,391 / 56,314 | 3-7 / 3-8 / 3-7 | 0 | 0.25 -> 0.21 | 1,162 (street envelope 96, party wall 79) | 0.007 |
| amsterdam-de-pijp/courtyard | 1.17 | 0.77 | 1,253 | 1.02 | 58,892 / 58,892 / 58,837 | 3-3 / 3-3 / 2-3 | 0 | 0.34 -> 0.37 | 8,500 (brief height 247) | 0.006 |
| amsterdam-de-pijp/medieval | 2.25 | 0.80 | 21,123 | 1.36 | 78,489 / 78,479 / 78,488 | 3-14 / 3-14 / 3-14 | 0 | 0.21 -> 0.13 | 51,111 (party wall 243, street envelope 10) | 0.006 |
| amsterdam-de-pijp/towers | 3.85 | 0.41 | 184 | 0.64 | 36,680 / 36,630 / 36,680 | 3-26 / 3-27 / 3-26 | 0 | 0.83 -> 0.75 | 185,080 (plot size 24, plate shrinks with height 8) | 0.010 |

How to read the table:

- **Floor area lost to spacing is 0 on every 0.8.0 run.** Kernel 0.7.0 lost 9,398-23,168 m² on
  the Amsterdam sites by removing floors.
- **Spacing-floor violations are 0 in every design and every preview.**
- **FSI rises wherever there was room.** Examples: Mumbai towers 1.09 → 2.26, Amsterdam canals
  medieval 0.96 → 1.86. What is still missing is named per plot:
  - the brief's 3 floors;
  - 24 m party walls;
  - the street envelope;
  - "plot size", where tower lots are too small for the gaps a taller tower needs.
- **Previews:** the BUA of Max height and Max footprint is within 1% of the design in every row
  but two:
  - Max footprint on amsterdam-canals/demo is 3.1% lower;
  - Max footprint on amsterdam-de-pijp/demo is 1.9% lower.

  In both, plates filled to the buildable region crowd rows whose neighbours are at their caps.
  The preview reports its own shortfall.
- **Where the targets exceed the caps, the three previews nearly coincide.** Every plot is at
  capacity, so no other massing can hold the volume. The UI says "Same in all three".
- **Gap to height falls for towers**, from 0.98 to 0.28 on Mumbai. The same towers now carry 2×
  the floor area. The safety floor (0.3 × H) holds everywhere, but the climate's 0.5 × H between
  towers holds on 28% of floor area. See Gaps.

Images: `<site>--<brief>.png` is the plan shaded by floors plus three 3D-ish panels (As designed /
Max height / Max footprint) with FSI, BUA, floors and coverage. `<site>--<brief>-before.png` is
kernel 0.7.0. All use seed 1.

## 5. Density table re-run (8 briefs, both modes, Mumbai demo, seed 1)

The 0.7.0 numbers are from `docs/research/density-hierarchy/README.md`. The full data is in
`density-modes-0.8.0.json`.

| Brief | Mode | FSI target | 0.7.0 achieved (ratio) | 0.8.0 achieved (ratio) | heights (m) | what binds (0.8.0) | passed |
|---|---|---|---|---|---|---|---|
| courtyard | explore | 1.17 | 0.65 (56%) | 1.00 (86%) | 9.6-9.6 | the brief's maximum height on 191 plots | True |
| courtyard | comply | 1.17 | 1.13 (97%) | 1.13 (96%) | 9.6-9.6 | the brief's maximum height on 15 plots | True |
| medieval | explore | 2.25 | 0.94 (42%) | 1.62 (72%) | 22.4-44.8 | party-wall height (24 m) on 198 plots, street envelope on 5, the precedents' upper height on 1 | True |
| medieval | comply | 2.25 | 1.18 (52%) | 1.61 (72%) | 19.2-41.6 | open spaces that grow with height on 16 plots, upper height on 1, plot size on 1 | True |
| towers | explore | 3.85 | 0.98 (25%) | 1.63 (42%) | 12.8-48.0 | plot size (the gaps a taller tower needs) on 34 plots | True |
| towers | comply | 2.40 | 1.10 (46%) | 2.04 (85%) | 16.0-67.2 | plot size on 19, open spaces that grow with height on 3, the code at greater heights on 2 | True |
| cozy | explore | 1.66 | 1.00 (60%) | 1.66 (100%) | 12.8-22.4 | target reached | True |
| cozy | comply | 1.66 | 0.62 (37%) | 0.67 (40%) | 12.8-22.4 | open spaces that grow with height (DCPR Table A) on 30, upper height on 25, plot size on 1 | True |
| luxurious | explore | 1.29 | 0.53 (41%) | 1.29 (100%) | 16.0-25.6 | target reached | True |
| luxurious | comply | 1.29 | 0.56 (43%) | 0.80 (62%) | 12.8-25.6 | open spaces that grow with height on 37, upper height on 11, party wall on 11, plot size on 1 | True |
| new-york | explore | 3.37 | 1.49 (44%) | 2.23 (66%) | 12.8-48.0 | open spaces that grow with height on 40, plot size on 7, street envelope on 2 | True |
| new-york | comply | 2.40 | 0.88 (37%) | 2.13 (89%) | 16.0-48.0 | open spaces that grow with height on 13, upper height on 3, plot size on 2 | True |
| 5000-people | explore | 0.97 | 0.86 (89%) | 0.97 (100%) | 9.6-22.4 | target reached | True |
| 5000-people | comply | 0.97 | 0.97 (100%) | 0.97 (100%) | 16.0-19.2 | target reached | True |
| fsi-3.5 | explore | 3.50 | 0.98 (28%) | 1.97 (56%) | 12.8-32.0 | party-wall height (24 m) on 197, upper height on 5, street envelope on 4 | True |
| fsi-3.5 | comply | 2.40 | 0.75 (31%) | 0.89 (37%) | 19.2-32.0 | open spaces that grow with height on 13, upper height on 9, party wall on 3, plot size on 1 | True |

In Explore, the share of the target reached rises from 25-89% to 42-100%. Every remaining gap is
a named cap or safety floor: the brief's height, party walls at 24 m, the precedents' upper
height and the street envelope. Two are in the plot layout rather than a cap:

- **"Plot size" and "open spaces that grow with height":** the typology's k × H gaps on plots
  that stage 3 sized before the volume was known.

## Gaps found

- **Data**
  - No measured place steps down at water or parks, and water is Amsterdam only. There is no New
    York place with enough buildings near water.
  - Paris heights are mostly IGN estimates, so they are excluded (`--measured-only`).
  - Singapore has no official heights layer.
  - South Asia has no measured heights, so Mumbai uses the global profiles.
  - Only about a quarter of the H/W buildings carry a block typology. There is no
    tower-in-park or slab H/W group, and informal (n=33) is too small.
  - The precedents' `hw_ratio` (library, mostly estimated widths) is 2-3× the official measured
    H/W. Scaling it makes a loose envelope (2.5-3.1 × W).
  - There are no upper-floor set-back data (one roof height per footprint), so stepped street
    walls are not modelled.
  - There is no terrain data.
- **Interface**
  - RFC-0019 needs sign-off. `previews` about doubles the building geometry in a variant.
  - The site service does not emit `park` context features yet (`pingala_site.localdata.FEATURE_KINDS`).
    Only the benchmark sites carry them, and context parks outside a live site are not seen.
  - `massing.height_field_type` is dead in typology mode, so it was added to `edits.NOT_WIRED`.
    It is still read by `blocks.typology: off`.
- **System**
  - Generation is about 2× slower: GS-01 12 ha takes about 4.2 s against 2.2 s in 0.7.0,
    because of three massings and amalgamation. The generator contract test's job wait went
    from 10 s to 30 s.
  - The previews can lose up to 3% of BUA on crowded row sites (above).
- **Architecture**
  - Plots are sized in stage 3 for the expected height before the volume is allocated in stage 4.
    For towers this is the main remaining limit ("plot size": Explore towers 42% of target).
    This needs a stage 3 ↔ 4 loop (plots sized for the allocated volume) or a tower-lot split or
    merge.
  - "Split into more buildings" is only indirect: the volume moves to other plots. There is no
    second plate on one lot.
- **Logical flow**
  - The climate gap-to-height between towers (0.5 × H) is now a preference, not a limit. Tower
    districts carry 2× the floor area with the 0.3 × H safety floor kept, but the tower-to-tower
    air share drops (Mumbai 0.98 → 0.28). The owner should decide whether k × H is a cap.
  - Character heights are suggestions. Medieval and New York designs rise above them (Mumbai
    medieval up to 14 floors in both modes) to hold the precedents' FSI. That is faithful to the
    FSI but not to the "medieval" silhouette. The W3 judge's height-distribution fidelity will
    see it.
- **UI**
  - The previews carry no open-space metric, so "open space %" does not change between them.
  - The selected option is faint in dark mode (axe passes).
  - The mock "Max footprint" plates overlap. This is mock geometry only.
  - With Undo live and "Breaks N rules" shown, Refine reaches 10 controls. This was already the
    case before this change and is not tested.
