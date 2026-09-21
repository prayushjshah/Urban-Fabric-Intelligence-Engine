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

## From the density-hierarchy / modes wave (`c044622`, RFC-0018, constitution 2.2.0)

### Data

| Gap | Why it matters | Evidence |
|---|---|---|
| No sale rates (the IGR stage is empty) | Revenue briefs can't become floor area; they are shown as "not considered: no data" | density README |
| No population layers (GHSL / WorldPop: 0 items) | People per floor area comes from 8 Ahmedabad CEPT cases only (homes n=7, persons n=8) | density README |
| Mumbai surrounding heights are 1% measured | The surroundings tier falls back to library heights | density README |
| The library's maximum FSI is 4.86 (Hudson Yards) | No data supports very dense (FSI ~7) tower briefs | density README |
| `form.fsi` confidence is about 0.5 on most South Asian places | The heights behind these FSI values are modelled, not measured | density README |

### Interface

| Gap | Why it matters | Evidence |
|---|---|---|
| DCPR baseline is base Table 12 only | Scheme FSI waits for the owner's DCPR engine at the `baseline_fsi` seam (`libs/codepacks/.../baseline.py`) | RFC-0018 |
| The "street width" feel dimension is read but not applied | It is recorded as a `no_data` step | density README |
| `Builder.build(mode=)` defaults to Comply | R&D and benchmark callers differ from the API path, which defaults to Explore | density report |

### System behaviour

| Gap | Why it matters | Evidence |
|---|---|---|
| Explore reaches only 26–58% of the FSI target on the Mumbai demo site | Kernel typology character-height caps and the code-gated FSI moves (courtyard rings, amalgamation, podiums run only with a code pack) hold it back; this is addressed by the volume-conservation wave | density README table |
| Explore drops the DCPR open-space minimum, so public open space falls to 4–7% on some briefs | The data targets for open space are low | density README |

### Architecture

| Gap | Why it matters | Evidence |
|---|---|---|
| The kernel builds a second limits view and re-runs the code check for the baseline | This is a double evaluation; the code check needs a proper mode parameter | density report |
| `gap.py` reasons from the site's hard constraints, not the variant's own report | It can disagree with the mode the design was built in | density report |

### Logical flow

| Gap | Why it matters | Evidence |
|---|---|---|
| The feel lexicon's directions are hand-set; an LLM reading can differ from the rules fallback | Different readers can land on different tiers | density report |
| The chat-edit "limited by the building rules" flag has not been checked end to end in Explore | Users may see a stale limit | density report |

### UI

| Gap | Why it matters | Evidence |
|---|---|---|
| The web does not render `massing.fsi_basis`/`fsi_target` provenance; "Why?" covers buildings only | The target hierarchy is invisible to users | `WhyDrawer.tsx` |
| "Explore mode" collides with the existing "Explore cities" route | The same word means two different things | density report |
| The mode switch lives only on Describe | Users can't switch mode from later steps | density report |

## From the volume / height policy / previews wave

Pending.

## From W4 (500 scenarios, audit v2, end-to-end)

Pending.
