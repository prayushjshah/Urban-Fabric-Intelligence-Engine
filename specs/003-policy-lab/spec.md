# Feature Specification: Policy Lab (Comply and Policy modes)

**Feature Branch**: `003-policy-lab`

**Created**: 2026-09-21

**Status**: Draft

**Input**: User description: "Policy Lab: two modes of use for UrbanLM/Pingala. COMPLY mode for designers who must adhere to current statutory guidelines; POLICY mode for policy makers, planning authorities and researchers who write or revise guidelines — statutory parameters become variables, alternative rule sets as values or ranges, side-by-side comparison, seeded heuristic and Monte Carlo simulation across sites and ranges, results never discarded for breaking the current code but always reported as honest deltas against a chosen baseline, statistical and comparative outputs (distributions, spider charts, sensitivity, trade-off frontiers, robustness), versioned shareable scenarios exported as a policy brief. Same kernel, data and judge in both modes; mode always visible. Goal: UrbanLM becomes the default tool for urban development policy makers worldwide. Requires a constitution amendment scoping 'hard constraints win' to Comply mode while keeping honesty guarantees in both modes."

## Clarifications

### Session 2026-09-22 (owner direction)

- **Q: What is the non-binding mode called, and what does it do today?** → A: **Explore**, and it
  is the default for new projects. In Explore mode the statutory code is not binding for single
  designs: it is reported as a baseline delta, and a design is never labelled compliant with a
  code it goes beyond. Comply is today's behaviour. Policy studies (rule sets, ranges, simulation:
  User Stories 1–4) build on Explore later.
- **Implemented:**
  - RFC-0018 (UPS 1.9.0) and constitution 2.2.0 (V scoped to Comply mode, FR-024).
  - FR-001 to FR-003: the mode is recorded on the project, intent and variant; a static badge
    shows it; the switch is in the site-rules chip panel.
  - FR-011: every rule the design goes beyond is kept, with its delta, in
    `constraint_report.baseline`.
- **Density comes from data before the code.** In both modes the FSI target follows the density
  hierarchy (`massing.fsi_basis`). The code's FSI comes last and only through the code pack's
  evaluation (`pingala_codepacks.baseline.baseline_fsi`).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Test a proposed rule change against today's rules (Priority: P1)

A planning officer wants to know what happens if the maximum FSI near a transit corridor rises from 2.4 to 4.0 and the rear setback is relaxed. In Policy mode they start a policy study from the current code (the "baseline"), change two values to create a "proposed" rule set, pick a district (a set of sites) and run it. Pingala generates designs under both rule sets on the same sites and shows how the outcomes change: housing capacity, open space, daylight, walkability and parking. Designs that break today's code but follow the proposed rules are kept and clearly labelled as such.

**Why this priority**: this is the core promise of Policy mode and the smallest slice that makes Pingala useful to someone who writes rules. It is valuable on its own, even without ranges or Monte Carlo.

**Independent Test**: create a study with a baseline and one edited rule set on one district, run it, and check that both sets of results appear side by side with deltas. Results that exceed the baseline must be labelled "not allowed under current rules", never "compliant".

**Acceptance Scenarios**:

1. **Given** a district with sites that use DCPR 2034, **When** the officer creates a study from the baseline and raises FSI to 4.0, **Then** the study shows baseline and proposed outcomes side by side for every chosen outcome, with the difference, e.g. "+38% housing units".
2. **Given** a proposed rule set that exceeds the baseline, **When** a resulting design breaks a baseline rule, **Then** the design is kept, marked "Allowed under Proposal A · Not allowed under DCPR 2034 (Reg. 30)", and never marked compliant with the baseline.
3. **Given** a finished study, **When** the officer opens any single result, **Then** they can view that design in 3D with its rule set, seed and baseline status, as in the design journey.

---

### User Story 2 - Explore ranges with seeded simulation and read the statistics (Priority: P1)

A researcher does not know the right height cap. They enter ranges instead of values (height cap 24–70 m, open space 15–35%, parking 0–1 space per home) and ask for a simulation of, say, 500 runs across the district. Pingala samples the ranges reproducibly, generates and judges each run, and presents the results statistically:
- the distribution of each outcome (a histogram or bell curve with the median and spread);
- which rule drives which outcome (sensitivity);
- the trade-off frontier between two chosen outcomes, e.g. housing units against open space;
- how often each outcome target is met.

**Why this priority**: range exploration is what separates writing rules from checking them, and it is the statistical view policy makers expect.

**Independent Test**: define three ranges and 200 runs on one district, run it twice with the same seed, and confirm identical statistics. Sensitivity must rank the parameters, and each chart must show its sample size and method.

**Acceptance Scenarios**:

1. **Given** ranges for three rules and a run count, **When** the simulation runs, **Then** each outcome shows a distribution with median, spread and sample size, and results stream in while it runs.
2. **Given** the same study, seed and versions, **When** the simulation runs again, **Then** every number is identical.
3. **Given** a finished simulation, **When** the researcher opens "What drives it", **Then** each outcome lists the rules in order of influence, with a plain-language sentence such as "Height cap explains most of the change in housing units".
4. **Given** targets for outcomes (e.g. open space ≥ 25%), **When** the simulation finishes, **Then** Pingala reports the share of runs that meet each target and the ranges of rules where they are most often met.

---

### User Story 3 - Compare several guideline sets side by side (Priority: P2)

A policy team has three candidate guideline sets: "Transit bonus", "Green first" and "Status quo". They compare all three on the same districts. A spider (radar) chart overlays the sets across the chosen outcomes, a table lists the medians and deltas against the baseline, and a single sentence summarises the strongest trade-off.

**Why this priority**: comparing options is how policy decisions are made. It builds on stories 1 and 2.

**Independent Test**: compare three rule sets on one district. The spider chart shows three shapes on the same normalised axes, the table matches the individual studies, and the axis scales are shown.

**Acceptance Scenarios**:

1. **Given** two to five rule sets on the same districts, **When** the team compares them, **Then** a spider chart and a table show each set's median outcomes on the same scales, with the baseline drawn as a reference.
2. **Given** a comparison, **When** a set is better on some outcomes and worse on others, **Then** the summary states the trade-off in plain words without declaring a winner unless targets were set.

---

### User Story 4 - Share and export a policy brief (Priority: P2)

The team shares a study with colleagues in the organisation and exports a policy brief for a council meeting. The brief contains:
- the rule sets and ranges, and the baseline;
- the sites and districts;
- charts, tables and example designs;
- method notes: sampling, seeds, run count, versions and data status.

**Why this priority**: results only matter if they reach decision makers with enough method detail to be trusted and reproduced.

**Independent Test**: export a finished study. The brief opens as a standalone document, contains every rule set, chart and method note, and its numbers match the study.

**Acceptance Scenarios**:

1. **Given** a finished study, **When** a colleague in the same organisation opens its link, **Then** they see the same results and can re-run it to reproduce them.
2. **Given** a finished study, **When** the team exports a policy brief, **Then** the brief includes the method notes and labels any result that relies on unvalidated local data.
3. **Given** a study edited after sharing, **When** it is saved, **Then** a new version is created and earlier versions stay viewable.

---

### User Story 5 - Always know which mode you are in (Priority: P1)

A designer uses Pingala to deliver a compliant scheme, and the same person later explores a policy idea. The current mode is always visible. Switching modes never changes how an existing design is labelled against the statutory code, and a design made in Policy mode is never presented as statutorily compliant unless it is.

**Why this priority**: mixing the two modes silently would destroy trust. In Comply mode Pingala's value is that it is right about the rules.

**Independent Test**: create a design in Comply mode, switch to Policy mode and back, and check the design's compliance label is unchanged. Then create a Policy-mode design that exceeds the code, and check that no screen, export or share presents it as compliant with the code.

**Acceptance Scenarios**:

1. **Given** any screen, **When** the user looks at the header, **Then** the current mode (Comply or Policy) is visible without opening a menu.
2. **Given** a design created under a proposed rule set, **When** it is viewed, exported or shared anywhere, **Then** it carries the proposed rule set's name and its baseline status, e.g. "Not allowed under DCPR 2034", in the same place a compliance label would appear.
3. **Given** a user in Comply mode, **When** they generate designs, **Then** behaviour is unchanged from today: the code is binding and violations are flagged exactly as before.

---

### Edge Cases

- **No code pack for the district** (e.g. a city without one): the study still runs, results are reported as absolute outcomes, and the baseline is shown as "No statutory baseline".
- **A range makes every run fail** (e.g. a height cap below the minimum floor height, or open space above 100%): the study refuses to run and names the impossible range in plain words.
- **Conflicting rules in a proposed set** (e.g. a minimum plot size larger than the site): the conflict is reported before running, with the rules involved.
- **Very large run counts:** results stream as they arrive, a run can be paused and resumed, and every chart states the sample size so partial results are never mistaken for final ones.
- **Unvalidated local data:** results carry the data-status note, and the policy brief says how much of the result depends on unvalidated data.
- **Machine crash or interruption during a long simulation:** completed runs are kept and the simulation resumes where it stopped, giving the same final numbers.
- **Outcome undefined for some runs** (e.g. daylight cannot be computed): those runs are excluded from that outcome's chart, and the excluded count is shown.

## Requirements *(mandatory)*

### Functional Requirements

**Modes**
- **FR-001**: The system MUST offer two explicit modes: Comply (the statutory code is binding) and Policy (rules are variables). The current mode MUST be visible on every screen.
- **FR-002**: In Comply mode the system MUST behave exactly as today: code packs and user limits are hard constraints, violations are flagged, and no violating design is shown as valid.
- **FR-003**: Switching modes MUST NOT change the statutory compliance label of any existing design. A design MUST NEVER be shown as compliant with a statutory code it breaks, in either mode, on any screen, export or share.

**Rule sets**
- **FR-004**: In Policy mode users MUST be able to create a rule set by starting from a baseline code pack (or from no baseline) and changing any of its limits. The editable limits include FSI, height caps, setbacks, open-space ratios, coverage, parking norms, plot size and frontage minimums, amalgamation and podium rules, and bonuses such as TOD or premium FSI.
- **FR-005**: Each rule in a rule set MUST accept either a fixed value or a range (minimum and maximum, with an optional distribution: uniform by default, or triangular or normal with a centre).
- **FR-006**: The system MUST check a rule set before running and refuse impossible or self-contradictory combinations, naming the rules involved.

**Studies and simulation**
- **FR-007**: Users MUST be able to create a policy study: one or more rule sets plus a baseline, applied to one or more districts or sites, with a chosen list of outcomes and optional targets.
- **FR-008**: The system MUST run studies in two ways:
  - **Fixed:** one run per rule set per site, for fixed values.
  - **Simulation:** N seeded runs that sample the ranges. The default is a space-filling sample (e.g. Latin hypercube), with pure random Monte Carlo available.
- **FR-009**: Given the same study definition, seed and system versions, a study MUST produce identical results.
- **FR-010**: Each run MUST use the same design engine, data and judge as the design journey, so results are comparable with designs made in Comply mode.
- **FR-011**: Results that break the baseline MUST be kept and labelled with the baseline rules they break and by how much. They MUST NOT be discarded or hidden.

**Outputs**
- **FR-012**: For each outcome the system MUST show its distribution (histogram with a smoothed curve) with median, interquartile range, minimum, maximum and sample size.
- **FR-013**: The system MUST show sensitivity: for each outcome, the rules ranked by influence, with a plain-language summary.
- **FR-014**: The system MUST show a trade-off frontier between any two chosen outcomes, highlighting runs that no other run beats on both.
- **FR-015**: When targets are set, the system MUST report robustness: the share of runs meeting each target, overall and per site. It MUST also report the rule ranges where targets are met most often.
- **FR-016**: The system MUST compare two to five rule sets side by side with a spider (radar) chart on normalised axes (scales shown) and a table of medians and deltas against the baseline.
- **FR-017**: Every chart and number MUST carry provenance on demand: rule set, runs, seed, versions, data status and method. It MUST state its sample size.
- **FR-018**: Users MUST be able to open any single run as a full design, with its 3D view, rules and baseline status.

**Sharing, versions and export**
- **FR-019**: Studies MUST be versioned. Every edit after running creates a new version, and earlier versions stay viewable and re-runnable.
- **FR-020**: Studies MUST be shareable within the organisation (view or edit).
- **FR-021**: Users MUST be able to export a policy brief as a document containing:
  - the rule sets and baseline;
  - the districts;
  - the charts and tables;
  - example designs;
  - method notes (sampling, seeds, runs, versions);
  - data-status notes.

**Experience and scale**
- **FR-022**: Policy mode MUST follow the clutter-free principle. It has one clear entry point. A new study opens with sensible defaults (baseline = the district's code pack, three key outcomes, 200 runs), and advanced options (distributions, sampling method, targets) are one step away, never on the default view.
- **FR-023**: Long simulations MUST stream partial results, be pausable and resumable, and survive interruption without changing final results.

**Governance**
- **FR-024**: The constitution MUST be amended to scope "Hard Constraints Win" to Comply mode, while keeping its honesty guarantees in both modes: conflicts are always surfaced, and nothing is ever presented as compliant when it is not.

### Key Entities

- **Mode:** Comply or Policy; set per user session and shown on every screen. It is recorded on every study and every design created in it.
- **Baseline:** the statutory code pack a study is measured against (e.g. DCPR 2034, Suburbs), or "No statutory baseline".
- **Rule set:** a named, versioned set of rules derived from a baseline or written from scratch. Each rule is a fixed value or a range with a distribution.
- **District:** a named collection of one or more sites with their context and local-data status.
- **Policy study:** rule sets plus a baseline, applied to districts, with chosen outcomes, optional targets, a sampling method, a run count and a seed. It is versioned and shareable.
- **Run:** one design generated for one site under one sampled set of rule values. It carries its outcomes, baseline status (the rules it breaks and the deltas), seed and provenance.
- **Outcome:** a measured result per run, such as FSI achieved, housing units, open space share, walkability, daylight, parking, street continuity or brief fidelity.
- **Study result:** the aggregated statistics (distributions, sensitivity, frontier, robustness, comparison) for one study version.
- **Policy brief:** the exported document for one study version.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A policy officer who is new to Pingala can create a study from a baseline, change two rules and see the side-by-side comparison in under 10 minutes, with no training.
- **SC-002**: A 200-run simulation on a district of up to 5 sites produces its first charts within 1 minute and finishes within 30 minutes on the reference workstation.
- **SC-003**: Re-running any study with the same seed and versions reproduces 100% of its numbers exactly.
- **SC-004**: In an audit of every screen, export and share, no Policy-mode design that breaks the statutory baseline is presented as compliant (0 occurrences).
- **SC-005**: Switching modes changes the compliance label of 0 existing designs.
- **SC-006**: In a validation set of known cases, where one rule deliberately dominates an outcome, sensitivity analysis ranks the dominant rule first in at least 90% of cases.
- **SC-007**: Test users from planning authorities rate the exported policy brief as "ready to present with minor edits" or better in at least 4 out of 5 reviews.
- **SC-008**: The default Policy-mode views stay within the clutter-free control budget (no more than 9 controls on a default view).

## Assumptions

- **Access:** Policy mode is available to all signed-in users. Organisations may later restrict it to a role; access controls reuse the existing organisation and capability model.
- **Outcomes:** the default outcome list is housing capacity (units or built area), open space share and walkability. Daylight, parking, street continuity, FSI achieved and brief fidelity can be added.
- **Housing units:** estimated from built floor area and a configurable average unit size per district. The default is taken from local practice where known, and the estimate is always labelled.
- **Baseline:** where a district has a code pack (today DCPR 2034, later UDCPR and GDCR), it is the default baseline. Elsewhere the baseline is "No statutory baseline".
- **Sampling:** the default is a space-filling design (Latin hypercube), because it covers ranges better than pure random sampling for the same run count. Pure Monte Carlo is available as an option.
- **Sensitivity:** uses standard global methods, for example variance-based indices, or rank correlation as a fast fallback. Each method's limits are stated in the method notes.
- **Scale:** simulations run on the organisation's own compute. The v1 target is up to 1,000 runs per study; larger studies can be queued.
- **Data:** results may use unvalidated local data, always labelled (the existing data-status rules from feature 002 apply).
- **Engine:** the design engine, data hub, judge and design memory from features 001, 002 and the R&D loop are reused; this feature adds the rule-set layer, the study and simulation orchestration, the statistics and the Policy-mode experience.
- **Out of scope for v1:** legal drafting of regulation text, public consultation portals, and financial feasibility modelling beyond simple built-area and unit estimates.
