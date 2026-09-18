Fixtures for `tests/unit/test_official_stages.py` (official open data of the reference cities).

Recorded from the real official APIs on 2026-09-18 (8 features each, the stage's own field
whitelist, no personal fields), used unchanged:

- `nyc_buildings.json`: NYC Open Data Building Footprints (`5zhs-2jue`), Socrata rows, Greenwich
  Village cell g5:8146:-14801. Terms: NYC Open Data (no usage restrictions).
- `nyc_pluto.json`: NYC Open Data PLUTO (`64uk-42ks`), same cell.
- `nl_3dbag.json`: 3DBAG WFS `BAG3D:lod12`, Amsterdam Jordaan cell g5:10475:976. CC BY 4.0,
  © 3DBAG by tudelft3d and 3DGI.
- `berlin_heights.json`: Berlin WFS `ua_gebaeudehoehen:gebaeudehoehen`, Kreuzberg cell
  g5:10499:2685. dl-de/zero-2.0.
- `fr_bdtopo.json`: IGN Géoplateforme WFS `BDTOPO_V3:batiment`, Le Marais cell g5:9771:471.
  Licence Ouverte 2.0.

Synthetic (authored by hand in the real file's shape; values invented):

- `sg_mp19_land_use.geojson`: three land-use polygons shaped like the URA Master Plan 2019 Land
  Use layer around Tanjong Pagar (cell g5:255:20768).
