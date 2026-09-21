# R&D judge rubric (`pingala_rnd.judge`, version 0.2.0)

The judge scores every option the Pingala 1 pipeline produces for an R&D scenario. It is
deterministic (no model, no randomness), explainable (every criterion is a plain formula on the
design's geometry, the site and the brief) and bounded: each criterion is in `[0, 1]`.

It is an internal research instrument, not a product score. The designer-facing scores stay the
generator's (`DesignVariant.scores`), which since W3 are measured against the same real places
(`pingala_generator.scoring.ranking`, see "Option ranking" below).

**Version 0.2.0 (W3)** checks brief fidelity on the *measured form* of the result against real
distributions, adds typology-matched realism and a mild, reported cost for unchecked rules. With no
real places loaded (`RealismReference.places` empty) the 0.1.0 formulas below still apply and the
result says `fidelity_method: "delivered-v1"`.

## Inputs

| Input | Where it comes from |
|---|---|
| Ground-truth asks | The scenario's brief generator (`briefs.py`) records what the brief *meant*: height (storeys or level), density (FSI or level), open space (share, "green", central park), trees, car stance, typology. |
| Delivered measures | The variant: floors and heights of non-podium buildings, `fsi_achieved`, `open_space_ratio`, tree cover, central park area, share of pedestrian-only street length, on-street parking, street orientation entropy (form feature), ground coverage. |
| Asked-vs-delivered report | `pingala_intent.gap.brief_gap(intent, variant, site)` (what the product tells the designer). |
| Surroundings | The 60 m band around the site, cut from the collected Data Hub area (buildings with heights, open space, streets). |
| Real samples | The R&D precedent library's form vectors (12 scalar form features), with city and archetype. |
| Real places (v2) | The same library's measured form metrics per place (`samples/<key>/metrics.json`: `form.fsi`, `form.building.coverage`, `form.network.intersection_density`, `form.block.mean_area`, `form.open_space.ratio`, `form.network.orientation_entropy`, `form.height.mean/max/std`, each weighted by its confidence), where the place is (`knowledge.json`: city, region, Koppen zone; `index.json`: bounding box) and its pedestrian street share (`layer_stats.json` lengths). Loaded by `pingala_generator.scoring.reference.places_from_library`. |
| Measured form (v2) | `pingala_generator.scoring.form.measure_form(variant)`: the same quantities on the design (street orientation entropy with the library's own function, mean block area, junction density, coverage, FSI, open share, height mean / max / spread, floors, tower share, share of blocks with a courtyard, use mix, pedestrian street share, street parking, central park). |

## Criteria

### a. Compliance (hard gate)

`compliance = 1` when the kernel's constraint report passes, else `1 - min(1, V / 5)` where
`V = sum(1 + |actual - limit| / |limit|)` over violations. **Gate:** `gated_total = 0` for a
non-compliant option (Constitution V: a design that breaks a hard constraint never out-ranks one
that does not). Learning and all "best option" statistics use `gated_total`.

**Unchecked rules (v2).** Rules a missing site input kept from running
(`constraint_report.unchecked`, RFC-0015) are not violations and never close the gate, but the
total is multiplied by `1 - min(0.2, 0.02 * U)` (`U` = rules not checked), and `unchecked` and
`unchecked_penalty` are reported: an option that could not be fully checked is trusted slightly
less.

### b. Brief fidelity (weight 0.30)

#### v2: on the measured form, against real distributions

Each ground-truth ask becomes a measured-form ask (`judge_asks`) scored by the generator's own ask
scoring (`pingala_generator.scoring.fidelity.score_ask`), so the judge and the option ranking
agree on what "faithful" means. `p` is the design's position (reliability-weighted empirical CDF)
among real places: places comparable to the *site* (its city if at least 5 places are measured,
else its region or climate group, else all) for levels, and *all* places for style cues, which
name a kind of place anywhere. A cue names a quantile `q` (the intent builder's `CUE_QUANTILE`);
towards a high quantile the score is `p / q`, towards a low one `(1 - p) / (1 - q)`; a "typical"
ask scores `1 - |2p - 1|`.

| Ask (ground truth) | Measure | Score |
|---|---|---|
| up to *N* storeys | tallest building's floors | 1 if `floors_max <= N`, else `N / floors_max` |
| *N* to *M* storeys (`min`) | tallest building's floors | `floors_max / min`, capped at 1 |
| high-rise / low-rise | tallest building's height | `q = 0.75` / `q = 0.25`, places like the site |
| mid-rise | mean height | typicality, places like the site |
| FSI *x* | FSI | `1 - |fsi - x| / x` |
| high / low / moderate density | FSI | `q = 0.75` / `q = 0.25` / typicality, places like the site |
| open-space share *p* | open share | `share / p` |
| green | open share | `q = 0.75`, places like the site |
| central park | open share and a central park | `0.5 * (q = 0.9) + 0.5 * [a central park is built]` |
| trees | tree cover | `cover / target`, target = the intent's data-derived tree cover (not scored without it) |
| car-free | pedestrian street share and street parking | `0.5 * (q = 0.9, all places) + 0.5 * [no street parking]` |
| limited cars | pedestrian street share | `q = 0.75`, all places |
| full car access | pedestrian street share | low towards the median (`q = 0.5`), all places |
| organic / medieval / informal typology | street orientation entropy | `q = 0.75`, all places: **a grid (entropy about 0.39) scores about 0** |
| organic typology or `fine_grain` (narrow lanes) | mean block area | `q = 0.25` (small blocks), all places |
| grid typology (or "also grid") | street orientation entropy | `q = 0.1`, all places |
| towers typology | floor-area share in tower typologies (towers in a park, point blocks) | the share itself: **no towers scores 0** |
| courtyard / perimeter block typology | share of blocks with a courtyard | `share / target`, target = the intent's typology-profile courtyard presence |
| garden city | ground coverage | `q = 0.25`, places like the site |
| use mix (`uses_shares`) | floor-area shares (a mixed building counts as homes over a shop) | `1 - total variation distance` |

Per topic the asks are averaged, then the surfacing rule below applies with the v2 topic map
(street pattern, grain, towers, courtyards and coverage count as the report's `typology` topic).

#### v1 (no real places): on delivered numbers

Per ground-truth ask, a delivered score:

| Ask | Score |
|---|---|
| up to *N* storeys | `1 - 1.5 * over - 0.5 * under`, `over = max(0, floors_max - N) / N`, `under = max(0, N/2 - floors_mean) / (N/2)` |
| low-rise | `1 - max(0, floors_max - 4) / 6` |
| mid-rise | mean height inside 12-30 m, linear decay outside |
| high-rise | `max(height_max / 45 m, height_mean / 30 m)` |
| FSI *x* | `1 - |fsi - x| / x` |
| dense / moderate / low density | `fsi / 2.5`; `1 - |fsi - 1.8| / 1.8`; `1 - max(0, fsi - 1.2) / 1.2` |
| open-space share *p* | `ratio / p` (more is not penalised) |
| "green" | `ratio / 0.25` |
| central park | `0.5 * ratio / 0.3 + 0.5 * central_park_area / (0.12 * site area)` |
| trees | `tree_cover / 0.3` |
| car-free | `0.5 * pedestrian_share / 0.5 + 0.5 * [no on-street parking]` |
| limited cars | `pedestrian_share / 0.2` |
| full car access | `(1 - pedestrian_share) / 0.8` |
| typology form | organic / informal: `(entropy - 0.35) / 0.4`; grid: `(0.85 - entropy) / 0.4`; towers: `height_max / 60 m`; garden city: `1 - max(0, coverage - 0.3) / 0.3` |

All clamped to `[0, 1]`. **Surfacing rule** for a shortfall (score < 0.75):

- *explained*: the asked-vs-delivered report lists the topic as `limited` **with a rule reason**
  (e.g. DCPR FSI, the site's height cap) -> score kept, floor 0.5 (holding back for a hard
  constraint is correct behaviour, and the designer was told why);
- *surfaced*: listed as `limited` without a reason -> score kept;
- *silent*: not reported (or reported as met) -> **score halved**. This is also what happens when
  the brief reader missed the ask altogether (e.g. a Hindi brief, "keep vehicles out").

`fidelity` = mean over asks. `silent_gaps` counts the silent ones.

### c. Context fit (weight 0.20)

Mean of the measurable parts:

- **Street continuity**: when the site carries context streets (UPS 1.4.0
  `SiteContext.context.streets`, RFC-0012; the R&D pipeline fills them from the area since the
  kernel 0.5.0 merge) the kernel's own `block_metrics.street_continuity` is used
  (`continuity_source: "kernel"`). Otherwise the judge's vector version: context street stubs =
  points where streets outside the site (>= 10 m outside) reach the site edge (merged within
  12 m); a stub is *continued* when a design street passes within 15 m
  (`continuity_source: "rnd-vector"`). `continuity = continued / stubs` (not measurable without
  stubs). The 2026-09-21 training run predates the merge and used the vector version throughout.
- **Metric fit to the 60 m ring**: Urban OpenGen's six conditioning metrics (coverage, green share,
  street share, mean height, FAR with 3 m floors, equivalent building side `4A/P`), computed on
  vectors for the site (design) and the ring (context).
  `metric_fit = exp(-mean_k |design_k - ring_k| / SD_k)` with OpenGen's corpus SDs.

### d. Realism (weight 0.20)

The design is re-analysed with the precedent library's own analysis catalogue
(`pingala_analysis.form.vector.form_vector` on `AnalysisContext.from_design_variant`). Reference
samples: those of the scenario typology's archetype or the same city (all samples when fewer than
3). `d` = mean Euclidean distance of the 12 scalar features to the 3 nearest reference samples;
`realism_nn = exp(-(d / tau)^2)` with `tau` set so a real sample at the library's median
nearest-neighbour distance scores 0.8.

**v2:** `realism = mean(realism_nn, typicality)`, where `typicality` is the mean of
`1 - |2p - 1|` over FSI, coverage, mean block area, junction density, street orientation entropy,
mean height, tallest height, height spread and open share, each positioned among the real places
of the matching typology (the scenario archetype's places, when at least 5 are measured), else
among places comparable to the site. Per-measure parts and their scope are reported
(`realism_parts`).

### e. Liveability (weight 0.20)

The generator's own measures: `0.4 * walkability + 0.3 * open_space + 0.3 * daylight_proxy`.

### f. Diversity (weight 0.10)

Distance of the option's 12 scalar form features to its nearest sibling option, divided by 0.15,
clamped. A set of near-identical options scores low.

### Breathability

Light and air between buildings (the kernel's `metrics.buildable.breathability`, RFC-0013) is a
quarter of liveability and reported on its own. Our data has no measured distribution of it, so
it is the kernel's measure, not a position.

## Total

`total = (sum(w_k * c_k) / sum(w_k)) * (1 - unchecked_penalty)` over the measurable criteria
(weights above); `gated_total = total` if compliant else `0`.

## Option ranking (product, W3)

The generator ranks options with the same measured form and real places
(`pingala_generator.scoring`, audit row #23): yield = position of FSI, walkability = mean of the
positions of junction density and of small blocks, open space = position of the open share,
realism = typicality, all among places comparable to the site; character match = brief fidelity
on the measured form (above; typicality when the brief asked nothing measurable); light =
breathability; context fit = street continuity. Weights come from the brief: one default unit per
objective, plus one unit per measurable brief ask for fidelity and per density / open-space /
walking ask for yield / open space / walkability, normalised, each with its source and reasons in
`metrics.block_metrics.ranking.weights`. Compliance stays a gate. Without a library the pre-W3
formulas apply and the ranking says `method: "no-reference-data"`.

## Data sources

| Source | Licence / terms | Used for |
|---|---|---|
| Analysed precedent library (`LIBRARY_DIR`; OpenStreetMap and Overture via the Data Hub) | ODbL-1.0 (derived metrics only); Overture CDLA-Permissive-2.0 | real distributions (v2 fidelity, realism, ranking) |
| Library form vectors | as above | nearest-neighbour realism |
| Library layer statistics (`layer_stats.json`) | ODbL-1.0 (derived statistics) | pedestrian street share distribution |
| Intent data-derived targets (typology profiles, tree cover) | as recorded in each value's `data_ref` | courtyard and tree targets |
| Data Hub surroundings band | as recorded per area | context fit |

## LLM judge hook

`LLMJudge` is a protocol for a later second opinion (summary in, criteria out). The only
implementation wired in is `DisabledLLMJudge`, which never calls anything.

## Known limits

- v2 positions heights among places whose heights are partly estimated (reliability-weighted).
  Mumbai places' measured junction density is far above what the kernel builds, so walkability
  positions on the Mumbai demo site are near 0 for every option (a real gap, not a scoring bug).

- Fidelity trusts the scenario generator's ground truth; typology form checks exist only for
  organic, informal, grid, towers and garden city.
- Context fit rewards resemblance to the surroundings; a brief that deliberately contrasts with its
  context (towers in a low-rise area) loses some context score by design.
- Realism uses the library as it is: 105 areas, many with estimated heights.
