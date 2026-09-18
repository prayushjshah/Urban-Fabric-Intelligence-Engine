"""Compact precedent headline (UPS 1.3.0 ``PrecedentHeadline``, RFC-0004 decision 1).

Every search match carries at most four headline values, precomputed at library-index time and
stored with the sample in the search index, so a search needs no per-result lookup. The headline
records the analysis version each value came from (``analysis_versions``); when the analysis
registry moves on, the index treats the stored headline as stale and rebuilds it.

Choice of the four values (in this order; the first four a sample has are used):

1. ``form.network.intersection_density``: street grain, how walkable and permeable the network is;
2. ``form.block.mean_area``: block size, the scale a planner reads first;
3. ``form.fsi``: built intensity, the number codes regulate (DCPR FSI);
4. ``form.open_space.ratio``: openness / green share, the counterweight to intensity.

They are the least correlated of the base form metrics (height follows FSI; coverage and street
width follow block size and grain) and each is measured, not modelled, on OSM geometry except FSI,
which carries its own ``estimated`` flag. Fallbacks, used only when one of the four is missing:
average height, ground coverage, typical street width.

Seed (synthetic-seed) samples have no measured metrics, so their headline is honestly empty.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import Any, Final

from pingala_analysis import AnalysisError, get

log = logging.getLogger(__name__)

MAX_HEADLINE_METRICS: Final = 4

#: (analysis id, label, unit), in priority order.
HEADLINE_SPEC: Final[tuple[tuple[str, str, str], ...]] = (
    ("form.network.intersection_density", "Intersections", "per km²"),
    ("form.block.mean_area", "Typical block", "m²"),
    ("form.fsi", "Built intensity (FSI)", ""),
    ("form.open_space.ratio", "Open space", "share"),
)
HEADLINE_FALLBACKS: Final[tuple[tuple[str, str, str], ...]] = (
    ("form.height.mean", "Average height", "m"),
    ("form.building.coverage", "Ground coverage", "share"),
    ("form.street.median_width", "Typical street width", "m"),
)


def empty_headline() -> dict[str, Any]:
    return {"metrics": [], "analysis_versions": {}}


def build_headline(
    metrics: Iterable[Mapping[str, Any]], *, indexed_at: str | None = None
) -> dict[str, Any]:
    """Pick up to four scalar ``MetricValue``s (see the module docstring) into a UPS
    ``PrecedentHeadline``."""
    by_id = {m["analysis_id"]: m for m in metrics if m.get("scalar") is not None}
    chosen: list[dict[str, Any]] = []
    versions: dict[str, str] = {}
    for analysis_id, label, unit in (*HEADLINE_SPEC, *HEADLINE_FALLBACKS):
        if len(chosen) == MAX_HEADLINE_METRICS:
            break
        m = by_id.get(analysis_id)
        if m is None:
            continue
        item: dict[str, Any] = {
            "analysis_id": analysis_id,
            "label": label,
            "value": round(float(m["scalar"]), 6),
            "unit": unit,
            "estimated": bool(m.get("estimated", False)),
        }
        if "confidence" in m:
            item["confidence"] = float(m["confidence"])
        chosen.append(item)
        versions[analysis_id] = str(m["analysis_version"])
    headline: dict[str, Any] = {"metrics": chosen, "analysis_versions": versions}
    if indexed_at:
        headline["indexed_at"] = indexed_at
    return headline


def registry_version(analysis_id: str) -> str | None:
    """Version the analysis registry runs today (``None`` for an id it no longer knows)."""
    try:
        return get(analysis_id).version
    except AnalysisError:
        return None


def stale_ids(analysis_versions: Mapping[str, str]) -> list[str]:
    """Analysis ids whose recorded version differs from the registry's (unknown ids are ignored)."""
    out = []
    for analysis_id, version in sorted(analysis_versions.items()):
        current = registry_version(analysis_id)
        if current is not None and current != version:
            out.append(analysis_id)
    return out


def headline_is_stale(headline: Mapping[str, Any] | None) -> bool:
    """A missing headline, or one built by an analysis version the registry has moved on from."""
    if not headline or "analysis_versions" not in headline:
        return True
    return bool(stale_ids(headline["analysis_versions"]))


def index_headline(
    stored: Mapping[str, Any] | None,
    metrics: Iterable[Mapping[str, Any]],
    *,
    key: str = "",
) -> dict[str, Any]:
    """The headline to put in the search index for one sample.

    A stored headline is reused while the registry still runs the versions it records. Otherwise it
    is rebuilt from the sample's metrics. If those metrics are themselves older than the registry,
    the rebuilt headline still names their (old) versions, honestly, and a re-index is logged as
    recommended (``pingala_ingest.pipeline.reindex_library`` re-runs the analyses on the layers).
    """
    if stored is not None and not headline_is_stale(stored):
        return dict(stored)
    metric_list = list(metrics)
    headline = build_headline(metric_list)
    old = stale_ids(headline["analysis_versions"])
    if old:
        log.warning(
            "precedent %s: headline metrics %s come from older analysis versions; "
            "re-index the library to refresh them",
            key or "?",
            old,
        )
    return headline
