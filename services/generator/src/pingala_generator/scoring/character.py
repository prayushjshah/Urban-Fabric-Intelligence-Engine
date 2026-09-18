"""Character match of an option against the design intent it was made for (T131, first pass).

An option is generated from an intent whose parameters the optimiser has moved within bounds, so
the kernel's own ``character_match`` (adherence to the parameters it was *given*) would flatter
every option. This scores the finished geometry against the *original* intent instead, with the
kernel's parameter-adherence measure (``pingala_kernel.evaluate.scores``): built intensity, open
space share, mean building height and ground coverage. The intent's values are blended from the
matched precedents, so this is also the option's precedent fit.

The honest measure — re-analysing the variant's form and feel with the precedent library's own
analysis catalogue — is future work (T131 re-analysis, T132 street-view renderer); the method is
reported with every option so the two are never confused.
"""

from __future__ import annotations

import statistics
from typing import Any

from pingala_generator.scoring.objectives import clamp, permissible_fsi, pvalue

METHOD = "parameter-adherence-to-original-intent"


def adherence(actual: float, target: float) -> float:
    return clamp(1 - abs(actual - target) / max(target, 1e-6))


def character_match(
    variant: dict[str, Any], intent: dict[str, Any], site: dict[str, Any] | None
) -> float:
    metrics = variant["metrics"]
    bm = metrics.get("block_metrics") or {}
    target_fsi = pvalue(intent, "massing", "fsi_target", 1.5)
    permissible = permissible_fsi(site)
    fsi_target = min(target_fsi, permissible) if permissible is not None else target_fsi
    heights = [float(b["height_m"]) for b in variant["buildings"] if b["use"] != "parking"] or [0.0]
    open_ratio = float(metrics["open_space_ratio"])
    coverage = float(bm.get("ground_coverage", 0.0))
    parts = [
        adherence(float(metrics["fsi_achieved"]), fsi_target),
        adherence(open_ratio, pvalue(intent, "open_space", "ratio", 0.1)),
        adherence(statistics.fmean(heights), pvalue(intent, "massing", "height_mean", 12.0)),
        adherence(
            coverage / max(1e-6, 1 - open_ratio),
            pvalue(intent, "massing", "ground_coverage", 0.5) * 0.7,
        ),
    ]
    return statistics.fmean(parts)


__all__ = ["METHOD", "adherence", "character_match"]
