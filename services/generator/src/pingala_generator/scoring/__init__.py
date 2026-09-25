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

Data-driven ranking (W3, audit row #23; ``ranking``): whenever the analysed precedent library is
available, every objective is the design's position among comparable real places and the weights
come from the brief (``ranking.rank_option``); the UPS scores then carry those values and the full
record (positions, distributions, asks, weights and their sources) is written to
``metrics.block_metrics.ranking``. The hand-weighted formulas below (``WEIGHTS``) are used only
when no library exists (no data), and the variant then says so
(``block_metrics.ranking.method = "no-reference-data"``).
"""

from __future__ import annotations

from typing import Any

from pingala_generator.scoring import ranking as data_ranking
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
from pingala_generator.scoring.reference import Reference, reference_for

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


#: ``score_option(reference=AUTO)`` loads the library's comparable places for the site
AUTO: Any = object()
NO_DATA_METHOD = "no-reference-data"


def score_option(
    variant: dict[str, Any],
    intent: dict[str, Any],
    site: dict[str, Any] | None,
    reference: Reference | None = AUTO,
) -> dict[str, Any]:
    """Scores of a finished variant against the original intent and the site's hard limits.

    With a ``reference`` (default: the library's places comparable to the site) the objectives
    are data-positioned and brief-weighted (W3); without one, the legacy formulas apply."""
    ref = reference_for(site) if reference is AUTO else reference
    if ref is not None:
        return _score_with_data(variant, intent, site, ref)
    legacy = _score_legacy(variant, intent, site)
    legacy["ranking"] = {
        "method": NO_DATA_METHOD,
        "note": "Not considered: no data. No analysed precedent library, so options are ranked "
        "by the pre-W3 formulas (hand-set weights).",
        "weights": {k: {"weight": w, "source": "default"} for k, w in WEIGHTS.items()},
    }
    return legacy


def _score_with_data(
    variant: dict[str, Any],
    intent: dict[str, Any],
    site: dict[str, Any] | None,
    ref: Reference,
) -> dict[str, Any]:
    ranked = data_ranking.rank_option(variant, intent, site, ref)
    got = ranked["scores"]
    report = variant["constraint_report"]
    permissible = permissible_fsi(site)
    breath = breathability(variant)
    fit = context_fit(variant)
    scores = {
        "yield": r3(got.get("yield", 0.0)),
        "walkability": r3(got.get("walkability", 0.0)),
        "character_match": r3(got.get("character_match", 0.0)),
        "daylight_proxy": r3(daylight(variant)),
        "overall": r3(ranked["overall"]),
    }
    if breath is not None:
        scores["breathability"] = r3(breath)
    return {
        "scores": scores,
        "open_space_score": r3(got.get("open_space", 0.0)),
        "open_space_target": r3(open_space_target(intent, site)),
        "fsi_permissible": r3(permissible) if permissible is not None else None,
        "passed": bool(report["passed"]),
        # RFC-0021: an option that placed no building is not a design (see ``rank_key``)
        "has_buildings": bool(variant.get("buildings")),
        "violations": len(report["violations"]),
        "character_method": ranked["character_method"],
        "context_fit": r3(fit) if fit is not None else None,
        "breathability": r3(breath) if breath is not None else None,
        "ranking": ranked,
    }


def _score_legacy(
    variant: dict[str, Any], intent: dict[str, Any], site: dict[str, Any] | None
) -> dict[str, Any]:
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
        # RFC-0021: an option that placed no building is not a design (see ``rank_key``)
        "has_buildings": bool(variant.get("buildings")),
        "violations": len(report["violations"]),
        "character_method": CHARACTER_METHOD,
        "context_fit": r3(fit) if fit is not None else None,
        "breathability": r3(breath) if breath is not None else None,
    }


def objectives(scored: dict[str, Any]) -> tuple[float, ...]:
    """The optimiser's objective vector (maximise every entry)."""
    ranked = scored.get("ranking") or {}
    if ranked.get("objectives"):  # W3: the data-positioned objectives that apply
        return tuple(float(ranked["scores"][k]) for k in ranked["objectives"])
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
    """Gallery order: a design with buildings first, then compliant, then fewer violations, higher
    overall, then seed.

    An option that placed **no building at all** is not a design and is never shown first, however
    it scores: it breaks no rule precisely because it built nothing, so compliance alone would rank
    it above every real option (RFC-0021; a 3.2 ha site with a stated FAR 3.2 and a 125 m cap
    produced one on the held-out split and it was the headline)."""
    return (
        not scored.get("has_buildings", True),
        not scored["passed"],
        scored["violations"],
        -scored["scores"]["overall"],
        seed,
    )


__all__ = [
    "AUTO",
    "BREATH_OBJECTIVE",
    "BREATH_WEIGHT",
    "CONTEXT_OBJECTIVE",
    "CONTEXT_WEIGHT",
    "NO_DATA_METHOD",
    "OBJECTIVES",
    "WEIGHTS",
    "objectives",
    "rank_key",
    "score_option",
]
