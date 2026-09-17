# Golden-site regression report

- Generated: 2026-09-17T07:07:55Z
- Provider: `mock` (analysis catalogue 0.1.0)
- Mean score: **0.394** across 10 sites (24/60 checks; 18 hard failures)
- Regressions vs previous report: **0**

> Mock provider: scores exercise the harness only, not design quality.

## Sites

| Site | Score | Passed | Hard failures |
|---|---|---|---|
| GS-01 | 0.571 | 4/7 | `form.fsi` |
| GS-02 | 0.571 | 4/7 | `form.fsi`, `form.height.max` |
| GS-03 | 0.333 | 2/6 | `form.height.max` |
| GS-04 | 0.400 | 2/5 | `form.fsi` |
| GS-05 | 0.167 | 1/6 | `form.fsi` |
| GS-06 | 0.167 | 1/6 | `form.building.coverage`, `form.fsi`, `form.height.max` |
| GS-07 | 0.400 | 2/5 | `form.building.coverage`, `form.fsi` |
| GS-08 | 0.667 | 4/6 | `form.fsi`, `form.height.max` |
| GS-09 | 0.500 | 3/6 | `form.fsi`, `form.height.max` |
| GS-10 | 0.167 | 1/6 | `form.building.coverage`, `form.fsi`, `form.height.max` |

### GS-01

| Metric | Value | Range | Hard | Result |
|---|---|---|---|---|
| `form.block.mean_area` | 7380.000 | 1500 to 6000 | no | FAIL |
| `form.building.coverage` | 0.556 | 0.35 to 0.6 | yes | pass |
| `form.fsi` | 2.844 | 1.6 to 2.5 | yes | FAIL |
| `form.height.max` | 22.400 | 9 to 24 | yes | pass |
| `form.open_space.ratio` | 0.061 | 0.1 to 0.25 | no | FAIL |
| `form.street.hw_ratio` | 1.778 | 1 to 2.5 | no | pass |
| `form.street.median_width` | 9.000 | 5 to 12 | no | pass |

### GS-02

| Metric | Value | Range | Hard | Result |
|---|---|---|---|---|
| `form.block.mean_area` | 2253.067 | 600 to 3000 | no | pass |
| `form.building.coverage` | 0.573 | 0.4 to 0.6 | yes | pass |
| `form.fsi` | 2.969 | 1.2 to 1.8 | yes | FAIL |
| `form.height.max` | 22.400 | 6 to 16 | yes | FAIL |
| `form.open_space.ratio` | 0.086 | 0.08 to 0.2 | no | pass |
| `form.street.hw_ratio` | 1.778 | 1.2 to 3 | no | pass |
| `form.street.median_width` | 9.000 | 3 to 7.5 | no | FAIL |

### GS-03

| Metric | Value | Range | Hard | Result |
|---|---|---|---|---|
| `form.building.coverage` | 0.556 | 0.3 to 0.5 | no | FAIL |
| `form.fsi` | 2.844 | 2.5 to 4 | yes | pass |
| `form.height.max` | 22.400 | 24 to 70 | yes | FAIL |
| `form.network.intersection_density` | 74.534 | 80 to 250 | no | FAIL |
| `form.open_space.ratio` | 0.061 | 0.12 to 0.25 | no | FAIL |
| `form.street.median_width` | 9.000 | 9 to 18 | no | pass |

### GS-04

| Metric | Value | Range | Hard | Result |
|---|---|---|---|---|
| `form.building.coverage` | 0.606 | 0.2 to 0.4 | no | FAIL |
| `form.fsi` | 3.084 | 1.2 to 2.25 | yes | FAIL |
| `form.height.max` | 22.400 | 12 to 40 | yes | pass |
| `form.open_space.ratio` | 0.073 | 0.25 to 0.45 | no | FAIL |
| `form.street.median_width` | 9.000 | 9 to 18 | no | pass |

### GS-05

| Metric | Value | Range | Hard | Result |
|---|---|---|---|---|
| `form.block.mean_area` | 15375.000 | 4000 to 15000 | no | FAIL |
| `form.building.coverage` | 0.556 | 0.25 to 0.45 | no | FAIL |
| `form.fsi` | 2.844 | 1.5 to 2.5 | yes | FAIL |
| `form.height.max` | 22.400 | 15 to 45 | yes | pass |
| `form.network.intersection_density` | 24.000 | 40 to 120 | no | FAIL |
| `form.open_space.ratio` | 0.061 | 0.15 to 0.3 | no | FAIL |

### GS-06

| Metric | Value | Range | Hard | Result |
|---|---|---|---|---|
| `form.building.coverage` | 0.577 | 0.15 to 0.33 | yes | FAIL |
| `form.fsi` | 3.045 | 0.4 to 0.8 | yes | FAIL |
| `form.height.max` | 22.400 | 4 to 9.5 | yes | FAIL |
| `form.network.orientation_entropy` | 0.387 | 0.6 to 1 | no | FAIL |
| `form.open_space.ratio` | 0.094 | 0.2 to 0.5 | no | FAIL |
| `form.street.median_width` | 9.000 | 4.5 to 9 | no | pass |

### GS-07

| Metric | Value | Range | Hard | Result |
|---|---|---|---|---|
| `form.building.coverage` | 0.557 | 0.12 to 0.35 | yes | FAIL |
| `form.fsi` | 2.837 | 0.5 to 1.2 | yes | FAIL |
| `form.height.max` | 22.400 | 8 to 25 | yes | pass |
| `form.open_space.ratio` | 0.064 | 0.3 to 0.6 | no | FAIL |
| `form.street.median_width` | 9.000 | 6 to 15 | no | pass |

### GS-08

| Metric | Value | Range | Hard | Result |
|---|---|---|---|---|
| `form.building.coverage` | 0.556 | 0.5 to 0.75 | no | pass |
| `form.fsi` | 2.844 | 1.4 to 2 | yes | FAIL |
| `form.height.max` | 22.400 | 9 to 21 | yes | FAIL |
| `form.open_space.ratio` | 0.061 | 0.05 to 0.15 | no | pass |
| `form.street.hw_ratio` | 1.778 | 1.2 to 3 | no | pass |
| `form.street.median_width` | 9.000 | 4 to 9 | no | pass |

### GS-09

| Metric | Value | Range | Hard | Result |
|---|---|---|---|---|
| `form.block.mean_area` | 2435.400 | 1500 to 5000 | no | pass |
| `form.building.coverage` | 0.556 | 0.5 to 0.65 | yes | pass |
| `form.fsi` | 2.844 | 1.3 to 1.8 | yes | FAIL |
| `form.height.max` | 22.400 | 7 to 13 | yes | FAIL |
| `form.open_space.ratio` | 0.061 | 0.08 to 0.18 | no | FAIL |
| `form.street.median_width` | 9.000 | 4.5 to 9 | no | pass |

### GS-10

| Metric | Value | Range | Hard | Result |
|---|---|---|---|---|
| `form.block.mean_area` | 12300.000 | 3000 to 12000 | no | FAIL |
| `form.building.coverage` | 0.556 | 0.2 to 0.4 | yes | FAIL |
| `form.fsi` | 2.844 | 0.8 to 1.5 | yes | FAIL |
| `form.height.max` | 22.400 | 6 to 15 | yes | FAIL |
| `form.open_space.ratio` | 0.061 | 0.25 to 0.4 | no | FAIL |
| `form.street.median_width` | 9.000 | 7.5 to 18 | no | pass |
