# Next package: consolidated gap list (draft, accumulating)

This list is built from the "Gaps found" sections of each integration wave (plan: `docs/integration/data-driven-plan.md`, package model). It is finalised at the end of W4 for the owner's review.

Categories: **data**, **interface** (schema / API contracts), **system behaviour**, **architecture**, **UI**, **logical flow across layers**. Each item gives why it matters and its evidence.

## Owner-provided inputs expected

- **Owner's DCPR engine repository** (FSI system, Reg. 33 schemes, fungible, TDR), to integrate directly. Until then the DCPR baseline is base Table 12 only, and is labelled so.
- **Data resources and methodology** for:
  - household and dwelling size;
  - sale rates and construction costs;
  - zoning/FAR maps;
  - a corpus linking "feel" words to form;
  - climate.

  See the chat of 2026-09-22 and `docs/roadmap/backlog.md`.

## From W3 (ranking + judge v2, `1d2b0cc`)

### Data

| Gap | Why it matters | Evidence |
|---|---|---|
| Mumbai junction density: 251–285 per km² in real places, about 100 in designs | Every option's walkability percentile is 0, so walkability cannot tell options apart on the demo site | W3 report |
| Mumbai median open share is 0.024, against the 25% DCPR recreational minimum | The open-space objective saturates and does nothing there | W3 report |
| Mumbai maximum heights are clustered and partly estimated | Height percentiles are coarse | W3 report |
| 44 of 105 library places have no mapped pedestrian streets | Car-free and pedestrian cues are weak | W3 report |
| Precedents with stale analysis versions (barcelona-eixample, mumbai-fort, pune-kasba) | Their FSI comes from an older analysis; the library needs re-indexing | W3 report |

### Interface

| Gap | Why it matters | Evidence |
|---|---|---|
| UPS `Scores` has no typed fields for realism, fidelity, weights or positions | These live untyped in `block_metrics.ranking`; they need an additive RFC | W3 report |
| BriefSignals has no minimum storeys | "20–30 storeys" becomes a maximum of 30 only | W3 report |
| No brief signal for spacing asks ("generous gaps") | The light-and-air weight can never come from the brief | W3 report |

### System behaviour

| Gap | Why it matters | Evidence |
|---|---|---|
| A pedestrian-only courtyard brief's as-briefed option has 0 pedestrian streets | The intent asks for a 0.25 pedestrian share; only some options reach 0.16 | W3 report |
| The towers "residential" brief still places 12–16% civic floor area | The design contradicts the brief | W3 report |
| Little Pareto pressure with 7 objectives and 8 options | Ranking may not separate options well (a risk; front sizes not measured) | W3 report |
| When the brief says nothing about density, yield weighs 0.10, so the medieval winner's FSI is 1.09 against a 1.44 option (data target 2.25) | Ranking should score closeness to the target FSI, not raw yield. This interacts with the density hierarchy (primary/secondary/tertiary target) | W3 report |

### Architecture

| Gap | Why it matters | Evidence |
|---|---|---|
| The generator re-implements site location and cue quantiles copied from `pingala_intent/estimate.py:80-106` | These should live in one shared "places" module | W3 report |
| R&D ranking uses the settings' `LIBRARY_DIR`, while the judge uses the workspace library | The two can differ | W3 report |

### Logical flow

| Gap | Why it matters | Evidence |
|---|---|---|
| The ranking re-derives brief asks from `brief_reading.signals` | The builder and the ranking can drift apart; the intent should carry a typed ask list | W3 report |
| The brief-gap report (`gap.py:30`) has no street-pattern, grain, courtyard or uses topics | The judge maps them to "typology", so a courtyard or grain shortfall can count as "explained" by an unrelated reason | W3 report |

### UI

| Gap | Why it matters | Evidence |
|---|---|---|
| The "Character" option-card label now means brief fidelity | The label no longer matches what it shows | W3 report |
| Option cards don't say why an option ranks where it does | Users can't see the weights or their sources (possibly fine under progressive disclosure) | W3 report |

## From the density-hierarchy / modes wave

Pending.

## From the volume / height policy / previews wave

Pending.

## From W4 (500 scenarios, audit v2, end-to-end)

Pending.
