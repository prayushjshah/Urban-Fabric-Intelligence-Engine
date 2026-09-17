"""Shared fixtures: canonical intent/site plus an irregular, multipart-free golden-style site."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from pingala_schema import factories as f


@pytest.fixture
def intent() -> dict[str, Any]:
    return f.design_intent("GS-01", "confirmed")


@pytest.fixture
def site() -> dict[str, Any]:
    return f.site_context("GS-01")


@pytest.fixture
def irregular_site() -> dict[str, Any]:
    """A 9-ha pentagon-ish site with a skewed edge (tests non-rectangular handling)."""
    s = copy.deepcopy(f.site_context("GS-IRR"))
    x0, y0 = f.ORIGIN
    ring = [
        [x0, y0],
        [x0 + 360, y0 + 40],
        [x0 + 330, y0 + 260],
        [x0 + 120, y0 + 310],
        [x0 - 20, y0 + 180],
        [x0, y0],
    ]
    s["boundary"] = {"type": "Polygon", "coordinates": [ring]}
    s["area_ha"] = 9.1
    s["buildable_envelope"]["footprint"] = {"type": "MultiPolygon", "coordinates": [[ring]]}
    return s
