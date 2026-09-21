"""Option scoring (T130/T131): compliance first, then yield, walkability, character and open space.

``score_option`` returns the UPS ``DesignVariant.scores`` (yield, walkability, character_match,
daylight_proxy, overall) plus the option facts the gallery and compare views need. The optimiser
writes them as the UPS fields ``scores.open_space`` and ``metrics.fsi_permissible`` (RFC-0008),
and for one release also in ``metrics.block_metrics.option``.

Compliance is a gate, never a weight (Constitution V): a variant whose constraint report has
violations is never ``passed`` and always ranks after every compliant option, whatever its score.

Context fit (RFC-0012): when the site carries surrounding streets, the share of them the design
continues (the kernel's ``street_continuity``) is a fifth objective and takes ``CONTEXT_WEIGHT`` of
the overall score (the other weights are scaled down by the same share). Sites without context
streets score exactly as before.

Breathability (RFC-0013): light and air between buildings (the kernel's
``metrics.buildable.breathability``: gap-to-height, light wells, plot coverage and the spacing
floor) is an objective and takes ``BREATH_WEIGHT`` of the overall score whenever the kernel
measured it (kernel >= 0.6.0); variants without it score as before.
"""

from __future__ import annotations

from typing import Any

from pingala_generator.scoring.character import METHOD as CHARACTER_METHOD
from pingala_generator.scoring.character import character_match
from pingala_generator.scoring.objectives import (
    breathability,
    context_fit,
    daylight,
    open_space_score,
    open_space_target,
    permissible_fsi,
    r3,
    walkability,
    yield_score,
)

#: Weights of the overall score. Character and yield lead (the brief and the code), then walking.
WEIGHTS: dict[str, float] = {
    "yield": 0.3,
    "character_match": 0.3,
    "walkability": 0.25,
    "open_space": 0.1,
    "daylight_proxy": 0.05,
}
#: Objectives the optimiser maximises (all 0-1).
OBJECTIVES: tuple[str, ...] = ("yield", "character_match", "walkability", "open_space")
#: RFC-0012: share of the overall score given to context fit when the site has context streets,
#: and the objective the optimiser adds for such sites.
CONTEXT_WEIGHT = 0.15
CONTEXT_OBJECTIVE = "context_fit"
#: RFC-0013: share of the overall score given to breathability when the kernel measured it
BREATH_WEIGHT = 0.1
BREATH_OBJECTIVE = "breathability"


def score_option(
    variant: dict[str, Any], intent: dict[str, Any], site: dict[str, Any] | None
) -> dict[str, Any]:
    """Scores of a finished variant against the original intent and the site's hard limits."""
    parts = {
        "yield": yield_score(variant, intent, site),
        "walkability": walkability(variant),
        "character_match": character_match(variant, intent, site),
        "daylight_proxy": daylight(variant),
        "open_space": open_space_score(variant, intent, site),
    }
    overall = sum(WEIGHTS[k] * parts[k] for k in WEIGHTS)
    breath = breathability(variant)
    if breath is not None:
        overall = (1 - BREATH_WEIGHT) * overall + BREATH_WEIGHT * breath
    fit = context_fit(variant)
    if fit is not None:
        overall = (1 - CONTEXT_WEIGHT) * overall + CONTEXT_WEIGHT * fit
    report = variant["constraint_report"]
    permissible = permissible_fsi(site)
    scores = {
        k: r3(v)
        for k, v in {
            "yield": parts["yield"],
            "walkability": parts["walkability"],
            "character_match": parts["character_match"],
            "daylight_proxy": parts["daylight_proxy"],
            "overall": overall,
        }.items()
    }
    if breath is not None:
        scores["breathability"] = r3(breath)
    return {
        "scores": scores,
        "open_space_score": r3(parts["open_space"]),
        "open_space_target": r3(open_space_target(intent, site)),
        "fsi_permissible": r3(permissible) if permissible is not None else None,
        "passed": bool(report["passed"]),
        "violations": len(report["violations"]),
        "character_method": CHARACTER_METHOD,
        "context_fit": r3(fit) if fit is not None else None,
        "breathability": r3(breath) if breath is not None else None,
    }


def objectives(scored: dict[str, Any]) -> tuple[float, ...]:
    """The optimiser's objective vector (maximise every entry)."""
    s = scored["scores"]
    base: tuple[float, ...] = (
        s["yield"],
        s["character_match"],
        s["walkability"],
        scored["open_space_score"],
    )
    breath = scored.get("breathability")
    if breath is not None:  # RFC-0013, before context fit (which stays last)
        base = (*base, float(breath))
    fit = scored.get("context_fit")
    return base if fit is None else (*base, float(fit))


def rank_key(scored: dict[str, Any], seed: int) -> tuple[Any, ...]:
    """Gallery order: compliant first, then fewer violations, higher overall, then seed."""
    return (not scored["passed"], scored["violations"], -scored["scores"]["overall"], seed)


__all__ = [
    "BREATH_OBJECTIVE",
    "BREATH_WEIGHT",
    "CONTEXT_OBJECTIVE",
    "CONTEXT_WEIGHT",
    "OBJECTIVES",
    "WEIGHTS",
    "objectives",
    "rank_key",
    "score_option",
]
