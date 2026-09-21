# Investor-readiness checklist (end of the data-driven integration package)

Date: 2026-09-22. Branch `003-policy-lab` plus the W4 commits. Kernel 0.8.0, UPS 1.10.0, judge 0.2.0,
constitution 2.2.0 (amendment pending sign-off).

Three lists: what works end to end today (with evidence), what is honestly partial, and what is
blocked on the owner. Nothing here is a plan; the plan is `docs/roadmap/next-package.md`.

## 1. Works end to end today

| Capability | Evidence |
|---|---|
| **Brief → site → review → generate → refine → export**, in a browser, on the real engines | Live Playwright suite (`apps/web/playwright.live.config.ts`) passes 2/2 after both waves merged (`144a635`): the journey, and 10 options compared with one used. `docs/roadmap/next-package.md`, "Live end-to-end" |
| **Explore and Comply modes** (Explore is the default for new projects) | Refine shows the Explore badge and the DCPR baseline ("Beyond it on 4 rules"). Constitution 2.2.0, RFC-0018, `docs/research/density-hierarchy/README.md` |
| **Every intent value has a source** | Guard test `services/intent/tests/unit/test_data_driven.py`. In the 500-scenario run, an intent averages about 43 `data` values, 7 `user`/brief values and 26 flagged "not considered: no data" placeholders (facade, feel, parking split and similar; the no-data list in `docs/integration/data-driven-plan.md`). No archetype presets remain |
| **FSI target from the density hierarchy**, explained in "Why?" | `services/intent/src/pingala_intent/density.py`; `massing.fsi_basis`. In the held-out run, every intent records its tier (primary / secondary / tertiary / context) |
| **Built-up area conserved**, with the binding caps named | Kernel 0.8.0 `volume.py`. Floor area lost to spacing is 0 on every study run; the shortfall names the binding cap (brief height, party wall, street envelope, plot size) |
| **No building pair below the spacing floor** | 0 spacing violations over every option of the 500-scenario run (section "W4 results" in `docs/rnd/results-data-era.md`) |
| **Height policy measured on official heights** | 26,738 measured buildings in 29 places (`libs/kernel/src/pingala_kernel/data/height_context.json`); the data's findings are followed, not assumed |
| **Three previews of the same built-up area** | `variant.previews` (RFC-0019); one radio group in Refine |
| **Data-positioned option ranking and judge v2** | `docs/research/w3/README.md`; option ranking positions each design among comparable real places |
| **Exports** | 3DM, DXF, glTF (GLB), OBJ, IFC4, XLSX, GeoJSON and the PDF guideline book, each re-opened by an independent reader in the gateway tests (`services/gateway/src/pingala_gateway/exports/`) |
| **Worldwide scenario evaluation at scale** | 900 runs (500 scenarios, 55 cities, 3 languages) on the data-driven engine, resumable, with a before/after against the archived preset-era baseline: `docs/rnd/results-data-era.md` |
| **Audit of every decision** | `docs/audit/decision-provenance-v2.md`: 28 decisions, none HARD-CODED at row level (v1: 16) |
| **Tests** | All 18 Python packages pass (`uv run python scripts/test_all.py`; counts in `STATUS.md`); web tsc, Vitest and live Playwright pass |

## 2. Honestly partial

| Area | What is missing | Evidence |
|---|---|---|
| Brief reading | The rule reader is English-only and misses paraphrases. Hindi and Marathi briefs fall back to precedents. The Gemini reader exists but is not used for batch evaluation | `docs/rnd/results.md` (worst cases); W4 run used rules by rule |
| FSI reached | In Explore the top option reaches the intent's FSI target within 15% on only part of the scenarios; the binding caps are mostly the brief's own height ask and the 24 m party-wall cap | `docs/rnd/results-data-era.md` |
| Typed constants on data-backed paths | 7 constants remain where data exists (gap-to-height k, precedent search targets, headline labels, optimiser gene ranges, daylight proxy, grid aspect, height-noise damping) | `docs/audit/decision-provenance-v2.md` §5–6 |
| Sun, shadow and wind | Not modelled, and not yet flagged to the user as "not considered" | audit v2 row #27 |
| Street network logic | No connectivity or dead-end control; no arterials without context streets | audit v2 §6 |
| DCPR | Base Table 12 only; all 80 rules `needs_expert_review`; Reg. 33 schemes, fungible FSI and TDR not evaluated (and must not be built here) | RFC-0018; `libs/codepacks` |
| Design memory | Rebuilt for the data era, but the learned priors add no measurable gain (see results) and it stays off in the product | `docs/rnd/results-data-era.md` |
| Kernel robustness | Rare deterministic GEOS failures fixed in W4 (`core.overlay`); random native crashes on this machine remain (hardware / injected overlay) | W4 run log |
| UI polish | "High-rise" chip on a 7.7-floor design; FSI explanation is one long paragraph; Refine reaches 10 controls with Undo + "Breaks N rules" | next-package.md |
| Infrastructure | No Docker: PostgreSQL/PostGIS, Temporal and MinIO have never run; dev uses SQLite and in-process jobs | `STATUS.md` §5.2 |

## 3. Blocked on the owner

| Item | What it unblocks |
|---|---|
| **DCPR engine repository** (FSI system, Reg. 33 schemes, fungible, TDR) | The real Explore baseline and Comply cap at the `baseline_fsi` seam (`libs/codepacks/.../baseline.py`) |
| **RFC-0016 sign-off** (uses, catchment, water; UPS 1.8.0) | Freezing the W2b contract |
| **RFC-0018 sign-off** (density hierarchy, design mode; UPS 1.9.0) and the **constitution 2.2.0 amendment** | Freezing Explore/Comply and the FSI basis |
| **RFC-0019 sign-off** (massing previews, height context; UPS 1.10.0) | Freezing the previews contract |
| **Owner decisions** in `docs/roadmap/next-package.md`: the 0.5 × H tower gap as a cap or a preference; character height as a suggestion or a cap; whether official estimated heights (Paris IGN) count; the 24 m party-wall cap | The biggest FSI shortfalls (medieval, FSI 3.5 briefs) and tower spacing |
| **Data resources**: sale rates; population (GHSL / WorldPop); zoning / FAR maps; a feel-word to form corpus; climate; South Asian measured building heights | Revenue and people-based briefs; the surroundings tier in Mumbai; feel-word directions from data; climate-specific gaps; Mumbai height profiles from local data |
| **Gemini billing and key rotation** | Model brief reading for real users (the free tier is 5 requests per minute) |
| **Planner verification of DCPR** | Any use of Comply results for approvals |
