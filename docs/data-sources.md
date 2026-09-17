# Data sources — licence review register

Status: **draft for Gate 0 legal review** (constitution VIII; research R9). Owner: data lead.
Last updated: 2026-09-17.

This register lists every external source planned for M1 ingestion. Each source adapter in
`services/ingest` must declare the same `access_mode`, licence and attribution as its row here, and
every stored dataset must produce a UPS `DatasetRecord` (source, licence, terms URL, attribution,
acquisition date, checksum, `derived_only`).

Rules:

- `access_mode`: `official_api` (documented API under its terms), `bulk_download` (published dumps or
  files), or `excluded` (not used; adapter registered for audit only and never produces records).
- Sources whose terms forbid automated collection are used only through official APIs, or excluded.
- **derived-only**: we store and serve derived features (vectors, metrics, masks), not the raw
  imagery or pixels, unless the row says otherwise.
- Entries marked **VERIFY at legal review** reflect our best understanding but have not been
  confirmed by counsel; do not rely on them commercially until verified. Licences of individual
  datasets can change between releases — re-check the terms URL at each acquisition and record the
  licence version in the `DatasetRecord`.

## Register

| Source | Data used | access_mode | Licence | Attribution text | Terms URL | Derived-only policy | Notes |
|---|---|---|---|---|---|---|---|
| OpenStreetMap | streets, footprints, land use, POIs, open space, trees | bulk_download (planet / regional extracts) | ODbL 1.0 | © OpenStreetMap contributors | https://www.openstreetmap.org/copyright | No for vector data, but share-alike applies to derivative *databases*; produced works (renders, exports) must carry attribution | Do not bulk-query public Overpass / Nominatim / tile servers (usage policies); use extracts or self-hosted instances. OSM attribution must be carried into exports (constitution VIII). |
| OpenStreetMap via Overpass API (development tiles) | same as OpenStreetMap, for single tiles of about 0.25 km² | official_api (public Overpass instance for development only; self-hosted Overpass or extracts in production) | ODbL 1.0 | © OpenStreetMap contributors | https://www.openstreetmap.org/copyright (usage policy: https://dev.overpass-api.de/overpass-doc/en/preface/commons.html) | Same as OpenStreetMap | Adapter `pingala_ingest.adapters.osm` (implemented). One request at a time, >= 2 s apart, backoff on 429/504, requests <= 1 km², disk cache in `data/raw/osm` (gitignored), User-Agent from `INGEST_USER_AGENT` without personal e-mail. Tiles over 4 km² are refused. Every run records one `DatasetRecord` per layer with the response checksum and the Overpass `timestamp_osm_base`. |
| Overture Maps | buildings (incl. heights), transportation, places, base, addresses | bulk_download (cloud releases, GeoParquet) | Per theme: ODbL 1.0 for themes containing OSM data (buildings, transportation, base, divisions); CDLA-Permissive-2.0 for places — **VERIFY at legal review** per release | © OpenStreetMap contributors, Overture Maps Foundation (plus per-theme source attributions) | https://docs.overturemaps.org/attribution/ | Same as OSM for ODbL themes | Themes mix upstream sources with their own attribution requirements; record theme + release in `DatasetRecord`. |
| Microsoft Global ML Building Footprints | footprints (some heights) | bulk_download | ODbL 1.0 | Microsoft (Global ML Building Footprints), ODbL | https://github.com/microsoft/GlobalMLBuildingFootprints | As ODbL | ML-derived; flag heights as estimated. |
| Google Open Buildings | footprints (v3 polygons); 2.5D building heights where available | bulk_download | v3 polygons: CC BY 4.0 or ODbL 1.0 (user's choice); 2.5D temporal dataset licence — **VERIFY at legal review** | Google Open Buildings (Sirko et al.) | https://sites.research.google/open-buildings/ | Choose one licence per ingestion and record it | Coverage includes India; confidence scores should feed `estimated` flags. |
| GHSL (JRC) — built height, built surface, population | heights (raster, estimated), population | bulk_download | CC BY 4.0 (JRC open data) — **VERIFY at legal review** for each product | European Commission, Joint Research Centre (JRC) — GHSL, plus dataset citation | https://human-settlement.emergency.copernicus.eu/ | No | 100 m / 10 m grids: use only as estimated heights and density context. |
| 3D BAG (Netherlands) | 3D buildings (LoD1.2–2.2), heights | bulk_download | CC BY 4.0 | 3DBAG by tudelft3d and 3DGI | https://docs.3dbag.nl/en/copyright/ (URL: VERIFY) | No | Netherlands only (e.g. Amsterdam seed sample). Underlying BAG/AHN are public-domain/open Dutch registers. |
| PLATEAU (MLIT Japan) | CityGML 3D city models | bulk_download (G-Spatial Information Center) | Open data under PLATEAU site policy, described as compatible with CC BY 4.0 — **VERIFY at legal review** | Project PLATEAU, Ministry of Land, Infrastructure, Transport and Tourism (MLIT) | https://www.mlit.go.jp/plateau/site-policy/ (URL: VERIFY) | No | Tokyo / Kyoto seed samples. Check per-city dataset notes. |
| CityGML open data portals (various cities) | 3D city models, LiDAR-derived heights | bulk_download | Varies by portal (e.g. CC BY 4.0, dl-de/by-2-0, public domain) — **VERIFY at legal review per portal** | As required by each portal | Per portal (record in adapter) | No | One register row per portal once selected; never assume a licence from another city. |
| Mapillary | street-level imagery → perception features, facade traits | official_api (Graph API v4) | Imagery CC BY-SA 4.0; API use under Mapillary / Meta developer terms — commercial derived-feature use **VERIFY at legal review** | © Mapillary contributors (image-level attribution to contributors where displayed) | https://www.mapillary.com/terms | **Yes** — store derived features only; no raw image redistribution | Respect API rate limits; blur check before any display; no identification of people or plates. |
| KartaView | street-level imagery → perception features | official_api | CC BY-SA 4.0 for imagery — **VERIFY at legal review** (terms and current operator) | © KartaView contributors | https://kartaview.org/terms (URL: VERIFY) | **Yes** — derived features only | Coverage in India is patchy; treat as supplementary. |
| Sentinel-2 (Copernicus) | multispectral imagery → tree cover, NDVI, permeable surface | official_api (Copernicus Data Space Ecosystem) or bulk_download | Free, full and open Copernicus data policy | Contains modified Copernicus Sentinel data [year] | https://dataspace.copernicus.eu/terms-and-conditions | Derived features preferred; raw redistribution permitted with attribution | 10 m resolution: tile-level land cover only. |
| Landsat (USGS) | multispectral / thermal imagery → heat proxy, land cover | official_api (USGS M2M) or bulk_download | Public domain (US Government work) | Landsat imagery courtesy of the U.S. Geological Survey | https://www.usgs.gov/information-policies-and-instructions/crediting-usgs | No (credit requested) | 30 m; thermal band for urban heat proxy. |
| ERA5 (Copernicus Climate Change Service) | wind statistics, temperature for wind proxy | official_api (CDS API) | Copernicus Products licence / CC BY 4.0 per current CDS terms — **VERIFY at legal review** | Generated using Copernicus Climate Change Service information [year] | https://cds.climate.copernicus.eu/ (dataset licence page) | No | Hourly reanalysis ~31 km; aggregate to wind roses per sample. |
| EPW / TMY weather files | solar and climate simulation (sun hours, radiation) | bulk_download | Varies by source: US DOE / EnergyPlus files generally public; climate.onebuilding.org files carry per-source terms; ISHRAE India files are commercially licensed — **VERIFY at legal review per file** | Per file source | https://climate.onebuilding.org/ (and each file's source) | No for derived simulation results | Record the exact file source and licence in `DatasetRecord`; do not redistribute licensed files. |
| WorldPop | population density grids | bulk_download | CC BY 4.0 | WorldPop (www.worldpop.org) and dataset citation | https://www.worldpop.org/ | No | Modelled data: mark `estimated = true`. |
| Maharashtra IGR — Annual Statement of Rates (ready reckoner) | land/property reference rates for pricing analyses | bulk_download (officially published rate statements), manual — **VERIFY at legal review** | Government publication; no explicit open licence found — **VERIFY at legal review** | Department of Registration and Stamps, Government of Maharashtra | https://igrmaharashtra.gov.in/ | **Yes** — aggregated per-tile indicators only | Do not scrape the portal's interactive search; use published statements or an official data agreement. |
| Commercial real-estate listing portals (e.g. 99acres, MagicBricks, Housing.com, NoBroker; Zillow and similar abroad) | listing prices | **excluded** | Proprietary; terms of use prohibit scraping / automated collection | — | Each portal's terms of use | — | Excluded (research R9). Use only licensed data feeds or official APIs under a signed agreement; add a new row if one is obtained. |

## Analysed library (M1 -> M2 -> M4)

`pingala ingest` writes analysed tiles to `data/cache/library` (gitignored; ODbL-derived). Their form
vectors are measured on OSM geometry (`vectors_provenance = "analysed"`, estimated inputs flagged);
their feel vectors remain the synthetic seed placeholders (`feel_provenance = "synthetic-seed"`)
until M3 perception exists. The HTML report (`data/reports/library.html`, gitignored) is a produced
work and carries "© OpenStreetMap contributors, ODbL".

## Seed library

`services/knowledge/seed/library.json` records OSM (ODbL 1.0) as the nominal source for every seed
sample with `derived_only = true`. No OSM data has been downloaded for the seed yet: its vectors are
**synthetic placeholders** (`vectors_provenance = "synthetic-seed"`) derived from curated tags, and
checksums/storage URIs in its `DatasetRecord`s are placeholders until M1 ingests the tiles.

## Review checklist (per source, at Gate 0)

- [ ] Licence and version confirmed by counsel; commercial SaaS use permitted
- [ ] Attribution text and placement (UI, exports, guideline book) agreed
- [ ] Share-alike obligations understood for derived databases
- [ ] Rate limits / fair-use policies encoded in the adapter
- [ ] Personal data risk assessed (imagery: faces, plates; pricing: individual transactions)
- [ ] Retention and deletion policy recorded
