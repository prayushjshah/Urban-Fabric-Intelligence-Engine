# GS-07 — Knowledge campus across a public road (two parts)

- **City**: Gandhinagar, Gujarat (EPSG:32643)
- **Jurisdiction / code pack**: `gdcr` 2017.1
- **Site area**: 32.0 ha

Files:

| File | Content |
|---|---|
| `brief.md` | Natural-language client brief (input to M5 intent) |
| `boundary.geojson` | Site boundary in the projected CRS above (synthetic benchmark polygon) |
| `site.json` | Jurisdiction, code-pack inputs and user limits (`UserLimits`) |
| `expected.json` | Target metric ranges an expert reference design should satisfy |
| `reference/` | **Placeholder.** Expert reference design, to be hand-built by designers |

## Expert reference design (to do)

The reference design in `reference/` must be hand-built by the design team (not generated), exported
as a UPS `DesignVariant` JSON (`reference/variant.json`) plus a 3DM/DXF for review, and signed off by
the design lead. Until it exists, the golden-site runner scores a mock variant (the schema factory
layout fitted to this boundary) against `expected.json`; those scores only prove the harness works.

The boundary is approximate and synthetic — do not use it for real entitlement decisions.
