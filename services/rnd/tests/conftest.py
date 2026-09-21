"""Synthetic areas (no D: access): a regular street grid with blocks, buildings and a park."""

from __future__ import annotations

import numpy as np
import pytest
from pingala_rnd.areas import Area, Building, Street
from pingala_rnd.judge import RealismReference, RealSample
from shapely.geometry import LineString, box

#: A 600 m tile in Mumbai's UTM zone (Dadar, so the DCPR pack applies) and one in Paris's.
MUMBAI = ("EPSG:32643", 272600.0, 2104000.0, "Mumbai")
PARIS = ("EPSG:32631", 452000.0, 5411000.0, "Paris")


def grid_area(where: tuple[str, float, float, str], key: str = "test-area") -> Area:
    crs, x0, y0, city = where
    size, step, width = 600.0, 100.0, 12.0
    tile = box(x0, y0, x0 + size, y0 + size)
    area = Area(key=key, name=f"{city} - Test grid", city=city, crs=crs, tile=tile,
                data_status="provisional", treated_as_validated=True)
    for i in range(7):
        v = x0 + i * step
        h = y0 + i * step
        area.streets.append(Street(LineString([(v, y0), (v, y0 + size)]), width, "residential"))
        area.streets.append(Street(LineString([(x0, h), (x0 + size, h)]), width, "residential"))
    for i in range(6):
        for j in range(6):
            bx, by = x0 + i * step + width / 2, y0 + j * step + width / 2
            block = box(bx, by, bx + step - width, by + step - width)
            area.blocks.append(block)
            if (i, j) == (2, 2):
                area.open_space.append(block)
                continue
            for k in range(3):
                fp = box(bx + 4 + k * 28, by + 4, bx + 26 + k * 28, by + 20)
                area.buildings.append(Building(fp, 9.0 + 3 * ((i + j + k) % 4), True))
    return area


@pytest.fixture(scope="session")
def mumbai_area() -> Area:
    return grid_area(MUMBAI, "mumbai-test")


@pytest.fixture(scope="session")
def paris_area() -> Area:
    return grid_area(PARIS, "paris-test")


@pytest.fixture(scope="session")
def reference() -> RealismReference:
    rng = np.random.default_rng(3)
    samples = [
        RealSample(f"s{i}", "Paris" if i % 2 else "Mumbai",
                   ("organic", "perimeter_grid", "dense_mixed", "garden_city")[i % 4],
                   rng.uniform(0.2, 0.8, 12))
        for i in range(12)
    ]
    return RealismReference.build(samples)
