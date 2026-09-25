"""Pingala's learned evaluation layer: surrogates, a failure predictor and the rejection rule.

What this package is for: a full kernel evaluation costs 0.4-20 s, so the optimiser can afford a
few hundred candidates. A surrogate answers the same question in microseconds, so the search can
look at a hundred thousand. That is the whole point — throughput, not judgement.

What it is **not** for. Three rules bound it, and they are not negotiable:

1. **Surrogates filter; the kernel decides.** Geometry and compliance never come from a model. A
   surrogate may say "do not bother building this one"; it may never say "this one complies".
2. **Nothing subjective goes in.** Inputs are intent parameters and site descriptors; outputs are
   measured kernel results. No judge score, no realism, no preference (see
   :mod:`pingala_surrogate.features`).
3. **A surrogate is bound to the kernel version it learned.** Predicting against a different
   kernel raises :class:`pingala_surrogate.bundle.KernelMismatch` until it is retrained. A model
   that has silently drifted off its kernel is worse than no model.

And one measured promise: the rejection rule discards a candidate only when the surrogate is
*confident* it fails, and its false-rejection rate against the kernel is measured and published
(:mod:`pingala_surrogate.reject`). Anything uncertain goes to the kernel.
"""

from __future__ import annotations

SURROGATE_VERSION = "surrogate/1.0.0"

__all__ = ["SURROGATE_VERSION"]
