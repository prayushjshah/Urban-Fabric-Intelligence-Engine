"""The dilated (atrous) convolutional site model, and the condition under which it is trained.

The owner asked for dilated convolutions specifically, and the reason is sound: the site raster is
3.125 m per pixel, so a city block is about 30-50 pixels across and the 300 m context band the
kernel continues streets from is about 96 pixels. A plain stack of 3x3 convolutions needs roughly
fifty layers to see that far; a stack with dilation 1, 2, 4, 8, 16, 32 sees 253 pixels — 790 m —
with six layers and no downsampling, so the model keeps full resolution where the block grain lives
while still knowing what is happening a block away. No pooling, no upsampling, no lost detail, and
the parameter count stays in the low millions.

**It is not trained yet, and that is the point.** The tabular surrogates
(:mod:`pingala_surrogate.trees`) reach their decision thresholds on the corpus we have, so a neural
model over the raster would cost the GPU and add a second thing to keep in step with the kernel,
for no measured gain. The rule this module encodes is :func:`should_train`: the raster model is
trained only when trees have plateaued *and* are still outside the threshold a decision needs.

When that day comes, everything needed is here: the architecture, the receptive-field arithmetic
that justifies it, and the training loop. It runs on the local RTX 5070 (12 GB) and nowhere else —
site rasters never leave the machine. ``torch`` is an optional extra (``pingala-surrogate[raster]``)
and is imported inside the functions, so this module is safe to import without it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

#: metres per pixel of the site rasters (matches Pingala Fabric)
PIXEL_M = 3.125
#: dilation rates: 1, 2, 4, ... one layer per doubling
DILATIONS: tuple[int, ...] = (1, 2, 4, 8, 16, 32)
#: a block is ~30-50 px at 3.125 m; the context band the kernel reads is 300 m = 96 px
BLOCK_PX = 40
CONTEXT_PX = 96


def receptive_field(dilations: Sequence[int] = DILATIONS, kernel: int = 3) -> int:
    """Receptive field in pixels of a stack of ``kernel``-wide convolutions with these dilations.

    Each layer adds ``(kernel - 1) * dilation`` pixels. With 3x3 kernels and dilations
    1, 2, 4, 8, 16, 32 that is 1 + 2*(1+2+4+8+16+32) = 127 px = 397 m, which covers a block and the
    300 m window with margin, at six layers.
    """
    return 1 + sum((kernel - 1) * int(d) for d in dilations)


def covers_context(dilations: Sequence[int] = DILATIONS, kernel: int = 3) -> bool:
    """Does this dilation schedule see both a block and the 300 m window?"""
    field = receptive_field(dilations, kernel)
    return field >= BLOCK_PX and field >= CONTEXT_PX


@dataclass(frozen=True)
class RasterConfig:
    """Shape of the dilated stack. Kept small: the corpus is thousands of rows, not millions."""

    in_channels: int = 4  # site mask, surrounding building height, street mask, cap mask
    width: int = 48
    dilations: tuple[int, ...] = DILATIONS
    kernel: int = 3
    #: how many tabular features are concatenated to the pooled raster embedding
    tabular_features: int = 0
    outputs: int = 1

    def field_m(self) -> float:
        return receptive_field(self.dilations, self.kernel) * PIXEL_M


def build_model(config: RasterConfig | None = None) -> Any:
    """The dilated (atrous) stack: no pooling, one 3x3 layer per dilation, then a head.

    Dilation, not striding, is what makes this affordable. Striding would throw away the grain the
    metrics depend on (plot widths of 8-15 m are 3-5 px) and then need an upsampling path to get it
    back. Holding the resolution and opening the kernel instead keeps every pixel and still reaches
    across a block.
    """
    config = config or RasterConfig()
    import torch
    from torch import nn

    layers: list[Any] = []
    channels = config.in_channels
    for dilation in config.dilations:
        layers += [
            nn.Conv2d(
                channels,
                config.width,
                kernel_size=config.kernel,
                padding=dilation * (config.kernel - 1) // 2,
                dilation=dilation,
            ),
            nn.GroupNorm(8, config.width),
            nn.GELU(),
        ]
        channels = config.width
    trunk = nn.Sequential(*layers)

    class DilatedSiteModel(nn.Module):
        """Raster through the dilated trunk, pooled, concatenated with the tabular features."""

        def __init__(self) -> None:
            super().__init__()
            self.trunk = trunk
            self.pool = nn.AdaptiveAvgPool2d(1)
            self.head = nn.Sequential(
                nn.Linear(config.width + config.tabular_features, 128),
                nn.GELU(),
                nn.Linear(128, config.outputs),
            )

        def forward(self, raster: Any, tabular: Any | None = None) -> Any:
            pooled = self.pool(self.trunk(raster)).flatten(1)
            if tabular is not None:
                pooled = torch.cat([pooled, tabular], dim=1)
            return self.head(pooled)

    return DilatedSiteModel()


def parameter_count(config: RasterConfig | None = None) -> int:
    """Trainable parameters, so the cost of the architecture is a number and not an impression."""
    model = build_model(config)
    return int(sum(p.numel() for p in model.parameters() if p.requires_grad))


#: A target counts as plateaued when more rows stop helping: the error on the last doubling of the
#: corpus improved by less than this share.
PLATEAU_IMPROVEMENT = 0.05


def should_train(
    target_name: str,
    *,
    heldout_error: float,
    threshold: float,
    error_history: Sequence[float],
) -> tuple[bool, str]:
    """Whether the raster model is worth training for this output, and the reason either way.

    Two conditions, both required:

    1. The trees are **outside** the threshold the decision needs. If they are inside it, a better
       model changes no decision and costs GPU time and a second thing to keep in step.
    2. The trees have **plateaued** — the last doubling of the corpus improved held-out error by
       less than 5%. If more rows are still helping, more rows are the cheaper answer.
    """
    if heldout_error <= threshold:
        return False, (
            f"{target_name}: trees are already inside the {threshold:g} threshold "
            f"({heldout_error:.4f}); a neural model would change no decision"
        )
    if len(error_history) < 2:
        return False, (
            f"{target_name}: only {len(error_history)} corpus size(s) measured; grow the corpus "
            f"before reaching for a different model"
        )
    previous, latest = error_history[-2], error_history[-1]
    improvement = (previous - latest) / previous if previous > 0 else 0.0
    if improvement >= PLATEAU_IMPROVEMENT:
        return False, (
            f"{target_name}: more rows are still helping ({improvement:.1%} better on the last "
            f"doubling); grow the corpus, do not change the model"
        )
    return True, (
        f"{target_name}: trees are outside the {threshold:g} threshold ({heldout_error:.4f}) and "
        f"have plateaued ({improvement:.1%} on the last doubling) — train the dilated model"
    )


def train(
    model: Any,
    rasters: Any,
    tabular: Any,
    targets: Any,
    *,
    epochs: int = 30,
    batch: int = 16,
    learning_rate: float = 3e-4,
    seed: int = 0,
    device: str | None = None,
    log: Any = None,
) -> Any:
    """Train the dilated model on the local GPU. Deterministic for a given seed.

    Batch 16 at 48 channels and 6 dilated layers fits the 12 GB card with room to spare; nothing is
    sent anywhere. The loss is plain L1, because the decision thresholds are absolute errors.
    """
    import torch
    from torch import nn

    torch.manual_seed(seed)
    if device is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"
    model = model.to(device)
    optimiser = torch.optim.AdamW(model.parameters(), lr=learning_rate)
    loss_fn = nn.L1Loss()
    rasters = torch.as_tensor(rasters, dtype=torch.float32)
    tabular = torch.as_tensor(tabular, dtype=torch.float32) if tabular is not None else None
    targets = torch.as_tensor(targets, dtype=torch.float32).reshape(-1, 1)
    count = rasters.shape[0]
    generator = torch.Generator().manual_seed(seed)
    for epoch in range(epochs):
        order = torch.randperm(count, generator=generator)
        total = 0.0
        model.train()
        for start in range(0, count, batch):
            index = order[start : start + batch]
            optimiser.zero_grad()
            predicted = model(
                rasters[index].to(device),
                tabular[index].to(device) if tabular is not None else None,
            )
            loss = loss_fn(predicted, targets[index].to(device))
            loss.backward()
            optimiser.step()
            total += float(loss.item()) * len(index)
        if log:
            log(f"  epoch {epoch + 1}/{epochs}: L1 {total / max(1, count):.5f}")
    return model


__all__ = [
    "BLOCK_PX",
    "CONTEXT_PX",
    "DILATIONS",
    "PIXEL_M",
    "PLATEAU_IMPROVEMENT",
    "RasterConfig",
    "build_model",
    "covers_context",
    "parameter_count",
    "receptive_field",
    "should_train",
    "train",
]
