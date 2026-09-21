"""Deterministic inpainting with the Urban OpenGen diffusion inpainter (internal baseline).

Loads ONLY the converted safetensors + JSON config (see ``convert.py``); the original pickle is
never touched at runtime. Candidate ``k`` of a request with seed ``s`` uses its own generator
seeded with ``s * 1000 + k`` on the sampling device, so a candidate does not depend on how many
others were asked for, and replays are bitwise identical on the same machine/driver/torch build
(checked by the determinism test). The sampled rasters are returned so callers can store them;
a stored raster, not a re-run, is the replay of record across machines.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from pingala_opengen.codec import WORK_PX, load_lut
from pingala_opengen.isolation import set_deterministic

METRIC_KEYS = ("coverage", "green", "street", "height_m", "far", "bsize_m")
TARGET_ALIASES = {"far": "far", "coverage": "coverage", "green_share": "green", "green": "green",
                  "street_share": "street", "street": "street", "height_m": "height_m",
                  "mean_height_m": "height_m", "bsize_m": "bsize_m", "grain_m": "bsize_m"}


def autocast(dev: Any, precision: str) -> Any:
    """bf16 autocast on CUDA (with cuDNN autotuning off this is ~9x faster than fp32 on the
    RTX 5070 and still bitwise reproducible across processes); fp32 otherwise."""
    import contextlib

    import torch

    if precision == "bf16" and dev.type == "cuda":
        return torch.autocast("cuda", dtype=torch.bfloat16)
    if precision not in ("bf16", "fp32"):
        raise ValueError("precision must be bf16 or fp32")
    return contextlib.nullcontext()


def candidate_seed(seed: int, k: int) -> int:
    return int(seed) * 1000 + int(k)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@dataclass
class InpainterRuntime:
    model: Any
    sched: Any
    config: dict[str, Any]
    lut: Any
    norm: Any
    device: Any
    model_id: str
    weights_sha256: str

    @classmethod
    def load(cls, weights_dir: str | Path, device: str | None = None) -> InpainterRuntime:
        import torch
        from safetensors.torch import load_file

        from pingala_opengen.vendor.urban_opengen.data import CondNorm
        from pingala_opengen.vendor.urban_opengen.diffusion import Schedule
        from pingala_opengen.vendor.urban_opengen.unet import UNet

        wd = Path(weights_dir)
        cfg = json.loads((wd / "inpainter_config.json").read_text(encoding="utf-8"))
        st_path = wd / "inpainter_ema.safetensors"
        digest = hashlib.sha256(st_path.read_bytes()).hexdigest()
        if cfg.get("safetensors_sha256") and cfg["safetensors_sha256"] != digest:
            raise RuntimeError("inpainter safetensors checksum mismatch")
        set_deterministic(0)
        dev = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        model = UNet(**cfg["unet"]).to(dev).eval()
        model.load_state_dict(load_file(str(st_path), device="cpu"), strict=True)
        norm = CondNorm(cfg["cond_norm"]["mean"], cfg["cond_norm"]["std"])
        return cls(model, Schedule(device=dev), cfg, load_lut(cfg), norm, dev,
                   f"urban-opengen-inpainter@step{cfg.get('step')}", digest)

    @property
    def empty_height(self) -> int:
        return int(self.config.get("empty_height_byte", 128))

    def byte_to_m(self) -> Any:
        from pingala_opengen.vendor.urban_opengen.data import byte_to_metres_table

        return byte_to_metres_table(self.lut)

    def inpaint(self, raw: np.ndarray, mask128: np.ndarray, targets: dict[str, float] | None,
                n: int, seed: int, *, steps: int = 50, cfg: float = 2.0,
                resample: int = 0, precision: str = "bf16") -> list[dict[str, Any]]:
        """raw: uint8 [4, side, side] cache layout (side = window / 3.125 m); mask 1 = generate."""
        import torch

        from pingala_opengen.vendor.urban_opengen.data import (
            fields_to_bytes,
            hole_metrics,
            raw_to_fields,
            targets_to_cond,
        )
        from pingala_opengen.vendor.urban_opengen.diffusion import sample

        dev = self.device
        side = raw.shape[-1]
        scale = side / WORK_PX
        lo = self.config["args"].get("scale_lo", 0.75)
        hi = self.config["args"].get("scale_hi", 2.0)
        if not (lo * 0.99 <= scale <= hi * 1.01):
            raise ValueError(f"window scale {scale:.2f} outside trained range {lo}..{hi}")
        x0 = raw_to_fields(torch.from_numpy(np.ascontiguousarray(raw)).unsqueeze(0).to(dev), WORK_PX)
        mask = torch.from_numpy(mask128.astype(np.float32)).view(1, 1, WORK_PX, WORK_PX).to(dev)
        norm_t = {TARGET_ALIASES[k]: float(v) for k, v in (targets or {}).items()
                  if k in TARGET_ALIASES and v is not None}
        cond = targets_to_cond(norm_t, self.norm, dev) if norm_t else None
        l2s = torch.full((1,), math.log2(scale), device=dev)
        ctx = x0 * (1 - mask)
        b2m = self.byte_to_m()
        res_m = float(self.config.get("extra", {}).get("res_m_per_px", 3.125))
        out = []
        for k in range(n):
            cs = candidate_seed(seed, k)
            gen = torch.Generator(device=dev).manual_seed(cs)
            if dev.type == "cuda":
                torch.cuda.synchronize()
            t0 = time.perf_counter()
            with torch.no_grad(), autocast(dev, precision):
                y = sample(self.model, self.sched, ctx, mask, cond, l2s, steps=steps, cfg=cfg,
                           resample=resample, generator=gen)
            if dev.type == "cuda":
                torch.cuda.synchronize()
            dt = time.perf_counter() - t0
            got = hole_metrics(y, mask, scale, b2m, res_m)[0].cpu().numpy()
            b = fields_to_bytes(y)[0]
            out.append({
                "k": k,
                "seed": cs,
                "bytes": b,
                "achieved": {m: float(v) for m, v in zip(METRIC_KEYS, got, strict=True)},
                "raster_sha256": sha256_bytes(b.tobytes()),
                "seconds": dt,
            })
        return out

    def provenance(self, seed: int, steps: int, cfg: float, resample: int,
                   precision: str = "bf16") -> dict[str, Any]:
        import torch

        return {
            "model_id": self.model_id,
            "weights_sha256": self.weights_sha256,
            "source_sha256": self.config.get("source_sha256"),
            "seed": seed,
            "sampler": {"kind": "ddim+repaint-replace", "steps": steps, "cfg": cfg,
                        "resample": resample, "precision": precision},
            "torch": torch.__version__,
            "device": str(self.device),
            "cuda": torch.version.cuda,
        }
