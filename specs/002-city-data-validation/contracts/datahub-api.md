# Data Hub API (internal service) and gateway extensions

All routes require a signed actor context from the gateway. Errors use the UPS `Problem` shape with plain-language messages. There is no bulk export route for library layers (FR-003).

## Coverage and on-demand (used by the site service and gateway)

| Method & path | Who | Body / query | Response |
|---|---|---|---|
| `GET /coverage?bbox=minlon,minlat,maxlon,maxlat` | services | — | `{status, cells:[{key, status, current_version_id?, layers_available[]}], missing_layers[]}` |
| `POST /collections` | services (on behalf of designer) | `{bbox, project_id, requested_by, context_band_m?}` | `202 {collection_id, area_id, lane:"on_demand", stages[]}` |
| `GET /collections/{id}` | services | — | `CollectionRequest` with stage progress (plain labels) |
| `GET /cells/{key}/resolved?layers=streets,buildings,land_use&version=current\|<id>` | services only | — | Resolved layers for kernel/site context (internal only) |

## Background queue (data_admin)

| Method & path | Body | Response |
|---|---|---|
| `GET /queue?lane=&status=` | — | Queue items with progress, failures, regional quota coverage |
| `POST /queue` | `{name, bbox \| cells[], priority, region, tags}` | `202 {area_id}` (idempotent by cells) |
| `PATCH /queue/{area_id}` | `{priority?, paused?}` | Updated item |
| `PATCH /queue/lanes/{lane}` | `{paused, reason?}` | Lane pause state (audited; paused work is kept) |
| `GET /sources` / `PATCH /sources/{id}` | `{status: enabled\|paused, reason}` | Source registry with licence entries |

## Validation (validator; rollback needs senior_validator; settings need data_admin)

| Method & path | Body | Response |
|---|---|---|
| `GET /review/queue` | — | Areas awaiting review, ordered by urgency, with summary counts (flags by layer, projects waiting, reviews done / required) and `can_review` for the caller |
| `GET /review/areas/{area_version_id}` | — | `{area_version_id, name, bbox, boundary, layers:[{key: streets\|buildings\|land_use\|code, review_state, lease_holder?, flags_count}], reviews:[{reviewer, ordinal, outcome}], required_reviews, max_reviewers:5, my_role: first_reviewer\|additional_reviewer\|already_reviewed\|panel_full\|none}` (added for the review screen) |
| `POST /review/areas/{area_version_id}/claim` | `{layer}` | Lease `{layer, holder, expires_at}` or 409 with the current holder |
| `DELETE /review/areas/{area_version_id}/claim/{layer}` | — | Released |
| `GET /review/areas/{area_version_id}/layers/{layer}/items?flagged_first=true&cursor=` | — | Items with `value {key, label, value, unit, estimated, options?}`, plain-language flags, evidence (sources with licence, method, conflicting values, nearby photos), resolved value. Layer keys: `streets`, `buildings`, `land_use`, `code` |
| `POST /review/areas/{area_version_id}/actions` | `{layer, item_ids[], action: accept\|correct\|reject, after?, reason?}` | `ValidationAction` (lease required) |
| `POST /review/areas/{area_version_id}/layers/{layer}/complete` | — | Layer marked reviewed |
| `POST /review/areas/{area_version_id}/reviews` | `{outcome: approved\|flagged, notes?}` | `Review`; merges when distinct approvals ≥ required; 409 if the reviewer already reviewed, 5 reviewers reached, or layers are incomplete (first review) |
| `GET /review/areas/{area_version_id}/history` | — | Audit entries (who, what, when, before/after) |
| `GET /review/areas/{area_version_id}/layers/{layer}/geojson` | — | Review map FeatureCollection (value, estimated, flags, decision per item) |
| `GET /review/areas/{area_version_id}/imagery` | — | `{kind: sentinel2_true_colour, url\|null, tiles[], reason?, attribution?}` (our own render from open data; `url: null` with a plain reason when none exists) |
| `GET /library/cells/{key}/versions` | — | Library versions of a place with reviewers and correction counts (validator) |
| `POST /library/cells/{key}/rollback` | `{to_version_id \| "provisional", reason}` | New current pointer (audited, notices triggered; later versions stay in history) |
| `GET /settings` / `PATCH /settings` | `{required_reviews: 2..5, context_band_m?}` | Settings (audited) |

Implementation notes: `my_role` values are `first_review | later_review | already_reviewed | panel_full | merged` (as `apps/web/src/api/types.ts`); items are paged (`limit` ≤ 2000, `next_cursor`); a flag returns the version (`status: returned`) and opens a new round whose id is returned as `area_version_id`, keeping item decisions.

## Designer status (services and the gateway, organisation-scoped)

| Method & path | Who | Body | Response |
|---|---|---|---|
| `POST /usage` | site service | `{project_id, bbox, site_id?, code_pack?, inputs?}` | Recorded usage (which project's site uses which cells; code inputs for notice diffs) |
| `GET /projects/{id}/data-status` | gateway | — | `{project_id, status, layers[{layer,label,status}], notices[], collection?{id,progress,label}}` |
| `POST /projects/{id}/notices/{notice_id}/seen` | gateway | — | `{id, seen_at}` |
| `POST /sites/{id}/refresh-local-data` | gateway | — | `{site_id, summary, conflicts[{message}], status, inputs}` |

## Events (project event stream via gateway)
- `local_data.collecting` `{project_id, collection_id}`
- `local_data.stage_done` `{project_id, layer, status}`
- `local_data.provisional` `{project_id, missing_layers[]}`
- `local_data.changed` `{project_id, notice: DataNotice}` (verified, verified_with_changes, returned_to_review, rolled_back)

## Gateway public additions (designers)
- `GET /v1/projects/{id}/data-status` → `{status, layers[], notices[]}` (only the designer-facing summary)
- `POST /v1/projects/{id}/data-notices/{notice_id}/seen`
- `POST /v1/sites/{id}/refresh-local-data` → re-evaluates constraints on the current verified versions and returns new conflicts before regenerating
