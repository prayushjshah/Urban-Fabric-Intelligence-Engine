"""Synthetic rows for the model tests.

The tests never call a hosted model and never read the real corpus off ``D:``: they build a small
table from a known function, so a failure means the code is wrong rather than the data having moved.
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture
def synthetic_rows() -> list[dict[str, Any]]:
    """400 rows over 40 scenarios from a known function of two features, plus noise.

    ``fsi`` rises with height and coverage; ``spacing_violations`` appears only in a corner of the
    space; compliance fails when the FSI is over the cap. All of it is learnable, so a
    model that cannot fit this table is broken.
    """
    import numpy as np
    from pingala_surrogate import corpus
    from pingala_surrogate.features import FEATURE_NAMES

    rng = np.random.default_rng(7)
    rows: list[dict[str, Any]] = []
    for scenario in range(40):
        split = "heldout" if scenario % 5 == 0 else "train"
        for sample in range(10):
            height = float(rng.uniform(6, 60))
            coverage = float(rng.uniform(0.1, 0.8))
            area = float(rng.uniform(5_000, 120_000))
            fsi = 0.05 * height * coverage + 0.2
            open_share = max(0.0, 0.7 - coverage - 0.002 * height)
            daylight = float(np.clip(1.1 - height / 80.0, 0.0, 1.0))
            spacing = 3.0 if (height > 35 and coverage > 0.45) else 0.0
            comply = 0.0 if fsi > 1.2 else 1.0
            values: dict[str, float | None] = dict.fromkeys(FEATURE_NAMES, 0.0)
            values["p_massing_height_mean"] = height
            values["p_massing_ground_coverage"] = coverage
            values["site_area_m2"] = area
            values["site_log_area"] = float(np.log(area))
            values["cap_fsi_max"] = 1.2
            rows.append(
                corpus.row(
                    scenario_id=f"S{scenario:03d}",
                    site_id=f"site:{scenario}",
                    split=split,
                    sample_kind="wide_sobol",
                    sample_index=sample,
                    seed=scenario * 100 + sample,
                    label="test",
                    kernel_version="0.9.0",
                    features=values,
                    targets={
                        "fsi": fsi + float(rng.normal(0, 0.01)),
                        "open_space_share": open_share,
                        "daylight_proxy": daylight,
                        "spacing_violations": spacing,
                        "street_continuity": None,
                        "intersection_density": 40.0 + coverage * 60.0,
                        "hard_rule_compliance": comply,
                    },
                    failures={
                        "spacing": 1.0 if spacing else 0.0,
                        "code": 1.0 - comply,
                        "fsi_miss": 1.0 if abs(fsi - 1.5) / 1.5 > 0.15 else 0.0,
                        "connectivity": 0.0,
                        "daylight": 1.0 if daylight < 0.45 else 0.0,
                    },
                    wall_time_s=0.5,
                )
            )
    return rows
