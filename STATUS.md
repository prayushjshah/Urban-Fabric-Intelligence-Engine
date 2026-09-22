# Pingala 1: Intermediate Status Update

**Date:** 2026-09-17, updated 2026-09-18 and 2026-09-22 · **Branch:** `003-policy-lab` (+ W4 commits) · local only
**Source of truth:** `docs/PRD.md`, `.specify/memory/constitution.md` (v2.2.0, amendment pending sign-off), `specs/001-urban-fabric-engine/` and `specs/003-policy-lab/`

Sections 1–10 below are the 2026-09-17/18 snapshot and are kept for history; where they conflict
with §00, §00 is current.

---

## 00. Update: 2026-09-22 (data-driven integration package, W0–W4)

**Owner directive:** integrate everything built so far, end to end, so the output is data-driven
and can be shown to investors. Plan: `docs/integration/data-driven-plan.md`. Checklist:
`docs/roadmap/investor-readiness.md`. Consolidated gaps and next-package priorities:
`docs/roadmap/next-package.md`.

| Wave | What it delivered | Where |
|---|---|---|
| W0 | Spacing between buildings scales with height (safety floors), workable streets, plots sized to height, several typologies | kernel, `validation.py`, `typology.py` |
| W1 | Archetype presets removed as a numeric source; every intent value carries `data` / brief / `user` / `code` provenance, or a flagged "not considered: no data" | `services/intent/.../estimate.py`, `builder.py` |
| W2a / W2b | Zone from data; use per building; parks by walking catchment; trees from the measured green share; parking in podiums; mapped water out of blocks (kernel 0.7.0, UPS 1.8.0, RFC-0016) | `docs/research/w2a`, `w2b` |
| W3 | Option ranking positions each design among comparable real places; judge v2 checks brief fidelity on the measured form | `docs/research/w3` |
| Density + modes | FSI target from the density hierarchy; Explore (default) vs Comply (UPS 1.9.0, RFC-0018, constitution 2.2.0) | `docs/research/density-hierarchy` |
| Volume + height + previews | Built-up area conserved; height policy measured on 26,738 official heights; three previews (kernel 0.8.0, UPS 1.10.0, RFC-0019) | `docs/research/volume-height` |
| W4 | 500 scenarios re-run on the data-driven engine against the archived preset-era baseline; audit v2; this update; the investor checklist; the final gap list | `docs/rnd/results-data-era.md`, `docs/audit/decision-provenance-v2.md` |

**Audit v2** (`docs/audit/decision-provenance-v2.md`): of 28 decisions, DATA 21, BRIEF 1, CODE 2,
SAFETY-FLOOR 1, NO-DATA 3, HARD-CODED 0 (v1: 16 hard-coded, 1 data-driven). Seven typed constants
remain on data-backed paths and are listed as gaps (gap-to-height k, precedent search targets,
headline labels, optimiser gene ranges, daylight proxy, grid aspect, height-noise damping).

**500-scenario re-run** (`docs/rnd/results-data-era.md`; kernel 0.8.0, judge 0.2.0, rule reader, Explore): 900/900 runs, 0 native crashes. Held-out 100 against the archived preset-era baseline, on the same ruler:

| Measure | Preset era | Data era |
|---|---|---|
| Brief fidelity (like for like, top option) | 0.745 | 0.666 |
| Realism, nearest-neighbour part | 0.464 | 0.503 |
| Spacing violations | not recorded | 0 of 792 options |
| Top option within 15% of a brief FSI ask | 37% | 9% |
| Street continuity | 0.33 | 0.84 |

Judge totals (0.632 → 0.641 best) are not comparable, because the judge changed. The learned priors show no effect. The provenance is now data-driven: an intent averages 44 data values, 6 brief/user values and 27 flagged no-data placeholders. The fidelity loss comes from FSI reach (the 24 m party-wall cap and storey/FSI contradictions) and the lower data-derived green targets. Both are listed first in `docs/roadmap/next-package.md`.

**Fixes made in W4** (minimal, found by the run):
- the R&D pipeline built intents without the library, brief text or site and in Comply, so it
  was not exercising the data-driven engine (`services/rnd/.../pipeline.py`);
- a deterministic kernel failure, GEOS "Overlay input is mixed-dimension" in stage 4, now falls
  back to the areal parts (`libs/kernel/.../core.py`; only reached where it used to fail).

**Tests (2026-09-22, after the W4 changes):** Python **1,758 passed / 40 skipped, 18/18 packages**
(`uv run python scripts/test_all.py`; kernel 157, schema 403, intent 227, site 190, datahub 180,
gateway 121, knowledge 96, generator 64, ingest 64, typology 55, rnd 48, analysis 44, benchmarks
29, common 27, codepacks 22, methods 12, fabric 12, perception 7). Web tsc / Vitest / live
Playwright (2/2) passed after the merges (`144a635`); W4 changed no web code.

**Waiting for you:** the DCPR engine repository; sign-off of RFC-0016, RFC-0018, RFC-0019 and the
constitution 2.2.0 amendment; the owner decisions in `docs/roadmap/next-package.md`; the data
resources (sale rates, population, zoning maps, a feel-word corpus, climate, South Asian building
heights); Gemini billing and key rotation.

---

## 0. Update: 2026-09-18 (overnight run)

**Tasks:** feature 001 **126 of 205** done (was 114); feature 002 (city data + validation) **67 of 72** done.
**Tests:** Python **893 passed / 51 skipped** (15 packages, one process each) · web unit 57 · web browser 61 (mock) + 2 live (journey, options).

| What changed | Where | Notes |
|---|---|---|
| **Gemini API reads briefs** (Gemma on hold, owner decision) | `services/intent/.../gemini_llm.py`, constitution **2.0.0** | Only brief/edit text is sent. Falls back to the rule reader on any failure and fills gaps from it. **The key is free tier: 5 requests/min** (429s seen). Enable billing for real use (paid tier also excludes training). **Rotate the key** (it was pasted in chat). |
| **Data Hub review workflow** | `services/datahub` | Layer-by-layer review with leases; merge at 2–5 distinct approvals; flags return a new round; one-step audited rollback; designer notices and refresh. Live Nashik run: collect → 2 reviews → merge → notice → rollback. |
| **Reference cities first** (owner, 2026-09-18) | `services/datahub/queue/priority-areas.yaml` | NYC, Copenhagen, Amsterdam, Paris, London, Singapore, Helsinki, Stockholm, Barcelona, Berlin, Zurich: 29 areas at priority 120. Collection runs in the background (public Overpass throttles: 3–9 min per area). |
| **Official open data** | `services/datahub/.../stages/official_*.py`, `sources.yaml` | NYC footprints + PLUTO zoning, 3DBAG (NL), Berlin LoD2, IGN BD TOPO (Paris), URA Master Plan 2019 (Singapore). Licences verified. Measured heights are evidence in the review window and feed the height-disagreement flag. **Paused:** Helsinki (server unreachable), Copenhagen (needs your Dataforsyningen account/token). **Not built:** London, Stockholm, Zurich, Barcelona. |
| **Real exports** | `services/gateway/.../exports/`, `book/` | 3DM, DXF, glTF (GLB), OBJ (zip), IFC4, XLSX, GeoJSON and the PDF guideline book; the same named layers everywhere; deterministic; each file re-opened by an independent reader in tests. |
| **DCPR yield** | `libs/kernel/.../amalgamate.py`, `docs/dcpr-yield.md` | Plot amalgamation: compliant FSI **0.81 → 1.31** (1.20–1.49) on the Mumbai demo, 100% DCPR pass. Tower-on-podium built and checked but never chosen (DCPR counts the podium in height and Table A grows with height). |
| **Options and compare (US4)** | `services/generator/.../optimiser.py`, `apps/web/src/features/{variants,compare}` | 10/20/50 scored options (compliance first) in 12/19/43 s live; best 3 first, Show all; Compare 2–3 with synced 3D; Use this (Undo works). |
| **Draft RFCs** | `docs/rfcs/0003`–`0008` | Brief, PrecedentMatch, CitySample layers/versions, violation clause fields, amalgamation/podium options, design options: **need your decisions**. |
| **Fixes** | | Orientation entropy is alignment-invariant (Eixample 0.66 → 0.53, analysis 0.2.0); the review window counts only real warnings (Mumbai Fort was 244 "to decide", now 1); a concurrent first sign-in no longer returns 500; kernel mypy clean. |

**How to see it:** `http://localhost:5391` (designer) and `http://localhost:5391/validate?as=validator-a` / `?as=validator-b` (two tabs = two validators, so one person can test the 2-review quorum; development only). Servers: `uv run pingala preview` and `npm run -w apps/web dev:live`.

**Decisions waiting for you**
1. Enable billing on the Gemini key and rotate it.
2. Copenhagen: create a Dataforsyningen account/token if you want Danish official data.
3. RFC-0003…0008 open questions (one 1.3.0 bump, or separate ones).
4. DCPR: the longest building on amalgamated plots (45 m now; 30 m costs about 10% yield) and the mean-height allowance (still 1.0).
5. UI contract: the "Options" button is always visible in Refine (it's also where options are made), and Compare opens as a dialog on top of Refine. Accept or change.
6. DCPR podium questions for a planner (`docs/dcpr-yield.md`, "For expert review").

**Known machine issue:** native test crashes (access violation / illegal instruction) at random places, also on older commits. An injected overlay process (Epic Games `EOSOverlayRenderer`) is the likely cause; rerunning passes.

---

## 1. Summary

| Area | State |
|---|---|
| Overall tasks | **114 of 205 done** (56%), plus 13 partial. The early phases are complete; the later user stories have not started. |
| Can you see it? | **Yes.** A local website runs the full journey, from brief and Mumbai site through DCPR checks, generation and 3D view to GeoJSON export, on the real engines (§6). |
| Real engines | Geometry kernel (M7), site processor (M6), DCPR 2034 code pack, intent engine (M5, rule-based brief reader), OSM data pipeline (M1→M2→M4) |
| Still on sample data | Perception/"feel" (M3), most of the precedent library (31 seed fabrics with synthetic vectors), data services over HTTP (M1/M2/M4) |
| Not started | Real 3DM/IFC/DXF/glTF export, PDF guideline book, XLSX, variant gallery and compare (US4), precedent explorer UI (US5), fingerprint an area (US6), teams/versions/sharing (US8), production infrastructure |
| Blocked on you | Gemma 4 12B weights (the file on `D:` is only the drafter); designer review of brief labels; planner review of the DCPR rules |
| Tests | Python 613 passed / 37 skipped · web unit 38 · web browser 35 (mock) + 1 live journey |

---

## 2. Decisions recorded (owner, 2026-09-17)

| Decision | Where it is recorded |
|---|---|
| Name **Pingala 1** | PRD §1, constitution |
| **Own geometry kernel**, never Rhino.Compute | Constitution IV, ADR-0001 |
| **Production-ready commercial SaaS**, no MVP-first | PRD §10, constitution |
| Code packs: **DCPR 2034 (Greater Mumbai) first**, then UDCPR, GDCR | Constitution V (v1.1.0), RFC-0001, PRD |
| **No external AI APIs**; self-hosted, fine-tuned **Gemma 4 12B** | Constitution VIII + tech constraints, research R6, `docs/ml/gemma-intent-model.md` |
| Acquire all available public data (3D, street, satellite, pricing), lawfully | Constitution VIII, `docs/data-sources.md` |
| **Clutter-free, progressive-disclosure UI** | Constitution I (non-negotiable), `contracts/ui-disclosure.md` |
| Everything stays **local** (git only, no GitHub) | Your instruction; no remote configured |

---

## 3. Architecture as built

```mermaid
flowchart LR
  subgraph Web["apps/web (React, three.js)"]
    J[5-step journey<br/>Describe → Review → Generate → Refine → Export]
  end
  subgraph GW["services/gateway (FastAPI, SQLite in dev)"]
    API[Public API + dev sign-in + RBAC]
  end
  subgraph Real["Real engines (in-process in preview)"]
    INT[M5 Intent<br/>rule reader / Gemma slot]
    SITE[M6 Site<br/>readers, repair, DCPR]
    GEN[M7 Generator<br/>own kernel + code checks]
  end
  subgraph Libs
    K[libs/kernel]
    CP[libs/codepacks<br/>DCPR 2034: 80 rules]
    AN[libs/analysis<br/>13 form metrics]
    SCH[packages/schema<br/>UPS v1.1.0]
  end
  subgraph Data["Offline data (CLI)"]
    ING[M1 OSM ingest] --> FAB[M2 analyse] --> KN[M4 library JSON]
  end
  subgraph Mocks["Still sample data"]
    PER[M3 perception]
    KNS[M4 HTTP service]
  end
  J --> API --> INT & SITE & GEN
  GEN --> K --> CP
  SITE --> CP
  INT --> KN
```

Every module boundary uses the Urban Parameter Schema (UPS). Each module has a stand-in with
contract tests, and the real services pass the same suites.

---

## 4. What is implemented, in detail

### 4.1 Foundations (Phases 1–2: 52 of 54 tasks)

- **Monorepo:** uv workspace (Python 3.12, 13 packages) and npm workspaces (web + generated TS types). Node 24 is installed per-user.
- **Spec Kit workflow:** constitution → spec → plan → tasks, with all artifacts under `specs/001-urban-fabric-engine/`.
- **Urban Parameter Schema v1.1.0** (`packages/schema`):
  - JSON Schema is the source; Pydantic, TypeScript and Protobuf bindings are generated, with a CI drift check.
  - At least 3 valid and 5 invalid fixtures per object; 8 contract invariants (provenance weights sum to 1, locks, compliance honesty, determinism, geometry inside site).
  - RFC-0001 added `dcpr`.
- **Shared platform** (`libs/common`): settings, `pingala` CLI, tracing, storage (local + S3), in-process job runner (Temporal wrapper), plain-language errors, reusable contract harness.
- **Stand-ins** for all 7 backend modules, each passing its contract suite.
- **Gateway:** the full public API, SQLite migrations with a Postgres row-level-security migration (untested on Postgres), OIDC plus dev tokens, roles (owner/editor/viewer), tenant isolation, SSE events.
- **Web foundation:** design tokens (light/dark, AA contrast), components, journey state machine, and automated checks for control limits, one primary action and axe accessibility.
- **Benchmarks:** 10 golden sites (briefs, boundaries, expected ranges), a regression runner, and skeletons for the 300-brief, 200-query, perception, code-pack and hand-measured benchmarks.
- **Governance docs:** ADR-0001/0002, RFC template and RFC-0001, data-source licence register.
- **Open:** T043 (sync the remembered UI state to the server), T054 (formal schema freeze tag: four schema RFCs pending, §8.4).

### 4.2 Geometry kernel (M7, `libs/kernel`): real

- **Eight deterministic stages:** street network (grid in the site's own frame, bent by organicness, collectors at access points, pedestrian share), attractors, blocks/plazas/pocket parks/plots, massing (attractor height field, coverage, depth, FSI cap), street edge (arcades), facades (window ratios, bays, roof), open space and walking network, parking.
- **Determinism:** seeded per stage, canonical ordering, millimetre rounding. The same seed gives a byte-identical content hash, verified by property tests.
- **Robust overlays:** precision-safe geometry operations fixed crashes on ~12% of seeds on real sites; the failing seeds are now regression tests.
- **Locks:** locked roads are kept exactly; locked attractors keep their position.
- **Code-aware massing** (T204/T205): every building is checked against DCPR Table A side/rear open spaces, Table 18A front setbacks and Reg. 19 road width, and reshaped to comply. 0 violations on 40 Mumbai seeds, confirmed by an independent re-measurement.
- **Output:** a UPS DesignVariant with guideline rules carrying provenance (precedent or DCPR clause), metrics, first-pass scores and an honest constraint report.
- **Performance:** about 0.4–0.75 s per variant for 12 ha (gate: 25 ha under 90 s), with a regression guard test.
- **Real generator service:** job API with 8 plain-language progress stages; passes the M7 contract.

### 4.3 Code packs (`libs/codepacks`): DCPR 2034 real, unverified

- **Rule format:** declarative decision tables (JSON-Schema-validated YAML), with a clause citation, source line numbers, a verbatim quote, a plain-language statement and review status on every rule.
- **Anti-hallucination tests:** every cited number must appear on its cited source lines; quotes must exist in the source; the source file checksum is pinned.
- **DCPR coverage (80 rules):**
  - Reg. 14 amenity · 19 access / road width by height · 23–24 internal access and pathways · 26 minimum plot sizes · 27 recreational open space
  - Reg. 30 Table 12 FSI (Island City / Suburbs × road width) · 31 FSI exemptions and fungible area · 41 open spaces and setbacks (Table A, 18A, 17, 19)
  - Reg. 43 height · 44 parking · 45 aerodrome advisories
- **Honest evaluation:**
  - Missing inputs are asked for, never guessed.
  - Hard limits skipped for missing inputs are listed as `unchecked_limits`, labelled "waiting for site" or "waiting for design".
  - Rules that the known inputs already rule out (e.g. industrial rules on a residential zone) are dropped.
- **All 80 rules are `needs_expert_review`.** Planner verification is outstanding (T199).

### 4.4 Site processor (M6, `services/site`): real

- **Readers:** DXF (layers, blocks, units), DWG via the ODA converter, 3DM (rhino3dm file reading), KML/KMZ, GeoJSON. Garbage input gets a plain-language error, never a crash.
- **Repair:** snap, close gaps up to 1 m, fix self-intersections, merge parts, drop slivers, detect units. Every repair is listed for the user.
- **Georeferencing:** UTM (Mumbai EPSG:32643), map-pin confirmation, 0.5–50 ha range check.
- **Constraints:** code pack plus user limits with "strictest wins"; plot area, width and depth derived from the boundary; buildable envelope.
- **Extras:** code check (missing inputs, advisories, review status, unchecked limits), jurisdiction and area-type suggestions (coarse boxes: Mumbai / Gujarat / Maharashtra; Island City vs Suburbs at latitude 19.04).

### 4.5 Intent engine (M5, `services/intent`): real, running on the rule reader

- **Pipeline:** brief → `BriefSignals` (local Gemma when `LOCAL_LLM_URL` is set, else the deterministic rule reader) → precedent retrieval (seed library + analysed tiles) → five archetype presets blended by precedent weight → brief overrides (user provenance) → deterministic conflicts against site, code and user limits → DesignIntent for review.
- **Example:** "A medieval European city with a modern twist that supports car traffic" → Siena, Cairo Darb al-Ahmar and Tokyo Yanaka; organic fabric; 15 m collectors and 24 m arterials; lanes kept at 5 m.
- **Edits, confirm, explain:** chat edits currently understand fixed phrases only ("taller", "more green", "fewer cars").
- **Model client:** only local or private endpoints are accepted (public URLs refused); JSON-schema-constrained output; automatic fallback to rules.

### 4.6 Self-hosted model scaffolding (`ml/intent`, `docs/ml`)

- **Dataset builder:** curated briefs (300-brief seed set + 10 golden sites) plus seeded synthetic briefs. Rule labels are marked `weak_label_needs_review`; designer-reviewed labels override them.
- **QLoRA training script** for Gemma 4 12B. It refuses the drafter archive and unreviewed data by default. The memory plan targets the 12 GB RTX 5070 (tight).
- **Evaluator:** measures schema validity and per-field accuracy of any reader against verified labels. The rule reader is the baseline Gemma must beat.
- **Serving plan:** llama.cpp `llama-server` with a Q4 GGUF on Windows, then `LOCAL_LLM_URL=http://127.0.0.1:8080/v1`.

### 4.7 Data pipeline (M1 → M2 → M4): real for OSM

- **Commands:** `pingala ingest --key … --bbox …`, `pingala library list`, `pingala library report` (report at `data/reports/library.html`).
- **OSM adapter:** Overpass with one request at a time, backoff, disk cache (idempotent re-runs), configurable User-Agent (no personal email), and licence records per layer (ODbL, attribution, checksum, date).
- **Normalisation:** UTM layers; street widths from tags, lanes, sidewalks or class defaults; building heights from `height`, `building:levels` or estimates. All estimates are flagged.
- **Tiles analysed** (0.25 km² each):

| Tile | Streets | Buildings | Heights tagged | Mean block | Median street width | FSI (est.) |
|---|---|---|---|---|---|---|
| Pune Kasba Peth | 63 | 770 | 4% | ~4,502 m² | ~8.0 m | ~1.10 |
| Mumbai Fort | 84 | 127 | 1% | ~4,162 m² | ~8.0 m | ~1.37 |
| Barcelona Eixample | 83 | 312 | 35% | ~12,356 m² (real ≈ 12,000) | ~16.8 m | ~4.31 |

- **Analysed samples** replace their seed entries in retrieval (form vector = analysed; feel = still synthetic).

### 4.8 Website (M8, `apps/web`): real journey, some features pending

- **Describe:**
  - Brief box and site drop zone.
  - Boundary repair confirmation.
  - Quiet "Mumbai DCPR 2034 · Suburbs · change" chip.
  - One-click Site details, which says when details are needed for key limits.
- **Review:** character summary, 3 headline controls, precedent cards, "Rules that apply" drawer (clashes, needs site details, depends on design, limits with clauses, "machine-read, verify with a planner" advisories), Show all parameters.
- **Generate:** plain-language progress through 8 stages; keeps running if you navigate away; retry on failure.
- **Refine:** 3D model (instanced, calm model look, 2D plan fallback), summary strip (FSI, built area, open space), chat edit, Undo, building menu with "Why?".
- **Export:** 3 presets (Rhino / BIM / GIS), share link, compliance-gated download with an explicit violation label. GeoJSON is real.
- **Clutter-free guarantees are tested:** control count per screen, exactly one primary action, axe with zero serious/critical findings, first-time journey without opening settings.

---

## 5. What is left

### 5.1 By user story

| Story | Done | Remaining |
|---|---|---|
| **US1 Brief → 3D district** | 32/46 | Real 3DM/IFC/DXF/glTF/OBJ exporters (T087), PDF guideline book (T088), XLSX (T089), persistent export storage (T090), live site context from public data (T065), CGAL extension (T078, not needed yet) |
| **US2 Code compliance** | 12/16 | **Planner verification of DCPR (T199)**, UDCPR pack (T104), GDCR pack (T105), 20-site compliance benchmark (T101/T102) |
| **US3 Refine** | 5/12 | Regenerate only affected stages (T120), full lock set + UI (T121/T124/T125: move attractor, paint height), persistent versions (T122), **open-ended chat edits (needs Gemma)** |
| **US4 Compare variants** | 0/9 | Optimiser (NSGA-II), scoring incl. honest character match by re-analysis (T131), gallery and compare UI |
| **US5 Explore precedents** | 0/8 | Precedent explorer UI, text→feel/form query model, relevance benchmark |
| **US6 Fingerprint an area** | 0/4 | Fingerprint endpoint on real data, "Design with this character" |
| **US7 Grow the library** | 5/28 | Overture / Microsoft / Google footprints, GHSL heights, 3D city models, **street imagery + perception (M3)**, satellite analyses (solar, wind proxy, tree cover, permeability, isovists, space syntax, access, socio-economic/pricing), back-fill workflow, pgvector, **300 fabrics** |
| **US8 Projects, versions, sharing** | 0/8 | Versions, share links that open projects, comments, encryption per project, training opt-in |
| **Polish / Gates** | 0/14 | Viewer 60 fps at 5,000 buildings, load tests (200 jobs), observability dashboards, nightly export validation in Rhino/Revit/AutoCAD/QGIS, security review, 50 golden sites, usability tests, production infra, pilots |
| **Model work** | 1/3 | Download weights (T201), label review + first fine-tune (T202) |

### 5.2 Infrastructure not yet exercised

- **Docker is not installed.** PostgreSQL + PostGIS + pgvector, Temporal, MinIO and Redis have never run. The dev path uses SQLite, in-process jobs and in-memory stores.
- **No persistence across restarts** for sites, intents and variants (in-memory in the preview). A browser reload in live mode returns to Describe.
- **Auth:** OIDC code exists but is untested against a real identity provider; SAML is not started.

---

## 6. How to see it today

From the ULM_P1 folder, in two terminals:

```bash
uv run pingala preview
```
```bash
npm run -w apps/web dev:live
```

1. Open http://localhost:5391 → **New project**.
2. Type a brief and drop `samples/mumbai-demo-site.geojson` (a **fictitious** demo boundary).
3. Open **Site details** → Land-use zone: *Residential* (otherwise FSI and open space are reported as not checked).
4. **Read my brief → Generate → Refine → Export (For GIS)**.

**Data view:** `uv run pingala library report`, then open `data/reports/library.html`.

---

## 7. Quality and verification

| Suite | Result |
|---|---|
| Python (all packages) | 613 passed, 37 skipped (skips = live network tests and "real app" contract targets for modules still on stand-ins) |
| Web unit (Vitest) | 38 passed |
| Web browser (Playwright, mock mode) | 35 passed (journey, control limits, primary action, accessibility) |
| Web live E2E (real engines) | 1 journey passing |
| Kernel determinism | Property tests across random seeds; same seed ⇒ identical hash |
| Code-pack citations | Every cited value found on its cited lines; quotes verified; source checksum pinned |

**Manual verification done:** full live journey in a real browser; 3D render checked by screenshot; DCPR open-space rule confirmed in geometry (27% ≥ 25% with zone set).

---

## 8. Known issues, risks and honest caveats

### 8.1 Product and design
1. **(Improved 2026-09-18: plot amalgamation gives 1.20–1.49; see §0.)** **FSI under DCPR was low (≈0.73–0.85 on the Mumbai demo vs 2.4 permitted).** Each small plot is treated as its own DCPR plot, so Table A open spaces eat most of it. Real Mumbai projects amalgamate plots into podium+tower or larger blocks. **Next kernel step:** plot amalgamation and tower-on-podium typologies. A tuning knob (`MEAN_HEIGHT_ALLOWANCE`) awaits your decision.
2. **Precedent match scores are low (~20–25%)**, because 28 of 31 seed fabrics still have synthetic vectors. They improve only as real tiles are ingested and M3 perception exists.
3. **Character match score is a proxy** (parameter adherence), not a re-analysis of the generated design (T131).
4. **(Now Gemini reads briefs, with the rule reader as fallback; see §0.)** **Rule reader limits:** misses phrasing like "a main road on the edge for cars and buses", handles no Hindi/Marathi, and understands only fixed edit phrases. **This is what Gemma is for (§9).**

### 8.2 Code packs
5. **DCPR rules are machine-read.** Known OCR doubts (e.g. "H/S" read as H/5 in Table A), internal contradictions (parking premium 25% vs 50%; lodging 100 vs 120 m²) and garbled table rows are listed in each rule's notes. **Do not use for real approvals until a planner verifies them.**
6. **Not modelled yet:** Reg. 33 schemes (redevelopment, SRA, cluster), TOD, TDR/premium logic beyond FSI caps, layout-level rules (distance between wings, internal roads), Commissioner discretion.

### 8.3 Data
7. **OSM heights are mostly estimated** (1–35% tagged). Mumbai Fort looks under-mapped. Kasba lanes mapped as footways inflate block size.
8. **Fixed 2026-09-18:** orientation entropy is alignment-invariant (analysis 0.2.0); Eixample 0.66 → 0.53 (chamfered corners and the Diagonal keep it above a pure grid).
9. **Public Overpass is for development only.** Production needs planet extracts or our own Overpass instance (recorded in the licence register for Gate 0 review).
10. **Pricing, imagery, satellite and 3D-model sources are not acquired yet;** licence entries marked "VERIFY" need legal review.

### 8.4 Schema and contracts
11. **UPS changes: Accepted, UPS 1.3.0** (owner decisions 2026-09-18; schema, bindings, fixtures
    and invariants done; producers and consumers are phase 2):
    - a `Brief` object with the recorded reading and a confidentiality flag: [RFC-0003](docs/rfcs/0003-brief-object.md)
    - `PrecedentMatch` (compact headline), `PrecedentSearchResult` and `BlendResult`: [RFC-0004](docs/rfcs/0004-precedent-match-and-blend.md)
    - `CitySample.layers`, `DatasetRecord.source_version`, object-store `storage_uri`, vector origins, analysis versions: [RFC-0005](docs/rfcs/0005-city-sample-layers-and-versions.md)
    - rule kind/clause/review status on violations and conflicts: [RFC-0006](docs/rfcs/0006-violation-rule-kind-and-clause.md)
    - amalgamation/podium switches, podium buildings, FSI-exempt area: [RFC-0007](docs/rfcs/0007-plot-amalgamation-and-podium.md)
    - design options, open-space score, permissible FSI: [RFC-0008](docs/rfcs/0008-design-options.md)
    - follow-ups: [RFC-0009 `LayerBundle`](docs/rfcs/0009-layer-bundle.md) (Draft) and the
      [UPS 2.0 cleanup list](docs/rfcs/ups-2.0-cleanup.md)
12. **Public API docs** don't yet list the new site endpoints (code-check, suggestions, codepacks) or error responses.

### 8.5 Engineering hygiene
13. **Lint:** fixed (schema lint clean; kernel mypy clean).
14. **Web SSE:** the web app polls jobs instead of using the event stream (browser EventSource can't send auth headers).
15. **Privacy note:** one early connectivity test request to Overpass included your account email in its User-Agent. The pipeline now rejects email addresses in that setting.

---

## 9. Gemma: when it becomes a hard requirement

> **On hold (owner, 2026-09-17).** The Google Gemini API reads briefs and edits instead (constitution 2.0.0). The milestones below now apply to the Gemini reader: it must pass the Gate 1 intent benchmark (T193). Kept for when self-hosting returns.

**What works without Gemma:** the kernel, code packs, site processing, data pipeline, exports, variants and most of the UI. The rule reader keeps the product functional for demos with clear, English, keyword-rich briefs.

**Where the rule reader can't meet the PRD:**

| Milestone | Why Gemma is needed | Status |
|---|---|---|
| **A. Start designer label review** | Reviewers correct weak labels; not blocked by Gemma, but it takes the longest, so it must start first | Should start now |
| **B. Real designer usability tests (T194), first external demos** | Real briefs are long, vague, mixed-language; the rule reader will visibly misread them | **Soft limit:** base Gemma (not fine-tuned) should be serving by then |
| **C. Open-ended chat edits (US3)** | "Make the market street feel busier but keep the lanes shaded" can't be handled with fixed phrases | Needs Gemma serving |
| **D. Gate 1 intent benchmark (T193: ≥90% schema-valid on 300 briefs, fidelity ≥4/5)** | Rule-reader fidelity on varied briefs won't reach 4/5 | **Absolute limit:** a fine-tuned model must pass here; no Gate 1 without it |
| **E. Client pilots (Gate 2)** | Real client briefs | Fine-tuned model in production serving |

**Recommended timing.** It depends on work order, not calendar dates:
1. **Now:** download the weights; start designer label review (can run in parallel with everything).
2. **Next working phase** (while exports and variants are built): serve the **base** Gemma 4 12B Q4 locally and run `eval_signals.py` against the rule reader. Base Gemma with schema-constrained output likely already beats the rules on free text.
3. **Before US3 chat edits and before any usability test:** base Gemma serving is **the soft limit**.
4. **Before Gate 1:** the fine-tuned model on ≥300 verified labels passes the benchmark. **This is the absolute limit.** Everything after it (pilots, launch) depends on it.

**Hardware reality:** 4-bit inference of 12B fits on the RTX 5070. Fine-tuning 12B on 12 GB is tight (short sequences, WSL2/Linux recommended). Plan for a 24 GB+ GPU (rented or owned) for the real fine-tune.

---

## 10. Recommended next steps (in order)

1. **(Done 2026-09-18, except the nightly checks.)** **Make the output usable in practice (US1 finish):**
   - Real 3DM (rhino3dm), DXF (ezdxf), glTF and IFC4 (IfcOpenShell) exporters with named layers.
   - The PDF guideline book: one page per rule with a diagram, rationale and clause/precedent citations.
   - The XLSX area sheet.
   - Nightly "opens cleanly" checks.
   *Why first:* designers judge the product by what opens in Rhino and Revit.
2. **(Partly done: amalgamation 0.81 → 1.31.)** **Fix the DCPR yield problem:** plot amalgamation and tower-on-podium / perimeter-block typologies chosen by plot size, so compliant designs reach realistic FSI (target: approach 2.0–2.4 on the demo). Decide the height allowance knob.
3. **Planner verification sprint on DCPR** (you arrange a planner): verify the 80 rules in priority order (Reg. 30, 41, 27, 19, 44), flip them to `verified`, and add Reg. 43 and the Reg. 33 schemes most relevant to your projects.
4. **Gemma track (parallel):** download weights → serve base model → evaluate vs rules → designer label review → first QLoRA run.
5. **(US4 done 2026-09-18; US3 remaining.)** **Variants and Refine (US4 + US3):** 10–50 scored variants, gallery and compare, stage-level regeneration after edits, attractor move and height painting, persistent versions.
6. **Grow real data (US7):** more OSM tiles (Mumbai wards, Pune peths, Ahmedabad pols, and the 31 seed cities); Overture/Microsoft/Google footprints and GHSL heights; fix the orientation-entropy bins; then street imagery + perception (M3) to replace synthetic feel vectors; then satellite analyses (tree cover, permeability, solar).
7. **Precedent explorer and data view in the app (US5):** browse analysed cities, compare fingerprints, "use in brief", in the same clutter-free style.
8. **Infrastructure step:** install Docker; run PostgreSQL/PostGIS/pgvector, Temporal and MinIO locally; move in-memory stores to the database so projects survive restarts; test row-level security and OIDC.
9. **Schema RFCs** (§8.4), then the Gate 0 schema freeze tag.
10. **Then:** UDCPR and GDCR packs, teams/versions/sharing (US8), performance and load tests, security review, 50 golden sites, pilots.
