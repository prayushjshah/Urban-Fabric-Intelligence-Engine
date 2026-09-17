# Feature Specification: On-demand City Data with Professional Validation

**Feature Branch**: `002-city-data-validation`

**Created**: 2026-09-17

**Status**: Draft

**Input**: User description: "On-demand city data acquisition with professional validation. Pingala 1 must work for any city a designer picks, not only cities already in the library. One data pipeline runs in two modes: continuous background collection over a prioritised queue, and on-demand collection when a designer places a site where we have no local data. Open sources only, internal use only, licence recorded for every dataset. Staged delivery: site and surroundings within about two minutes, automatic quality checks, heavier layers later. Designers may design on provisional data but are always informed. Trusted Validators review layer by layer (accept, correct, reject); corrections become training data; validated data merges into the main library with audit trail and versioned reversible merges. Owner update: every new dataset gets a second validator's review, and up to 5 validators can review a new dataset."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Design anywhere, with local data fetched on the spot (Priority: P1)

A designer places a site in a city Pingala has never seen (for example, a plot in Nashik). Instead of an
empty context, the product says, in one quiet line, that it is getting local data. Within about two
minutes the site's streets, surrounding buildings and land use appear, and the designer continues:
the brief is read, rules are checked where a code pack exists, and designs are generated. A small
status chip reads "Provisional local data" and every result made on it (intent, variants, exports,
guideline book) states that the local data has not yet been checked by a professional.

**Why this priority**: Without it the product only works in pre-collected cities. It is the core
promise of working for "any site".

**Independent Test**: Place a site in an area with no collected data; confirm surroundings appear
within the time target, a design can be generated, and the provisional notice appears on screen and
in every export.

**Acceptance Scenarios**:

1. **Given** a site where no local data exists, **When** the designer confirms the boundary, **Then**
   collection starts automatically and the designer sees a single plain status ("Getting local data…")
   without extra steps.
2. **Given** collection is running, **When** the site and surroundings are ready, **Then** they appear
   on the site preview and the status changes to "Provisional local data".
3. **Given** provisional local data, **When** the designer generates or exports, **Then** the design,
   guideline book and exported files carry a clear "based on provisional local data" notice.
4. **Given** an area where local data already exists and is verified, **When** a designer places a
   site there, **Then** no collection runs and the status reads "Verified local data".
5. **Given** a source is unavailable or returns nothing, **When** collection finishes, **Then** the
   designer is told plainly which layers are missing and can still design with their own inputs.

---

### User Story 2 - Validators review and approve local data (Priority: P1)

A trusted professional with the Validator role opens a dedicated validation window listing areas
waiting for review, most urgent first (areas used by live projects first). For one area, they review
layer by layer on a map with imagery: street centrelines, classes and widths; building footprints
and heights (estimated values highlighted); land-use zone and plan reservations; which building code
applies and the area type. Automatic quality checks point them to likely problems first. For each
item or group of items they accept, correct (e.g. change a street width from 9 m to 12 m, set a
building to 7 floors) or reject. When every layer is reviewed they approve the area; once a second, different
validator has also reviewed it, it merges into the main library.

**Why this priority**: Unchecked data silently shapes code checks (road width drives permissible
FSI) and designs. Professional validation is what makes the library trustworthy.

**Independent Test**: A validator reviews a collected area, makes corrections in each layer, approves
it, and the corrected values are visible to the next project that uses that area.

**Acceptance Scenarios**:

1. **Given** areas awaiting review, **When** a validator opens the queue, **Then** areas are ordered by
   urgency (in use by projects, then age) with a plain summary of what needs attention.
2. **Given** an area under review, **When** the validator opens a layer, **Then** flagged items
   (estimated, conflicting between sources, outliers) are listed first and located on the map.
3. **Given** a flagged item, **When** the validator corrects a value, **Then** the old value, new value,
   validator and time are recorded and the correction is marked as training data.
4. **Given** all layers reviewed, **When** the validator approves, **Then** the area goes to a second,
   different validator; when the required reviews pass it merges into the main library as a new
   version and its status becomes "Verified".
5. **Given** a user without the Validator role, **When** they try to open the validation window or
   approve data, **Then** access is denied and nothing about the queue is revealed.

---

### User Story 3 - Designers learn when their data changes status (Priority: P2)

A designer's project was built on provisional data. Later, the area is verified, possibly with
corrections (a road turned out to be 12 m, not 9 m, changing the permissible FSI). The designer is
told once, in plain words, that local data for their site has been verified and what changed that
affects their design. They can refresh the project to use the verified data. Existing designs are
never changed silently; they keep the data version they were made with.

**Why this priority**: Designers must be able to trust that numbers don't change behind their back,
and must know when a correction matters to their design.

**Independent Test**: Generate a design on provisional data, verify the area with a correction that
changes a code limit, and confirm the designer is notified with the specific change and can refresh.

**Acceptance Scenarios**:

1. **Given** a project using provisional data, **When** the area is verified, **Then** the designer
   sees a one-time notice with the changes that affect their site (e.g. road width, zone, limits).
2. **Given** the notice, **When** the designer chooses to refresh, **Then** constraints and intent are
   re-evaluated on verified data and any new conflicts are shown before regenerating.
3. **Given** an existing design, **When** the underlying data changes, **Then** the design keeps its
   original data version and remains reproducible.
4. **Given** a verified area is rolled back, **When** a project uses it, **Then** the designer is
   informed that the data returned to an earlier version.

---

### User Story 4 - Continuous background collection (Priority: P2)

An operator maintains a prioritised queue of areas to collect continuously (Mumbai wards, Pune peths,
Ahmedabad pols, then precedent cities worldwide by regional quota). Collection runs all the time
without disturbing on-demand requests, respects every source's usage limits, resumes after
interruptions, never duplicates areas, and sends collected areas into the same validation queue.

**Why this priority**: Builds the library ahead of demand and keeps the precedent library growing,
but designers are not blocked by it.

**Independent Test**: Queue 20 areas, interrupt collection midway, resume, and confirm all 20 are
collected once each with licence records and appear in the validation queue; an on-demand request
submitted meanwhile is served first.

**Acceptance Scenarios**:

1. **Given** a queue of areas, **When** collection runs, **Then** areas are processed in priority order
   and on-demand requests always jump ahead.
2. **Given** a source signals it is overloaded or limits usage, **When** collection continues, **Then**
   it slows down automatically and resumes later without failing the area.
3. **Given** an interruption, **When** collection restarts, **Then** completed work is kept and no area
   is collected twice.
4. **Given** the operator, **When** they view the queue, **Then** they see progress, failures with
   reasons, and per-region coverage against quotas.

---

### User Story 5 - Progressive enrichment with heavier layers (Priority: P3)

After the fast layers arrive, heavier layers fill in over time for the same area: building heights
from height datasets, terrain, greenery and permeable surfaces from satellite imagery, climate for
sun and wind, population, street-level imagery for facade and "feel" measurements, and official land
rates. Each layer appears in analyses and scores when ready; nothing waits for everything.

**Why this priority**: These layers improve accuracy and character matching but are not needed to
start designing.

**Independent Test**: For a freshly collected area, confirm each heavier layer is added later with its
own licence record and status, and scores that depend on it update without affecting existing
designs.

**Acceptance Scenarios**:

1. **Given** an area with fast layers only, **When** a heavier layer completes, **Then** it is added
   with its own provenance and becomes available for new analyses and designs.
2. **Given** a heavier layer is unavailable for a region, **When** analyses run, **Then** results state
   that the layer is missing rather than presenting estimates as measured.
3. **Given** street imagery, **When** it is processed, **Then** only derived measurements are kept and
   no faces, number plates or other personal information are stored.

---

### User Story 6 - Accountability: second reviews, audit, versions and rollback (Priority: P2)

Every change to library data is traceable: who collected, validated, corrected, approved or rolled
back what, when, and the before and after values. Each approval creates a new library version for
that area; an administrator or senior validator can roll an area back to any previous version in one
step. Every newly collected area needs a second review by a different validator before it merges, and
up to 5 validators can review the same new area (for example, specialists for streets, buildings and
plan maps). If any reviewer finds a problem, the area returns to review. An administrator can set how
many reviews an area needs (minimum 2, maximum 5).

**Why this priority**: Trusted experts still make occasional slips; traceability and one-step
rollback keep the library defensible without slowing experts down.

**Independent Test**: Collect several areas, confirm none merges until a second, different validator
has reviewed it, have up to 5 validators review one area, roll one area back, and confirm the audit
history shows every step with before/after values.

**Acceptance Scenarios**:

1. **Given** any validation action, **When** it is saved, **Then** an audit entry records actor, time,
   item, action, old value, new value and reason (if given).
2. **Given** an approved area, **When** an authorised person rolls it back, **Then** the previous
   version becomes current in one step and the rollback itself is audited.
3. **Given** a first validator approves a new area, **When** they submit, **Then** the area waits for a
   second review by a different validator and does not merge until that review passes.
4. **Given** a new area, **When** additional validators open it, **Then** up to 5 validators in total
   can review it; a sixth sees that the review panel is full.
5. **Given** any reviewer finds a problem, **When** they flag it, **Then** the area returns to review
   and projects using it are informed per User Story 3.
6. **Given** an administrator, **When** they change the number of required reviews (2–5), **Then** the
   change applies to areas not yet merged and is audited.

### Edge Cases

- A site straddles two collected areas, or an area boundary cuts through the site: data is joined
  seamlessly; the site's status is the weakest of the areas involved (provisional if any part is).
- Sources disagree (e.g. two footprint datasets overlap differently): the conflict is flagged for the
  validator; the designer sees one consistent choice labelled provisional.
- An area has almost no open data (sparse mapping): the designer is told plainly that surroundings
  are incomplete; the area is prioritised for validator attention.
- Two validators open the same area: each item can only be edited by one person at a time; the second
  sees who is working on it.
- A validator rejects a layer that a designer already used: the designer is informed; their existing
  designs keep their data version.
- A very large on-demand request (beyond the 50 ha site limit plus surroundings): the product collects
  the site and a bounded surrounding band only.
- A source's licence or terms change: new collection from that source stops until reviewed; existing
  data keeps its original licence record.
- A validator's access is removed: their past actions stay in the audit history; work in progress is
  released back to the queue.
- Rollback of an area that has since been validated again: rolling back selects a specific version,
  never silently discarding later versions (they remain in history).
- Collection is requested for an area in a restricted location: only what open sources publish is
  used; nothing is inferred beyond it.

## Requirements *(mandatory)*

### Functional Requirements

**Sources and responsible data**

- **FR-001**: The system MUST collect data only from open sources and official public registers, via
  their official interfaces or published downloads, respecting each source's terms and usage limits.
- **FR-002**: Every collected dataset MUST record source, licence, terms link, attribution, collection
  date, source version (where available) and checksum.
- **FR-003**: Collected and validated data MUST be for internal use only; the system MUST NOT offer any
  function to export or share the library's raw or corrected datasets outside the organisation.
  (Designs and required attributions in design exports remain allowed.)
- **FR-004**: The system MUST NOT store personal information derived from imagery or records (faces,
  number plates, individual owners); only derived, non-personal measurements are kept.
- **FR-005**: The system MUST NOT use external AI services for any collection, checking or estimation
  step.

**Collection pipeline (both modes)**

- **FR-010**: One pipeline MUST serve both continuous background collection and on-demand collection;
  on-demand requests MUST take priority over background work.
- **FR-011**: On-demand collection MUST start automatically when a designer confirms a site in an area
  without local data and MUST cover the site plus a surrounding context band.
- **FR-012**: Collection MUST be staged: fast layers (streets, buildings, land use) first; heavier
  layers (heights, terrain, greenery, climate, population, street imagery measurements, land rates)
  later, each independently.
- **FR-013**: Collection MUST be resumable and idempotent: repeating a request for the same area and
  source versions MUST NOT duplicate data.
- **FR-014**: Automatic quality checks MUST run on collected data and flag: estimated values, missing
  layers or gaps, conflicts between sources, and outliers (e.g. implausible street widths or heights).
- **FR-015**: The background queue MUST support priorities, regional quotas, pause/resume, and show
  progress and failures with reasons to operators.

**Status and designer experience**

- **FR-020**: Every area MUST have a data status visible to designers in plain words: Collecting,
  Provisional, Verified (and "Returned to review" when applicable).
- **FR-021**: Designers MUST be able to design, check rules and generate on provisional data.
- **FR-022**: Designers MUST always be informed when their site uses provisional data: on the site, in
  the review of the brief, on generated designs, and in every export and guideline book.
- **FR-023**: Designers MUST NOT see the validation machinery; only the status and plain notices
  (Constitution I). Status details (which layers are provisional or missing) MUST be one click away.
- **FR-024**: Each project and design MUST record the data version it used; data changes MUST NOT alter
  existing designs.
- **FR-025**: When an area used by a project changes status or version, the project's designer MUST be
  notified once, with the changes relevant to their site, and offered a refresh.

**Validation window**

- **FR-030**: Only users with the Validator role MUST be able to access the validation window and act
  on data; access MUST be role-based and organisation-scoped.
- **FR-031**: The validation queue MUST order areas by urgency (in use by live projects first, then age)
  and summarise what needs attention per area.
- **FR-032**: Validation MUST be layer by layer: streets (centreline, class, width), buildings
  (footprint, height/floors, estimated flag), land use and plan reservations, applicable code pack and
  area type — each on a map with imagery.
- **FR-033**: For each item or selected group, validators MUST be able to accept, correct (with value
  entry or geometry edit) or reject, with an optional reason.
- **FR-034**: Flagged items MUST be shown first, and validators MUST be able to see the evidence behind a
  value (source, estimation method, conflicting source values).
- **FR-035**: An area MUST only be approvable when every layer has been reviewed; while awaiting further
  reviews its status to designers stays "Provisional".
- **FR-036**: Only one validator at a time MUST be able to edit a given area layer; others see who holds
  it.
- **FR-037**: Corrections MUST be stored as labelled examples for improving estimation (heights, street
  widths, classes), linked to their evidence.

**Library merge, reviews, versions, audit**

- **FR-040**: When the required reviews pass (FR-043), the area MUST merge into the main library as a new
  version, keeping all previous versions.
- **FR-041**: Authorised users (administrators, senior validators) MUST be able to roll an area back to
  any previous version in one step.
- **FR-042**: Every collection, check, validation action, approval, merge, rollback and setting change
  MUST be audited with actor, time, item, action, old and new values and reason.
- **FR-043**: Every new area MUST be reviewed by at least 2 different validators (the first reviewer
  plus a second) before it merges; the required number of reviews MUST be configurable by
  administrators between 2 and 5 (default 2, audited).
- **FR-044**: Up to 5 validators MUST be able to review the same new area; a reviewer's own approval
  never counts as the second review.
- **FR-046**: If any reviewer flags a problem, the area MUST return to review and designer
  notifications MUST be triggered (FR-025).
- **FR-045**: Validated data MUST become available to new projects and to the precedent library
  analyses after merge.

### Key Entities

- **Area**: a geographic unit of collected data (tile or site-plus-surroundings), with status
  (collecting, provisional, verified, returned to review) and current version.
- **Collection Request**: an on-demand or background request for an area, with priority, requester,
  stages and progress.
- **Source Dataset**: one collected layer from one source for an area, with licence record, source
  version, checksum and collection date.
- **Layer**: a reviewable group of items in an area (streets, buildings, land use & reservations, code
  & area type, heavier layers), with review state and holder.
- **Quality Flag**: an automatically raised issue on an item (estimated, missing, conflict, outlier),
  with evidence.
- **Validation Action**: accept, correct or reject on an item or group, with actor, before/after values
  and reason.
- **Library Version**: an immutable snapshot of an area's approved data; the current version is used by
  new projects.
- **Review**: one validator's review of an area (first, second or additional; up to 5 per area), with
  reviewer, layers covered and outcome.
- **Training Example**: a validator correction with its evidence, used to improve estimation.
- **Data Notice**: a message to a designer about data status or version changes affecting their project.
- **Validator Profile**: a trusted professional with the Validator role (and optional senior rights for
  rollback), scoped to an organisation.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For 95% of on-demand requests, a site and its surroundings (streets, buildings, land use)
  are available to the designer within 2 minutes.
- **SC-002**: 100% of designs, guideline books and exports made on provisional data carry the
  provisional notice (verified by automated checks on every release).
- **SC-003**: 100% of stored datasets have complete licence records; 0 datasets come from non-open or
  terms-prohibited sources.
- **SC-004**: A validator can review and approve a typical 25 ha area (with its surroundings) in under
  20 minutes when flags are few, and flagged items are shown first in 100% of reviews.
- **SC-005**: Rolling an area back to a previous version takes one action and completes in under 1
  minute; 100% of rollbacks are audited.
- **SC-006**: 100% of merged areas show at least two reviews by different validators in their audit
  history; no area ever has more than 5 reviewers.
- **SC-007**: Designers affected by a status or version change are notified within 5 minutes, and no
  existing design changes as a result.
- **SC-008**: Background collection processes at least 50 areas per day without breaching any source's
  published usage limits, and on-demand requests are never delayed by it by more than 30 seconds.
- **SC-009**: After 500 validator corrections, the share of height and street-width values needing
  correction in newly collected areas falls by at least 30%.
- **SC-010**: In usability tests, designers correctly understand whether their local data is
  provisional or verified in 95% of cases, and validators rate the validation window ≥ 4/5 for clarity.

## Assumptions

- Validators are a small group of highly trained, trusted professionals; the product trusts their
  judgement. Every new dataset still gets a second review, up to 5 validators may review it, and
  audit, versioning and rollback provide traceability.
- All collected and validated data is internal to the organisation and never sold or shared; design
  outputs still carry the attributions required by source licences.
- Only open sources and official public registers are used; commercial imagery and paid feeds are out
  of scope.
- Where a published Development Plan map exists only as a document, extracting zones and reservations
  may need validator correction; the plan-map layer is therefore always reviewed.
- Building code packs remain limited to those already available (DCPR 2034 first); areas without a
  code pack use the generic "no local code applied" behaviour.
- The surrounding context band for on-demand collection defaults to a few hundred metres around the
  site and is bounded to keep collection within the time target.
- Validation happens on desktop; designers' status notices must work wherever designers work.
- Estimation models improved from corrections are self-hosted; no external AI services are used.
