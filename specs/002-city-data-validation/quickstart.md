# Quickstart & Validation Guide: On-demand City Data with Professional Validation

## Prerequisites
- Feature 001 preview works (`uv run pingala preview`, `npm run -w apps/web dev:live`).
- Network access for live checks; `PINGALA_NETWORK_TESTS=1` to run live tests.
- Dev users: a designer, three validators (one senior), one data admin (dev tokens).

## V1: On-demand collection and provisional design (US1)
```bash
uv run pytest services/datahub/tests/integration/test_on_demand.py
```
Manual: place a site in a city with no data (e.g. a Nashik polygon).

Expected:
- The status line says "Getting local data…", then "Provisional local data" within 2 minutes.
- A design can be generated.
- The GeoJSON export and the guideline book contain the provisional notice.

## V2: Review with two validators (US2, US6)
```bash
uv run pytest services/datahub/tests/unit/test_review_rules.py
```
Manual:
1. Validator A opens `/validate`, starts the area, corrects one street width and one building height,
   marks every layer reviewed, approves. The area waits for a second review.
2. Validator A tries to review again → refused.
3. Validator B confirms → the area merges and becomes Verified.

Expected: the audit history shows both reviews and before/after values; corrections appear as training
examples.

## V3: Up to 5 reviewers and required-review setting (US6)
Expected:
- The data admin sets required reviews to 3; a merge needs 3 distinct approvals.
- A 6th reviewer sees "review panel is full".
- Any "Flag a problem" returns the area to review.

## V4: Designer notice and refresh (US3)
Expected:
- After merge with a corrected road width, the designer gets one notice listing the change and new FSI
  limit.
- "Refresh with verified data" shows new conflicts before regenerating.
- Old variants keep their data versions.

## V5: Rollback (US6)
```bash
uv run pytest services/datahub/tests/integration/test_rollback.py
```
Expected: a senior validator rolls a cell back in one action (< 1 min); projects are notified; the audit
records it.

## V6: Background queue (US4)
```bash
uv run pingala data queue add --name "Mumbai G/North" --bbox ...
uv run pingala data run --lane background
```
Expected:
- An interrupted run resumes without duplicates.
- An on-demand request submitted meanwhile starts within 30 s.
- Queue status shows progress, failures and quotas.

## V7: Progressive heavy layers (US5)
Expected:
- Heights, terrain, greenery, climate and population arrive later with their own licence records.
- Missing layers are stated as missing.
- The Mapillary stage stores no images or personal data, only measurements.

## V8: Internal-only, open-only guards
```bash
uv run pytest services/datahub/tests/unit/test_policy_guards.py
```
Expected:
- There is no route returning bulk library layers to designers.
- Sources without a licence register entry cannot be enabled.
- A paused source is skipped with a logged reason.

## V9: UI budgets and accessibility
```bash
npm run -w apps/web e2e
```
Expected:
- `/validate` screens stay within budgets with one primary action and no serious axe issues.
- Non-validators cannot see the queue.
