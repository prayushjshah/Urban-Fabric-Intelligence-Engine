# RFC 0010: Pingala Fabric, our own generative fabric model ("Continue the surroundings")

| Field | Value |
|---|---|
| Status | Draft |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-21 |
| Target UPS version | 1.4.0 (MINOR, additive; only when step 5 is implemented) |
| Implementation PR | Research code: `services/opengen/` (isolated, not wired into the product) |

## 1. Motivation

Designers ask for options that *continue the real surroundings*: streets that carry on from the
stubs at the site edge, block grain and heights that match the neighbours. Our kernel (NSGA-II
options over intent parameters) produces compliant options, but it does not read the context
fabric. The spike (section 8) shows this clearly on the Mumbai demo site: the kernel's 10 options
continue 17% of the street stubs at the site edge and sit 0.96 corpus SDs from the surrounding
fabric; a diffusion inpainter continues 76% and sits 0.35 SDs away.

Urban OpenGen (Differential) showed the approach works with open data. The owner decided
(2026-09-18) that Pingala trains **its own model, "Pingala Fabric"**, on Data Hub data, which is
richer than OSM rasters: real street widths, official measured heights, and (soon) validator
corrections. Their inpainter and GAN are **internal baselines only**: we measure what we must
beat, and we reuse their Apache-2.0 code design, never NVIDIA's code. Nothing of theirs ships.

Principles: the model only **proposes** a street and block pattern (III, own kernel); the kernel
builds, regularises and DCPR-checks every design (V, hard constraints win); outputs are
reproducible per seed (IV); the model is self-hosted and no data leaves the machine (VIII).

## 2. What we learned from Urban OpenGen (deconstruction)

| Part | Their choice | Keep / change for Pingala Fabric |
|---|---|---|
| Encoding | 4 channels at 3.125 m/px: signed distance fields for footprint, street, green (truncated at 8 working px, positive inside) + rank-normalised height byte filled outside footprints | **Keep** (our rasteriser `services/opengen/.../rasterise.py` writes it). Build the height LUT from *our* corpus. Consider a 5th channel later (street class / width) |
| Scale | one model for 300–800 m windows; log2(scale) as a condition | **Keep** |
| Architecture | 23.2M-param UNet (base 64, mults 1-2-3-4, attention at 32 and 16 px), AdaGN, v-prediction, cosine schedule, min-SNR-5, DDIM + RePaint replacement, CFG 2 | **Keep as v0** (same size so the comparison is fair); add a style token |
| Conditioning | 6 hole metrics (coverage, green, street, mean height, FAR with 3 m floors, grain 4A/P), each with a given flag; 30% per-metric dropout, 15% all | **Keep**; brief targets map directly (FAR/FSI, green share, street share, height) |
| Masks | 7 kinds; quarter-shaped masks (flood fill over "not street") are the plurality | **Keep**; add "site polygon from a real SiteContext" as an 8th kind |
| "In the style of city X" | StyleGAN2-ADA with 60 one-hot city labels; latent directions fitted to FAR/coverage/green/street (R² 0.49–0.79) | **Replace** with a style token in the diffusion model (section 5) plus metric targets; no GAN, no NVIDIA code |
| Vectorisation | fitted building outlines along their own axis, snapped to the tile axis (5°), street runs snapped (8°), widths from the SDF, height splits at 6 m | **Keep** (vendored, Apache 2.0) for the seed layout; the kernel re-derives the final geometry |
| Evaluation | per-metric 1-Wasserstein / real SD; "condition delivered" probe; held-out-city validation loss with frozen noise | **Keep all three**, add street continuity and kernel-side scores |

## 3. Dataset

**Source.** Data Hub areas (`areas` with all cells collected). Each area is rendered at 3.125 m/px
into the cache layout (`fabric/dataset.py`); crops are drawn at train time, so there are no fixed
tiles.

- Buildings: official measured footprints and heights win (NYC OTI, 3DBAG, Berlin LoD2, IGN BD
  TOPO), then OSM, then Overture; heights never default to a flat 7 m (Data Hub estimates are
  levels × 3 m, class defaults, tile medians, all flagged).
- Streets: Data Hub `width_m` (measured where tagged, class estimate otherwise), driveable classes.
- Green: parks, gardens, grass, forest, cemeteries, pitches (their tag set, for comparability).
- **Validated data:** `validation_actions` is empty today. When area versions are merged, the
  builder reads `library_versions` (validated) instead of provisional items, and each training
  area records its version id; validator-corrected areas get 2× sampling weight.
- Quality filters: drop areas with < 200 buildings or < 5% content; flag areas whose building
  heights are > 80% class-default estimates (train on them, but exclude from height metrics).

**Current corpus (v0, built 2026-09-18):** 86 areas (≈ 1.05 × 1.1 km each, 168–344 px), 36 city
styles, 143,788 buildings of which 24,994 have official measured heights, 17,222 street segments
(333 with measured width). Cache on `D:/pingala-data/fabric/cache_v0` (≈ 40 MB).

**How much we need.** Their inpainter saw 60 cities × 10 km (≈ 6,000 km², 30,957 non-empty
400 m tiles). Our areas are ≈ 1.1 km² each. Targets:

| Milestone | Areas | km² | Purpose |
|---|---|---|---|
| v0 (now) | 86 | ≈ 95 | pipeline + smoke training only |
| v1 | ≥ 600 | ≈ 650 | first comparable run; the queued 60-city OpenGen set (2 areas each) + 120 extra cities + India priority (Mumbai wards, Pune, Ahmedabad, Delhi) |
| v2 | ≥ 3,000 | ≈ 3,300 | production candidate; ≥ 25% of areas with official heights; ≥ 20% India |

Crops per epoch are unlimited (random position, scale 0.75–2.0, dihedral flips), so area count
matters for diversity, not sample count. Diffusion inpainters overfit by memorising layouts,
so held-out-city validation loss decides when more data is needed.

**Splits.** City-level (a city is in exactly one split; salted hash): ≈ 80 / 10 / 10 train / val /
test, plus an **eval** hold-out that is never trained on: the Mumbai demo site surroundings,
Amsterdam Jordaan and NYC Greenwich Village (v0: 67 / 8 / 8 / 3 areas).

## 4. Architecture and budget

- v0 "base": the inpainter UNet (vendored, Apache 2.0) + a style embedding → **23.2M params**
  (`fabric/model.py`). Input 9 channels (noisy fields, context with the hole zeroed, mask);
  embedding = timestep + scale + metric MLP (12-dim) + style.
- v1 "large" (only if v0 underfits on ≥ 600 areas): base 96 → ≈ 52M params.
- Training on the RTX 5070 (12 GB): measured 0.28 s/step at batch 16, 128 px, bf16, strict
  deterministic algorithms, 8.0 GB peak (probe run, 2026-09-21). 100k steps ≈ 8 h; batch 32 needs
  gradient checkpointing (≈ +30% time). Plan: 100k steps × batch 16 for v1 (≈ 8–10 h overnight),
  EMA 0.9995, AdamW 2e-4, 1k warm-up, checkpoints every 10k to D:, resumable.
- Because the development machine currently has hardware instability, long runs wait until it is
  stable or move to a rented GPU with the same container image (data stays ours; no managed
  training service).
- Inference: 50 DDIM steps with CFG 2 = 100 UNet evaluations ≈ **1 s per candidate** in bf16
  (measured for the baseline); 8 candidates per request ≈ 8 s.

## 5. Conditioning

1. **Surrounding context**: the site mask is the hole; the window (300–800 m, chosen so the site
   keeps ≥ 6 working px of context on every side) is the real Data Hub fabric around it.
2. **Brief targets**: FAR (from the intent's target FSI), coverage (target ground coverage),
   green share (open-space share), street share, mean height; withheld ones are inferred from the
   context. Hard limits are *not* conditions: the kernel enforces them (section 7).
3. **Style ("in the style of <city>")**: a learned style embedding (city now; later typology
   clusters from the precedent library, e.g. "pol", "Haussmann block", "Eixample"), withheld 15%
   of the time so "no style" means "continue the context". Two uses:
   - *Continue with a style*: hole + context + style → surroundings-aware fill with that grain;
   - *Generate in a style*: the whole window masked → a fresh tile of that fabric (what the GAN
     did with city labels).
4. **Latent-direction equivalent**: the GAN needed post-hoc directions (R² 0.49–0.79; the
   measured slope for "far" was 3.0 FAR per unit, but "green" moved only 1.2 points per unit).
   Pingala Fabric gets the same sliders directly from the metric condition with CFG, plus
   optional gradient guidance on differentiable metrics (`soft_hole_metrics` in the vendored
   code) when a target must be met more tightly.

## 6. Evaluation (gate before any product use)

On the val/test/eval splits, 8 samples per site, fixed seeds:

| Measure | Definition | Pass for v1 |
|---|---|---|
| Distribution distance | per-metric W1 / real SD on `tile_metrics` of generated vs real tiles | mean ≤ baseline inpainter's on the same sites |
| Context fit | mean |candidate − 60 m ring| / corpus SD over the six metrics | ≤ baseline (spike: 0.13–0.79) |
| Street continuity | share of context street stubs that continue ≥ 6 px into the site | ≥ 0.9 on grid fabrics, ≥ baseline elsewhere |
| Condition delivered | fills asked ±1.5 SD from the same noise: achieved gap / asked gap | ≥ 0.5 for FAR, coverage, green, street |
| Held-out val loss | frozen crops, masks, timesteps, noise | must not rise while train loss falls |
| Kernel outcome | after section 7: DCPR compliance, and our scores (character, walkability) | 100% compliance; character/walkability ≥ NSGA-II options on ≥ 3 demo sites |

The baseline numbers (section 8) are recomputed on the same splits with the same code
(`services/opengen/spike/`).

## 7. How it plugs into the kernel (never bypassing DCPR)

"Continue the surroundings" becomes one more **option strategy** in the Options drawer (one
click from the default view, Principle I); it appears only when the Data Hub has the context.

1. Generator job builds the window from the SiteContext and Data Hub (local data versions pinned),
   calls the model service (127.0.0.1, same machine) for N candidates.
2. `POST /vectorise` → GeoJSON seed layout in the site's projected CRS: street centrelines with
   widths, blocks, building footprints with 6 m-banded heights.
3. **Kernel hooks needed** (libs/kernel, separate PR):
   - `KernelOptions.seed_layout` (network edges + blocks) consumed by `s1_network` instead of its
     own grid: edges are snapped to the site boundary and adjacent roads, merged within 8 m,
     widths mapped to our road classes (DCPR road-width table), dead ends < 20 m dropped;
   - `s3_parcels` subdivides the seed blocks with its usual rules; seed building footprints are
     *hints* for `s4_massing` (orientation, grain), never final geometry;
   - heights and coverage come from the intent and DCPR (FSI, setbacks, height limits), the seed
     heights only inform the mix.
4. The kernel applies DCPR and scores as for every option. A candidate whose regularised
   network cannot meet road-width, access or open-space rules is dropped with a reason, never
   shown as valid (V). Hard limits are never decided by the model.
5. Schema (additive, UPS 1.4.0): `DesignVariant.option.method = "fabric-inpaint"` and a
   `VersionStamp.generative_model` object `{model_id, weights_sha256, seed, sampler, raster_sha256}`
   (`raster_sha256` = the stored sampled raster, the replay of record). The raster itself is
   stored with the variant in object storage.

## 8. Baseline spike results (2026-09-18/21, RTX 5070)

Urban OpenGen inpainter, step 46000, bf16, 50 DDIM steps, CFG 2, 8 samples per row
(`docs/research/opengen-spike/`). "Fit" = mean |metric − ring| / corpus SD.

| Site (window) | | coverage | street | FAR | mean h (m) | continuity | fit vs ring |
|---|---|---|---|---|---|---|---|
| Mumbai demo (800 m) | real fabric in the hole | 0.36 | 0.22 | 1.25 | 10.6 | 0.33 | — |
| | 60 m ring | 0.51 | 0.14 | 1.66 | 9.8 | | |
| | inpaint, targets withheld | 0.41 | 0.15 | 1.04 | 7.6 | **0.76** | **0.35** |
| | inpaint, FAR = kernel mean 1.34 | 0.43 | 0.15 | 1.11 | 7.7 | 0.75 | 0.32 |
| | our kernel, 10 options (all DCPR-compliant) | 0.27 | 0.27 | 1.74 | 19.7 | 0.17 | 0.96 |
| Amsterdam Jordaan (600 m) | truth / inpaint withheld / targets | 0.57 / 0.55 / 0.59 | 0.24 / 0.24 / 0.25 | 2.47 / 2.18 / 2.43 | 13.1 / 11.9 / 12.3 | 1.0 / 0.93 / 0.95 | — / 0.14 / 0.13 |
| NYC Greenwich Village (600 m) | truth / inpaint withheld / targets | 0.47 / 0.54 / 0.56 | 0.34 / 0.26 / 0.30 | 3.05 / 2.87 / 3.32 | 19.4 / 15.9 / 17.7 | 1.0 / 1.0 / 1.0 | — / 0.79 / 0.63 |

- Time: 0.93–0.98 s per candidate (bf16); fp32 is ≈ 10× slower on this GPU.
- The baseline under-predicts heights on our measured-height areas (Mumbai 7.6 vs 10.6 m, NYC 15.9
  vs 19.4 m): it learned OSM's 7 m defaults. This is exactly where our data should win.
- It narrows wide real streets (NYC street share 0.26 vs 0.34): trained on 8 m streets everywhere.
- The kernel's options are compliant but ignore the context (continuity 0.17): the case for the
  strategy.

GAN baseline (StyleGAN2-ADA snapshot 3000, 64 samples per city, psi 1.0), vs that city's real v1
tiles: mean W1/SD 0.42 Barcelona, 0.32 Berlin, 0.31 Addis Ababa, 0.21 Beijing (Beijing's v1
tiles are mostly empty); 13 ms per tile. Direction sweep (Barcelona, α −1..+1): FAR 0.04 → 6.1,
coverage 4.7 → 58%, street 0.04 → 42%, green 1.0 → 3.4% (weak, as their fit R² 0.58 says).

Pingala Fabric smoke train (tiny preset, 1.7M params, 300 steps, batch 8, 22 s on the GPU):
train loss 0.26 → 0.07, held-out val loss 0.190 → 0.167; checkpoint sha256 `d85e8003…`. It
proves the pipeline only.

## 9. Failure modes and mitigations

| Failure | Mitigation |
|---|---|
| Coarse fabric: 3.125 m px, buildings 3–5 px, neighbours merge | seed layout uses streets and blocks only; kernel re-parcels and re-masses; 300 m windows for small sites |
| Merged buildings / about ⅔ of the real building count, 1.5× footprint (their stated bias) | grain condition (`bsize_m`); evaluate building count vs ring; kernel owns footprints |
| 7 m default heights in OSM-trained models | our corpus: measured or flagged estimates; exclude default-height areas from height metrics |
| Hallucinated street through a plot / not meeting the adjacent road | kernel snapping + road-width rules; drop candidate with a reason |
| Target not met (e.g. FAR) | report achieved vs asked in the option's "Why?"; the kernel sets final FSI anyway |
| GPU nondeterminism across machines | store the sampled raster + sha256; replays use it |
| Data drift (new cities) | city-level held-out validation; retrain milestones v1/v2 |

## 10. Provenance, licences, attribution

- VersionStamp (section 7.5): model id (e.g. `pingala-fabric-v1-base`), weights sha256, seed,
  sampler settings, raster sha256; the training dataset manifest sha256 is in the model config.
- Pingala Fabric is trained from scratch on Data Hub data; each training area's sources and
  licences are in the Data Hub register (OSM ODbL, 3DBAG CC BY, NYC Open Data, Berlin dl-de/zero,
  IGN Etalab 2.0, Overture). Weights are not a database; OSM credit stays in exports as today.
- Urban OpenGen code: Apache 2.0, adapted files listed in `services/opengen/NOTICE`.
- Their weights and datasets: internal baselines only, licences recorded in
  `services/datahub/sources.yaml`; nothing of theirs ships, so no product attribution is needed.

## 11. Plan

1. Collect v1 corpus (≥ 600 areas; queue exists) and merge validated area versions.
2. Train v1 base (100k × 16) when the machine is stable; evaluate against the baseline (section 6).
3. If the gate passes: kernel hooks (7.3), schema RFC-0010 phase 2 (UPS 1.4.0), Options-drawer
   strategy behind a feature flag.
4. Style tokens → typology clusters from the precedent library.
