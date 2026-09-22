# Brand — Pingala by UrbanLM

## Naming hierarchy

| Level          | Name                           | Like      | Where it appears                                                                                                                                                                                                                                                        |
| -------------- | ------------------------------ | --------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Company        | **UrbanLM** (monogram **ULM**) | Anthropic | The ULM monogram in the header, before "Pingala" (ink, text colour); quiet colophon ("Pingala by UrbanLM") on the projects home and in the account menu's About line; app icon and favicon; the first-load splash; "by UrbanLM" on the PDF cover and the XLSX title row |
| Product        | **Pingala**                    | Claude    | Document title, web manifest `name`/`short_name`, the header wordmark, the splash, the PDF cover and the XLSX title row                                                                                                                                                 |
| Model / engine | **Pingala 1**                  | Opus      | Version stamps (PDF cover, provenance page, XLSX title row and About sheet), the About line ("Model: Pingala 1")                                                                                                                                                        |

Don't use "UrbanLM" as the app name, and don't call the product "Pingala 1".

**Header** (owner decision, 2026-09-22): the ULM monogram in ink (`<CompanyMark variant="monogram"
height={18} />`, text colour), then "Pingala". The monogram is the company mark shown beside the
product name, not a product logo of its own.

## Palette

Owner palette (reference: [`docs/brand/palette-reference.jpg`](../../../../docs/brand/palette-reference.jpg)),
exported as `brand` in `tokens.ts`:

| Name         | Hex       | Role                                                                                                |
| ------------ | --------- | --------------------------------------------------------------------------------------------------- |
| Amalfi Tile  | `#2E5AA7` | Light-mode primary: buttons, links, current step, selection in 3D. White text on it is 6.70:1       |
| Sea Breeze   | `#86C5FF` | Dark-mode primary (navy text 9.50:1). Its tints are the secondary and selected fills (`accentSoft`) |
| Citrus Zest  | `#FFA62B` | Accent. Dark-mode focus ring. Used only as a fill with dark ink (8.08:1)                            |
| Cream Gelato | `#F8E6A0` | Warm tint for text selection (`highlightSoft`) and the favicon glyph                                |

**Citrus rules:** never white text on citrus (1.96:1). Never citrus text or lines on white (1.96:1).
Never use citrus to show status. Compliance states use `danger`, `warning` and `success` only.
A unit test keeps `danger` at least 25° of hue away from citrus, so "breaks N rules" always reads as red.

### Semantic tokens and contrast

Source of truth: `tokens.ts`, mirrored in `tokens.css`. `tokens.test.ts` checks that the two stay in
sync and asserts every pair below: text pairs must reach 4.5:1 and focus rings 3:1. Values are WCAG 2.x
contrast ratios.

| Pair                                      | Light                         | Dark                          |
| ----------------------------------------- | ----------------------------- | ----------------------------- |
| `text` on `bg`                            | #1B2330 / #F8F6F0 = **14.61** | #ECEBE6 / #12161D = **15.19** |
| `text` on `surface`                       | #1B2330 / #FFFFFF = **15.79** | #ECEBE6 / #1A1F28 = **13.85** |
| `textMuted` on `bg`                       | #545D6B / #F8F6F0 = **6.16**  | #A4ACB9 / #12161D = **7.93**  |
| `textMuted` on `surfaceSunken`            | #545D6B / #EFEDE6 = **5.68**  | #A4ACB9 / #0E1117 = **8.26**  |
| `accentText` on `accent` (primary button) | #FFFFFF / #2E5AA7 = **6.70**  | #0B1A30 / #86C5FF = **9.50**  |
| `accentText` on `accentHover`             | #FFFFFF / #254B8F = **8.46**  | #0B1A30 / #A6D5FF = **11.28** |
| `accentText` on `accentPressed`           | #FFFFFF / #1D3D76 = **10.60** | #0B1A30 / #6BB3F5 = **7.80**  |
| `accent` (links) on `surface`             | #2E5AA7 / #FFFFFF = **6.70**  | #86C5FF / #1A1F28 = **9.01**  |
| `accent` on `accentSoft` (chips)          | #2E5AA7 / #E4EEFB = **5.71**  | #86C5FF / #1C2A40 = **7.87**  |
| `focus` ring on `bg`                      | #2E5AA7 / #F8F6F0 = **6.20**  | #FFA62B / #12161D = **9.27**  |
| `focus` ring on `surfaceSunken`           | #2E5AA7 / #EFEDE6 = **5.72**  | #FFA62B / #0E1117 = **9.67**  |
| `highlightText` on `highlight` (citrus)   | #1B2330 / #FFA62B = **8.08**  | #1B2330 / #FFA62B = **8.08**  |
| `text` on `highlightSoft` (selection)     | #1B2330 / #F8E6A0 = **12.65** | #ECEBE6 / #4A3A12 = **9.23**  |
| `danger` on `surface`                     | #B42318 / #FFFFFF = **6.57**  | #FF8B8B / #1A1F28 = **7.33**  |
| `danger` on `dangerSoft`                  | #B42318 / #FCE9E7 = **5.62**  | #FF8B8B / #3B1F22 = **6.63**  |
| `warning` on `warningSoft`                | #8A5A00 / #FBF1DC = **5.28**  | #E8BF6A / #342B18 = **8.04**  |
| `success` on `surface`                    | #2F6B3A / #FFFFFF = **6.39**  | #8FD19A / #1A1F28 = **9.25**  |

Selected states are non-text UI and need 3:1 against their surroundings (also asserted in
`tokens.test.ts`):

| Indicator                                            | Light                         | Dark                          |
| ---------------------------------------------------- | ----------------------------- | ----------------------------- |
| `text` on `accentSoft` (selected segment label)      | #1B2330 / #E4EEFB = **13.48** | #ECEBE6 / #1C2A40 = **12.09** |
| `accent` hairline on `surfaceSunken` (segment track) | #2E5AA7 / #EFEDE6 = **5.72**  | #86C5FF / #0E1117 = **10.30** |
| `accentText` tick on `accent` (selected option card) | #FFFFFF / #2E5AA7 = **6.70**  | #0B1A30 / #86C5FF = **9.50**  |

Other tokens:

- **Selected** (segmented controls, including the Refine massing preview): `accentSoft` fill, `text`
  label and a 1 px `accent` hairline. A raised `surface` segment alone nearly vanished on the dark
  track. Option-card ticks are painted in `accentText` through a CSS mask, never a fixed white.
- **Maps**: the open basemap of the site picker stays light in both themes, so drawing on it uses the
  light tokens (`color.light.accent` line, `color.light.surface` corners); Sea Breeze is under 2:1
  on a light map. The Explore and validation maps read the live CSS tokens, with `color.light.*` as
  fallbacks rather than literal hex.
- **Disabled** state: `surfaceSunken` fill with `textMuted` text.
- **Borders**: `border` and `borderStrong` are decorative dividers. They are not the only boundary cue.
- **Scene colours** (`scene`, `massing`, `road`, `openSpace`) stay neutral so buildings and plots read
  clearly. The only change is a slightly navy scene in dark mode.
- **Page background**: light mode uses a faint warm neutral (`#F8F6F0`), not full Cream Gelato. Cream
  behind maps and the 3D view would tint the massing and weaken plot colours.

### 3D model

The 3D view looks like a physical massing model. Its colours live in `src/viewer/useSceneColors.ts`.
WebGL can't read CSS variables, so they aren't in `tokens.ts`.

- **Proposed buildings**: warm off-white, lightly tinted by use. Homes are near-white, mixed use is a
  pale Citrus/Cream tint, shops and offices a pale Sea Breeze tint, and civic a deeper Amalfi tint.
  Parking and podiums are neutral stone. The tints sit on the blue–orange axis and step in
  lightness, so people with common colour-vision deficiencies can still tell them apart. A small key
  and the text summary give the same information.
- **Existing surroundings**: light neutral grey with lower contrast, so they sit behind the proposal.
- **Ground**: stone. Streets are asphalt with lighter footpaths, open space is soft green, and trees
  are low-poly canopies placed from the variant seed (deterministic).
- **Selection** uses the primary (Amalfi, or Sea Breeze in dark mode). **Locked** uses `warning`.
  The site boundary is a dashed line in the primary colour.
- **Dark mode** is a navy night version of the same model, not an inverted one.

Before and after screenshots are in [`docs/viewer-screens/`](../../docs/viewer-screens/). To
regenerate them, run `VIEWER_SCREENS=after npx playwright test tests/visual`.

Use colour sparingly. Each screen has one Amalfi (or Sea Breeze) primary button. Citrus shows up only
as the dark-mode focus ring and in tiny touches.

## Logos

| File                                                        | Use                                                                                        |
| ----------------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| `src/assets/brand/urbanlm-wordmark-solid.svg`               | UrbanLM wordmark with the windows filled. Use it in the UI at 12–40 px (`<CompanyMark />`) |
| `src/assets/brand/ulm-monogram-solid.svg`                   | ULM monogram with the windows filled. Use it at small sizes                                |
| `src/assets/brand/urbanlm-wordmark.svg`, `ulm-monogram.svg` | Detailed masters with lit windows. Use them at 48 px or more (print, covers, splash)       |
| `public/brand/*.png` (1x/2x)                                | Black-ink transparent PNG fallbacks for e-mail and places that can't take SVG              |

All SVGs use a single `fill="currentColor"` path, with the windows as holes. `<CompanyMark>` paints the
current text colour through a CSS mask, so one file serves every theme: ink on light, off-white on dark,
and `CanvasText` in forced-colours mode. Colour the mark by setting `color` on its parent. Don't use
separate light and dark files.

- **Clear space**: keep at least 0.5× the mark height clear on every side. In running text, one space
  is enough.
- **Minimum size**: wordmark 12 px tall, monogram 16 px tall. Below 48 px, use the `-solid`
  variants, because window dots turn into noise.
- **Don'ts**: don't recolour the mark in citrus on white or put it on busy imagery. Don't add strokes,
  shadows or gradients. Don't stretch it. Don't redraw the skyline letters. Don't show the ULM
  monogram on its own as if it were the product: it always sits beside the name "Pingala" (header,
  splash, PDF cover). An earlier rule kept the monogram out of the header; the owner's decision of
  2026-09-22 supersedes it.

## First load

`index.html` paints a quiet splash inside `#root` until React mounts and replaces it: the solid ULM
monogram (inline SVG, `fill: currentColor`) over "Pingala", centred, fading in after 250 ms so fast
loads never flash it. It has no controls. Its colours are `var(--color-bg)` and `var(--color-text)`
with the `tokens.css` values as fallbacks for the moment before the stylesheet arrives
(`splash.test.ts` keeps the fallbacks and the path in sync). A tiny inline script applies the saved
theme (`pingala.preferences`) before first paint, so a user who picked Light or Dark never sees
the other theme flash. The development sign-in has no screen of its own: the live client exchanges
a development token in the background during this load.

## Exports

The service keeps its own copies of the solid marks in
`services/gateway/src/pingala_gateway/book/brand/` (never read from the web app at runtime);
`pingala_gateway.book.brand` holds the names and palette.

- **PDF guideline book cover**: the ULM monogram as a vector fill in ink `#1B2330`, "Pingala" in
  Amalfi Tile (18 pt bold), a quiet "by UrbanLM" in `textMuted` on the right, over a 0.8 pt Amalfi
  rule. Then the title, the variant and the version stamp ("Model: Pingala 1 · kernel … · code pack
  …"). The provisional-data notice, the Explore/Comply statement with the code deltas and the
  NOT COMPLIANT label follow unchanged. The provenance page repeats "Model: Pingala 1".
- **XLSX**: the Summary sheet starts with a title row, "Pingala: parameters and areas" (Amalfi, bold)
  and "by UrbanLM · Model: Pingala 1" (muted). A provisional-data notice, when there is one, stays the
  very first row. The About sheet lists "Made with: Pingala by UrbanLM" and "Model: Pingala 1".
- Citrus is not used in exports: print is on white, where citrus fails every pairing.

## Review screenshots

[`docs/brand-screens/`](../../docs/brand-screens/) holds every main screen in light and dark
(`<screen>-<scheme>-<tag>.png`) and the PDF cover (`pdf-cover-<comply|explore>-<tag>.png`). To
regenerate the app screens, run `BRAND_SCREENS=<tag> npx playwright test tests/visual/brand-screens.spec.ts`.

## App icon and favicons

The icon is the ULM monogram in Cream Gelato on an Amalfi Tile tile (5.36:1). In dark mode,
`favicon.svg` switches to Sea Breeze on a deep-navy tile `#1B2A44` (7.83:1).

| File                                  | Details                                                             |
| ------------------------------------- | ------------------------------------------------------------------- |
| `public/favicon.svg`                  | Solid monogram. Includes a `prefers-color-scheme: dark` media query |
| `public/favicon.ico`                  | 16 / 32 / 48 px, solid silhouettes (no window dots)                 |
| `public/apple-touch-icon.png`         | 180 px, full-bleed tile (iOS rounds the corners)                    |
| `public/icon-192.png`, `icon-512.png` | Maskable. The glyph sits inside the central 80 % safe zone          |
| `public/manifest.webmanifest`         | `name: Pingala`, `theme_color #2E5AA7`, `background_color #F8F6F0`  |

`index.html` sets `theme-color` to `#F8F6F0` in light mode and `#12161D` in dark mode.

## Regenerating assets

Run the build script:

```sh
uv run --no-project --with pillow --with numpy --with scipy --with vtracer \
  python apps/web/scripts/brand/build_brand.py MONOGRAM.png WORDMARK.png
```

Tracing uses [vtracer](https://github.com/visioncortex/vtracer) (MIT) in polygon mode. It's a
dev-only tool and never a runtime dependency. The sources are the owner's PNGs: the ULM monogram and
the transparent-background UrbanLM wordmark.
