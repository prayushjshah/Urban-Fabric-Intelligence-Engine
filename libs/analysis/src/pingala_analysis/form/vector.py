"""FormVector builder.

The feature index is ONE ordered list (``FEATURE_INDEX``). It is append-only: adding, removing or
reordering features requires bumping ``FEATURE_INDEX_VERSION`` (and re-indexing stored vectors).
"""

from __future__ import annotations

from itertools import pairwise
from typing import Any

from pingala_schema import UPS_VERSION, validate

from pingala_analysis.context import AnalysisContext
from pingala_analysis.form.streets import WIDTH_BIN_EDGES
from pingala_analysis.registry import CATALOGUE_VERSION, analysis_versions, get, run

FEATURE_INDEX_VERSION = "0.1.0"
SCHEMA_VERSION = UPS_VERSION  # stamped on vectors; follows the UPS bindings (RFC-0005)

SCALAR_FEATURES: tuple[str, ...] = (
    "form.block.mean_area",
    "form.block.shape_compactness",
    "form.street.median_width",
    "form.network.intersection_density",
    "form.building.coverage",
    "form.fsi",
    "form.height.mean",
    "form.height.std",
    "form.height.max",
    "form.open_space.ratio",
    "form.street.hw_ratio",
    "form.network.orientation_entropy",
)
DISTRIBUTION_FEATURE = "form.street.width_distribution"

FEATURE_INDEX: tuple[str, ...] = SCALAR_FEATURES + tuple(
    f"{DISTRIBUTION_FEATURE}[{lo:g}-{hi:g}]" for lo, hi in pairwise(WIDTH_BIN_EDGES)
)


def feature_analysis_versions() -> dict[str, str]:
    """Version of every analysis behind a ``FEATURE_INDEX`` entry
    (``VersionStamp.analysis_versions``, RFC-0005), so vectors made before and after an analysis
    fix can be told apart."""
    return analysis_versions([*SCALAR_FEATURES, DISTRIBUTION_FEATURE])


def default_version_stamp() -> dict[str, Any]:
    """``{schema, analysis_catalogue (deprecated, kept until UPS 2.0), analysis_versions}``."""
    return {
        "schema": SCHEMA_VERSION,
        "analysis_catalogue": CATALOGUE_VERSION,
        "analysis_versions": feature_analysis_versions(),
    }


def form_vector(
    ctx: AnalysisContext, version_stamp: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Run the base form analyses and return a schema-valid, normalised UPS ``FormVector``.

    ``version_stamp`` entries override the defaults; ``analysis_versions`` is always recorded."""
    features: list[float] = []
    mask: list[bool] = []
    for analysis_id in SCALAR_FEATURES:
        mv = run(analysis_id, ctx)
        features.append(round(get(analysis_id).normalisation.apply(mv["scalar"]), 6))
        mask.append(bool(mv["estimated"]))
    dist = run(DISTRIBUTION_FEATURE, ctx)
    for share in dist["distribution"]["counts"]:
        features.append(round(min(1.0, max(0.0, share)), 6))
        mask.append(bool(dist["estimated"]))
    if len(features) != len(FEATURE_INDEX):
        raise RuntimeError("feature vector length does not match FEATURE_INDEX")
    fv: dict[str, Any] = {
        "subject_id": ctx.subject_id,
        "features": features,
        "feature_index_version": FEATURE_INDEX_VERSION,
        "estimated_mask": mask,
        "version_stamp": {**default_version_stamp(), **(version_stamp or {})},
    }
    validate("FormVector", fv)
    return fv
