# R&D judge rubric (`pingala_rnd.judge`, version 0.1.0)

The judge scores every option the Pingala 1 pipeline produces for an R&D scenario. It is
deterministic (no model, no randomness), explainable (every criterion is a plain formula on the
design's geometry, the site and the brief) and bounded: each criterion is in `[0, 1]`.

It is an internal research instrument, not a product score. The designer-facing scores stay the
generator's (`DesignVariant.scores`).

## Inputs

| Input | Where it comes from |
|---|---|
| Ground-truth asks | The scenario's brief generator (`briefs.py`) records what the brief *meant*: height (storeys or level), density (FSI or level), open space (share, "green", central park), trees, car stance, typology. |
| Delivered measures | The variant: floors and heights of non-podium buildings, `fsi_achieved`, `open_space_ratio`, tree cover, central park area, share of pedestrian-only street length, on-street parking, street orientation entropy (form feature), ground coverage. |
| Asked-vs-delivered report | `pingala_intent.gap.brief_gap(intent, variant, site)` (what the product tells the designer). |
| Surroundings | The 60 m band around the site, cut from the collected Data Hub area (buildings with heights, open space, streets). |
| Real samples | The R&D precedent library's form vectors (12 scalar form features), with city and archetype. |

## Criteria

### a. Compliance (hard gate)

`compliance = 1` when the kernel's constraint report passes, else `1 - min(1, V / 5)` where
`V = sum(1 + |actual - limit| / |limit|)` over violations. **Gate:** `gated_total = 0` for a
non-compliant option (Constitution V: a design that breaks a hard constraint never out-ranks one
that does not). Learning and all "best option" statistics use `gated_total`.

### b. Brief fidelity (weight 0.30)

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
`realism = exp(-(d / tau)^2)` with `tau` set so a real sample at the library's median
nearest-neighbour distance scores 0.8.

### e. Liveability (weight 0.20)

The generator's own measures: `0.4 * walkability + 0.3 * open_space + 0.3 * daylight_proxy`.

### f. Diversity (weight 0.10)

Distance of the option's 12 scalar form features to its nearest sibling option, divided by 0.15,
clamped. A set of near-identical options scores low.

## Total

`total = sum(w_k * c_k) / sum(w_k)` over the measurable criteria (weights above);
`gated_total = total` if compliant else `0`.

## LLM judge hook

`LLMJudge` is a protocol for a later second opinion (summary in, criteria out). The only
implementation wired in is `DisabledLLMJudge`, which never calls anything.

## Known limits

- Fidelity trusts the scenario generator's ground truth; typology form checks exist only for
  organic, informal, grid, towers and garden city.
- Context fit rewards resemblance to the surroundings; a brief that deliberately contrasts with its
  context (towers in a low-rise area) loses some context score by design.
- Realism uses the library as it is: 105 areas, many with estimated heights.
