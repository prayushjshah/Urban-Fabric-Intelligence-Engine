"""Base form (morphology) analyses. Importing this package registers them."""

from pingala_analysis.form import blocks, buildings, network, streets
from pingala_analysis.form.vector import FEATURE_INDEX, FEATURE_INDEX_VERSION, form_vector

__all__ = [
    "FEATURE_INDEX",
    "FEATURE_INDEX_VERSION",
    "blocks",
    "buildings",
    "form_vector",
    "network",
    "streets",
]
