# Urban OpenGen (Differential): assessment for Pingala

**Date:** 2026-09-18
**Source:** github.com/differential-studio/urban-opengen, the launch post, and the video transcript (`NoteGPT_Transcript_…txt` at the repo root)
**Status:** assessed 2026-09-18; baselines downloaded, safety-reviewed and evaluated 2026-09-21 (see the update section at the end). Internal use only.

## What it is

**Dataset.** 60 cities, 10 per continent, across 36 countries.
- Each city is a 10 km window cut into 25 × 25 tiles of 400 m, so 625 tiles per city and about 37,500 tiles in total.
- Every tile is rendered from OpenStreetMap as 4 channels: footprint, height, street and green. The v2 tiles are 128 px at 3.125 m per pixel.
- Simplifications:
  - Every street class is drawn 8 m wide.
  - Height comes from `height`, else `building:levels` × 3 m, else a 7 m default. Where OSM carries no heights, most buildings sit at 7 m.

**StyleGAN2-ADA generator.** It generates tiles "in the character of" one of the 60 cities, using a city label, and has latent directions fitted to FAR, coverage, green share and street share.

**Conditional diffusion inpainter.** 23.2M parameters, a U-Net working in pixel space.
- Input: a real site with an area masked out, plus 6 target numbers.
- Output: the masked area rebuilt, continuing the surrounding streets and blocks.
- Windows range from 300 to 800 m.

**Metrics** (`tile_metrics()`): coverage, street, green and open share; building count, mean footprint, heights and a FAR proxy; street length, intersections and density; block count and mean area; sun hours and sky view factor. Generated tiles are compared with real ones by 1-Wasserstein distance divided by the real standard deviation.

**Post-processing to geometry.** Outlines are snapped to the dominant street direction and heights are quantised in 6 m steps. The result can be exported to Rhino or QGIS.

**Limitations they state:**
- A typical building is 3–5 px wide, so neighbours merge and the fabric is coarse.
- There are about two thirds as many buildings as in reality, at 1.5× the footprint, and half as many blocks.
- The 7 m default applies wherever OSM has no heights.
- It is not a daylight tool.

**Runtime.** PyTorch on one consumer GPU (8 GB or more). This fits the RTX 5070.

## Licences (verified 2026-09-18)

| Artefact | Licence | Usable by Pingala (commercial SaaS)? |
|---|---|---|
| Code | Apache 2.0; NOTICE requires "Urban OpenGen by Differential" | **Yes**, with the NOTICE attribution |
| Datasets v1/v2 | ODbL 1.0, © OpenStreetMap contributors | **Yes**, same terms as our OSM data (attribution; share-alike only if we publicly distribute a derived database, and we don't) |
| Diffusion inpainter weights (`.pt`) | CC BY 4.0: "Commercial use is fine, credit is required" | **Yes**, crediting "Urban OpenGen inpainter, Differential (differential.studio), CC BY 4.0, github.com/differential-studio/urban-opengen" |
| GAN generator weights (`.pkl`) | NVIDIA Source Code License: non-commercial research and education only | **No.** Not in the product, and not in company R&D that feeds the product |

## Security note

The checkpoints are PyTorch pickles (`.pt` / `.pkl`), and loading a pickle can execute arbitrary code.
- If used, load only with `torch.load(..., weights_only=True)`.
- Convert to `safetensors` inside an isolated environment.
- Pin the checksums.

The downloads are on Google Drive with no sizes stated. Downloading needs the owner's explicit approval.

## How it fits Pingala (constitution check)

- **Own geometry kernel.** The inpainter produces raster sketches, not a design. It may propose a starting street and block pattern, which our kernel regularises and checks against DCPR. It never bypasses the code check (V) and never replaces the kernel (III).
- **VIII (AI).** A self-hosted model is allowed ("all other models stay self-hosted"). No client data leaves the machine.
- **IV (determinism).** Diffusion sampling must be reproducible per seed. Use deterministic CUDA settings, or store the sampled raster with the variant.
- **Provenance.** The model id and version go in the VersionStamp, and CC BY attribution appears in exports and About. This needs an RFC.

## Recommended integration, in order

1. **Collection plan (no download needed).** Queue the same 60 city centres through our own Data Hub. We get richer vector data: real street widths, official heights and validation. This replaces the 28 synthetic seed fabrics in the precedent library with real ones. Then compute their `tile_metrics` definitions on our tiles so our numbers are comparable with theirs.
2. **Morphology search (optional).** Encode our tiles in their 4-channel signed-distance-field convention and add "find fabric like this" to precedent search. It could use their ODbL dataset for breadth.
3. **Inpainter as a generation strategy (spike, then RFC).** This would be a "Continue the surroundings" option in the Options drawer:
   - Rasterise the site and its context in their convention.
   - Sample N candidates, conditioned on the brief's targets (FAR, green, street share).
   - Vectorise them with their snapping rules.
   - Feed the street and block pattern to the kernel as a seed layout.
   - Let the kernel apply DCPR and score as usual.

   Success criterion: context-fit scores (street continuity, grain) beat the NSGA-II options on at least 3 demo sites, with no loss of compliance.
4. **Do not use** the GAN weights.

## Update 2026-09-21: downloads, safety review, baseline spike

**Owner decisions (2026-09-18).** Use all Urban OpenGen assets as *internal* baselines and
references (including the GAN, non-commercial research); build our own model, Pingala Fabric, on
Data Hub data (plan: `docs/rfcs/0010-context-inpainting-strategy.md`). Nothing of theirs ships and
nothing is shown in the product; licences are recorded in `services/datahub/sources.yaml`.

**Downloaded** to `D:/pingala-data/external/urban-opengen/` (sizes checked first; 502 MB total,
2,531 files, sha256 of every file in `MANIFEST.sha256.json`): inpainter `latest.pt` (372 MB),
GAN `network-snapshot-003000.pkl` (113 MB), dataset v2 rasters for the 10 cities the Drive
folder holds so far (Abidjan..Berlin, 12 MB), dataset v1 tiles for 4 cities (5 MB). NVIDIA
stylegan3 cloned separately (commit c233a91) for the network class only.

**Pickle review** (`services/opengen/.../pickle_review.py`, opcode scan, nothing unpickled):
- `latest.pt`: only `collections.OrderedDict`, `torch.FloatStorage`, `torch._utils._rebuild_tensor_v2`;
  loads with `torch.load(weights_only=True)`.
- GAN `.pkl`: globals `torch_utils.persistence._reconstruct_persistent_obj`, `dnnlib.util.EasyDict`,
  `torch.storage._load_from_bytes`, tensor rebuilders, numpy scalar/dtype; no os/subprocess/network
  globals. Two embedded module sources (the code that normal unpickling `exec`-s) are
  byte-identical to NVIDIA's `training/networks_stylegan2.py` and `training/augment.py`, with no
  file, network, process or dynamic-code use. We still never executed them: a restricted
  unpickler rebuilt the tensors and the network came from the reviewed clone.
- Both converted to safetensors (checksums in `services/opengen/checksums.json`).

**Spike results**: RFC-0010 section 8 and `docs/research/opengen-spike/`. In short, the inpainter
continues the real street network far better than our kernel's options (76% vs 17% of edge stubs
on the Mumbai demo site) but under-predicts measured heights (7 m OSM defaults) and narrows wide
streets (8 m convention). Both gaps are what our richer data should close.
