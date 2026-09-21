# RFC 0012: Surrounding context streets and features in `SiteContext.context`

| Field | Value |
|---|---|
| Status | Draft, implemented behind additive fields (needs schema owner approval before merge) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-21 |
| Target UPS version | 1.4.0 (MINOR, together with RFC-0011's `claude-code:` reader prefix) |
| Implementation PR | `feat(kernel): context-connected street network; UPS 1.4.0 context streets (RFC-0012)` |

## 1. Motivation

Investor-demo priority 1: a design has to connect to the city around it. Today the kernel gets
`context.access_points` and `context.adjacent_roads` (the roads along the boundary) and nothing
else, so stage 1 (`libs/kernel/.../stages/s1_network.py`) lays a rotated grid that ignores the
streets arriving at the site. The RFC-0010 spike measured the result: the kernel's options continue
**17%** of the surrounding street stubs on the Mumbai demo site, against 76% for the Urban OpenGen
inpainter (RFC-0010 §8). The CEPT methodology study (`docs/research/cept-computational-urbanism.md`
§4 step 1, §5 items 1-3) reaches the same conclusion: studios start from what touches the site
(stubs, junctions, water) and lock it first; our kernel cannot, because context streets never reach
it. The site service already fetches the surrounding streets from the Data Hub (for adjacent roads)
and throws the rest away.

This can't be done without a schema change: modules talk only through the UPS (constitution II),
and the kernel reads the `SiteContext` it is given.

## 2. Proposed change

`site-context.schema.json` → `SiteContext.context` gets two **optional** arrays, and two new
`$defs` (both exported as top-level bindings):

- `context.streets: ContextStreet[]` (max 2000): street centrelines **outside** the site within the
  300 m context band. A street crossing the site is clipped into its two outside parts, so both
  of its ends at the boundary are visible to the kernel.
- `context.features: ContextFeature[]` (max 500): features new streets must respect: `water`,
  `rail`, `protected_tree`.

```json
"ContextStreet": {
  "type": "object", "additionalProperties": false, "required": ["geometry", "class", "width_m", "source"],
  "properties": {
    "geometry": { "$ref": "common.schema.json#/$defs/LineString" },
    "class": { "enum": ["arterial", "collector", "local", "lane", "pedestrian"] },
    "width_m": { "type": "number", "exclusiveMinimum": 0, "maximum": 200 },
    "width_estimated": { "type": "boolean", "default": true },
    "name": { "type": "string", "maxLength": 200 },
    "source": { "type": "string", "pattern": "^[a-z0-9_.:-]{1,64}$" },
    "version_id": { "$ref": "common.schema.json#/$defs/DataVersionId" }
  }
},
"ContextFeature": {
  "type": "object", "additionalProperties": false, "required": ["kind", "geometry", "source"],
  "properties": {
    "kind": { "enum": ["water", "rail", "protected_tree"] },
    "geometry": { "$ref": "common.schema.json#/$defs/Geometry" },
    "name": { "type": "string", "maxLength": 200 },
    "source": { "type": "string", "pattern": "^[a-z0-9_.:-]{1,64}$" },
    "version_id": { "$ref": "common.schema.json#/$defs/DataVersionId" }
  }
}
```

Geometry is in the site's CRS (metres), like every other `SiteContext` geometry.

**Provenance** (constitution III, responsible data): `source` names the dataset (a Data Hub
source id such as `osm_overpass`, or `user` for a street the designer draws); `version_id` pins the
Data Hub version the street came from, and every such cell is also listed in `local_data.cells`,
so `VersionStamp.data_versions` of a design pins the context it was connected to. Licence, terms
and collection date stay on the Data Hub's `source_datasets` record the id points to.

**Who fills it** (`services/site/.../localdata.py`): on a merely `confirmed` site with local data,
`context_streets_from` / `context_features_from` take the resolved `streets` and `land_use` layers
of every Data Hub cell touching the 300 m band. Streets: OSM classes motorway…tertiary, busway,
unclassified, residential, road, living_street and pedestrian (footways, paths, cycleways and
service roads are not part of the network the kernel continues); deduplicated across cells, simplified
to 0.5 m, ordered by distance to the site then id. Features: `natural=water`/reservoir/basin →
`water`, `landuse=railway` → `rail`. Protected trees are not in open data; designers add them.
Cells only in the band don't change the site's local-data status. As before, a `constrained` site
is never changed silently (constitution VI). The fields are filled even when the designer drew
the adjacent roads.

**Who reads it** (`libs/kernel`, 0.5.0): stage 1, methodology v1 step 1 (see §2a). Absent or
empty `streets` → exactly the previous network (tested byte for byte).

### 2a. Kernel algorithm (stage 1, `stages/context_net.py`, `gen.stub-extension` + `net.connector-junctions`)

1. **Stubs**: a context street end within 25 m of the boundary whose bearing points into the site
   (steeper than 30° to the boundary) gives a stub: gate point on the boundary, inward bearing,
   class, width. Gates closer than 15 m are one entrance (the major street wins). Streets running
   along the boundary are not stubs.
2. **Aligned stubs anchor the grid**: a stub within 20° of a grid axis gets a grid line through
   its gate (the organic noise is corrected so the line hits the gate exactly). Two aligned stubs
   facing each other share one line bent through both gates. The remaining lines are spread at
   the usual spacing between the anchors, so blocks keep their size.
3. **Pairs → through streets**: other stubs facing each other across the site (each within 20° of
   the chord) become through streets, straightest pairs first, gently bent by `organicness`.
4. **Extensions**: an unpaired stub is extended along its bearing to the first street it meets at
   least 60 m in (crossings nearer than that are passed through), else to the far side.
5. **Gap connectors**: where more than 250 m of boundary has no connection (gates, access points,
   grid lines reaching the boundary), a connector enters mid-gap to the first street.
6. **Lock first, fill after**: the grid is cleared where it would run parallel and close
   (0.45 × spacing) to a through street or extension; a through street or extension that would
   run parallel and close to an anchored line or another continuation is not laid (no sliver
   blocks). Through streets and extensions shorter than 60 m inside the site are dropped.
7. **Class and width** come from the context street: never below the brief/code minimum for the
   class (`width(cls)`, DCPR Reg. 19 access width included) and never wider than the brief's
   widest street; with `car_access_level = none` they become lanes. Edges carry
   `rule_refs: ["R-NET-<class>", "R-NET-CONTEXT"]`; the new guideline rule `R-NET-CONTEXT` says
   how many street ends are joined.
8. Water and rail are barriers: no pair across them, extensions stop short of them. Protected trees
   are carried but not yet used by the kernel (follow-up: keep them in stage 7 open space).

Deterministic per seed: stubs are ordered by boundary position and class, streets by class and
geometry (input order doesn't matter, tested), and the only extra randomness (the bend of through
streets) comes from its own seeded stream (`SeedSequence([seed, 101])`).

### 2b. Metric: `street_continuity`

`DesignVariant.metrics.block_metrics.street_continuity` (plus `context_stubs`,
`context_stubs_continued`), present only when the site has stubs: the share of stubs whose gate is
reached (within 12 m, or half the stub's width) by a design street at least 20 m long. This is the
vector form of the spike metric (`services/opengen/.../metrics.py::street_continuity`: a stub
counts when its street pixels connect to ≥ 6 px ≈ 19 m of street inside the region).
`block_metrics` is a free-form object, so no further schema change; a typed `scores.context_fit`
can follow in a later MINOR if the gallery needs it.

The generator (`services/generator/.../scoring`) uses it as a **context-fit objective**: a fifth
NSGA-II objective and 15% of the overall score (other weights scaled by 0.85), only for sites with
context streets. Sites without context score exactly as before. The golden report gains a
"Street continuity" column (reported, not gated); `benchmarks/runner/context_continuity.py`
writes the before/after report.

## 3. Semver impact

- [ ] **PATCH**
- [x] **MINOR**: two new optional arrays and two new `$defs`; every stored `SiteContext` stays
  valid. Older receivers that validate a `SiteContext` carrying `streets`/`features` would reject
  it (`additionalProperties: false`); all receivers are in this repo and move to 1.4.0 together.
  RFC-0011's pattern change (`claude-code:` reader prefix, implemented without a bump) is folded
  into the same bump: `UPS_VERSION = "1.4.0"`.
- [ ] **MAJOR**

## 4. Migration

Nothing to migrate: stored sites have no context streets and generate the same networks as
before (apart from the kernel version in the stamp, 0.4.0 → 0.5.0). Sites confirmed again with
the Data Hub on get the fields on their next read. Rollback: drop the fields (the kernel then lays
the previous grid), or roll the schema and kernel back together (a 1.3.0 validator rejects a site
that carries them).

## 5. Fixtures

- Valid (3): `SiteContext/valid/with-context-streets.json`,
  `with-context-streets-and-features.json`, `user-drawn-context-street.json`
  (`pingala_schema.factories.context_streets`, `context_features`, `site_with_context_streets`).
- Invalid (6): `context-street-without-source`, `context-street-unknown-class`,
  `context-street-zero-width`, `context-street-polygon`, `context-street-bad-source`,
  `context-feature-unknown-kind`.
- Regenerated bindings: Pydantic, TypeScript, Protobuf (`SiteContextContext.streets = 6`,
  `features = 7`, appended last; locked in `test_bindings.py`).
- Benchmark sites with real surroundings: `benchmarks/context-sites/{mumbai-demo,
  amsterdam-jordaan, nyc-greenwich-village}` built by `benchmarks/runner/context_sites.py` from a
  **copy** of `datahub.db` (read-only), with `provenance.json` per site (OSM, ODbL 1.0). The Mumbai
  one is also the kernel fixture `libs/kernel/tests/fixtures/mumbai_demo_site_context.json`.

## 6. Consumers affected

| Consumer | Impact | Owner | Contract tests updated |
|---|---|---|---|
| M1 ingest / Data Hub | None (already stores streets and land use) | datahub | [x] unchanged |
| M2 fabric / `libs/analysis` | None | fabric | [x] unchanged |
| M3 perception | None | perception | [x] unchanged |
| M4 knowledge | None | knowledge | [x] unchanged |
| M5 intent | None (reads the site's code pack only) | intent | [x] unchanged |
| M6 site | Fills `context.streets` / `features` from the Data Hub (300 m band) | site | [x] `tests/unit/test_local_data.py` |
| M7 generator / `libs/kernel` | Stage 1 connects to the context; `street_continuity` metric; context-fit objective | kernel, generator | [x] `libs/kernel/tests/test_context_network.py`, `services/generator/tests/integration/test_context_fit.py` |
| M8 gateway / `apps/web` | Pass-through; TypeScript types regenerated | gateway, web | [x] `tsc` |
| Public API (OpenAPI) / exports | None (SiteContext is passed through) | gateway | [x] unchanged |

UX impact: none in this change. The data is behind the scenes; the guideline book gains one
network rule ("N streets continue the surrounding streets into the site; k of m street ends are
joined") that appears with the other network guideline rules.
Drawing the context on the map is a later, separate UI change.

## 7. Results (kernel 0.5.0, seeds 1, 7, 42; `benchmarks/reports/context-continuity-latest.md`)

Before = the same site without `context.streets` (kernel 0.4.0 behaviour). Same stubs, same
metric, same intent (the Mumbai demo intent).

| Site | Stubs | Continuity before → after (min) | FSI before → after | Compliance | Mean block m² |
|---|---|---|---|---|---|
| Mumbai demo (DCPR 2034) | 12 | 0.25 → **0.69** (0.67) | 1.37 → 1.17 | 100% → 100% | 3142 → 3054 |
| Amsterdam Jordaan (240 m square) | 15 | 0.24 → **0.84** (0.80) | 1.39 → 1.15 | 100% → 100% | 3114 → 2070 |
| NYC Greenwich Village (240 m square) | 11 | 0.33 → **1.00** (1.00) | 1.34 → 0.85 | 100% → 100% | 3057 → 1607 |

- The vector metric gives the old grid 0.25 on Mumbai where the raster spike measured 0.17 (it
  credits a grid line that happens to end within 12 m of a stub). Both say the same thing.
- **Trade-off, stated plainly**: continuing the city costs floor area. Continuations keep their
  context width and class (a 12 m collector becomes a 15 m collector street, NYC streets stay
  18-30 m wide), there are more streets and some blocks are cut diagonally. Mumbai FSI drops
  about 15% (1.08-1.23, still fully DCPR-compliant); NYC's small, wide-street blocks drop it most.
  This is why continuity is an objective next to yield in the optimiser, not a hard rule.
- Stage 1 stays fast: 13-150 ms per run on these sites.
- Plans: `docs/research/context-connection/*-{before,after}.png` (grey: context streets; orange:
  continuations; green/red dots: stubs continued / not).

Remaining unconnected stubs on Mumbai are (a) a stub whose continuation would be shorter than
60 m inside the site, (b) minor lanes 15-30 m from a major continuation (a second parallel street
there would cut a sliver block), and (c) stubs whose extension would crowd an anchored line.

## 8. Alternatives considered

- **Keep context in `adjacent_roads`**: rejected; that list means roads running along the boundary
  (their widths feed the code pack's road-width input) and is capped at 8.
- **Pass the context as a `LayerBundle` (RFC-0009)**: the right long-term carrier for heavy layers,
  but still Draft; the kernel needs only centrelines, class and width now.
- **Rotate the grid to the context grain / to the stubs**: tried; it helped Amsterdam's FSI
  (1.15 → 1.30) but hurt NYC (0.85 → 0.67) and did not raise continuity. Not shipped.
- **Inpainting model (RFC-0010)**: continues the context better (0.76) but is not code-aware; it
  stays a separate track. This RFC closes most of the gap inside the own, DCPR-checked kernel.

## 9. Approval

- [ ] Schema owner approval
- [x] Owners of every affected consumer acknowledged
- [ ] Golden-site suite and all contract tests green on the implementation PR

| Role | Name | Decision | Date |
|---|---|---|---|
| Schema owner | @Prayush | | |
| Product owner | @Prayush | | |
