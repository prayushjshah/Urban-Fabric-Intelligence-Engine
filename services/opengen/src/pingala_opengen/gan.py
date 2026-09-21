"""Urban OpenGen StyleGAN2-ADA generator: INTERNAL research baseline for "in the style of city X".

The network class comes from a local NVlabs/stylegan3 clone (``OPENGEN_STYLEGAN3_DIR``; not in
this repository), whose ``training/networks_stylegan2.py`` was verified identical to the source
embedded in the released pickle. Weights come only from the converted safetensors. NVIDIA's
``dnnlib/util.py`` (downloads, file cache) is never imported and native CUDA plugins are never
built: the reference PyTorch ops are used (see ``convert._import_stylegan3``).

Sampling follows ``phase4/serve.py``: ``z = RandomState(seed).randn(z_dim)``, one-hot city label,
``w = mapping(z, c, psi)``, metric directions ``w += alpha * w_scale * direction_k`` (fitted by
Differential in ``assets/directions.npz``), ``synthesis(w, noise_mode="const")``.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from pingala_opengen.codec import load_lut
from pingala_opengen.isolation import set_deterministic

DIRECTION_ALIASES = {"far": "far_proxy", "coverage": "coverage_pct", "green": "green_pct",
                     "green_share": "green_pct", "street": "street_pct",
                     "street_share": "street_pct", "height": "mean_height_m",
                     "mean_height_m": "mean_height_m"}


@dataclass
class GanRuntime:
    G: Any
    config: dict[str, Any]
    cities: list[str]
    lut: Any
    directions: dict[str, Any]
    device: Any
    weights_sha256: str

    @classmethod
    def load(cls, weights_dir: str | Path, assets_dir: str | Path, stylegan3_dir: str | Path,
             device: str | None = None) -> GanRuntime:
        import torch
        from safetensors.torch import load_file

        from pingala_opengen.convert import build_generator

        wd, ad = Path(weights_dir), Path(assets_dir)
        cfg = json.loads((wd / "gan_config.json").read_text(encoding="utf-8"))
        st_path = wd / "gan_g_ema.safetensors"
        digest = hashlib.sha256(st_path.read_bytes()).hexdigest()
        if cfg.get("safetensors_sha256") and cfg["safetensors_sha256"] != digest:
            raise RuntimeError("GAN safetensors checksum mismatch")
        set_deterministic(0)
        dev = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        G = build_generator(stylegan3_dir, cfg.get("init_args") or [], cfg["init_kwargs"])
        G.load_state_dict(load_file(str(st_path), device="cpu"), strict=True)
        G = G.to(dev).eval()
        cities = json.loads((ad / "cities.json").read_text(encoding="utf-8"))["names"]
        d = np.load(ad / "directions.npz", allow_pickle=False)
        directions = {
            "names": [str(n) for n in d["names"]],
            "vectors": d["directions"].astype(np.float32),
            "w_scale": float(d["w_scale"]),
            "r2": d["r2"].astype(float).tolist(),
        }
        return cls(G, cfg, list(cities), load_lut(ad / "height_lut.json"), directions, dev, digest)

    def city_index(self, label: str) -> int:
        norm = label.strip().replace(" ", "_").lower()
        for i, c in enumerate(self.cities):
            if c.lower() == norm:
                return i
        raise KeyError(label)

    def generate(self, city: str, n: int, seed: int, offsets: dict[str, float] | None = None,
                 psi: float = 1.0) -> list[dict[str, Any]]:
        import torch

        G, dev = self.G, self.device
        ci = self.city_index(city)
        c = torch.zeros(1, G.c_dim, device=dev)
        c[0, ci] = 1.0
        delta = np.zeros(G.w_dim, np.float32)
        for k, alpha in (offsets or {}).items():
            name = DIRECTION_ALIASES.get(k, k)
            if name not in self.directions["names"]:
                raise KeyError(k)
            j = self.directions["names"].index(name)
            delta += float(alpha) * self.directions["w_scale"] * self.directions["vectors"][j]
        delta_t = torch.from_numpy(delta).to(dev)
        out = []
        for k in range(n):
            s = (int(seed) * 1000 + k) & 0x7FFFFFFF
            z = torch.from_numpy(np.random.RandomState(s).randn(1, G.z_dim).astype(np.float32)).to(dev)
            t0 = time.perf_counter()
            with torch.no_grad():
                w = G.mapping(z, c, truncation_psi=float(psi))
                w = w + delta_t.view(1, 1, -1)
                img = G.synthesis(w, noise_mode="const")
            if dev.type == "cuda":
                torch.cuda.synchronize()
            b = ((img[0].clamp(-1, 1) + 1) * 127.5).round().to(torch.uint8).cpu().numpy()
            out.append({"k": k, "seed": s, "bytes": b, "seconds": time.perf_counter() - t0,
                        "raster_sha256": hashlib.sha256(b.tobytes()).hexdigest()})
        return out

    def provenance(self, seed: int, psi: float) -> dict[str, Any]:
        return {"model_id": "urban-opengen-gan@snapshot-003000", "weights_sha256": self.weights_sha256,
                "source_sha256": self.config.get("source_sha256"), "seed": seed, "psi": psi,
                "network_code": "NVlabs/stylegan3 networks_stylegan2.py (local clone)"}
