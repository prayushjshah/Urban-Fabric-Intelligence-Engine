# pingala-opengen (internal)

Isolated runtime for generative urban fabric research:

- the **Urban OpenGen baselines** (diffusion inpainter, StyleGAN2-ADA generator), used only to
  measure what our own model must beat;
- **Pingala Fabric**, our own conditional diffusion model trained on Data Hub tiles
  (plan: `docs/rfcs/0010-context-inpainting-strategy.md`).

Nothing here is wired into the product, the gateway or the UI. No attribution or data-source
labels are shown to users; licences are recorded internally in `services/datahub/sources.yaml`
and `docs/data-sources.md`, code provenance in `NOTICE`.

## Isolation

- Its own `pyproject.toml` / `uv.lock`; **not** a member of the root uv workspace (torch is large).
- Venv outside the repo: `D:/pingala-data/opengen-venv` (Python 3.12, torch 2.11.0+cu128 for the
  RTX 5070, sm_120).
- Every entry point calls `isolation.scrub_environment()` first: all variables except an
  allow-list (system paths, CUDA, `OPENGEN_*`) are removed, so no `.env` secret is ever visible.
- The HTTP service binds 127.0.0.1 only (`check_bind_host` refuses anything else).
- Weights, datasets and caches live on D:, never in git. Checksums: `checksums.json`.

```bash
cd services/opengen
UV_PROJECT_ENVIRONMENT=D:/pingala-data/opengen-venv uv sync --all-extras
D:/pingala-data/opengen-venv/Scripts/python.exe -m pytest -q        # 16 tests, GPU ones marked
```

## Checkpoint safety (done once; repeat for any new checkpoint)

1. `python -m pingala_opengen.pickle_review <file> --json ... --dump-src ...` walks the opcode
   stream only (no unpickling): lists every imported global, extracts embedded source, scans it for
   file/network/process/dynamic-code use, recurses into nested pickles.
2. `python -m pingala_opengen.convert inpainter <latest.pt> <out>`: `torch.load(weights_only=True)`
   only, no fallback.
3. `python -m pingala_opengen.convert gan <pkl> <stylegan3_clone> <out>`: restricted unpickler that
   resolves 9 allow-listed globals; the persistent-class hook returns metadata instead of `exec`-ing
   the embedded source; the network is rebuilt from the reviewed clone (source verified identical),
   `dnnlib` is stubbed so NVIDIA's download/cache utilities are never imported, native CUDA plugins
   are never built.
4. The runtime loads only the safetensors, and checks their sha256 against the config.

## Service

```bash
set OPENGEN_WEIGHTS_DIR=D:/pingala-data/external/urban-opengen/weights/converted
set OPENGEN_ASSETS_DIR=D:/pingala-data/external/urban-opengen/assets
set OPENGEN_STYLEGAN3_DIR=D:/pingala-data/external/stylegan3
set OPENGEN_DATAHUB_DB=D:/pingala-data/external/opengen-work/datahub-copy.db   # a COPY
D:/pingala-data/opengen-venv/Scripts/python.exe -m pingala_opengen.app          # 127.0.0.1:8765
```

| Route | Body | Returns |
|---|---|---|
| `POST /inpaint` | `window {centre [lon,lat], size_m 300..800}`, `context {source datahub\|layers\|raster, street_mode measured\|opengen}`, `mask` (GeoJSON polygon, lon/lat), `targets {far, coverage, green_share, street_share, height_m, grain_m}`, `n`, `seed`, `steps`, `cfg`, `precision` | `n` candidates: 4-channel raster (base64 uint8), `achieved`, `tile_metrics`, `region_metrics`, `street_continuity`, `raster_sha256`, PNG; context truth and 60 m ring metrics; georef; provenance (model id, weights sha256, seed, sampler) |
| `POST /generate` | `city_label` (one of 60), `n`, `seed`, `direction_offsets {far, coverage, green, street, height}`, `psi` | INTERNAL GAN baseline: 400 m tiles + `tile_metrics` + provenance |
| `POST /vectorise` | `raster` (bytes or cache layout), `size_m`, optional `centre` (adds georef), `region` + `only fit\|real`, `lonlat` | GeoJSON: street centrelines with `width_m`, blocks, buildings with `height_m`, `height_q6_m` (6 m bands), `floors`, greens; local metres (x east, y north, origin at the window centre) or lon/lat |

Errors are UPS `Problem` bodies (`application/problem+json`).

## Determinism

- Candidate `k` of seed `s` uses its own generator `s*1000+k`: independent of `n`.
- cuDNN autotuning off, TF32 off; inference in bf16 autocast. Measured: bitwise-identical rasters
  across repeated runs and separate processes on this machine (test
  `test_inpainter_replay_is_bitwise_identical`). With autotuning **on**, outputs change between
  processes, so it stays off.
- Residual risk: a different GPU, driver, CUDA or torch build can pick other kernels. The sampled
  raster (and its sha256) is therefore the replay of record; store it with the variant.
- Training (`fabric/train.py`) runs with `torch.use_deterministic_algorithms(True)`.

## Data

- Rasteriser (`rasterise.py`, `layers.py`): Data Hub layers (a read-only COPY of `datahub.db`)
  → Urban OpenGen's 4-channel SDF encoding at 3.125 m/px, windows 300–800 m, their height LUT.
  Official measured footprints/heights win over OSM, then Overture; streets keep their Data Hub
  width (`street_mode="opengen"` reproduces their 8 m convention).
- Dataset v2 metrics index (`benchmark.py`): `D:/pingala-data/external/urban-opengen/index/v2_tile_metrics.{parquet,csv}`,
  6,250 tiles of the 10 cities published so far.
- Pingala Fabric cache (`fabric/dataset.py`): `D:/pingala-data/fabric/cache_v0`, 86 areas, 36 styles,
  city-level splits (67 train / 8 val / 8 test / 3 eval hold-out).

## Spikes

`spike/kernel_options.py` (root workspace env: our kernel's 10 options for the Mumbai demo site),
`spike/evaluate_inpainter.py`, `spike/evaluate_gan.py`. Results and contact sheets:
`docs/research/opengen-spike/`.
