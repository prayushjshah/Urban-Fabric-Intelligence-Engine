# Pingala 1 — Urban Fabric Intelligence Engine (UFIE) — PRD v0.1

Sep 17, 2026 · @Prayush

> Source product requirements document. Specs in `specs/` trace back to the numbered sections here.
> Open questions from §10 were answered by the product owner on 2026-09-17 (see §10 "Decisions").

## 1. Overview & vision

The engine turns a plain-language brief plus a site boundary into a complete, buildable urban-block or
small-district design: guidelines, parameters and a 3D model. "A medieval European city with a modern
twist that supports car traffic" becomes street hierarchy, block grain, height profile, attractor
points, frontage rules and window-to-wall ratios, fitted to the actual site.

It works because every city in the reference library is analysed into two linked vector spaces:
physical form (what the fabric measurably is) and experience (how it looks and feels). Prompts are
embedded into the experience space, matched to precedent fabrics, and translated back into physical
parameters that a generative engine applies to the site.

**Core promise:** from brief to defensible massing in minutes, with every rule traceable to real
precedent cities.

**Name:** Pingala 1 (core engine). Working product name: Urban Fabric Intelligence Engine (UFIE).

| Input | Output |
|---|---|
| Natural-language brief | Design guideline book (codes, diagrams, rationale) |
| Site boundary (DXF, DWG, 3DM, KML, GeoJSON, map pick) | Parametric 3D model (3DM, IFC, glTF, OBJ) |
| Optional constraints: FSI/FAR, setbacks, heights, program mix, local code (DCPR 2034, UDCPR, GDCR) | Parameter sheet: FSI achieved, areas, parking, block metrics |
| Optional reference images or cities | Precedent board: matched cities with similarity scores |

## 2. Problem, users & use cases

Early-stage urban design is slow and taste-driven: a feasibility-level masterplan takes 2–6 weeks,
precedent research is manual, and the "feel" a client asks for rarely maps to measurable rules. UFIE
makes that mapping explicit and instant.

| User | Need | Primary use |
|---|---|---|
| Architects & urban designers | Fast, defensible massing options | Brief → options → export to Rhino/Revit |
| Real-estate developers | What can be built and how it will sell | Feasibility, FSI yield, character positioning |
| Planning authorities | Consistent, character-based codes | Form-based code drafting for a district |
| Researchers & educators | Comparable city metrics | Query and compare fabrics across cities |

### Core use cases

1. **Brief to district:** prompt + site boundary → full guideline book and 3D model.
2. **Precedent search:** "show me fabrics like Siena but with 6-storey blocks" → ranked cities with metrics.
3. **Iterate by language:** "make the streets narrower, add a central plaza" → model updates in place.
4. **Compliance fit:** apply local bye-laws (FSI, setbacks, height caps, parking) as hard constraints.
5. **Option comparison:** generate 10–50 variants, score on yield, walkability and character match.
6. **Analyse existing site:** upload a context city area → get its fabric fingerprint.

## 3. Principles & scope

### Principles

- **Contract first.** One canonical Urban Parameter Schema (§6) is frozen before build; every module
  reads and writes it.
- **Traceable, not magic.** Every generated rule cites the precedent fabrics and weights behind it.
- **Deterministic core, probabilistic front.** The LLM interprets intent; geometry generation is
  deterministic and reproducible from a seed.
- **Hard constraints win.** Local code and user limits override stylistic matches; conflicts are
  reported, never silently resolved.
- **Designer stays in control.** Every parameter is editable; exports are clean, layered, native.

### In scope (v1 production)

- Urban blocks and small districts: 0.5–50 ha.
- Street network, parcels, block and building massing, open space, attractors, frontage and facade rules.
- Library of at least 300 analysed city fabrics worldwide, including Indian cities.
- Local code packs (v1, in order): Greater Mumbai DCPR 2034, Maharashtra UDCPR, Gujarat GDCR.
- Exports: 3DM, IFC, DXF, glTF, GeoJSON, PDF guideline book.

### Out of scope (v1)

- Detailed building design, floor plans and structure.
- City-scale plans above 50 ha.
- Traffic microsimulation, energy and CFD analysis (hooks only).
- Cost estimation beyond area-based rates.

## 4. System architecture

Eight modules around one shared schema. Offline modules build the knowledge; online modules turn a
brief into a model.

```mermaid
flowchart LR
  subgraph OFF[Offline knowledge build]
    M1[M1 Data ingestion<br/>OSM, cadastre, heights]
    M2[M2 Fabric analysis<br/>morphometrics]
    M3[M3 Perception layer<br/>street imagery to feel]
    M4[(M4 Vector store<br/>form + feel embeddings)]
  end
  subgraph ON[Online generation]
    M5[M5 Intent engine<br/>LLM + retrieval]
    M6[M6 Site processor<br/>boundary + code]
    M7[M7 Generative engine<br/>network to massing]
    M8[M8 Output + app<br/>3D, book, exports]
  end
  M1 --> M2 --> M4
  M1 --> M3 --> M4
  M4 --> M5
  M5 --> M7
  M6 --> M7
  M7 --> M8
  M8 -. edits .-> M5
```

### Suggested stack

| Layer | Choice |
|---|---|
| Geo data & processing | PostGIS, GeoPandas, Shapely, momepy, OSMnx |
| Perception | CLIP/SigLIP image embeddings, street-view imagery, trained perception heads |
| Vector store | pgvector or Qdrant, with metadata filters |
| Intent | Google Gemini API (gemini-flash-latest) with schema-constrained JSON; rule-based fallback. Local-only: Claude Code CLI (`LLM_PROVIDER=claude_code`, constitution 2.1.0). Chat edits are read by the same model from the editable-parameter catalogue and the edit text (constitution 2.1.1), asking a clarifying question when the request is ambiguous; rule-based edits as fallback. Gemma on hold |
| Geometry | **Own kernel** (Python/C++: OCCT, CGAL) — Rhino.Compute is NOT used |
| Services | Python FastAPI workers, job queue (Temporal or Celery), object storage |
| Frontend | React + three.js / deck.gl viewer, MapLibre for site picking |
| Exports | rhino3dm, IfcOpenShell, ezdxf, glTF writer, PDF renderer |

## 5. Module specs

### M1 — Data ingestion
- Sources: OpenStreetMap, national cadastre/parcel data, building footprints (Microsoft, Google Open
  Buildings), heights (LiDAR, GHSL, Overture), street imagery (Mapillary, KartaView), POIs, satellite
  imagery, open 3D city models, real-estate price listings (commercial + residential).
- Output: CitySample tiles (e.g. 500 m × 500 m) with streets, blocks, parcels, buildings, open space, land use.
- Ready when: 300+ city samples ingested; height coverage ≥ 90% of footprints or flagged as estimated;
  licences logged per sample; re-run is idempotent.

### M2 — Fabric analysis (form)
- Metrics: block size and shape, street width distribution, intersection density, connectivity and
  integration (space syntax), parcel grain, building coverage, FSI, height mean/variance, street-wall
  continuity, setback profile, open-space ratio, street H:W, orientation entropy.
- Environmental & socio-economic analyses (see §11): solar radiation, sunlight hours, isovists, wind,
  tree cover, permeable surface area, density, distance to public space, human density, real-estate
  pricing — the metric registry is extensible and expected to grow ~10×.
- Output: FormVector (~150 normalised features, extensible) + FabricProfile with distributions.
- Ready when: metrics validated against 20 hand-measured samples within ±5%; one 25 ha sample in < 60 s.

### M3 — Perception layer (feel)
- Embed street-level images; train heads for enclosure, complexity, legibility, human scale,
  transparency, imageability, safety, liveliness; derive facade traits (WWR, rhythm, materials,
  ground-floor activity).
- Output: FeelVector + text description per sample.
- Ready when: perception scores correlate ≥ 0.7 with an expert panel of 500 images; WWR within ±10%.

### M4 — Vector store & knowledge base
- Holds FormVector, FeelVector, text embedding, style tags, climate, region, era.
- Hybrid search (vector + metadata filters), weighted blending of precedents, form↔feel mapping model.
- Ready when: p95 query < 150 ms at 100k vectors; expert top-5 relevance ≥ 80% on 200-query benchmark.

### M5 — Intent engine
- Parse brief → extract style, uses, mobility, constraints → retrieve precedents → blend → resolve
  conflicts → emit DesignIntent. Follow-up edits are diffs on current intent; every choice explained.
- Ready when: 90% of 300-brief test set yields valid schema; intent fidelity ≥ 4/5; conflicts always surfaced.

### M6 — Site processor
- Inputs: DXF/DWG/3DM/KML/GeoJSON boundary or map pick; optional roads, trees, levels, easements.
- Cleans and closes geometry, georeferences, pulls context, applies code pack.
- Output: SiteContext with buildable envelope and hard constraints.
- Ready when: 95% of 100 real client files processed without manual fixes; code pack matches manual checks on 20 sites.

### M7 — Generative engine
- Stages: 1) access + road hierarchy; 2) attractors; 3) blocks + parcels; 4) massing with attractor
  height fields; 5) frontage/setbacks/arcades/street wall; 6) facade params; 7) open space + NMT
  network; 8) parking.
- Optimiser: multi-objective (yield, walkability, character match, daylight proxy) → N scored variants.
- Ready when: every output passes hard constraints; same seed → identical output; 25 ha in < 90 s;
  character match ≥ 0.8 when re-analysed by M2/M3.

### M8 — Output, app & API
- App: prompt box, site upload, map, 3D viewer, parameter panels, variant gallery, precedent board, chat edits.
- Outputs: layered 3D model, guideline book (PDF), parameter/area sheet (XLSX), public API.
- Ready when: exports open cleanly in Rhino 8, Revit (IFC), AutoCAD, QGIS; book in < 30 s; WCAG AA.

## 6. Urban Parameter Schema (v1 contract)

Versioned (JSON Schema + Protobuf), owned by one architect, frozen at Gate 0. Changes via RFC only.

| Group | Key parameters | Units / type |
|---|---|---|
| Network | hierarchy levels, ROW width per level, carriageway vs footpath split, intersection spacing, block perimeter max, connectivity index, curvature/organicness, dead-end ratio | m, count, 0–1 |
| Mobility | car access level, one-way ratio, pedestrian-only share, cycle network, transit stops, parking ratio and type | %, spaces/100 m² |
| Blocks & parcels | block size range, shape irregularity, parcel frontage and depth, grain, courtyard presence | m, m², enum |
| Massing | FSI target, ground coverage, height min/max/mean, height variance, height field type, stepback rules, building depth | ratio, m, floors |
| Attractors | type, location rule, influence radius, height/density falloff | enum, m, curve |
| Street edge | street-wall continuity, build-to line, setback, H:W ratio, arcade/colonnade, active frontage share | %, m, ratio |
| Facade | WWR by level, bay width, vertical rhythm, base-middle-top split, roof form, material palette | %, m, enum |
| Open space | open-space ratio, hierarchy, tree cover target, NMT network | %, m² |
| Feel targets | enclosure, complexity, legibility, human scale, transparency, liveliness | 0–1 |
| Provenance | precedent IDs, blend weights, rule source (precedent, code, user) | refs |

Shared objects: CitySample, FormVector, FeelVector, DesignIntent, SiteContext, DesignVariant, ExportBundle.

## 7. Key user flows

```mermaid
sequenceDiagram
  actor U as Designer
  participant A as App (M8)
  participant I as Intent (M5)
  participant V as Vector store (M4)
  participant S as Site (M6)
  participant G as Generator (M7)
  U->>A: Brief + site file
  A->>S: Clean boundary, apply code
  A->>I: Parse brief
  I->>V: Retrieve precedents
  V-->>I: Matches + weights
  I-->>A: DesignIntent to confirm
  U->>A: Adjust / approve
  A->>G: Intent + SiteContext
  G-->>A: Scored variants
  U->>A: Pick, edit by chat
  A-->>U: 3D model + guideline book
```

Supporting flows: intent review; chat edit; manual override (drag attractor, lock road, paint height
zone — locks persist); precedent explorer; team & projects (versions, share links, comments, exports).

## 8. Non-functional requirements

| Area | Requirement |
|---|---|
| Performance | Brief → first variant < 2 min for 25 ha; chat edit < 30 s; viewer 60 fps at 5,000 buildings |
| Scale | 200 concurrent generation jobs; horizontal worker autoscaling |
| Availability | 99.5% uptime for app and API |
| Reproducibility | Every variant stores schema version, model versions, seed and precedent IDs |
| Security | SSO, RBAC, client files encrypted at rest, per-project isolation, no training on client uploads without opt-in |
| Data & licensing | Licence recorded per source; OSM attribution in exports; imagery used only for derived features |
| Observability | Tracing across modules, per-stage timings, quality dashboards per gate metric |
| Quality | Contract tests on every schema object; golden-site regression suite of 50 sites per release |
| Units & regions | Metric default, imperial toggle; code packs per jurisdiction |
| UX | Clutter-free, progressive-disclosure UI (see constitution Principle I) |

## 9. Parallel build plan

No MVP: all eight modules built to production gates at once; contract + mocks front-loaded.

- **Gate 0 (weeks 0–4):** freeze schema v1, API specs, module boundaries; mock service per module;
  10 hand-built golden sites; agree benchmarks.
- **Workstreams (weeks 4–28):** A Data (M1) · B Morphology (M2) · C Perception (M3) · D Knowledge (M4)
  · E Intent (M5) · F Site & code (M6) · G Generation (M7) · H Product (M8).
- **Integration:** mocks swapped behind feature flags as each gate passes; weekly E2E on golden sites.
- **Gate 1 (week 28):** all modules meet "ready when". **Gate 2 (weeks 28–36):** hardening, load
  tests, pilot with 3–5 client projects. **Launch** when golden suite and pilot pass §10 targets.

## 10. Metrics, risks & decisions

### Success metrics

| Metric | Target at launch |
|---|---|
| Time from brief to usable massing | < 5 min |
| Designer rating of character fidelity | ≥ 4 / 5 |
| Outputs passing hard constraints | 100% |
| Variants used as project starting point | ≥ 60% |
| Export files opened without repair | ≥ 98% |

### Risks

| Risk | Mitigation |
|---|---|
| Integration failure from parallel build | Frozen schema, mocks, weekly E2E runs |
| "Feel" is subjective | Expert panels, re-analysis loop (M7 output scored by M2/M3) |
| Data gaps (heights, imagery, esp. Indian cities) | Height estimation models, own survey data |
| Licensing of imagery and footprints | Legal review at Gate 0, derived-features-only policy |
| LLM misreads a brief | Mandatory intent review before generation |
| Western-biased library | Quota for Asian, African and Latin American fabrics |

### Decisions (answers to open questions, 2026-09-17)

| Question | Decision |
|---|---|
| Final product name; is "Pingala 1" the core term? | **Yes — Pingala 1** |
| Geometry kernel: Rhino.Compute or own? | **Own open-source-based kernel. No Rhino.Compute.** |
| Internal studio tool or commercial SaaS? | **Production-ready commercial product from launch** |
| Code packs after Maharashtra and Gujarat? | **Only UDCPR + GDCR for now** — updated 2026-09-17: start with **DCPR 2034 (Greater Mumbai)**, then UDCPR, GDCR |
| LLM provider? (added 2026-09-17) | ~~Self-hosted Gemma 4 12B~~ → **updated same day: hold Gemma; use the Gemini API** for brief/edit reading only. **2026-09-21:** on the owner's machine only, the Claude Code CLI (owner's own account) reads briefs until Gemini billing is sorted (constitution 2.1.0); production still needs a paid provider |
| Own data from past projects / training data? | **Acquire all available public data from the internet** — 3D models, street images, satellite imagery — and run analyses on it (see §11) |

## 11. Analysis catalogue (seed list — expected to grow ~10×)

Every acquired sample is run through a pluggable analysis registry. Seed analyses:

- **Environmental:** solar radiation, sunlight hours / shadow, sky-view factor, wind (proxy + CFD hook),
  tree cover / canopy, permeable vs impervious surface area, urban heat proxy.
- **Spatial / visual:** isovist area & openness, visibility graph, view corridors, street H:W, enclosure.
- **Morphological:** building heights, road widths, block/parcel metrics, density (built, FSI, dwelling).
- **Access:** distance to public/open space, public place area per capita, transit proximity, walk-shed.
- **Socio-economic:** human/population density, real-estate pricing (commercial & residential), POI mix.

Data acquisition must respect source licences and terms of service (see §8 Data & licensing); sources
whose terms forbid automated collection are excluded or used via official APIs only.
