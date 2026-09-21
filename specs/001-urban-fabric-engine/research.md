# Phase 0 Research: Pingala 1

All Technical Context unknowns are resolved below. Format: Decision / Rationale / Alternatives.

## R1. Geometry kernel (own, no Rhino.Compute)

- **Decision**: Python kernel `libs/kernel` on Shapely 2 (GEOS) for 2D planar operations (network,
  blocks, parcels, setbacks, isovists), OCP (OpenCascade) for solids/B-rep export, CGAL straight
  skeleton via a nanobind C++ extension for roofs and offset-based parcel subdivision, NumPy for
  height fields. Explicit `numpy.random.Generator(PCG64(seed))` passed into every stage.
- **Rationale**: Product owner ruled out Rhino.Compute. GEOS/OCCT/CGAL are mature, open and
  cover all required operations; C++ only where profiling demands.
- **Alternatives**: Rhino.Compute (rejected by owner); pure C++ kernel (slower iteration for
  computational designers); Blender geometry nodes (non-deterministic ordering, licence friction).

## R2. Determinism guarantees

- **Decision**: Canonical ordering of all geometry collections (sort by stable IDs derived from
  seed + stage + index), fixed float rounding at stage boundaries (1e-6 m), no hash-set iteration,
  pinned library versions recorded in `VersionStamp`, hypothesis tests asserting byte-identical
  glTF/GeoJSON hashes across runs and machines.
- **Rationale**: Constitution IV requires identical output per seed.
- **Alternatives**: "Approximately equal" tolerance tests (insufficient for reproducibility claims).

## R3. Workflow orchestration

- **Decision**: Temporal for generation, ingestion and back-fill workflows; each M7 stage is an
  activity so chat edits re-run only affected stages from cached upstream results.
- **Rationale**: Durable long-running multi-stage jobs, retries, partial re-execution, visibility.
- **Alternatives**: Celery (weaker durable state and partial replay), Airflow (batch-oriented, not interactive).

## R4. Vector store

- **Decision**: pgvector (HNSW) inside the main PostGIS cluster, separate schema; hybrid query =
  metadata SQL filters + vector ANN + re-rank. Revisit Qdrant only if p95 > 150 ms at 100k.
- **Rationale**: 100k vectors is well within pgvector HNSW capacity; one database simplifies joins
  with spatial metadata and licence records.
- **Alternatives**: Qdrant (extra infra; kept as fallback behind the M4 interface).

## R5. Perception (feel) model

- **Decision**: SigLIP 2 image embeddings of street-level imagery; lightweight MLP heads per
  perception dimension, pre-trained on public pairwise-perception datasets where licence permits
  and fine-tuned on our 500-image expert panel; facade WWR via semantic segmentation
  (window/wall masks) on rectified facades. Output aggregated per sample with confidence.
- **Rationale**: Strong zero-shot urban semantics; heads are cheap to retrain as panels grow.
- **Alternatives**: End-to-end CNN per dimension (more data-hungry); text-only LLM descriptions (not measurable).

## R6. Intent engine (revised again 2026-09-17: Gemini API)

- **Local addendum (2026-09-21, constitution 2.1.0)**: while Pingala runs only on the owner's machine,
  `LLM_PROVIDER=claude_code` reads briefs with the locally installed Claude Code CLI on the owner's own
  account (headless `-p --output-format json`, one turn, no tools/MCP/customisations, empty temporary
  working directory, allow-listed environment), until Gemini billing is sorted. Same boundary: only
  the brief text plus the fixed prompt and `BriefSignals` schema is sent; failures fall back to the
  rule reader (`not_configured` | `quota` | `unavailable`); readings are cached locally except for
  restricted briefs. Recorded as `claude-code:<model|default>+rules:brief-reader-v1` (RFC-0011).
  Chat edits stay on the rule reader. Not for production/SaaS.

- **Decision (current)**: Google Gemini API (`gemini-flash-latest`) with `responseMimeType:
  application/json` and a response schema generated from `BriefSignals`. Only brief/edit text is
  sent; deterministic rule reader is the fallback; conflicts and limits stay deterministic. Key from
  `GEMINI_API_KEY` (env only). Owner decision: hold self-hosted Gemma (possible other challenges).

Superseded (Gemma, same day):


- **Decision (current)**: Self-hosted **Gemma 4 12B instruction-tuned**, fine-tuned with QLoRA on our
  own brief→intent data, served quantised (4-bit) by a local OpenAI-compatible server (llama.cpp
  server or vLLM) with JSON-schema-constrained decoding. The Gemma 4 MTP drafter
  (`gemma-4-12b-it-assistant`) is used only for speculative decoding speed-ups. A deterministic
  rule-based brief parser is the fallback and the source of weak labels for training data. Conflicts
  are still computed deterministically. Clients only accept loopback/private endpoints.
- **Rationale**: Product owner decision — no external APIs; data sovereignty; own model improves with
  our golden sites and designer feedback.
- **Hardware note**: Dev GPU is an RTX 5070 (12 GB): 4-bit inference of 12B fits; QLoRA fine-tuning
  of 12B is tight (short sequences, gradient checkpointing, Linux/WSL2 recommended). Production
  training/serving targets ≥ 24 GB GPUs.

Superseded decision (kept for history):


- **Decision**: Claude API (latest Claude model at build time) with tool use: `search_precedents`,
  `get_code_limits`, `propose_intent` (strict JSON Schema = UPS `DesignIntent`), `explain`.
  Edits produce RFC 6902 JSON Patch diffs on the current intent. Validation retries on schema
  failure; conflicts computed deterministically after LLM proposal, never by the LLM alone.
- **Rationale**: Structured output + tools give valid schema at ≥ 90% and auditable reasoning.
- **Alternatives**: Fine-tuned small model (no benefit at launch scale); free-text parsing (fragile).

## R7. Code packs (DCPR 2034 first, then UDCPR, GDCR)

- **Decision**: Declarative YAML rule files with clause references, conditions (zone, plot area,
  road width, use) and outputs (FSI incl. road-width-linked/premium/TDR fields, setbacks, heights,
  coverage, parking). Evaluated by `libs/codepacks` into `HardConstraint` objects; each pack has a
  20-site golden test set checked by a licensed planner.
- **Rationale**: Reviewable by bye-law experts without code changes; traceable clause refs.
- **Alternatives**: Hard-coded Python rules (not reviewable by domain experts).

## R8. Site file ingest

- **Decision**: DXF via ezdxf; 3DM via rhino3dm (file library only); KML/GeoJSON via GDAL/Fiona;
  DWG via the ODA File Converter under a commercial ODA membership (DWG → DXF). Georeferencing:
  embedded CRS → user map pin + two-point alignment fallback. Repair: snap, close, make-valid,
  unit detection (m / ft / mm by extents heuristics, confirmed by user).
- **Rationale**: DWG has no permissively licensed reader suitable for commercial SaaS.
- **Alternatives**: LibreDWG (GPL — incompatible with closed SaaS distribution of plugins).

## R9. Public data acquisition (Principle VIII)

- **Decision**: Source-adapter framework; each adapter declares `access_mode` (official_api /
  bulk_download / excluded), licence, attribution text, rate limits. Initial adapters:
  - Streets/POIs/land use: OpenStreetMap (planet extracts), Overture Maps.
  - Footprints/heights: Overture, Microsoft Building Footprints, Google Open Buildings (2.5D where
    available), GHSL built-height, open LiDAR/national 3D datasets (e.g. 3D BAG, PLATEAU, CityGML
    open data portals).
  - Street imagery: Mapillary API, KartaView API (derived features only).
  - Satellite: Sentinel-2, Landsat (open); commercial high-res only under licence.
  - Climate: EPW/TMY files, ERA5 for wind statistics.
  - Population: WorldPop, GHSL population, census where open.
  - Real-estate pricing: licensed data feeds / official APIs / government registry data (e.g.
    state IGR ready-reckoner rates in Maharashtra); portals whose terms forbid scraping are excluded.
- **Rationale**: Owner wants all available internet data; constitution requires lawful, licensed
  acquisition. Adapters make the "10× more parameters" growth mechanical.
- **Alternatives**: Generic crawling of listing portals (terms-of-service and legal risk; rejected).

## R10. Analysis catalogue

- **Decision**: Plugin registry in `libs/analysis`: each `Analysis` declares id, version, inputs
  (dataset types), output schema (scalar / distribution / raster), units, cost class (CPU/GPU,
  est. seconds per ha). Back-fill is a Temporal workflow over all samples for a new analysis version.
  Seed implementations:
  - Solar radiation & sunlight hours: pvlib sun vectors + embree ray casting on a mesh of
    footprints×heights using EPW sky; hourly sampled days.
  - Sky-view factor, isovists / visibility graph: Shapely 2D isovists on a sample grid.
  - Wind proxy: frontal area index, Lettau/Macdonald roughness, street-canyon orientation vs ERA5
    prevailing wind; CFD as external hook only.
  - Tree cover & permeable surface: land-cover segmentation on satellite (NDVI + model).
  - Space syntax: angular segment integration/choice on the street graph (igraph).
  - Access: network distance to public/open space, transit, walk-sheds.
  - Socio-economic: population density, pricing per m² (commercial/residential) aggregated per tile.
- **Rationale**: Same code runs in M2 (library) and M7 (variant re-analysis) for honest character match.
- **Alternatives**: Ladybug/Honeybee (Rhino-oriented stack), separate analysis code per module (drift risk).

## R11. Frontend and the clutter-free UX

- **Decision**: React + TS + Vite; Radix primitives with an in-house token-based design system
  (light/dark); react-three-fiber viewer with instanced meshes + LOD for 5,000 buildings;
  MapLibre for site pick. Journey implemented as a state machine (brief → site → review → generate
  → refine → export) that decides which surfaces exist. Enforcement: ESLint rule + Playwright test
  counting focusable controls in default state per route (budget ≤ 9); axe-core in CI.
- **Rationale**: Constitution I is non-negotiable; enforcement must be automatic, not taste-based.
- **Alternatives**: Dashboard-style layout with all panels docked (explicitly rejected by owner).

## R12. Exports and guideline book

- **Decision**: IFC4 via IfcOpenShell (IfcSite/IfcBuilding/IfcBuildingStorey stubs + IfcSpace
  massing), 3DM via rhino3dm with layer tree, DXF via ezdxf (layers per class), glTF 2.0 via pygltflib,
  OBJ, GeoJSON (EPSG:4326 + local CRS sidecar). Guideline book: HTML templates + SVG diagrams → PDF via
  WeasyPrint. XLSX via openpyxl. Nightly export validation in Rhino 8, Revit, AutoCAD, QGIS on a
  Windows validation runner.
- **Rationale**: All open or file-format libraries; no hosted geometry dependency.
- **Alternatives**: Speckle as export hub (optional later integration).

## R13. Auth, tenancy, security

- **Decision**: OIDC/SAML SSO via a managed identity provider; org → project RBAC (owner, editor,
  viewer, share-link viewer); Postgres row-level security by `org_id`; per-project KMS data keys for
  uploads; training opt-in flag stored per org and enforced in the data pipeline.
- **Rationale**: FR-070–072 and NFR security.
- **Alternatives**: Custom auth (unnecessary risk).

## R14. Observability and quality dashboards

- **Decision**: OpenTelemetry traces across services (trace id carried in schema envelopes),
  Prometheus metrics per stage, Grafana dashboards per gate metric, golden-site scores published
  from CI.
- **Rationale**: NFR observability; gates must be visible weekly.

## Local environment note

- Development host (Windows 11) has Python 3.11, uv 0.11 and git; **Node.js is not installed** —
  required for `apps/web` (Node 22 LTS + pnpm). Services target Python 3.12 via `uv python install 3.12`.
  Docker Desktop is required for PostGIS, Temporal and object storage in local dev.
