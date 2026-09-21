# W3: option ranking against real places, judge v2

Date: 2026-09-22. Wave W3 of `docs/integration/data-driven-plan.md`: audit row #23 (option
ranking) and the R&D judge v2. Kernel 0.7.0 and UPS 1.8.0 unchanged (no schema change: the
ranking record lives in the untyped `metrics.block_metrics.ranking` carrier).

How to reproduce (rule reader, no model; the Data Hub copy is opened read-only):

```
LIBRARY_DIR=<main checkout>/data/cache/library \
  uv run python -m benchmarks.runner.w3_ranking --out docs/research/w3/w3-ranking.json
```

## Ranking method (`services/generator/src/pingala_generator/scoring/`)

- `reference.py`: the analysed library's places with their measured form metrics
  (`samples/<key>/metrics.json`, weighted by each metric's confidence), city / region / climate
  (`knowledge.json`) and pedestrian street share (`layer_stats.json`). Comparable places follow
  the plan's hierarchy: the site's city (nearest place within 50 km) with at least 5 measured
  places, else region or climate group, else all. On the Mumbai demo site: Mumbai, 9 places.
- `form.py`: the design's measured form, the same quantities (street orientation entropy with the
  library's own function, mean block area, junction density, coverage, FSI, open share, height
  mean / max / spread, tower share, courtyard blocks, use mix, pedestrian share).
- `ranking.py`: objectives are positions (weighted empirical CDF) among comparable places:
  yield = FSI; walkability = junction density and small blocks; open space = open share;
  realism = typicality; character match = brief fidelity on the measured form
  (`fidelity.py`); light = the kernel's breathability; context fit = street continuity.
- Weights: one default unit per objective (brief silent: equal), plus one unit per measurable brief
  ask for fidelity, and per density / open-space / walking ask for yield / open space /
  walkability; normalised; each weight records `source` (`brief` or `default`) and `because`.
- Compliance stays a gate (`rank_key`). Without a library, the pre-W3 formulas run and the ranking
  says `method: "no-reference-data"`.

## Results: Mumbai demo site, 8 options, seed 1

Both studies (old ranking, new ranking) ran the same NSGA-II search. Every option is scored both
ways, and judged by judge v2's brief fidelity (ground-truth asks from the brief text,
`benchmarks/runner/w3_ranking.py:ASKS`).

| Brief | Ranking, place | Option | Old overall | New overall | Judge v2 fidelity | Asks (judge) | Measured form |
|---|---|---|---|---|---|---|---|
| courtyard | old #1 | Option 10 | **0.688** | 0.552 | 0.744 | cars 0.62, courtyards 0.73, grain 0.63, height 1 | FSI 1.16, pedestrian share 0 |
| | old #2 | As briefed | 0.685 | 0.554 | 0.744 | cars 0.62, courtyards 0.73, grain 0.63, height 1 | FSI 1.13, pedestrian share 0 |
| | old #3 | Option 8 | 0.677 | 0.538 | 0.737 | cars 0.62, courtyards 0.79, grain 0.55, height 1 | FSI 1.12, pedestrian share 0 |
| | new #1 | Option 12 | 0.659 | **0.574** | **0.831** | cars 0.97, courtyards 0.73, grain 0.63, height 1 | FSI 1.13, pedestrian share 0.16 |
| | new #2 | Option 4 | 0.669 | 0.560 | 0.738 | cars 0.62, courtyards 0.69, grain 0.65, height 1 | FSI 1.15, pedestrian share 0 |
| | new #3 | Option 5 | 0.679 | 0.555 | 0.805 | cars 0.96, courtyards 0.71, grain 0.54, height 1 | FSI 1.17, pedestrian share 0.15 |
| medieval | old #1 | Option 8 | **0.786** | 0.742 | 0.880 | cars 1, grain 1, street pattern 0.64 | FSI 1.44, entropy 0.737 |
| | old #2 | Option 3 | 0.780 | 0.770 | 0.923 | cars 1, grain 1, street pattern 0.77 | FSI 1.22, entropy 0.759 |
| | old #3 | Option 13 | 0.777 | 0.761 | 0.935 | cars 1, grain 1, street pattern 0.81 | FSI 1.29, entropy 0.773 |
| | new #1 | Option 11 | 0.779 | **0.782** | **0.932** | cars 1, grain 1, street pattern 0.80 | FSI 1.09, entropy 0.768 |
| | new #2 | Option 4 | 0.732 | 0.761 | 0.880 | cars 1, grain 1, street pattern 0.64 | FSI 0.89, entropy 0.737 |
| | new #3 | Option 14 | 0.732 | 0.757 | 0.980 | cars 1, grain 1, street pattern 0.94 | FSI 0.96, entropy 0.829 |
| towers | old #1 = new #1 | Option 10 | **0.691** | **0.749** | 0.962 | height 1, at least 20 storeys 1, central park 1, towers 0.95, uses 0.86 | FSI 1.18, 26 floors |
| | old #2 | Option 14 | 0.691 | 0.740 | 0.972 | ... towers 0.95, uses 0.97, at least 20 storeys 0.95 | FSI 1.08, 19 floors |
| | old #3 / new #2 | Option 2 | 0.688 | 0.743 | 0.950 | ... towers 0.90, uses 0.85 | FSI 1.17, 24 floors |
| | new #3 | Option 4 | 0.666 | 0.740 | 0.976 | ... towers 0.96, uses 0.92 | FSI 0.92, 26 floors |

Weights (new ranking, from the brief): courtyard: brief fidelity 0.41 (6 asks), walkability 0.29
(car-free, pedestrian priority, lanes, market), the other five 0.06 each (default). Medieval:
fidelity 0.40 (3 asks), the other six 0.10 each (default). Towers: fidelity 0.40, open space 0.20
(green, central park), yield 0.13 (towers), the other four 0.07 each (default).

**Reading.** The chosen best option is the more brief-faithful one on courtyard (0.744 -> 0.831:
the new winner is the one that actually builds pedestrian streets) and medieval (0.880 -> 0.932:
more winding streets), and the same option on towers (already the best-fitting tower layout).
The trade-off is explicit: the medieval brief says nothing about density, so yield weighs 0.10
and the new winner's FSI is 1.09 against the old winner's 1.44 (data target 2.25, DCPR 2.4).

## Judge v2 (`services/rnd/src/pingala_rnd/judge.py`, rubric `docs/rnd/judge.md`)

Fidelity on the measured form against real distributions (organic -> street orientation entropy
at the upper quartile of all places: a grid scores about 0; towers -> floor area in tower
typologies: none scores 0), realism = mean of the nearest-neighbour score and the typicality among
the matching typology's places, unchecked rules cost `min(0.2, 0.02 * U)` of the total and are
reported, breathability stays in liveability.
