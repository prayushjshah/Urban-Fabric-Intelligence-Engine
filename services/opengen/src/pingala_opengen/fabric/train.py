"""Train Pingala Fabric (conditional diffusion inpainter + style token) on our Data Hub tiles.

    python -m pingala_opengen.fabric.train --cache <fabric_cache> --out <run_dir> --preset tiny \
        --steps 300 --batch 8            # smoke (CPU ok, ~minutes on the GPU)
    python -m pingala_opengen.fabric.train --cache <fabric_cache> --out <run_dir> --preset base \
        --steps 100000 --batch 32        # the real run (RFC-0010 budget)

Adapted from Urban OpenGen's ``phase6/train.py`` design (Apache 2.0): scale-aware crops, the same
seven hole kinds, per-metric condition dropout (30% each, 15% all), v-prediction with min-SNR-5,
loss weight 1 in the hole and 0.1 around it, EMA weights saved. Added: the style token (15%
withheld), city-level train/val splits, bf16 autocast, safetensors checkpoints with a config and
sha256 (the checksum that goes into the VersionStamp), strict determinism during training.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np
import torch

from pingala_opengen.fabric.dataset import FabricCache
from pingala_opengen.fabric.model import build, count_params
from pingala_opengen.isolation import scrub_environment, set_deterministic
from pingala_opengen.vendor.urban_opengen.data import (
    METRICS,
    CondNorm,
    cond_with_flags,
    content_fraction,
    fields_to_bytes,
    hole_metrics,
    random_masks,
    raw_to_fields,
    sample_scale,
    side_for_scale,
    train_flags,
)
from pingala_opengen.vendor.urban_opengen.diffusion import Schedule, sample, training_loss

SIZE = 128


class Sampler:
    """Synchronous crop sampler that also returns each crop's style id."""

    def __init__(self, cache: FabricCache, rng: np.random.RandomState, scale_lo: float,
                 scale_hi: float, device: torch.device, min_content: float = 0.05) -> None:
        self.cache, self.rng, self.dev = cache, rng, device
        self.lo, self.hi, self.min_content = scale_lo, scale_hi, min_content

    def batch(self, n: int, scale: float | None = None) -> tuple[torch.Tensor, float, torch.Tensor]:
        scale = scale if scale is not None else sample_scale(self.rng, self.lo, self.hi)
        side = side_for_scale(scale, SIZE)
        raws, styles = [], []
        tries = 0
        while len(raws) < n and tries < n * 20:
            tries += 1
            i = self.rng.randint(len(self.cache))
            arr = self.cache.arrays[i]
            H, W = arr.shape[1:]
            if H < side or W < side:
                continue
            y = self.rng.randint(0, H - side + 1)
            x = self.rng.randint(0, W - side + 1)
            raw = np.ascontiguousarray(arr[:, y:y + side, x:x + side])
            if float(content_fraction(torch.from_numpy(raw[None]))[0]) < self.min_content:
                continue
            raws.append(raw)
            styles.append(self.cache.style_ids[i])
        raw_t = torch.from_numpy(np.stack(raws)).to(self.dev)
        return raw_to_fields(raw_t, SIZE), scale, torch.tensor(styles, device=self.dev)


def ema_update(ema: torch.nn.Module, model: torch.nn.Module, decay: float) -> None:
    with torch.no_grad():
        for pe, pm in zip(ema.parameters(), model.parameters(), strict=True):
            pe.lerp_(pm, 1.0 - decay)


def save_safetensors(model: torch.nn.Module, path: Path) -> str:
    from safetensors.torch import save_file

    save_file({k: v.detach().float().contiguous().cpu() for k, v in model.state_dict().items()},
              str(path))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--preset", default="tiny", choices=["tiny", "base", "large"])
    ap.add_argument("--steps", type=int, default=300)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--warmup", type=int, default=100)
    ap.add_argument("--ema", type=float, default=0.999)
    ap.add_argument("--scale-lo", type=float, default=0.75)
    ap.add_argument("--scale-hi", type=float, default=0.0, help="0 = largest the areas allow (<= 2)")
    ap.add_argument("--p-style-null", type=float, default=0.15)
    ap.add_argument("--ctx-weight", type=float, default=0.1)
    ap.add_argument("--val-every", type=int, default=100)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    a = ap.parse_args()
    scrub_environment()
    set_deterministic(a.seed, strict=True)
    dev = torch.device(a.device)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    train = FabricCache(a.cache, "train")
    val = FabricCache(a.cache, "val")
    min_side = min(min(x.shape[1:]) for x in train.arrays + val.arrays)
    scale_hi = a.scale_hi or min(2.0, math.floor(min_side / SIZE * 100) / 100)
    rng = np.random.RandomState(a.seed)
    tr = Sampler(train, rng, a.scale_lo, scale_hi, dev)
    va = Sampler(val, np.random.RandomState(a.seed + 99), a.scale_lo, scale_hi, dev)
    gen = torch.Generator(device=dev).manual_seed(a.seed)

    # condition normaliser from training crops (like CondNorm.estimate)
    vals = []
    for _ in range(8):
        x0, scale, _s = tr.batch(a.batch)
        m = random_masks(x0, gen)
        r = hole_metrics(x0, m, scale, train.byte_to_m, train.res_m)
        vals.append(r[m[:, 0].mean((1, 2)) > 0.01].cpu())
    v = torch.cat(vals)
    norm = CondNorm(v.mean(0).tolist(), (v.std(0) + 1e-3).tolist())

    n_styles = len(train.styles)
    model = build(a.preset, n_styles).to(dev)
    ema = copy.deepcopy(model).eval().requires_grad_(False)
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=0.0)
    sched = Schedule(device=dev)
    use_amp = dev.type == "cuda"
    print(f"Pingala Fabric [{a.preset}] {count_params(model) / 1e6:.2f} M params, "
          f"{len(train)} train / {len(val)} val areas, {n_styles} styles, scale "
          f"{a.scale_lo}..{scale_hi}, device {dev}", flush=True)

    # frozen validation set (crops, masks, timesteps, noise)
    vgen = torch.Generator(device=dev).manual_seed(1234)
    val_items = []
    for _ in range(2):
        x0, scale, st = va.batch(a.batch, scale=1.0)
        m = random_masks(x0, vgen)
        t = torch.randint(0, sched.T, (x0.shape[0],), device=dev, generator=vgen)
        noise = torch.randn(x0.shape, device=dev, generator=vgen)
        r = hole_metrics(x0, m, scale, val.byte_to_m, val.res_m)
        cond = cond_with_flags(norm(r), torch.ones_like(r))
        val_items.append((x0, m, cond, torch.full((x0.shape[0],), math.log2(scale), device=dev),
                          t, noise, st))

    def val_loss(net: Any) -> float:
        tot = 0.0
        with torch.no_grad(), torch.autocast(dev.type, dtype=torch.bfloat16, enabled=use_amp):
            for x0, m, cond, l2s, t, noise, st in val_items:
                net.set_style(st)
                tot += float(training_loss(net, sched, x0, m, cond, l2s, a.ctx_weight, t=t, noise=noise))
        return tot / len(val_items)

    log = []
    t0 = time.time()
    for step in range(1, a.steps + 1):
        lr = a.lr * min(1.0, step / max(1, a.warmup))
        for g in opt.param_groups:
            g["lr"] = lr
        x0, scale, st = tr.batch(a.batch)
        m = random_masks(x0, gen)
        r = hole_metrics(x0, m, scale, train.byte_to_m, train.res_m)
        flags = train_flags(x0.shape[0], gen, dev)
        cond = cond_with_flags(norm(r), flags)
        drop = torch.rand(st.shape[0], device=dev, generator=gen) < a.p_style_null
        model.set_style(torch.where(drop, torch.full_like(st, n_styles), st))
        l2s = torch.full((x0.shape[0],), math.log2(scale), device=dev)
        with torch.autocast(dev.type, dtype=torch.bfloat16, enabled=use_amp):
            loss = training_loss(model, sched, x0, m, cond, l2s, a.ctx_weight)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        ema_update(ema, model, a.ema if step > a.warmup else 0.9)
        if step % a.val_every == 0 or step == a.steps:
            vl = val_loss(ema)
            rec = {"step": step, "loss": float(loss), "val_loss": vl, "lr": lr,
                   "sec": round(time.time() - t0, 1),
                   "vram_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2) if use_amp else 0}
            log.append(rec)
            print(json.dumps(rec), flush=True)

    # checkpoint (EMA) + config with checksum
    digest = save_safetensors(ema, out / "fabric_ema.safetensors")
    meta_sha = hashlib.sha256((Path(a.cache) / "fabric_meta.json").read_bytes()).hexdigest()
    cfg = {"model_id": f"pingala-fabric-v0-{a.preset}", "unet": ema.cfg, "styles": train.styles,
           "cond_norm": norm.state(), "metrics": list(METRICS), "args": vars(a),
           "scale_range": [a.scale_lo, scale_hi], "dataset_meta_sha256": meta_sha,
           "lut_file": "height_lut.json", "empty_height_byte": train.empty_height,
           "safetensors_sha256": digest, "n_params": count_params(ema), "log": log,
           "torch": torch.__version__, "device": str(dev)}
    (out / "fabric_config.json").write_text(json.dumps(cfg, indent=1), encoding="utf-8")

    # one preview on a validation crop: context | fill | truth, withheld targets, style = val's
    x0, scale, st = va.batch(4, scale=1.0)
    m = random_masks(x0, torch.Generator(device=dev).manual_seed(5))
    ema.set_style(torch.full_like(st, n_styles))
    with torch.no_grad(), torch.autocast(dev.type, dtype=torch.bfloat16, enabled=use_amp):
        y = sample(ema, sched, x0 * (1 - m), m, None,
                   torch.full((x0.shape[0],), math.log2(scale), device=dev), steps=30, cfg=1.0,
                   generator=torch.Generator(device=dev).manual_seed(0))
    got = hole_metrics(y, m, scale, val.byte_to_m, val.res_m).cpu().numpy()
    truth = hole_metrics(x0, m, scale, val.byte_to_m, val.res_m).cpu().numpy()
    np.save(out / "preview_fill.npy", fields_to_bytes(y))
    np.save(out / "preview_truth.npy", fields_to_bytes(x0))
    np.save(out / "preview_mask.npy", m.cpu().numpy())
    summary = {"model_id": cfg["model_id"], "sha256": digest, "params": cfg["n_params"],
               "final": log[-1] if log else None, "sec_total": round(time.time() - t0, 1),
               "preview_metric_abs_err": {k: float(np.abs(got[:, i] - truth[:, i]).mean())
                                          for i, k in enumerate(METRICS)}}
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
