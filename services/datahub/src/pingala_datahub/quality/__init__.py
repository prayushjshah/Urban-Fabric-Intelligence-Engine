"""Automatic quality checks v1 (T021, FR-014, research D8).

Deterministic, explainable rules per layer. Each check returns :class:`FlagSpec` values with a
plain-language message a professional can act on and the evidence behind it (source values,
thresholds). No external AI (FR-005). Persistence lives in :mod:`pingala_datahub.collect`.
"""

from __future__ import annotations

from pingala_datahub.quality.base import FlagSpec, item_view
from pingala_datahub.quality.buildings import check_buildings
from pingala_datahub.quality.land_use import check_land_use
from pingala_datahub.quality.streets import check_streets
from pingala_datahub.quality.tiles import check_missing, check_sparse

__all__ = [
    "FlagSpec",
    "check_buildings",
    "check_land_use",
    "check_missing",
    "check_sparse",
    "check_streets",
    "item_view",
]
