"""Pingala Fabric model: the inpainter UNet (Apache-2.0, adapted) plus a fabric-style token.

The embedding every residual block sees is ``t + scale + metrics + style``:

- ``t``: sinusoidal diffusion timestep;
- ``scale``: log2(metres per working pixel / 3.125), so one model spans 300..800 m windows;
- ``metrics``: MLP over 6 normalised targets + 6 given/withheld flags (FAR, coverage, green,
  street, mean height, grain), classifier-free guided;
- ``style`` (new): an embedding of the fabric style (city now; typology clusters later), with a
  learned null token used when the style is withheld (15% in training). This is how Pingala
  Fabric reproduces the GAN's "in the style of city X" with a diffusion model: condition on the
  style, and use the fully masked window ("generate from nothing") or a partially masked one.
"""

from __future__ import annotations

from typing import Any

import torch
from torch import nn

from pingala_opengen.vendor.urban_opengen.unet import UNet


class FabricUNet(UNet):
    def __init__(self, n_styles: int, **kw: Any) -> None:
        super().__init__(**kw)
        self.cfg["n_styles"] = n_styles
        self.style = nn.Embedding(n_styles + 1, self.emb)  # index n_styles = withheld
        nn.init.zeros_(self.style.weight)
        self.n_styles = n_styles
        self._style_ids: torch.Tensor | None = None

    def set_style(self, style_ids: torch.Tensor | None) -> None:
        """Style ids [B] (``n_styles`` = withheld) for the next forward call(s)."""
        self._style_ids = style_ids

    def embed(self, t: torch.Tensor, cond: torch.Tensor | None, log2scale: torch.Tensor) -> torch.Tensor:
        e = super().embed(t, cond, log2scale)
        ids = self._style_ids
        if ids is None:
            ids = torch.full((e.shape[0],), self.n_styles, device=e.device, dtype=torch.long)
        elif ids.shape[0] != e.shape[0]:  # classifier-free guidance doubles the batch
            ids = ids.repeat(e.shape[0] // ids.shape[0])
        return e + self.style(ids)


def count_params(m: nn.Module) -> int:
    return sum(p.numel() for p in m.parameters())


PRESETS = {
    # smoke: proves the loop on CPU / in minutes on the GPU
    "tiny": {"base": 32, "mults": (1, 2, 2, 2), "blocks": 1, "attn_levels": (3,)},
    # v0: same size as the Urban OpenGen inpainter (23M + style), the baseline to beat
    "base": {"base": 64, "mults": (1, 2, 3, 4), "blocks": 2, "attn_levels": (2, 3)},
    # v1: if v0 underfits on the larger corpus
    "large": {"base": 96, "mults": (1, 2, 3, 4), "blocks": 2, "attn_levels": (2, 3)},
}


def build(preset: str, n_styles: int) -> FabricUNet:
    p = PRESETS[preset]
    return FabricUNet(n_styles, in_ch=9, out_ch=4, cond_dim=12, **p)
