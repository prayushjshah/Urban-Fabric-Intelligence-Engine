# Golden sites (Gate 0: 10 sites; launch: 50)

Constitution VII: the golden-site regression suite runs on every release; regressions block release.

| Site | City | Pack | Area (ha) | Theme | Geometry |
|---|---|---|---|---|---|
| GS-01 | Pune | UDCPR | 12.0 | Medieval-feeling core with a car street | rectangle |
| GS-02 | Ahmedabad | GDCR | 2.6 | Pol-inspired courtyard housing | **irregular polygon** |
| GS-03 | Pune | UDCPR | 8.1 | Transit-oriented mixed use | rectangle |
| GS-04 | Rajkot | GDCR | 9.1 | Riverfront | curved river edge |
| GS-05 | Pimpri-Chinchwad | UDCPR | 25.0 | Superblock sector retrofit | square |
| GS-06 | Mahabaleshwar | UDCPR | 4.4 | Hill town | **irregular polygon** |
| GS-07 | Gandhinagar | GDCR | 32.0 | Campus split by a public road | **MultiPolygon (2 parts)** |
| GS-08 | Nashik | UDCPR | 5.0 | Market district renewal | rectangle |
| GS-09 | Vadodara | GDCR | 4.0 | Low-rise high-density housing | rectangle |
| GS-10 | Chhatrapati Sambhajinagar | UDCPR | 20.0 | Garden-city extension | rectangle |

**Gate metric**: every release scores each site's variant against `expected.json` ranges with the
shared `pingala_analysis` catalogue; the run fails (exit 1) if any site's score drops, any
previously passing check fails, or a site disappears relative to the previous report. Hard ranges
(from user limits / code pack) must always pass for a real generator (M7 gate: 100% compliance).

**CRS**: projected UTM, metres. Rajkot (70.8° E) lies in UTM zone 42N → `EPSG:32642`. Ahmedabad,
Gandhinagar and Vadodara are east of 72° E and therefore in zone 43N → `EPSG:32643`, like the
Maharashtra sites. Locations are approximate; boundaries are synthetic benchmark polygons.

**Code-pack versions** in `site.json` (`udcpr 2020.1`, `gdcr 2017.1`) are nominal labels until
`libs/codepacks` publishes its pack versions; `expected.json` ranges are marked `draft-gate-0` and
need design-lead and planner sign-off.

Run:

```bash
uv run python -m benchmarks.runner.golden --suite benchmarks/golden-sites --out benchmarks/reports
```
