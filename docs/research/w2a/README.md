# W2a: unchecked is not broken, a data-driven zone, no empty plots, brief-faithful typologies

Date: 2026-09-22. Wave W2a of `docs/integration/data-driven-plan.md` (the bug-fix part of W2),
from the lead's live run of the web journey on the Mumbai demo site (DCPR 2034).

How to reproduce (rule reader, no model; the Data Hub copy is opened read-only):

```
LIBRARY_DIR=<main checkout>/data/cache/library \
  uv run python -m benchmarks.runner.w2a_briefs --images docs/research/w2a --tag after
# before: the same runner on the sources of commit 2437ff8 (PYTHONPATH) with --no-zone
```

Briefs (exactly as typed in the live journey):

- **courtyard**: "Low-rise courtyard housing, three floors maximum, narrow shaded lanes, pedestrian
  only, markets on every corner"
- **medieval**: "A medieval European city with a modern twist that supports car traffic"
- **towers**: "Slender residential towers of 20 to 30 storeys standing in a large central park,
  with generous gaps between them."

Sites: `mumbai-demo` (DCPR 2034, Suburbs, real Andheri West surroundings) and `jakarta-centre`
(hot-humid, no code pack). **Before** = kernel 0.6.0 / W1 intent, zone not set (what the web
journey did). **After** = kernel 0.6.1; on Mumbai the zone is derived from the land use mapped
within 300 m (OpenStreetMap via the Data Hub copy: residential 98.8%, commercial 1.2%, so
`residential`, `zone_basis.source = data`). Means over seeds 1, 7 and 42; images use seed 1.

| Site / brief | | Typologies (buildings, 3 seeds) | Empty plots (silent) | Merged | Shown as "Breaks" | Broken | Not checked | Gap/H ok | Court share | FSI (target) | Pass |
|---|---|---|---|---|---|---|---|---|---|---|---|
| mumbai / courtyard | before | informal 228 | 125 (125) | 0 | 1 | 0 | 5 | 0.81 | 0.001 | 0.25 (1.17) | 0% |
| | after | courtyard house (DCPR form) 140 | 4.7 (0) | 14.3 | 0 | 0 | 0 | 1.00 | 0.084 | 0.42 (1.17) | 100% |
| mumbai / medieval | before | slab 120, open perimeter 5 | 0.3 (0.3) | 0 | 1 | 0 | 5 | 0.59 | 0 | 1.37 (2.25) | 0% |
| | after | informal fine grain (DCPR form) 128 | 1.7 (0) | 5.3 | 0 | 0 | 0 | 1.00 | 0 | 0.42 (2.25) | 100% |
| mumbai / towers | before | tower 71, slab 18, open perim. 3, detached 2 | 5.7 (5.7) | 0 | 1 | 0 | 5 | 0.17 | 0 | 1.07 (3.85, FSI cap unchecked) | 0% |
| | after | tower 52, slab 7 | 0 (0) | 1 | 0 | 0 | 0 | 0.98 | 0 | 1.14 (2.4 = DCPR Table 12) | 100% |
| jakarta / courtyard | before | informal 194 | 9.7 (9.7) | 0 | 0 | 0 | 0 | 0.49 | 0.019 | 0.58 (1.17) | 100% |
| | after | informal 103, courtyard 89, terrace 4 | 1.0 (0) | 7.3 | 0 | 0 | 0 | 0.56 | 0.051 | 0.44 (1.17) | 100% |
| jakarta / medieval | before | slab 38, open perimeter 25, detached 6 | 1.0 (1.0) | 0 | 0.3 | 0.3 | 0 | 0.62 | 0.002 | 0.83 (2.25) | 67% |
| | after | informal fine grain 224 | 2.3 (0) | 12 | 0 | 0 | 0 | 0.35 | 0.004 | 0.49 (2.25) | 100% |
| jakarta / towers | before | tower 17, slab 4 | 0 | 0 | 0 | 0 | 0 | 0.42 | 0 | 0.50 (3.85) | 100% |
| | after | tower 17, slab 4 | 0 | 0 | 0 | 0 | 0 | 0.89 | 0 | 0.48 (3.85) | 100% |

Columns: *Empty plots (silent)*: plots without a building, and in brackets those that are not
turned into a pocket open space with a counted reason (`metrics.buildable.plots_open`, reasons in
R-MAS-BUILDABLE). *Merged*: plots too small for any typology joined to a neighbour
(`plots_merged`). *Shown as "Breaks"*: what the web showed as broken rules; *Broken* the real
violations; *Not checked*: rules a missing site input kept from running
(`constraint_report.unchecked`). *Gap/H ok*: floor-area share keeping `k x height` (0.5, hot-humid)
to the next building.

## What changed

1. **Unchecked is not broken (RFC-0015, UPS 1.7.0).** The kernel reports rules a missing site
   input kept from running in `constraint_report.unchecked` (needs, rule count, clause), never in
   `violations`; `passed` is about broken rules only. Web: Refine says "5 rules not checked" in the
   summary (a note, not a warning), options say "N rules not checked" instead of "Keeps every
   rule", Export adds a quiet line; older variants' unchecked "violations" are recognised and
   moved. Exports: XLSX/PDF list them as NOT CHECKED, the summary has "Rules not checked", the PDF
   book says so in a notice (not the NOT COMPLIANT alert).
2. **Data-driven zone.** The site service (`pingala_site/zoning.py`) reads the land use mapped in
   the context band (Data Hub `land_use`, OSM `landuse=residential|commercial|retail|industrial`,
   area-weighted), suggests the zone with the largest share (`GET /suggestions` →
   `inputs.zone {value, label, reason, source}`), applies it when the designer gives none, else the
   brief's uses (gateway: rule reader on the stored brief, `brief_id` on `POST /constraints`), else
   nothing (rules stay "not checked"). `code_pack.zone_basis` records `data | brief | user`, the
   shares and the sources. The web shows it in the existing chip ("Mumbai DCPR 2034 · Suburbs ·
   Residential"); the chip's drawer has the zone select and the reason. No new controls on the
   default view; the zone left the "Site details" questions.
3. **No empty plots.** A plot that takes no building (its typology and fallbacks included) is
   joined to the touching plot of its block with the longest shared edge when the joined plot
   takes one; what still can't be built, and plots whose building the spacing floor, the code
   check or the FSI cap removed, become pocket open spaces counted in `plots_open` with the reason.
4. **Brief-faithful typologies, one source of evidence.** `pingala_kernel.typology.evidence_scores`
   is used by the kernel and by the intent builder (`estimate.choose_typology`):
   - modelled heights count only by their measured share (`data_ref.measured_share`): the medieval
     intent's 21 m mean height is 28% measured, so it no longer outweighs the measured form;
   - measured form: block size (log fit to each typology's measured block areas) and the street
     pattern (`network.organicness`: winding favours fine irregular fabric, not large-lot slabs and
     towers); values that only echo the typology the builder expected (typology-profile
     provenance) count nothing;
   - street-only words ("narrow lanes", "winding") count half and don't *name* a building type;
   - DCPR's side open spaces still halve party-wall typologies, except a typology the brief names
     whose character survives standing free (courtyard houses, fine-grain organic fabric): it is
     built in the code's form (free-standing, the code's marginal open space on every side, the
     court kept inside each house) and explained in R-BLK-TYPOLOGY, `block_metrics.
     typology_adapted` and a new brief-gap item: "Courtyard houses adapted to DCPR open spaces:
     free-standing, with the code's marginal open space on every side with the court kept inside
     each building." Perimeter blocks and terraces are their continuous wall, so DCPR still sets
     them aside;
   - a runner-up the brief names (or the surrounding fabric) mixes in from half the best score;
     without main streets to split by, blocks are shared by score.
5. **Towers keep air.** After massing, tower plates move inside their lots (up to 17 positions on
   the edge of where the plate's centre may stand, tallest first, two rounds) to the place with the
   most clear distance per height, keeping floor area; then towers still closer than `k x height`
   lose the floors that make the pair meet it (not below 8 floors), and that floor area goes to the
   towers with the most air that still meet it after growing (`block_metrics.tower_trade`). Mumbai:
   0.17 → 0.98 (seed 1: 19 towers, all meet 0.5 x H; FSI 1.16 → 1.12 on that seed).

## Honest gaps

- **FSI.** The organic and courtyard forms under DCPR are low (≤ 4 floors by their character, with
  Table A open spaces on every side): Mumbai medieval FSI 0.42 of 2.25 (the slabs reached 1.37),
  courtyard 0.42 of 1.17 (was 0.25). The shortfall is reported in `block_metrics.fsi_shortfall`
  and the brief gap. Jakarta medieval falls 0.83 → 0.49 and its gap/height share 0.62 → 0.35:
  informal fabric breathes inward (party walls, narrow lanes) — that is the typology the brief
  asks for, reported, not hidden.
- **Mix.** Mumbai courtyard and medieval use one typology: DCPR rules out the party-wall
  typologies they could mix with (perimeter blocks, terraces; the context's informal fabric is only
  "narrow lanes" in the courtyard brief), and nothing else the brief or context names scores within
  half. Jakarta courtyard mixes three.
- **Towers.** The height trade can lose floor area when no tower has room to grow (Jakarta 0.50 →
  0.48, Mumbai seed 1 −3%); `tower_trade.floor_area_lost_m2` says how much.
- **Zone.** Mapped land use stands in for the Development Plan zone (the note says so); a site with
  no mapped land use and a brief without uses keeps the zone rules "not checked".

## Images

`{mumbai-demo,jakarta-centre}--{courtyard,medieval,towers}-{before,after}.png` (seed 1). Colours as
in `docs/research/typology-massing`: brown = informal / courtyard fabric (courts cut out), blue =
towers, green-grey = slabs, green = open space (including the pocket spaces from unbuildable plots).
