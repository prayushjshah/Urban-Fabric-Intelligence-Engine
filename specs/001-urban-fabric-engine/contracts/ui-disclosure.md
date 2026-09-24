# UI Disclosure Contract (Constitution Principle I)

Binding contract for `apps/web`. Every feature MUST be placed at one disclosure level. Adding anything
to a **Default** surface requires a written justification in the feature's PR and must stay within
the control budget. CI enforces budgets (focusable-control count per route in default state).

## Levels

| Level | Meaning | Reach |
|---|---|---|
| **Default** | Visible on arrival at a step | 0 interactions |
| **One click** | Behind a clearly labelled toggle, drawer, "Show all" or contextual menu | 1 interaction |
| **Advanced** | Power features, raw data, debug | ≤ 2 interactions (e.g. "More" → "Advanced parameters") |

## Global chrome (every screen)

- Default: product mark (home), project name, journey stepper (5 steps, read-only progress),
  avatar menu. **Budget: 3 controls.**
- One click (avatar menu): projects, Explore cities, organisation, units (metric/imperial), theme, help, sign out.
- No persistent left toolbars, no docked multi-panel layouts.
- Design mode indicator (RFC-0018): when a project is open, a small static badge beside the project
  name says how the building rules apply to its new designs — "Explore mode" (the default for new
  projects: rules are reported against, not applied) or "Comply mode" (rules bind). It is text, not
  a control: not focusable, not counted in the chrome budget; its tooltip (and screen-reader text)
  explains it and says where to change it ("Change it in the building rules on Describe"). Always
  "Explore mode" / "Comply mode", never bare "Explore" (that names Explore cities).

## Journey

The app is a single guided journey. Only the current step's surface exists.

```text
1 Describe  →  2 Review  →  3 Generate  →  4 Refine  →  5 Export
```

### Step 1 — Describe (brief + site)

- **Primary action**: "Read my brief" (enabled when brief text + site exist).
- Default (budget 4 + chrome): brief text box (large, with 3 rotating example briefs as placeholder),
  site drop zone with "or draw on map" link, primary button.
- One click: attach reference images/cities; add limits (FSI, height, setbacks, program mix);
  choose code pack (auto-suggested from site location, shown as a quiet chip once site is known).
- Design mode switch (RFC-0018), one click: inside the building-rules chip's panel (the chip ends
  with "· Explore mode" / "· Comply mode"), a labelled select "How the rules apply" — "Explore
  mode: report against the rules (no cap)" / "Comply mode: the rules bind" — with a hint that
  designs already made keep their own mode. It changes the project (`PATCH /projects/{id}` `{mode}`)
  and adds no default-view control. Every label after it follows each design's own recorded mode,
  so switching never relabels a design (FR-003).
- Advanced: coordinate system override, unit override, file repair details.
- Site repair confirmation appears inline as a map preview with "Looks right" / "Adjust" — only if
  repairs were made or location is uncertain.
- One click ("or draw on map"): the map site picker, a full-surface dialog over an open basemap.
  Default (measured 6 incl. Close): place search box (one search per Enter, no autocomplete), "Use my
  location" (browser permission only on click), "Draw boundary", the map canvas (one tab stop;
  arrows pan, Space adds a corner at the centre, Enter finishes, Backspace undoes), primary "Use this
  site". While drawing, "Draw boundary" gives way to "Undo last point" and "Clear" (7). Area and
  perimeter show live in the status line; crossing edges and sites outside 0.5–50 ha are explained
  in plain words. The basemap's legally required attribution stays as MapLibre's standard control
  (bottom right) and is not counted as a surface control.
- Where Pingala has no statutory rules for the site's location (anywhere outside Greater Mumbai
  today), the building-rules chip is replaced by one plain line — "Statutory guidelines for this
  location aren't in Pingala yet, so designs aren't checked against local rules." — and a quiet
  "Request guidelines for this area" (1 control; a thank-you only for now). Review shows the same
  line in place of the rules banner ("Rules that apply" gives way to the request, same budget), and
  exports say "No statutory check". Justification (Constitution V): never imply a code check.

### Step 2 — Review intent

- **Primary action**: "Generate".
- Default (budget 6 + chrome): character summary sentence; the read values (FSI, tallest, blocks,
  open space, car access, uses) as one roving list (1 control: one tab stop, arrow keys move),
  each row plain text with a quiet provenance hint ("from your brief", "from <place>", "from data",
  "set by you"); clicking a value edits it inline (one row at a time, Enter commits, Escape
  cancels); an edited value gets user provenance and flows into the intent and the kernel. No
  sliders. Top-3 precedent cards (image, name, similarity %); conflicts banner (only if conflicts
  exist, with count); "Edit by typing" field; primary button.
- One click: each precedent card → weight + remove; conflicts banner → list with choices;
  "Show all parameters" → grouped, collapsed UPS groups (each shows ≤ 3 headline params first).
- Only when the brief was read without the language model (quota, busy, not set up): one quiet line
  under the summary ("Read with basic understanding — …"; never an error code). When reading again
  can help (model busy), it carries "Read again" (1 control), which takes the place of "Show all
  parameters" until the fuller reading arrives, so the screen stays ≤ 9 controls.
- Explore mode (RFC-0018): the rules banner says "Explore mode: reported against <code>, not
  applied." (never "Checked against" or "already handled" for the code); in "Rules that apply" the
  code clashes are listed with their delta as "Reported, not applied (Explore mode)." (never "The
  local rule wins."), and the code's limits as the baseline, not as limits. Questions that would
  sharpen the density target (steps of `massing.fsi_basis` with no data) appear only in that drawer.
- Advanced: raw intent JSON, provenance per parameter, feel target vector.

### Step 3 — Generate

- **Primary action**: none while running ("Cancel" secondary); on completion auto-advances to Refine.
- Default: 3D view (progressively builds), plain-language progress ("Laying out streets…", 1 of 8),
  option "Make more options (10–50)" appears only after the first variant is ready.
- One click: stage timeline details.
- Advanced: seed, versions.

### Step 4 — Refine

- **Primary action**: "Export".
- Default (budget 7 + chrome): full-bleed 3D view; chat edit box ("Tell me what to change");
  3 headline controls (collapsed pill that expands); summary strip with 3 numbers (FSI achieved,
  built area, open space %); Undo; "Options" (variant gallery, only if > 1 variant); primary button;
  "Massing preview" (only when the design carries previews, below).
- Chat edit box = **one** control: Enter sends, so the send arrow inside the box is a pointer
  affordance and not a separate tab stop.
- Massing preview (RFC-0019, UPS 1.10.0; justification: the designer sees at once how the same
  built-up area reads tall and slim or low and spread, without an edit): a quiet segmented control
  over the model, bottom-right above the actions (mirroring the colour key on the left), with three
  options "As designed" (default), "Max height", "Max footprint". **Budget counting**: one roving
  radio group = **1 control** (one tab stop, arrow keys move and select). It appears only when the
  design carries previews and resets to "As designed" whenever the design changes (edit, Undo,
  option). It is a view toggle, not an edit: nothing is sent, the version history is unchanged.
  The model, its text alternative and the summary's FSI and built area show the chosen preview;
  one quiet line of text under it (not a control) gives floors and coverage ("3–12 floors · 26%
  coverage"), adds "· 41,400 m² not placed (height caps)" when a cap keeps part of the goal off the
  site, and says "Same in all three: every plot is at its height cap" when the three agree.
  Default count with it: chrome 2 + surface 6 (3D view, Massing preview, headline pill, chat box,
  Options, Export) = 8; Undo (once there is something to undo), "Breaks N rules" or "What you
  asked for" each take it to 9. The refine budget stays 7.
- Chat edit feedback (text, not controls; constitution 2.1.1): after an edit, one quiet line in the
  chat status "Understood: …" and, only when part of it isn't possible, a second quieter line
  "Can't do yet: …". An ambiguous request gets one calm clarifying question in the same status line;
  the designer answers in the same box (placeholder "Your answer"; Escape sets the question aside).
  No new default-view controls; Undo stays.
- Follow-up options (transient choice surface): when a request has several materially different
  valid meanings ("less dense": fewer, taller buildings / lower and spread out / simply less built),
  the question comes with 2–4 options shown as a compact choice list directly above the chat box:
  each a label and one line with the concrete effect (a disabled option says why it isn't
  possible here), plus "Something else…" (focuses the chat box to answer in your own words).
  Keyboard: focus lands on the first option; arrow keys / Home / End move, Enter chooses, Escape
  sets the question aside. **Budget counting**: the list is a composite widget with a roving
  tabindex, so it counts as **one** control while it is shown (like an open menu, it exists only
  while the question is pending); the default view is unchanged when no question is pending, and
  the list disappears as soon as an option is chosen, the designer answers, or Escape is pressed.
- Undo follow-up: undoing an edit the language model read adds one quiet control to the status line,
  "Undone. Not what you meant? **Tell me more**" (focuses the chat box, placeholder "Tell me more");
  typing continues with the undone request as context. It replaces no control and disappears with
  the next edit or Escape.
- Only when the design falls short of the brief: one quiet line under the summary strip naming the
  most important gap and the rule that holds it back (e.g. "You asked for 40-storey towers. Here the
  rules allow about 10 floors: …"), with "What you asked for" (1 control) opening every ask, met or
  held back. When "Breaks N rules" is shown, that list moves into the broken-rules drawer instead
  (no extra control). Justification (Constitution V): a brief-vs-code gap must never be silent.
- Explore mode designs (RFC-0018), in the same summary-strip slot as "Breaks N rules" (a broken
  safety floor or own limit still comes first): the code's name ("DCPR 2034") with "Beyond it on N
  rules" (1 control, opening the deltas against the code in the broken-rules drawer, titled "Where
  this design goes beyond DCPR 2034"; "What you asked for" moves inside it), or the plain text
  "Within DCPR 2034" (no control). Option cards and Compare say "Beyond DCPR 2034 · N rules" and
  "FSI 3.1 · DCPR 2034 allows 2.4 · +29%", never "of X allowed" or "Keeps every rule".
- Contextual (select an element in 3D): floating mini-menu with ≤ 4 actions — Why?, Lock,
  Move (attractors only), Paint height (zones only).
- One click: variant gallery (cards with overall score + 3 sub-scores; select 2–3 → Compare);
  "Why?" drawer (rule, source, precedents, weights); full parameter panel; comments; version history.
- Advanced: constraint report detail, analysis overlays (solar, isovist, wind proxy, density…)
  under "More → Analysis layers" (one overlay at a time), re-analysis fingerprint.

### Step 5 — Export

- **Primary action**: "Download".
- Default (budget 4 + chrome): format picker as 3 presets — "For Rhino" (3DM + PDF book),
  "For Revit / BIM" (IFC + PDF book), "For GIS" (GeoJSON + XLSX); "Share link"; primary button.
- One click: "Choose formats" (all: 3DM, IFC, DXF, glTF, OBJ, GeoJSON, PDF, XLSX); share permissions.
- Advanced: layer naming scheme, CRS for GIS export, simplification notes.
- Non-compliant variants: Download disabled for "compliant" presets; explicit "Export with violation
  label" is available one click away.
- Explore mode designs (RFC-0018): the gate stays "passed" (only safety floors and the designer's
  own limits count), and one calm line says the design is not held to the code and whether it goes
  beyond it ("Explore mode: not held to DCPR 2034; this design goes beyond it on N rules. The files
  say so."). Text, not a control; never wording that implies compliance with a code it goes beyond.

## Secondary areas (not part of the journey)

### Precedent explorer (reached from avatar menu → "Explore cities", the projects home, or from a precedent card)
- Route `/explore` (`?project=<id>` when opened from inside a project).
- Default (budget 5): a world map with one quiet dot per library place — filled = validated data,
  hollow = provisional — (the canvas is not a tab stop); "Find fabric like…" search box; 2 filters
  (Region, Form type); "Show as list" (the keyboard path to every place). No primary action until a
  place is picked. Measured: 4 surface + 2 chrome controls.
- One click (pick a dot or a list row): side card with name, city, up to 4 headline facts, a small
  plan preview (streets and buildings), the data-status note ("Validated for use, not through our
  two-person review — source and date on request"; owner attestation 2026-09-25,
  `docs/data/validation-attestation.md`) and the one primary action "Use in a brief" (adds the place to the current
  project's brief references, or starts a new project with it).
- One more click: "All measurements" inside the card.
- Advanced: compare fabrics, raw metric table.
- Owner decision (2026-09): no data-source or licence badges in the UI — only the validated /
  provisional status. Sources and licences stay recorded with every dataset (Principle
  "Responsible data").

### Evidence (reached from avatar menu → "Evidence")
- Route `/evidence`. A reading page: what we have measured on the real engine, what changed, what
  we do not know, and where the data stands. Not part of the journey, and reached by one quiet
  menu item, so no journey step gains a control.
- Default (budget 6): one checkbox, "Show where each number comes from", and one quiet "What holds
  it back" per before/after case (five today). No primary action: there is nothing to do here but
  read. Everything else is text and tables.
- One click ("Show where each number comes from"): every figure shows the repository path and the
  exact line of the report it was read from.
- Justification (Constitution III, "Traceable, not magic"): the page's whole purpose is showing the
  measured evidence with its provenance, so provenance is one control away rather than per-row
  clutter. Every number is read from a committed report at build time
  (`apps/web/src/evidence/read.ts`); a figure whose row has left the report disappears from the
  page rather than being remembered, and the unit tests fail when that happens.
- Honesty rules: no figure that is not in a committed report; the gaps ("what we do not know") are
  read from the reports in the reports' own words and are given the same weight as the results; no
  marketing language and no colour used to persuade.

### Analyse an existing area
- Entry: in Step 1, "Or analyse an existing area" quiet link → same site input → fingerprint view →
  primary action "Design with this character".

### Projects home
- Default: project cards (last opened first) + primary "New project". Budget 2 + chrome.
  A quiet "Explore cities" link sits beside the primary; it uses the chrome slot the home leaves
  free (the home has no stepper), so the total stays within budget 2 + chrome (5).

## Content & behaviour rules

- One primary button per screen; it is always bottom-right of the step surface (consistent placement).
- Numbers shown by default are rounded and labelled in plain words ("Density: medium · FSI 2.4").
- No jargon in default views (no "FormVector", "UPS", "seed"). Technical terms appear only in Advanced.
- Empty states: one sentence + one action.
- Errors: what happened + what to do; never a stack trace.
- Progress: plain-language stage names; never block the UI — user can leave and return.
- Motion: ≤ 200 ms transitions; respect `prefers-reduced-motion`.
- Disclosure memory: expanded panels persist per user (`User.preferences.disclosure_state`).
- Keyboard: every action reachable; `/` focuses chat/brief box; `?` shows shortcuts (Advanced).
- Accessibility: WCAG 2.2 AA contrast, visible focus, 3D view has a text summary alternative.

## Enforcement

| Check | Tool | Gate |
|---|---|---|
| Default control budget per route | Playwright script counts focusable, visible controls | CI blocks on exceed |
| One primary button per route | Playwright + `data-primary` attribute | CI blocks |
| Accessibility | axe-core in Playwright | CI blocks on serious/critical |
| First-time journey without settings | Scripted E2E: brief → download touching no panel | CI blocks |
| Usability | 5-user moderated test per release candidate; clarity ≥ 4.5/5 | Release gate |
