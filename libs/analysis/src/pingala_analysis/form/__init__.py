"""Base form (morphology) analyses. Importing this package registers them."""

from pingala_analysis.form import blocks, buildings, network, streets
from pingala_analysis.form.vector import (
    FEATURE_INDEX,
    FEATURE_INDEX_VERSION,
    feature_analysis_versions,
    form_vector,
)

__all__ = [
    "FEATURE_INDEX",
    "FEATURE_INDEX_VERSION",
    "blocks",
    "buildings",
    "feature_analysis_versions",
    "form_vector",
    "network",
    "streets",
]
