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
- One click (avatar menu): projects, organisation, units (metric/imperial), theme, help, sign out.
- No persistent left toolbars, no docked multi-panel layouts.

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
- Advanced: coordinate system override, unit override, file repair details.
- Site repair confirmation appears inline as a map preview with "Looks right" / "Adjust" — only if
  repairs were made or location is uncertain.

### Step 2 — Review intent

- **Primary action**: "Generate".
- Default (budget 6 + chrome): character summary sentence; 3 headline controls (Density, Height,
  Street character) as simple segmented/slider controls; top-3 precedent cards (image, name,
  similarity %); conflicts banner (only if conflicts exist, with count); "Edit by typing" field; primary button.
- One click: each precedent card → weight + remove; conflicts banner → list with choices;
  "Show all parameters" → grouped, collapsed UPS groups (each shows ≤ 3 headline params first).
- Only when the brief was read without the language model (quota, busy, not set up): one quiet line
  under the summary ("Read with basic understanding — …"; never an error code). When reading again
  can help (model busy), it carries "Read again" (1 control), which takes the place of "Show all
  parameters" until the fuller reading arrives, so the screen stays ≤ 9 controls.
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
  built area, open space %); Undo; "Options" (variant gallery, only if > 1 variant); primary button.
- Only when the design falls short of the brief: one quiet line under the summary strip naming the
  most important gap and the rule that holds it back (e.g. "You asked for 40-storey towers. Here the
  rules allow about 10 floors: …"), with "What you asked for" (1 control) opening every ask, met or
  held back. When "Breaks N rules" is shown, that list moves into the broken-rules drawer instead
  (no extra control). Justification (Constitution V): a brief-vs-code gap must never be silent.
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

## Secondary areas (not part of the journey)

### Precedent explorer (reached from avatar menu → "Explore cities", or from a precedent card)
- Default (budget 5): search box, 3 filter chips (Region, Climate, Style), results grid, "Use in a brief" on hover/focus.
- One click: full fingerprint with 4–6 headline metrics; grouped metric sections collapsed.
- Advanced: compare fabrics, raw metric table, dataset licences.

### Analyse an existing area
- Entry: in Step 1, "Or analyse an existing area" quiet link → same site input → fingerprint view →
  primary action "Design with this character".

### Projects home
- Default: project cards (last opened first) + primary "New project". Budget 2 + chrome.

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
