# Feature Specification: Pingala 1 — Urban Fabric Intelligence Engine

**Feature Branch**: `001-urban-fabric-engine`

**Created**: 2026-09-17

**Status**: Draft

**Input**: User description: "Urban Fabric Intelligence Engine — PRD v0.1 (see `docs/PRD.md`). Turn a
plain-language brief plus a site boundary into a complete, buildable urban-block or small-district
design: guidelines, parameters and a 3D model, with every rule traceable to real precedent cities.
Always think of end-user experience; the UI must be clutter-free and must not show all functions at
once."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Brief + site to a first 3D district (Priority: P1)

An urban designer opens a new project, types a brief ("a medieval European city with a modern twist
that supports car traffic"), and gives the site by uploading a boundary file or drawing on a map. The
product shows a short, plain-language reading of the brief — character, key numbers (density, heights,
street character) and the top matched precedent cities — and asks the designer to confirm or adjust.
On confirmation it generates a massing model on the site: street hierarchy, blocks, parcels, building
masses, open spaces and attractors, shown in a 3D view with a small summary (FSI achieved, built area,
open-space share). The designer downloads the model and a guideline book.

The screen the designer sees at each step shows only that step: a single brief box and a site
drop zone first; then the intent card; then the 3D result with one "Download" action.

**Why this priority**: This is the core promise — brief to defensible massing in minutes. Without it,
nothing else has value.

**Independent Test**: With a seed precedent library and one golden site, a first-time user with no
training completes brief → confirmed intent → 3D model → download, and the files open in the target
design tools.

**Acceptance Scenarios**:

1. **Given** a new project, **When** the user enters a brief and uploads a valid boundary (DXF, DWG,
   3DM, KML or GeoJSON) or draws one on the map, **Then** the product shows the interpreted intent
   (character summary, 3 headline numbers, top 3 precedents with similarity scores) within 30 seconds.
2. **Given** the interpreted intent, **When** the user changes a headline value or removes a
   precedent and confirms, **Then** generation uses the edited intent.
3. **Given** a confirmed intent on a 25 ha site, **When** generation runs, **Then** a first variant is
   visible in 3D in under 2 minutes, with progress shown in plain language.
4. **Given** a generated variant, **When** the user asks "Why?" on any street, block or building,
   **Then** the product shows the rule applied and its source (precedent cities and weights, code, or user).
5. **Given** a generated variant, **When** the user downloads, **Then** they receive a layered 3D
   model in their chosen format and a guideline book with a diagram and rationale for every rule.
6. **Given** the first screen, **When** a first-time user views it, **Then** no parameter panel,
   metric table or settings are visible.

---

### User Story 2 - Hard compliance with local code (Priority: P2)

A developer working in Pune or Ahmedabad picks the local code (Maharashtra UDCPR or Gujarat GDCR) and,
optionally, adds their own limits (FSI target, height cap, setbacks, program mix). Every generated
variant respects these limits. Where the brief's character conflicts with the code (e.g. a narrow
medieval lane below the minimum road width), the product says so plainly and shows how it resolved
or which choice the user must make.

**Why this priority**: A beautiful but non-compliant massing is useless to developers and
authorities; compliance makes outputs defensible.

**Independent Test**: For 20 sites with manual code checks, generated variants match the manual FSI,
setback, height, ground coverage and parking results, and every character/code conflict is reported.

**Acceptance Scenarios**:

1. **Given** a site in Maharashtra, **When** the user selects UDCPR, **Then** buildable envelope,
   permissible FSI (including road-width-linked FSI), setbacks, height limits, ground coverage and
   parking norms are applied as hard constraints.
2. **Given** a brief that conflicts with a code rule, **When** intent is interpreted, **Then** the
   conflict is listed in plain language with the affected rule, before generation.
3. **Given** user limits stricter than code, **When** generating, **Then** the stricter limit wins
   and is marked as user-sourced.
4. **Given** any variant, **When** it is displayed or exported, **Then** it passes all hard
   constraints or carries a visible violation label and cannot be exported as compliant.
5. **Given** a site outside supported jurisdictions, **When** the user continues, **Then** the
   product offers a generic FSI/setback/height input and states that no local code pack is applied.

---

### User Story 3 - Refine by conversation and direct edits (Priority: P3)

The designer refines the result by typing ("make the streets narrower", "add a central plaza",
"raise heights near the plaza") or by acting directly in the 3D view: dragging an attractor, locking a
road, or painting a height zone. Only the affected parts update; locked elements stay put.

**Why this priority**: Designers never accept a first result; fast, natural iteration is what makes
the tool part of real practice.

**Independent Test**: On a generated variant, apply 5 scripted chat edits and 3 direct edits; each
update completes quickly, changes only affected elements, and locks survive regeneration.

**Acceptance Scenarios**:

1. **Given** a variant, **When** the user types an edit, **Then** the product shows a one-line
   summary of what will change, applies it, and the updated model appears in under 30 seconds.
2. **Given** a locked road, **When** any regeneration runs, **Then** the road is unchanged.
3. **Given** an edit that would break a hard constraint, **When** it is requested, **Then** the
   product explains the conflict and does not silently apply a non-compliant result.
4. **Given** any sequence of edits, **When** the user presses Undo, **Then** the previous state returns.
5. **Given** the refine view, **When** the user has not asked for parameters, **Then** only the chat
   box, the 3D view and at most 3 headline controls are visible; full parameters are one click away.

---

### User Story 4 - Compare variants (Priority: P4)

The designer asks for multiple options (10–50). The product shows them as a simple gallery sorted by
an overall score, with three scores per card — yield, walkability, character match. The user can
pick two or three to compare side-by-side and promote one as the working design.

**Why this priority**: Option studies are how designers and clients decide; this replaces days of
manual variant production.

**Independent Test**: Generate 20 variants for a golden site; all are compliant, scores are shown,
same seed reproduces identical variants, and side-by-side comparison works.

**Acceptance Scenarios**:

1. **Given** a confirmed intent, **When** the user requests N variants (10–50), **Then** N compliant
   variants appear progressively as they complete, each with yield, walkability and character-match scores.
2. **Given** a variant and its stored seed, **When** it is regenerated, **Then** the geometry is identical.
3. **Given** 2–3 selected variants, **When** the user opens compare, **Then** they see synced 3D views
   and a short difference summary.

---

### User Story 5 - Explore precedents (Priority: P5)

A designer, researcher or planner searches the library in plain language ("fabrics like Siena but with
6-storey blocks") or browses by style, region, climate or era. Results show city fabric thumbnails,
similarity scores and a few key metrics; opening one reveals its full fingerprint (form, feel and
environmental metrics). Favourites can be pinned into a brief.

**Why this priority**: Makes the knowledge base directly useful and builds trust in matches; also
serves researchers and educators.

**Independent Test**: Run the 200-query relevance benchmark; experts judge top-5 results relevant at
≥ 80%, and pinning a precedent to a brief changes the resulting intent.

**Acceptance Scenarios**:

1. **Given** a plain-language query, **When** searched, **Then** ranked fabrics with similarity scores
   appear within 1 second.
2. **Given** a result, **When** opened, **Then** its fabric fingerprint (form, feel, environmental and
   socio-economic metrics) is shown grouped and collapsed, with 4–6 headline metrics visible first.
3. **Given** a pinned precedent, **When** the user starts a brief, **Then** it is included in the
   intent with a visible, editable weight.

---

### User Story 6 - Fingerprint an existing area (Priority: P6)

A planner or designer uploads or selects an existing city area (a context site) and receives its
fabric fingerprint: measured form, feel and environmental metrics, plus the most similar fabrics in
the library. They can use that fingerprint as the target character for a new design ("continue the
fabric of this neighbourhood").

**Why this priority**: Supports contextual design and authority use (character-based codes).

**Independent Test**: Fingerprint 20 hand-measured areas; metrics fall within ±5% of hand
measurement and the fingerprint can seed a brief.

**Acceptance Scenarios**:

1. **Given** an existing area of 0.5–50 ha, **When** analysed, **Then** a fingerprint is produced in
   under 60 seconds for 25 ha.
2. **Given** a fingerprint, **When** the user selects "Design with this character", **Then** a new
   brief starts with that fabric as the primary precedent.
3. **Given** areas with missing data (e.g. unknown heights), **When** analysed, **Then** estimated
   values are clearly marked as estimated.

---

### User Story 7 - Build and grow the precedent library (Priority: P7)

A data curator (internal operator) adds cities to the library. The product acquires public data for a
sample area — street networks, building footprints and heights, 3D city models, street-level and
satellite imagery, open spaces, POIs, real-estate listings — records source and licence for each
dataset, and runs the full analysis catalogue: form metrics, perception (feel) scores, and
environmental and socio-economic analyses (solar radiation, sunlight hours, isovists, wind proxy, tree
cover, permeable surface, building heights, road widths, density, distance to public space, public
place area, human density, commercial and residential pricing, and more). New analyses can be added
to the catalogue and back-filled across the library.

**Why this priority**: The library is what every other story draws on. It is listed last because it
is an operator workflow, not an end-user one; user stories 1–6 run on a seed library while it grows.

**Independent Test**: Add 10 new city samples end-to-end; each has licence records, ≥ 90% height
coverage or estimated flags, all catalogue analyses computed, and appears in search. Re-running
ingestion produces no duplicates.

**Acceptance Scenarios**:

1. **Given** a city area, **When** the curator adds it, **Then** all available datasets are acquired
   with source, licence, terms and date recorded.
2. **Given** a source whose terms forbid automated collection, **When** acquisition runs, **Then** it is
   skipped or accessed via its official interface only, and the skip is logged.
3. **Given** a new analysis added to the catalogue, **When** back-fill runs, **Then** every existing
   sample gains the metric without re-acquiring data.
4. **Given** an ingestion re-run for the same area, **When** it completes, **Then** the library has no
   duplicate samples.
5. **Given** the library, **When** coverage is reviewed, **Then** regional quotas (including Indian,
   Asian, African and Latin American fabrics) are visible.

---

### User Story 8 - Projects, versions and sharing (Priority: P8)

Teams keep projects with version history, share a read-only link with a client, leave comments on the
model, and see export history. Access is controlled by organisation roles.

**Why this priority**: Needed for commercial, multi-person use, but builds on the core journey.

**Independent Test**: Two users in one organisation collaborate on a project; a third, external viewer
opens a share link read-only; version restore returns an earlier variant exactly.

**Acceptance Scenarios**:

1. **Given** a project, **When** any variant is generated or edited, **Then** a version is saved with
   everything needed to reproduce it.
2. **Given** a share link, **When** an external viewer opens it, **Then** they can view and comment but
   not edit or export (unless permitted).
3. **Given** a user without access to a project, **When** they try to open it, **Then** access is denied
   and no project data is revealed.

---

### Edge Cases

- Boundary file is open, self-intersecting, multi-part, in an unknown coordinate system, or in feet:
  the product repairs what it safely can, shows the result for confirmation, and asks one clear
  question when it cannot (e.g. "Where is this site?" with a map pin).
- Site below 0.5 ha or above 50 ha: the user is told the supported range; above 50 ha, the product
  offers to pick a sub-area.
- Brief is vague ("something nice"), contradictory, or in another language: the intent card states
  its assumptions and asks at most one question.
- No close precedent exists: the product shows the best matches with honest low scores and says so.
- Code makes the brief infeasible (e.g. requested FSI exceeds permissible): the conflict is reported
  with the maximum achievable value.
- Generation fails or times out mid-way: the user sees a plain message, keeps previous results, and can retry.
- Data gaps for a region (missing heights or imagery): results are marked as estimated.
- Export target cannot represent some element (e.g. arcades in GeoJSON): the export notes what was simplified.
- Very large result (5,000+ buildings): the 3D view stays responsive.
- Slow network or tab closed during generation: the job continues and the result is waiting on return.

## Requirements *(mandatory)*

### Functional Requirements

**Experience (applies to every user-facing surface)**

- **FR-001**: Each screen MUST present one primary action; secondary actions visually subordinate;
  tertiary actions behind an overflow or contextual menu.
- **FR-002**: The product MUST use progressive disclosure along the journey: Brief & Site → Review
  intent → Generate → Refine → Export. Only the current step's controls are visible by default.
- **FR-003**: Default views MUST show no more than 9 interactive controls; parameter groups MUST be
  collapsed by default showing at most 3 headline controls each, with "Show all" to expand.
- **FR-004**: Advanced content (full parameter schema, raw metrics, provenance details, debug data)
  MUST be reachable in at most 2 interactions but hidden by default.
- **FR-005**: Plain-language editing MUST be offered before parameter controls wherever a change can
  be described in words.
- **FR-006**: Every empty state MUST state the single next step; every error MUST say what happened
  and what to do, without technical jargon.
- **FR-007**: The product MUST meet WCAG 2.2 AA, support full keyboard use and honour reduced-motion
  preferences.
- **FR-008**: The product MUST remember a user's disclosure choices (e.g. expanded panels) per user.

**Brief, site and intent**

- **FR-010**: Users MUST be able to enter a brief in natural language and optionally attach
  reference images or reference cities.
- **FR-011**: Users MUST be able to provide a site as DXF, DWG, 3DM, KML or GeoJSON, or draw/pick it on a map.
- **FR-012**: The system MUST clean, close and georeference boundaries and show the result for
  confirmation before use.
- **FR-013**: The system MUST gather site context (adjacent roads, access points, neighbouring
  buildings) where public data exists.
- **FR-014**: The system MUST interpret the brief into a design intent covering network, mobility,
  blocks & parcels, massing, attractors, street edge, facade, open space and feel targets.
- **FR-015**: The system MUST match the intent to precedent fabrics and show the top matches with
  similarity scores and blend weights.
- **FR-016**: Users MUST review and be able to edit the interpreted intent before any generation.
- **FR-017**: The system MUST list every conflict (brief vs code, brief vs user limit, brief vs site)
  in plain language before generation.

**Compliance**

- **FR-020**: The system MUST support Maharashtra UDCPR and Gujarat GDCR code packs in v1, including
  FSI, road-width-linked FSI, setbacks, height limits, ground coverage and parking norms.
- **FR-021**: The system MUST treat code and user limits as hard constraints overriding style;
  when both exist, the stricter applies.
- **FR-022**: Sites outside supported jurisdictions MUST fall back to user-entered FSI/FAR, setback
  and height limits, clearly labelled as "no local code applied".
- **FR-023**: No variant violating a hard constraint may be presented as valid or exported as compliant.

**Generation**

- **FR-030**: The system MUST generate, on the site: access points and road hierarchy (arterial,
  collector, local, lane, pedestrian-only); attractors; blocks and parcels; building massing with
  attractor-driven height fields; frontage, setbacks, arcades and street-wall rules; facade parameters
  (WWR, bay rhythm, base-middle-top); open space and non-motorised network; parking allocation.
- **FR-031**: Generation MUST be deterministic: same intent, site, seed and versions produce identical output.
- **FR-032**: Users MUST be able to request 10–50 variants, each scored for yield, walkability,
  character match and a daylight proxy.
- **FR-033**: Each variant MUST be re-analysed with the same form and feel analysis used for the
  library and report its character match to the intent.
- **FR-034**: Chat edits MUST be applied as changes to the current intent and regenerate only affected stages.
- **FR-035**: Users MUST be able to drag attractors, lock roads and paint height zones; locks MUST
  persist across regenerations.
- **FR-036**: Users MUST be able to undo and redo edits.

**Transparency**

- **FR-040**: Every generated rule and parameter MUST carry provenance (precedent IDs and weights,
  code clause, or user) viewable via "Why?".
- **FR-041**: Every variant MUST store schema version, analysis and model versions, generator
  version, seed and precedent IDs.

**Outputs**

- **FR-050**: Users MUST be able to export the model as 3DM, IFC, DXF, glTF, OBJ and GeoJSON,
  organised in named layers (roads, parcels, buildings by use, open space, attractors).
- **FR-051**: The system MUST produce a guideline book (PDF) with, per rule: statement, diagram,
  rationale and provenance.
- **FR-052**: The system MUST produce a parameter and area sheet (spreadsheet) with FSI achieved,
  areas by use, parking, and block metrics.
- **FR-053**: Exports MUST carry required data attributions (e.g. OpenStreetMap).
- **FR-054**: The system MUST offer a public API covering brief/site submission, intent, generation,
  variants and exports.

**Precedent library & analysis**

- **FR-060**: The library MUST hold at least 300 analysed city fabrics at launch, with regional quotas
  including Indian, Asian, African and Latin American fabrics.
- **FR-061**: For each sample, the system MUST acquire available public data: street network,
  parcels, building footprints and heights, 3D city models, street-level imagery, satellite imagery,
  open space, land use, POIs and real-estate pricing (commercial and residential).
- **FR-062**: Every dataset MUST record source, licence, terms and acquisition date; sources whose
  terms forbid automated collection MUST be excluded or accessed only via official interfaces.
- **FR-063**: The system MUST compute form metrics (block size/shape, street widths, intersection
  density, connectivity/integration, parcel grain, coverage, FSI, height distribution, street-wall
  continuity, setback profile, open-space ratio, street H:W, orientation entropy).
- **FR-064**: The system MUST compute feel scores (enclosure, complexity, legibility, human scale,
  transparency, imageability, safety, liveliness) and facade traits (WWR, rhythm, materials,
  ground-floor activity) from imagery.
- **FR-065**: The system MUST compute environmental, spatial and socio-economic analyses including
  solar radiation, sunlight hours, sky-view factor, isovists, wind proxy, tree cover, permeable
  surface area, density, distance to public space, public place area, human density and real-estate pricing.
- **FR-066**: The analysis catalogue MUST be extensible: new analyses can be registered and back-filled
  across all samples without re-acquisition.
- **FR-067**: Estimated values (e.g. modelled heights) MUST be flagged as estimated wherever shown.
- **FR-068**: Ingestion MUST be idempotent (re-runs do not create duplicates).
- **FR-069**: Users MUST be able to search precedents by natural language and filter by style, region,
  climate and era, and to fingerprint an existing area (User Story 6).

**Accounts, projects, security**

- **FR-070**: The system MUST support organisations, single sign-on and role-based access
  (owner, editor, viewer).
- **FR-071**: Projects MUST keep version history, share links (read-only by default), comments and export history.
- **FR-072**: Client uploads MUST be encrypted at rest, isolated per project, and never used for
  training without explicit opt-in.
- **FR-073**: Units MUST default to metric with an imperial toggle.

### Key Entities

- **Project**: a design effort owned by an organisation; holds briefs, sites, intents, variants, versions, comments, exports.
- **Brief**: the user's natural-language description plus optional reference images/cities and user limits.
- **Site Context**: the cleaned site boundary, surroundings, applicable code pack and the resulting buildable envelope and hard constraints.
- **Code Pack**: a jurisdiction's rules (UDCPR, GDCR) expressed as hard constraints with clause references.
- **City Sample**: a tile of real city fabric with its acquired datasets and licence records.
- **Form Fingerprint**: the measured morphology and environmental/socio-economic metrics of a sample or design.
- **Feel Fingerprint**: perception scores, facade traits and a text description of how a sample looks and feels.
- **Analysis**: a registered, versioned metric in the extensible catalogue.
- **Precedent Match**: a library sample matched to an intent, with similarity score and blend weight.
- **Design Intent**: the interpreted, user-confirmed target parameters with provenance and conflicts.
- **Design Variant**: a generated design (network, parcels, massing, open space, facade parameters) with scores, seed and versions.
- **Lock / Override**: a user-fixed element (road, attractor, height zone) that persists across regenerations.
- **Export Bundle**: the set of files (3D model formats, guideline book, area sheet) produced from a variant.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Median time from starting a project to a usable first massing is under 5 minutes
  (versus 2–6 weeks today); first variant appears in under 2 minutes for a 25 ha site.
- **SC-002**: 90% of first-time users complete brief → download on first attempt with no help or documentation.
- **SC-003**: In usability tests, users rate interface clarity ≥ 4.5/5, and no default screen exceeds 9 interactive controls.
- **SC-004**: Designers rate character fidelity of results ≥ 4/5.
- **SC-005**: 100% of variants presented as valid pass all hard constraints; code-pack results match
  manual checks on 20 sites.
- **SC-006**: Chat edits produce an updated model in under 30 seconds.
- **SC-007**: ≥ 98% of exported files open without repair in Rhino 8, Revit, AutoCAD and QGIS.
- **SC-008**: Guideline book is ready in under 30 seconds.
- **SC-009**: ≥ 60% of generated projects use a variant as a project starting point.
- **SC-010**: Experts judge top-5 precedent results relevant in ≥ 80% of a 200-query benchmark;
  search results appear within 1 second.
- **SC-011**: Re-analysed variants score ≥ 0.8 character match to their intent.
- **SC-012**: The library holds ≥ 300 analysed fabrics with 100% licence records at launch.
- **SC-013**: 3D view stays smooth (no visible stutter) with 5,000 buildings on a standard designer laptop.
- **SC-014**: Service is available 99.5% of the time and supports 200 simultaneous generation jobs.
- **SC-015**: 95% of real client boundary files are processed without manual fixes.

## Assumptions

- Target users are professionals (architects, urban designers, developers, planners, researchers) on
  desktop/laptop browsers; phone use is limited to viewing shared projects.
- The product launches as a commercial, production-ready service; pricing, billing and plan tiers are
  handled in a separate specification.
- Code packs are limited to Maharashtra UDCPR and Gujarat GDCR in v1; others are later features.
- Public data acquisition follows each source's licence and terms; derived features (not raw imagery)
  are retained where terms require.
- Detailed building design, floor plans, structure, traffic microsimulation, energy/CFD analysis and
  cost estimation beyond area-based rates are out of scope (analysis hooks only).
- Geometry is produced by the product's own engine; no dependence on a third-party hosted geometry service.
- The build follows the PRD's parallel plan: a frozen shared parameter contract with mock modules first,
  then all modules to production gates.
- A seed library (≈ 30 fabrics) and 10 golden sites exist early so user stories 1–6 can be tested
  before the full 300-fabric library is complete.
