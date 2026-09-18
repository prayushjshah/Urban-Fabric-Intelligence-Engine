"""Extensible analysis catalogue (form, environment, spatial, access, socio-economic).

The same code runs in M2 (library fingerprints) and M7 (variant re-analysis)::

    from pingala_analysis import AnalysisContext, form_vector, run
    ctx = AnalysisContext.from_design_variant(variant, site_context)
    run("form.fsi", ctx)  # -> UPS MetricValue dict
    form_vector(ctx)      # -> UPS FormVector dict
"""

from pingala_analysis.context import AnalysisContext, Building, Street
from pingala_analysis.form import (
    FEATURE_INDEX,
    FEATURE_INDEX_VERSION,
    feature_analysis_versions,
    form_vector,
)
from pingala_analysis.registry import (
    CATALOGUE_VERSION,
    Analysis,
    AnalysisError,
    Distribution,
    Normalisation,
    Result,
    analysis_versions,
    catalogue,
    get,
    ids,
    register,
    run,
    run_many,
)

__all__ = [
    "CATALOGUE_VERSION",
    "FEATURE_INDEX",
    "FEATURE_INDEX_VERSION",
    "Analysis",
    "AnalysisContext",
    "AnalysisError",
    "Building",
    "Distribution",
    "Normalisation",
    "Result",
    "Street",
    "analysis_versions",
    "catalogue",
    "feature_analysis_versions",
    "form_vector",
    "get",
    "ids",
    "register",
    "run",
    "run_many",
]
