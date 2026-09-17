# Phase 0 Research: On-demand City Data with Professional Validation

Format: Decision / Rationale / Alternatives. All sources are open (owner decision 2026-09-17); all data is
internal use only.

## D1. Area identity and tiling
- **Decision**: A fixed geographic grid of 0.005° × 0.005° cells (≈ 550 m × 520 m at Mumbai's latitude),
  keyed `g5:<lat_index>:<lon_index>`. An "area" in the review queue is a connected group of cells
  collected together (a site plus its context band, or a background queue entry). Library data is stored
  per cell so neighbouring collections join seamlessly and never duplicate.
- **Rationale**: Deterministic keys make collection idempotent (FR-013). Rectangular cells map directly
  to source bounding-box queries (Overpass, Overture). Per-cell storage handles sites that straddle areas
  (edge case).
- **Alternatives**: H3 hexagons (hexagons don't match bbox APIs, and clipping adds work); per-request
  polygons (duplicates and seams across requests).

## D2. Stages and sources (open only)

| Stage | Layer | Open source (access) | Licence | Time target |
|---|---|---|---|---|
| Fast | Streets, paths, transit stops, land use, parks, POIs, trees | OpenStreetMap via Overpass (dev) → own planet extract / own Overpass (production) | ODbL | ≤ 60 s |
| Fast | Buildings (merged footprints) | Overture Maps buildings (GeoParquet on public cloud storage, bbox-filtered) + OSM | ODbL / CDLA-Permissive-2.0 (per Overture theme) | ≤ 60 s |
| Heavy | Extra footprints | Microsoft Global ML Building Footprints (quadkey tiles), Google Open Buildings v3 (S2 cell files) | ODbL / CC BY 4.0 | minutes |
| Heavy | Heights | GHSL built height (Copernicus, open), Google Open Buildings 2.5D where available | CC BY 4.0 | minutes |
| Heavy | Terrain | Copernicus DEM GLO-30 (open cloud tiles) | Copernicus DEM licence (free) | minutes |
| Heavy | Greenery / permeability | Sentinel-2 L2A via open STAC catalogues (e.g. Earth Search) | Copernicus open data | minutes |
| Heavy | Climate | Climate.OneBuilding EPW/TMY; Open-Meteo historical (ERA5-derived) | CC BY 4.0 | seconds |
| Heavy | Population | WorldPop, GHSL-POP | CC BY 4.0 | minutes |
| Heavy | Street imagery measurements | Mapillary API (free developer token) | CC BY-SA 4.0 (derived features only) | hours |
| Registry | Land rates | Maharashtra IGR Annual Statement of Rates (official public document) | Public government publication (VERIFY terms) | batch |
| Registry | DP zones/reservations | Published Development Plan maps (official PDFs/GIS where released) | Public government publication (VERIFY terms) | batch + validator digitisation |

- **Rationale**: Fast layers give designers streets, buildings and land use within the 2-minute target
  (SC-001). The rest fills in independently (FR-012).
- **Alternatives**: Esri/Google/Bing imagery basemaps (terms don't allow this use); property portals
  (excluded).

## D3. Imagery shown in the validation window
- **Decision**: Validators see (a) our own vector basemap built from OSM, (b) a true-colour Sentinel-2
  mosaic rendered by us from open data (10 m), (c) Mapillary street photos near the selected item (API,
  shown with attribution, not stored), and (d) national open orthophotos where a country publishes them.
- **Rationale**: Only open imagery may be used. 10 m satellite is too coarse for individual buildings in
  India, so street photos and footprint overlays carry the building-level evidence.
- **Known limitation**: No open high-resolution imagery covers most Indian cities. Validators may use
  their own professional knowledge and official documents (DP maps). This is recorded as an assumption.
- **Alternatives**: Commercial imagery (excluded by owner decision); EOX Sentinel-2 cloudless (CC BY-NC-SA
  for recent years; the non-commercial term is unsuitable for a commercial company).

## D4. Pipeline execution
- **Decision**: A new **Data Hub** service with a durable job queue (Temporal in production; the existing
  in-process runner in dev). Two priority lanes: `on_demand` (always first) and `background`. Workers run
  one stage per layer as idempotent activities with per-source rate limiters. Caches keyed by
  (source, cell, source version).
- **Rationale**: Meets FR-010/013/015 and SC-008 (on-demand never waits more than 30 s behind background
  work). Reuses the feature-001 OSM adapter and normaliser.
- **Alternatives**: A cron script (no priorities, no resume); a separate queue per source (harder to
  prioritise across a site).

## D5. Staging, corrections and versions
- **Decision**: Collected data is immutable **raw layers** per cell. Validator actions are stored as
  **corrections** (accept/correct/reject overlays with before/after values). The **resolved layer** is
  raw plus corrections. Merging writes an immutable **library version** per cell (resolved snapshot plus
  provenance). "Current version" is a pointer, so rollback is one pointer change (FR-041, SC-005). Projects
  store the version ids they used (FR-024).
- **Rationale**: Never mutating raw data keeps audits exact and training examples clean (FR-037, FR-042).
- **Alternatives**: Editing data in place (loses before-values; no rollback); a full copy per edit
  (storage heavy).

## D6. Review workflow (owner rule)
- **Decision**: Per area version, `required_reviews` (org setting, default 2, allowed 2–5) and a hard cap
  of 5 distinct reviewers. The first reviewer reviews every layer and approves. Each further reviewer (a
  different person) confirms or flags. Merge happens when the approvals from distinct reviewers reach
  `required_reviews`. Any flag returns the area to review. Layer edit leases (15 min, renewable) prevent
  concurrent edits (FR-036).
- **Rationale**: Implements the owner's "second validator always; up to 5 can look" exactly (FR-043/044/046).
- **Alternatives**: Sampled spot checks (superseded by owner decision); unanimous 5-person review (too
  slow).

## D7. Roles
- **Decision**: Add organisation-level capabilities in the gateway: `validator`, `senior_validator`
  (rollback), `data_admin` (queue priorities, required-review setting, source switches). These sit
  alongside the per-project owner/editor/viewer roles.
- **Rationale**: Validation is organisation-wide, not per project (FR-030).

## D8. Quality checks (automatic flags)
- **Decision**: Rule-based, deterministic checks per layer. Each flag carries evidence and a severity.
  - **Street width:** outside class band, or a width tag conflicting with sidewalk geometry.
  - **Building height:** estimated; implausible (< 2.5 m, or > 250 m outside known tall zones); a ≥ 3-floor
    disagreement between OSM and GHSL/Google.
  - **Footprint:** overlaps between sources above 30% without a match; slivers; tiles with building
    coverage far below neighbours (sparse mapping).
  - **Land use:** missing or conflicting; zone unknown.
  - **Code & area type:** jurisdiction suggestion is uncertain near boundaries.
- **Rationale**: Flags must be explainable to professionals (FR-014, FR-034). No external AI (FR-005).
- **Later**: Self-hosted estimation models trained on corrections (SC-009) replace heuristics once enough
  corrections exist.

## D9. Designer notices
- **Decision**: SiteContext gains a `local_data` summary (status, per-layer status, version ids) via
  **RFC-0002** (UPS 1.2.0, additive). The web app shows one chip (Collecting / Provisional / Verified /
  Returned to review) with details one click away. The kernel copies the data status into the variant
  (rule provenance note), and the export/book writers add the provisional notice (FR-022). Notifications
  are delivered through the gateway's project event stream plus a stored one-time notice.
- **Alternatives**: Notices only in the UI (exports would not say it, failing SC-002).

## D10. Internal-use and privacy enforcement
- **Decision**: No API route exports raw or resolved library layers outside authenticated internal
  services (no bulk download endpoint). Imagery processing keeps only derived measurements, and faces and
  plates are never stored. Licence register entries are checked before a source is enabled; a source's
  status switches to `paused` when its terms change (edge case).
- **Rationale**: FR-003, FR-004; ODbL share-alike is not triggered because the database is not
  distributed (owner decision: internal only).

## D11. Validation window technology
- **Decision**: Part of `apps/web` under a role-gated route. MapLibre GL with our own vector tiles
  (generated from collected OSM/Overture layers) and a raster overlay for Sentinel-2. Item lists are
  virtualised; geometry edits are limited to vertex moves and simple polygon edits.
- **Rationale**: One design system and auth; follows Constitution I with its own disclosure contract
  (contracts/ui-validation.md).
