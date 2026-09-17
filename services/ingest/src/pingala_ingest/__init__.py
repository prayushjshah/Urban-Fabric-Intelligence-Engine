"""M1 data ingestion.

- ``adapters``: source adapter framework and the OpenStreetMap (Overpass) adapter
- ``normalise``: projected layers (streets, buildings, blocks, open space, land use, trees, POIs)
- ``pipeline``: acquire -> normalise -> analyse (M2) -> index (M4), used by ``pingala ingest``
- ``report``: static HTML library report (``pingala library report``)
- ``mock``: contract-tested HTTP mock
"""
