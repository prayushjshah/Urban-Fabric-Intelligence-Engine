# RFC 0007: Plot amalgamation and tower-on-podium choices, podium buildings and FSI-exempt area

| Field | Value |
|---|---|
| Status | Accepted (2026-09-18, owner) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-17 |
| Target UPS version | 1.3.0 (MINOR; one bump for RFC-0003..0008) |
| Implementation PR | Phase 1 (schema, UPS 1.3.0): `packages/schema` (JSON Schema, bindings, fixtures, invariants). Phase 2: producers and consumers (see section 2a) |

## 1. Motivation

Under DCPR 2034 the kernel's compliant designs reached only FSI 0.73–0.92 on the Mumbai demo
(permissible 2.4), because every small plot kept its own Reg. 41 Table A side and rear open
spaces. Kernel 0.2.0 adds two code-aware typologies (measurements in `docs/dcpr-yield.md`):

1. **Plot amalgamation**: back-to-back rows become through plots, and rows facing a courtyard take
   the courtyard land behind them, wherever DCPR then permits more floor area. On the demo this
   lifts FSI to 1.20–1.49 with no violations.
2. **Tower on podium**: a parking podium (Reg. 37(31)) under a set-back tower, chosen only where
   the pack permits it and FSI floor area is kept. On the demo none is chosen (section 7).

No UPS field lets a designer switch either behaviour, and the variant has no way to say that a
building stands on a podium or that some floor area is free of FSI. Until this RFC is decided the
kernel keeps both behaviours **on by default** behind a kernel-level option
(`pingala_kernel.KernelOptions(amalgamate=True, podium=True)`, passed to `generate(...)`), and
represents a podium with fields that already exist (see section 2.3, "today").

## 2. Proposed change (all additive)

### 2.1 `DesignIntent.massing.plot_amalgamation` and `DesignIntent.massing.podium` (optional)

```json
"plot_amalgamation": { "value": "auto", "provenance": { "source": "default" } },
"podium": { "value": "auto", "provenance": { "source": "default" } }
```

- Type `Param` with `value` enum `auto | off`. `auto` (default when absent) = the kernel chooses per
  plot where the code pack permits more; `off` = every stage-3 plot is massed on its own row / no
  podiums. A future `always` is deliberately not proposed: forcing a typology that lowers compliant
  yield or breaks a rule would contradict Constitution V.
- Provenance as for every Param (`default`, `user`, or `code` when a pack forbids a podium).
- Chat edits: "keep the plots small", "no podiums" map to `off` (US3 edit vocabulary).

### 2.2 `DesignVariant.buildings[]`: `base_m` and `structure` (optional)

```json
{ "id": "bl-0018", "height_m": 22.4, "floors": 6, "base_m": 3.2, "structure": "building" },
{ "id": "bl-0018-podium", "height_m": 3.2, "floors": 1, "use": "parking", "structure": "podium" }
```

- `base_m` (number, m, ≥ 0, default 0): height of the podium the building stands on. `height_m`
  stays the height above ground (DCPR Reg. 2(73)); `floors` counts the floors above the base.
- `structure` (enum `building | podium`, default `building`).
- Footprints never overlap: a podium's footprint is the ring around its tower.

### 2.3 `DesignVariant.metrics.fsi_exempt_area_m2` (optional) and meaning of `built_area_m2`

- `built_area_m2` and `fsi_achieved` count only floor area that counts in FSI; floors used
  exclusively for parking are excluded (DCPR Reg. 31(1)(iii)).
- `fsi_exempt_area_m2` (number, m², ≥ 0): the excluded area, so the sum stays visible.
- **Today (kernel 0.2.0, no schema change):** podium buildings use `use: "parking"` (already in
  the enum), their area appears only in `built_area_by_use.parking`, a tower's `height_m` includes
  the podium while `floors` does not, and `stepbacks` is left untouched.

### 2.4 `VersionStamp.kernel_options` (optional)

`{"amalgamate": true, "podium": true}` so a variant made with non-default options can be reproduced
(Constitution IV). Until then only the defaults are used by the generator service, so the kernel
version alone pins behaviour.

## 2a. As implemented in UPS 1.3.0 (approved as written)

- `DesignIntent.massing.plot_amalgamation` / `.podium`: `ParamEnum` whose `value` is the new common
  enum `AutoOff` (`auto | off`), appended after `building_depth` (proto fields 10, 11).
- `DesignVariant.buildings[]`: `base_m` (≥ 0, default 0) and `structure` (`building | podium`, default
  `building`) appended (proto fields 11, 12). The building item has an `if/then`: `structure: podium`
  ⇒ `use: parking`.
- `DesignVariant.metrics.fsi_exempt_area_m2` (≥ 0) appended (proto field 7).
- `VersionStamp.kernel_options`: the new common definition `KernelOptions {amalgamate?, podium?}`
  (proto field 9 of `VersionStamp`).
- Fixtures: `DesignIntent/valid/typology-off-and-code-conflict.json`,
  `DesignVariant/valid/tower-on-podium.json` (tower `height_m` includes its 3.2 m base; the podium
  footprint is the ring around the tower, so footprints never overlap; `fsi_exempt_area_m2`,
  `kernel_options`); invalid `DesignIntent/invalid/{plot-amalgamation-always,kernel-options-unknown}.json`,
  `DesignVariant/invalid/{negative-base-m,structure-tower,podium-not-parking,negative-fsi-exempt-area}.json`.
  `factories.podium_variant()` builds the pair (the default `design_variant` is unchanged).

### Phase 2 (kernel 0.2.1)

- The kernel reads `massing.plot_amalgamation` / `massing.podium` (absent = `auto`);
  `KernelOptions` stays as an internal adapter (`KernelOptions.from_intent`) and an explicit
  override for benchmarks. Every variant records `version_stamp.kernel_options`.
- Buildings carry `base_m` (tower) and `structure: podium` only when set, so podium-free designs keep
  their content hash; `metrics.fsi_exempt_area_m2` is always written.
- Web viewer draws towers from `base_m`; exports extrude from `base_m` (3DM, DXF, glTF, OBJ, IFC),
  IFC puts podiums on the extra presentation layer `Podiums` (`ObjectType` `Podium`), and the XLSX
  lists structure, podium height, "counts in FSI" and the FSI-exempt total.

## 3. Semver impact

- [ ] **PATCH**
- [x] **MINOR** — new optional fields; `built_area_m2` meaning is narrowed only for variants that
  contain parking podiums, which no stored variant has (kernel 0.1.0 never produced one).
- [ ] **MAJOR**

## 4. Migration

- Stored variants: none (all fields optional; absent `base_m` = 0, absent `structure` = building).
- Intents without the new params behave as `auto` (current kernel default).
- Rollback: drop the fields; the kernel option stays as the switch.

## 5. Fixtures

- Valid: intent with `plot_amalgamation: off`; variant with a tower + podium pair; variant with
  `fsi_exempt_area_m2`.
- Invalid: `base_m` negative; `structure: "tower"`; `plot_amalgamation: "always"`; podium with
  `use` other than `parking`; `fsi_exempt_area_m2` negative.
- Regenerate Pydantic, Protobuf and TypeScript bindings; `factories.design_variant` gains an
  optional podium pair.

## 6. Consumers affected

| Consumer | Impact | Owner | Contract tests updated |
|---|---|---|---|
| M1 ingest | none | | [ ] |
| M2 fabric / `libs/analysis` | `floor_count()` derives floors from `height_m`; should use `floors` and skip podium buildings when estimating FSI | | [ ] |
| M3 perception | none | | [ ] |
| M4 knowledge | none | | [ ] |
| M5 intent | map "keep plots small" / "no podium" edits to `off` | | [ ] |
| M6 site / `libs/codepacks` | new design input `structure` (done in pack 2034.2026-05: Reg. 37(31) rules) | | [x] |
| M7 generator / `libs/kernel` | read the params instead of `KernelOptions`; write `base_m`, `structure`, `fsi_exempt_area_m2`, `kernel_options` | | [ ] |
| M8 gateway / `apps/web` | viewer draws a tower from `base_m`; XLSX area sheet lists FSI-exempt parking | | [ ] |
| Public API (OpenAPI) / exports | IFC/3DM: podium on its own layer | | [ ] |

UX impact: none in the default view. The two choices live at **Advanced** ("More" → "Advanced
parameters" → Massing), per `contracts/ui-disclosure.md`; the "Why?" on a building explains the
plot it stands on and cites the clause.

## 7. Alternatives considered

- **Always on, no switch.** Simplest, but designers of fine-grain briefs may want the small plots
  kept, and Constitution VI says every generated parameter is editable.
- **A plot-size parameter instead of a switch.** Plot size is an outcome of the code check, not a
  character input; a switch plus the existing `parcel_frontage` is clearer.
- **Podium floors counted in FSI.** Rejected: Reg. 31(1)(iii) excludes parking floors, so counting
  them would overstate yield.
- **Why podiums do not raise FSI (finding, for expert review).** DCPR counts the podium in building
  height (Reg. 2(73)), Table A side/rear open spaces grow with that height, and parking floors earn
  no FSI. A tower lifted onto a podium therefore needs wider margins and loses floor plate, so the
  kernel's rule "keep the tower's FSI floor area" rejects every podium on the demo. Two readings a
  planner should confirm could change this: whether open spaces for a tower above a podium are
  measured from the podium top, and how much required LOS may sit on a podium (Reg. 27 Note 2
  allows up to 40%), which would free ground for plots. Neither is assumed.

## 8. Approval

- [x] Schema owner approval (2026-09-18: approved as written)
- [ ] Owners of every affected consumer acknowledged (phase 2)
- [x] Product owner approval (@Prayush): not required for MINOR, given anyway
- [ ] Golden-site suite and all contract tests green on the implementation PR (phase 1 schema: all
  suites green; phase 2 consumers pending)

| Role | Name | Decision | Date |
|---|---|---|---|
| Schema owner | @Prayush | Accepted (approved as written), shipped in UPS 1.3.0 | 2026-09-18 |
| Product owner | @Prayush | Accepted | 2026-09-18 |
