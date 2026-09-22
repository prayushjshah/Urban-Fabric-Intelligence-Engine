# Next package: consolidated gap list (final for owner review, 2026-09-22)

This list is built from the "Gaps found" sections of each integration wave (plan: `docs/integration/data-driven-plan.md`, package model), the 500-scenario re-run (`docs/rnd/results-data-era.md`) and audit v2 (`docs/audit/decision-provenance-v2.md`). The per-wave detail is kept below the summary.

Categories: **data**, **interface** (schema / API contracts), **system behaviour**, **architecture**, **UI**, **logical flow across layers**. Each item gives why it matters and its evidence.

## Summary (deduplicated across waves)

### Data
1. **South Asian measured heights** (Mumbai heights 1% measured; no official source): Mumbai uses global height profiles, the surroundings tier falls back, `form.fsi` confidence ~0.5. *Owner resource.*
2. **Sale rates, population (GHSL / WorldPop), zoning / FAR maps, climate**: revenue and people briefs are "not considered"; people per floor area rests on 8 Ahmedabad CEPT cases. *Owner resources.*
3. **Feel-word → form corpus**: the lexicon's directions are typed (`signals.py:356-384`); only the numbers come from data. *Owner resource.*
4. **Measure what we already hold**: gap-to-height by climate from the 26,738 official heights (replaces `GAP_TO_HEIGHT`); library quantiles for precedent search targets and headline labels; block aspect; dead-end / connectivity from the OSM layers; street H/W for towers and slabs.
5. **Library quality**: 44 of 105 places without mapped pedestrian streets; stale analysis versions (barcelona-eixample, mumbai-fort, pune-kasba); library FSI tops out at 4.86; Mumbai junction density 2.5× the kernel's.
6. **New collection** (after approval): terrain (DEM), flood, tree canopy, parking supply and flat sizes (DCPR Table 21).

### Interface (schema / API; each needs an RFC)
1. Typed `Scores` fields for realism, fidelity, weights and positions (now untyped in `block_metrics.ranking`).
2. A typed ask list on the intent (the ranking re-derives asks from signals); `BriefSignals` minimum storeys and spacing asks.
3. Retire `height_field_type`; `Builder.build(mode=)` default (benchmarks still default to Comply; R&D fixed in W4).
4. The site service should emit surrounding parks; DCPR scheme FSI at the `baseline_fsi` seam (owner's engine).

### System behaviour
1. **FSI reached in Explore**: in the W4 run the top option is within 15% of the intent target on 24% of held-out scenarios, and within 15% of an explicit brief FSI ask on 9% (preset era: 37%). The binding caps are the 24 m party-wall cap (owner decision), the brief's own storey limit (a contradiction that is not reported as one) and the intent height. Plots are sized before floor area is shared; there is no second tower per lot; some perimeter-block and tower sites deliver under 0.4 FSI.
2. **Brief fidelity, like for like, fell 0.745 → 0.666** (density, trees, open space). **Rule reader**: English only, misses paraphrases; the dominant loss in the worst cases in both eras.
3. **Brief contradictions**: towers "residential" still gets civic floor area; pedestrian-only courtyards get 0 pedestrian streets in the as-briefed option; the median pedestrian share is 0 and car-free asks are met less often (0.55 → 0.50).
4. **Ranking**: little Pareto pressure with 7 objectives and 8 options; learned priors show no effect (+0.001, 51 better / 47 worse).
5. Explore drops the DCPR open-space minimum, so public open space can fall to 4–7%; the median open share of top options fell from 0.30 to 0.21.
6. Generation is ~3× slower (19.6 s vs 6.2 s per R&D scenario; three massings per design).
7. Sun, shadow and wind not modelled **and not flagged** (audit v2 #27).

### Architecture
1. One shared "places" module (site location and cue quantiles are duplicated in intent and generator; `CUE_QUANTILE` twice; floor height 3.2 m in four modules).
2. The code check needs a mode parameter instead of a second limits view and a re-run.
3. `gap.py` should reason from the variant's own report.
4. A guard test for typed constants in kernel, typology, generator and judge (today it covers intent parameters only).
5. R&D ranking reads `LIBRARY_DIR` while the judge reads the workspace library (W4 set both to the same copy).

### UI
1. Show `massing.fsi_basis` / `fsi_target` in "Why?"; make the FSI explanation one short line with details on demand.
2. "High-rise" chip on a 7.7-floor design (headline labels typed, and read from the intent's upper height).
3. Refine reaches 10 controls with Undo + "Breaks N rules"; "Explore mode" collides with "Explore cities"; the mode switch only on Describe.
4. Previews: open space % does not change; faint selection in dark mode; mock plate overlap. "Character" label now means brief fidelity.

### Logical flow across layers
1. ~~The 24 m party-wall cap and the 0.5 × H tower gap~~: decided 2026-09-22 (see "Owner decisions taken" below). Character height (suggestion) and Paris estimated heights are still open.
2. Optimiser genes ignore each parameter's measured IQR (already in `data_ref`); the daylight proxy and "light" objective ignore the measured H/W distributions.
3. Gap report lacks street-pattern, grain, courtyard and uses topics; chat-edit "limited by the rules" not checked end to end in Explore.
4. LLM and rule readers can land on different density tiers.

### Suggested priority order for the next package (data collection and features together)
1. **Owner inputs first**: integrate the DCPR engine at `baseline_fsi`; decide character height and Paris estimated heights (24 m cap, tower gap and RFC-0016/0018/0019 + constitution 2.2.0 decided 2026-09-22); add the Mumbai refuge-area rule (above 24 m) via the DCPR engine.
2. **FSI reach in Explore** (system behaviour 1 + logical flow 1): share floor area before sizing plots, allow a second tower per lot, then re-run the 500 scenarios.
3. **Measure what we hold** (data 4 + logical flow 2 + architecture 4): replace the seven typed constants with library measurements and add the constants guard test. No new collection needed.
4. **Brief reading** (system behaviour 2-3, interface 2): batch-evaluate the Gemini reader on the 500 briefs (paid tier), add the typed ask list, fix the car-free and residential-only contradictions.
5. **Collect South Asian heights and population** (data 1-2), with the owner's resources, then climate and the feel corpus (data 2-3).
6. **UI clarity pass** (UI 1-4) under the disclosure contract.
7. **Architecture clean-up** (architecture 1-3) alongside 3.
8. **New collection** (data 6: terrain, flood, canopy, parking) once approved; flag sun/wind now (system behaviour 7).

## Owner-provided inputs expected

- **Owner's DCPR engine repository** (FSI system, Reg. 33 schemes, fungible, TDR), to integrate directly. Until then the DCPR baseline is base Table 12 only, and is labelled so.
- **Data resources and methodology** for:
  - household and dwelling size;
  - sale rates and construction costs;
  - zoning/FAR maps;
  - a corpus linking "feel" words to form;
  - climate.

  See the chat of 2026-09-22 and `docs/roadmap/backlog.md`.

## From W3 (ranking + judge v2, `1d2b0cc`)

### Data

| Gap | Why it matters | Evidence |
|---|---|---|
| Mumbai junction density: 251–285 per km² in real places, about 100 in designs | Every option's walkability percentile is 0, so walkability cannot tell options apart on the demo site | W3 report |
| Mumbai median open share is 0.024, against the 25% DCPR recreational minimum | The open-space objective saturates and does nothing there | W3 report |
| Mumbai maximum heights are clustered and partly estimated | Height percentiles are coarse | W3 report |
| 44 of 105 library places have no mapped pedestrian streets | Car-free and pedestrian cues are weak | W3 report |
| Precedents with stale analysis versions (barcelona-eixample, mumbai-fort, pune-kasba) | Their FSI comes from an older analysis; the library needs re-indexing | W3 report |

### Interface

| Gap | Why it matters | Evidence |
|---|---|---|
| UPS `Scores` has no typed fields for realism, fidelity, weights or positions | These live untyped in `block_metrics.ranking`; they need an additive RFC | W3 report |
| BriefSignals has no minimum storeys | "20–30 storeys" becomes a maximum of 30 only | W3 report |
| No brief signal for spacing asks ("generous gaps") | The light-and-air weight can never come from the brief | W3 report |

### System behaviour

| Gap | Why it matters | Evidence |
|---|---|---|
| A pedestrian-only courtyard brief's as-briefed option has 0 pedestrian streets | The intent asks for a 0.25 pedestrian share; only some options reach 0.16 | W3 report |
| The towers "residential" brief still places 12–16% civic floor area | The design contradicts the brief | W3 report |
| Little Pareto pressure with 7 objectives and 8 options | Ranking may not separate options well (a risk; front sizes not measured) | W3 report |
| When the brief says nothing about density, yield weighs 0.10, so the medieval winner's FSI is 1.09 against a 1.44 option (data target 2.25) | Ranking should score closeness to the target FSI, not raw yield. This interacts with the density hierarchy (primary/secondary/tertiary target) | W3 report |

### Architecture

| Gap | Why it matters | Evidence |
|---|---|---|
| The generator re-implements site location and cue quantiles copied from `pingala_intent/estimate.py:80-106` | These should live in one shared "places" module | W3 report |
| R&D ranking uses the settings' `LIBRARY_DIR`, while the judge uses the workspace library | The two can differ | W3 report |

### Logical flow

| Gap | Why it matters | Evidence |
|---|---|---|
| The ranking re-derives brief asks from `brief_reading.signals` | The builder and the ranking can drift apart; the intent should carry a typed ask list | W3 report |
| The brief-gap report (`gap.py:30`) has no street-pattern, grain, courtyard or uses topics | The judge maps them to "typology", so a courtyard or grain shortfall can count as "explained" by an unrelated reason | W3 report |

### UI

| Gap | Why it matters | Evidence |
|---|---|---|
| The "Character" option-card label now means brief fidelity | The label no longer matches what it shows | W3 report |
| Option cards don't say why an option ranks where it does | Users can't see the weights or their sources (possibly fine under progressive disclosure) | W3 report |

## From the density-hierarchy / modes wave (`c044622`, RFC-0018, constitution 2.2.0)

### Data

| Gap | Why it matters | Evidence |
|---|---|---|
| No sale rates (the IGR stage is empty) | Revenue briefs can't become floor area; they are shown as "not considered: no data" | density README |
| No population layers (GHSL / WorldPop: 0 items) | People per floor area comes from 8 Ahmedabad CEPT cases only (homes n=7, persons n=8) | density README |
| Mumbai surrounding heights are 1% measured | The surroundings tier falls back to library heights | density README |
| The library's maximum FSI is 4.86 (Hudson Yards) | No data supports very dense (FSI ~7) tower briefs | density README |
| `form.fsi` confidence is about 0.5 on most South Asian places | The heights behind these FSI values are modelled, not measured | density README |

### Interface

| Gap | Why it matters | Evidence |
|---|---|---|
| DCPR baseline is base Table 12 only | Scheme FSI waits for the owner's DCPR engine at the `baseline_fsi` seam (`libs/codepacks/.../baseline.py`) | RFC-0018 |
| The "street width" feel dimension is read but not applied | It is recorded as a `no_data` step | density README |
| `Builder.build(mode=)` defaults to Comply | R&D and benchmark callers differ from the API path, which defaults to Explore | density report |

### System behaviour

| Gap | Why it matters | Evidence |
|---|---|---|
| Explore reaches only 26–58% of the FSI target on the Mumbai demo site | Kernel typology character-height caps and the code-gated FSI moves (courtyard rings, amalgamation, podiums run only with a code pack) hold it back; this is addressed by the volume-conservation wave | density README table |
| Explore drops the DCPR open-space minimum, so public open space falls to 4–7% on some briefs | The data targets for open space are low | density README |

### Architecture

| Gap | Why it matters | Evidence |
|---|---|---|
| The kernel builds a second limits view and re-runs the code check for the baseline | This is a double evaluation; the code check needs a proper mode parameter | density report |
| `gap.py` reasons from the site's hard constraints, not the variant's own report | It can disagree with the mode the design was built in | density report |

### Logical flow

| Gap | Why it matters | Evidence |
|---|---|---|
| The feel lexicon's directions are hand-set; an LLM reading can differ from the rules fallback | Different readers can land on different tiers | density report |
| The chat-edit "limited by the building rules" flag has not been checked end to end in Explore | Users may see a stale limit | density report |

### UI

| Gap | Why it matters | Evidence |
|---|---|---|
| The web does not render `massing.fsi_basis`/`fsi_target` provenance; "Why?" covers buildings only | The target hierarchy is invisible to users | `WhyDrawer.tsx` |
| "Explore mode" collides with the existing "Explore cities" route | The same word means two different things | density report |
| The mode switch lives only on Describe | Users can't switch mode from later steps | density report |

## From the volume / height policy / previews wave (`0b596e7`, kernel 0.8.0, RFC-0019)

Result: in Explore, the share of the FSI target reached rose from 25–89% to 42–100% across the 8 test briefs. Floor area lost to spacing is now 0 on every run (Amsterdam previously lost 17–23k m² per run).

### Owner decisions taken (2026-09-22)

| Decision | Applied |
|---|---|
| The 24 m party-wall cap was an unfounded assumption: there is no such general regulation | Removed from the kernel. Party walls are allowed at any height, and the "party_wall" height cap is gone |
| Mumbai fire provision: above 24 m a refuge area every 15 m, totalling 4% of the built-up area | Recorded for the DCPR code pack (the owner's DCPR engine), not modelled by Pingala's own rules. Until then it is not considered |
| Tower gap: keep the ratio (0.3 × H floor, 0.5 × H preferred), and two buildings taller than 24 m stand at least 12 m apart | Kernel spacing floor: max(12 m, 0.3 × H) above 24 m |
| RFC-0016, RFC-0018, RFC-0019 and constitution 2.2.0 | Accepted |

### Owner decisions pending

| Decision | Current behaviour | Evidence |
|---|---|---|
| Should character height be a suggestion or a cap? | A suggestion. Buildings rise only to reach the FSI target; Mumbai medieval reaches 14 floors (faithful to the FSI, less so to the medieval look) | volume-height README |
| Should official estimated heights (Paris IGN) count? | Measured heights only, so Paris drops out of most groups | volume-height README |

### Data

| Gap | Why it matters | Evidence |
|---|---|---|
| No measured place steps down toward water or parks; the water data is Amsterdam only (6 places, 1.11×) | Your riverfront step-up is not backed by data yet; parks across all places disagree (1.05×) | height_context.json |
| No measured building heights in South Asia; none officially for Singapore | Mumbai uses global height profiles | volume-height README |
| No measured street height/width for towers or slabs | Towers get no street daylight envelope | volume-height README |
| The precedents' height/width ratios are 2–3× the measured ones | The envelope is loose (2.5–3.1) | volume-height README |
| Upper-floor setbacks can't be measured (one roof height per building) | NYC-style stepped setbacks can't be learned | volume-height README |
| No terrain data | Terrain is "not considered: no terrain data" | plan NO DATA table |

### Interface

| Gap | Why it matters | Evidence |
|---|---|---|
| The site service doesn't emit park features from the surroundings | Live sites only see parks inside the site | volume-height README |
| `height_field_type` is dead in the default mode | Removed from chat edits; the parameter should be retired via RFC | volume-height README |

### System behaviour

| Gap | Why it matters | Evidence |
|---|---|---|
| Generation is about 2× slower (12 ha takes 4.2 s instead of 2.2 s), because each design is massed three times | The generator contract wait was raised from 10 s to 30 s | volume-height README |
| Every demo brief's FSI target is beyond its caps, so the three previews nearly coincide ("Same in all three") | The previews differ only when the target is within reach | volume-height README |

### Architecture

| Gap | Why it matters | Evidence |
|---|---|---|
| Plots are sized before the floor area is shared out | This is the main limit on tower FSI (towers reach 42% of target in Explore) | volume-height README |
| No "second tower on one lot" split | Floor area only moves to other plots | volume-height README |

### UI

| Gap | Why it matters | Evidence |
|---|---|---|
| Open space % doesn't change between previews | The previews compare only part of the picture | volume-height README |
| The selected preview option is faint in dark mode | Hard to see | volume-height README |
| Mock max-footprint plates overlap | Visual artefact | volume-height README |
| Undo plus "Breaks N rules" reaches 10 controls in Refine | Over the 9-control limit (this predates the wave) | ui-disclosure contract |

## From W4 (500 scenarios, audit v2, end-to-end)

### Live end-to-end (2026-09-22, after both waves merged at `144a635`)

The live Playwright suite (`playwright.live.config.ts`) passes 2/2: brief → site → review → generate → refine → export GeoJSON, and 10 options compared with one used.

The Refine screen shows:
- the Explore mode badge;
- the baseline "DCPR 2034: Beyond it on 4 rules";
- the three-preview control with the note "Same in all three: every plot is at its height cap";
- a "Why?" text that names the binding caps.

| Gap | Category | Why it matters | Evidence |
|---|---|---|---|
| The medieval brief reaches FSI 1.26 of 2.15, because the 24 m party-wall cap binds on 171 plots | Logical flow / owner decision | 24 m is a fire-separation assumption (the high-rise threshold), not a measured value. It drives most of the medieval shortfall | live Refine, "Why?" text |
| The summary chip says "High-rise" for a design averaging 7.7 floors | UI | The label contradicts the form | live Refine |
| The FSI explanation is one long paragraph | UI (Principle I) | It should be a short line with details on demand | live Refine |
| The 3D view stayed blank on opening an existing project until the first interaction | UI (to confirm) | No console errors; the WebGL context was valid | live Refine |

### 500 scenarios on the data-driven engine (`docs/rnd/results-data-era.md`)

The run covered 900/900 runs in Explore, with no native crashes. Two GEOS failures were fixed in the kernel and rerun once. Figures are for the held-out 100, paired against the preset-era baseline (archived, unchanged). "Like for like" means the same ask formulas were applied to both eras' delivered measures.

| Gap | Category | Why it matters | Evidence |
|---|---|---|---|
| Brief fidelity fell from 0.745 to 0.666 (like for like). Density fell from 0.65 to 0.52, trees from 0.79 to 0.49, open space from 0.90 to 0.75 | System behaviour | The data-driven engine is more honest but less faithful to the brief | results table |
| A top option lands within 15% of a brief's explicit FSI ask in 37% of scenarios before and 9% after (18% with priors). Median delivered / asked: 0.52 | System behaviour / logical flow | The target is right (primary tier = the ask), but the kernel cannot place it | `fsi_vs_brief_ask` |
| Binding caps over the top options' plots: 24 m party wall 1,764; the brief's storey limit 1,487; intent height 824; plates that shrink with height 340; street envelope 261; plot size 205 | Logical flow / owner decision | The party-wall cap and storey/FSI contradictions (not reported as contradictions) drive the shortfall | `plots_at_cap_top` |
| Pathological sites deliver under 0.4 FSI: perimeter block FSI 3.3 → 0.31 and → 0.09 (Zurich); towers 3.8 → 0.39 | System behaviour | Perimeter-block and tower plotting fails on some real sites | S0123, S0434, report worst cases |
| Data-derived green and tree targets sit below what a "green" brief expects | Data | Either the targets or the reading of the asks needs a corpus | trees and open-space asks |
| Median pedestrian share is 0 in both eras | System behaviour / data | Car-free asks stay weak (cars 0.55 → 0.50) | like-for-like cars |
| Learned priors: +0.001 (51 better / 47 worse), no effect | System behaviour | Design memory is not yet useful; it stays off | priors table |
| 19.6 s per scenario (6.2 s before) | System behaviour | Batch and interactive cost ×3 | run accounting |
| Realism (nearest neighbour) rose from 0.46 to 0.50; 0 spacing violations over 792 options; street continuity rose from 0.33 to 0.84 | (gains) | What the integration bought | results table |
| The baseline recorded no spacing, FSI target or provenance | Interface (R&D records) | Those rows have no "before"; they are now recorded | `facts`, `fsi_target`, `provenance` |
| The R&D pipeline was not calling the data-driven builder (no store, brief text, site; Comply) | Logical flow | Fixed in W4. The same risk exists for other internal callers (benchmarks default to Comply) | `pipeline.py` fix |

### Audit v2 (`docs/audit/decision-provenance-v2.md`)

Of the 28 decisions: DATA 21, BRIEF 1, CODE 2, SAFETY-FLOOR 1, NO-DATA 3, **HARD-CODED 0** (v1: 16 hard-coded). The W4 "done when" is met at row level but **not at constant level**:

| Gap | Category | Why it matters | Evidence |
|---|---|---|---|
| 7 typed constants remain where data exists: gap-to-height k (`typology.py:174-182`, mislabelled as data in "Why?"), precedent search targets (`precedents.py:161-212`), headline labels (`builder.py:855-860`), optimiser gene ranges (`optimiser.py:104-175`), daylight proxy (`evaluate.py:462-463`), grid aspect 1.3 (`s1_network.py:93`), height-noise damping 0.35 (`s4_massing.py:1876`) | Data / logical flow | These violate "no typed numbers where data exists" | audit §5 |
| Sun, shadow and wind are not modelled and not flagged; the stepback rule has no provenance and no effect; attractor sigma, tree spacing ladder, kerb bay and 4.5 m threshold carry no note | UI / logical flow | "Where data does not exist, say so" | audit §6 |
| The provenance guard covers intent parameters only | Architecture | Kernel, typology, generator and judge constants are unguarded | `test_data_driven.py:166-181` |
| The 24 m party-wall cap and the 0.25H / 0.3H spacing floors are SAFETY-FLOOR assumptions, stated when binding | Owner decision | They drive the medieval and FSI 3.5 shortfalls | audit §5 |
| Floor height 3.2 m is typed in four modules and baked into the typology profiles; `CUE_QUANTILE` appears twice | Architecture | Drift risk | audit §6 |
