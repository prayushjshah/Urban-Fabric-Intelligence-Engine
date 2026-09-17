# UI Contract: Local Data Status (designers) and Validation Window (validators)

Extends `specs/001-urban-fabric-engine/contracts/ui-disclosure.md`. Constitution I applies: one primary
action per screen, progressive disclosure, control budgets enforced by tests.

## A. Designers: local data status (no validation machinery)

**Describe step (site preview)**
- **Default:** one quiet status line or chip under the site line:
  - "Getting local data…" (with a thin progress bar)
  - "Provisional local data"
  - "Verified local data"
  - "Local data returned to review"
- **One click (chip):** which layers are ready, provisional, or missing, in plain words, with a short
  explanation: "Checked by a professional" or "Not yet checked; designs will say so".
- **No new controls in the default view.** The chip replaces nothing and adds at most 1 control; the
  Describe budget stays within 9.

**Review, Refine, Export**
- **Review:** the rules banner mentions provisional data only when relevant ("Based on provisional local
  data").
- **Refine:** the summary strip gains no control; a small text label appears when data is provisional.
- **Export:** a line above the presets: "Includes a provisional-data notice". Files and the guideline
  book always carry the notice (automated test).

**Notices (one-time)**
- A single dismissible notice when data changes (verified, verified with changes, returned, rolled back).
  It has one primary action, "Refresh with verified data", and a quiet "Later".
- "What changed" is one click away and lists only changes that affect the site (road width, zone,
  limits).

## B. Validators: validation window (role-gated route `/validate`)

**Queue screen**
- **Primary action:** "Start review" on the most urgent area.
- **Default (budget 5 + chrome):** a list of areas (name, flag counts, "projects waiting", reviews n/required),
  a filter chip (All / Mine / Needs second review), the primary action.
- **One click:** area details, history.

**Area review screen**
- **Layout:** full map on the left; a single layer panel on the right. Layers are shown as a stepper
  (Streets → Buildings → Land use & plan → Code & area type), one at a time.
- **Primary action per layer:** "Mark layer reviewed". On the last layer: "Approve area" (first review) or
  "Confirm" / "Flag a problem" (later reviews).
- **Default (budget 9 including map controls):**
  - flagged-items list (flagged first)
  - selected item card with value, estimated badge and source
  - Accept / Correct / Reject
  - "Accept all unflagged"
  - primary action
  - layer stepper
- **One click:** evidence panel (sources, estimation method, conflicting values, nearby street photos),
  imagery layer switch (Map / Satellite 10 m / Street photos), multi-select tools.
- **Advanced:** raw attributes, geometry vertex editing, audit history for the item.

**Content rules**
- Values in metres/floors with units.
- Estimated values marked with a small "estimated" tag.
- Plain-language flag messages that say why ("Width tag 6 m conflicts with sidewalks 14 m apart").
- Keyboard: `A` accept, `C` correct, `R` reject, `J`/`K` next/previous flagged item.

**Settings (data_admin, one click from avatar menu)**
- Required reviews per area (2–5, default 2), source switches, queue priorities.

## Enforcement
- Playwright budget and primary-action tests for `/validate` queue and review screens.
- An axe accessibility scan on both screens.
- A test that designers without capability get a 404-style page and no queue data.
- An export/book test that provisional data always yields the notice.
