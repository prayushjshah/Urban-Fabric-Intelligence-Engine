"""Build the typology-massing benchmark sites (RFC-0013) from a COPY of the Data Hub database.

    uv run python -m benchmarks.runner.typology_sites --db D:/pingala-data/rnd/datahub-ro-copy.db

Writes ``benchmarks/typology-sites/<name>/site.json`` (+ ``provenance.json``): SiteContexts whose
``context.neighbours`` are the surrounding buildings the site service would hand the kernel
(``pingala_site.localdata.neighbours_from_buildings``), so the kernel can read the typology of the
surroundings:

- ``mumbai-demo``: the context-continuity Mumbai demo site (fictitious boundary, DCPR 2034, real
  Andheri West streets) plus its neighbouring buildings;
- ``jakarta-centre``: a hot-humid site with no code pack, a 240 m square at the centre of the
  Data Hub's "Jakarta - centre (OpenGen)" area, with its streets and buildings;
- ``amsterdam-canals`` (kernel 0.8.0, height policy): a 240 m square at the centre of the Data
  Hub's "Amsterdam - Canal Ring" area, no code pack, with its canals (``natural=water`` from the
  open-space layer) and parks (``leisure=park``, ``leisure=garden`` >= 5,000 m2,
  ``landuse=recreation_ground``, ``leisure=common``, ``landuse=village_green``; >= 2,000 m2) as
  ``context.features`` (RFC-0018 adds ``park``; the site service does not emit parks yet).

The database is opened read-only (``mode=ro``); never point this at the live ``datahub.db``.
Data: OpenStreetMap contributors (ODbL 1.0) and the other sources the Data Hub records per
dataset; the dataset records (source, licence, terms, collection date) are copied into
``provenance.json``.
"""

from __future__ import annotations

import argparse
import copy
import json
import sqlite3
from pathlib import Path
from typing import Any

from pingala_schema import factories as f
from pingala_schema import validate
from pingala_site.context import build_context
from pingala_site.localdata import (
    CONTEXT_BAND_M,
    context_features_from,
    context_streets_from,
    neighbours_from_buildings,
    roads_from_streets,
    site_bbox_wgs84,
)
from shapely.geometry import box, shape

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "benchmarks" / "typology-sites"
CONTEXT_SITES = REPO / "benchmarks" / "context-sites"
SQUARE_M = 240.0
#: name -> (Data Hub area, UTM CRS)
SQUARES = {
    "jakarta-centre": ("Jakarta - centre (OpenGen)", "EPSG:32748"),
    "amsterdam-canals": ("Amsterdam - Canal Ring", "EPSG:32631"),
    "amsterdam-de-pijp": ("Amsterdam - De Pijp", "EPSG:32631"),
}
#: sites whose water and parks come from the open-space layer too (the height policy's context)
WITH_OPEN_SPACE = frozenset({"amsterdam-canals", "amsterdam-de-pijp"})
#: open-space kinds counted as parks (the height-context extraction's definition), least m2
PARK_KINDS = {
    "leisure=park": 2000.0,
    "leisure=garden": 5000.0,
    "landuse=recreation_ground": 2000.0,
    "leisure=common": 2000.0,
    "landuse=village_green": 2000.0,
}
LIVE_DB = Path("D:/pingala-data/datahub.db")


def _connect(db: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True)


def _items(
    db: str, bbox: tuple[float, float, float, float], layers: tuple[str, ...]
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Features of ``layers`` in the cells covering ``bbox`` (resolved-layer shape), and the
    dataset records they come from."""
    minx, miny, maxx, maxy = bbox
    con = _connect(db)
    try:
        cells = []
        for key, raw in con.execute("select key, bbox from cells order by key"):
            b = json.loads(raw)
            if b[0] <= maxx and b[2] >= minx and b[1] <= maxy and b[3] >= miny:
                cells.append(key)
        q = ",".join("?" * len(cells))
        lq = ",".join("?" * len(layers))
        rows = con.execute(
            "select i.layer, i.external_ref, i.geometry, i.attributes, d.source_id, d.licence, "
            "d.terms_url, d.attribution, d.collected_at, d.cell_key from items i "
            "join source_datasets d on d.id = i.source_dataset_id "
            f"where i.cell_key in ({q}) and i.layer in ({lq}) "
            "and i.geometry is not null order by i.layer, i.external_ref, i.id",
            [*cells, *layers],
        ).fetchall()
    finally:
        con.close()
    out: dict[str, list[dict[str, Any]]] = {layer: [] for layer in layers}
    seen: set[tuple[str, str]] = set()
    datasets: dict[tuple[str, str], dict[str, Any]] = {}
    for layer, ref, geom, attrs, src, lic, terms, attribution, collected, cell in rows:
        if (layer, ref) in seen:
            continue  # items repeat across neighbouring cells
        seen.add((layer, ref))
        props = {**json.loads(attrs or "{}"), "external_ref": ref, "source_id": src}
        out[layer].append(
            {"type": "Feature", "id": ref, "geometry": json.loads(geom), "properties": props}
        )
        rec = datasets.setdefault(
            (layer, src),
            {
                "layer": layer,
                "source_id": src,
                "licence": lic,
                "terms_url": terms,
                "attribution": attribution,
                "collected_at": str(collected)[:19],
                "cells": set(),
            },
        )
        rec["cells"].add(cell)
    prov = [{**d, "cells": sorted(d["cells"])} for _, d in sorted(datasets.items())]
    return out, prov


def _area_centre(db: str, name: str) -> tuple[float, float]:
    con = _connect(db)
    try:
        cells = json.loads(
            con.execute("select cells from areas where name=?", (name,)).fetchone()[0]
        )
        bbs = [
            json.loads(con.execute("select bbox from cells where key=?", (c,)).fetchone()[0])
            for c in cells
        ]
    finally:
        con.close()
    return (
        (min(b[0] for b in bbs) + max(b[2] for b in bbs)) / 2,
        (min(b[1] for b in bbs) + max(b[3] for b in bbs)) / 2,
    )


def with_neighbours(site: dict[str, Any], db: str) -> tuple[dict[str, Any], list[dict]]:
    geometry = shape(site["boundary"])
    bbox = site_bbox_wgs84(geometry.buffer(80.0), site["crs"])
    items, prov = _items(db, bbox, ("buildings",))
    out = copy.deepcopy(site)
    out["context"]["neighbours"] = neighbours_from_buildings(
        items["buildings"], geometry, site["crs"]
    )
    validate("SiteContext", out)
    return out, prov


def mumbai(db: str) -> tuple[dict[str, Any], list[dict]]:
    site = json.loads((CONTEXT_SITES / "mumbai-demo" / "site.json").read_text(encoding="utf-8"))
    out, prov = with_neighbours(site, db)
    before = json.loads(
        (CONTEXT_SITES / "mumbai-demo" / "provenance.json").read_text(encoding="utf-8")
    )
    return out, before + prov


def square(db: str, name: str) -> tuple[dict[str, Any], list[dict]]:
    """A 240 m square at the area centre with the site service's adjacent roads, access points,
    context streets and features, and neighbouring buildings; no code pack."""
    from pingala_site import georef

    area, crs = SQUARES[name]
    lon, lat = _area_centre(db, area)
    x, y = georef.point_transformer("EPSG:4326", crs)(lon, lat)
    half = SQUARE_M / 2
    boundary = box(round(x - half, 3), round(y - half, 3), round(x + half, 3), round(y + half, 3))
    site = f.site_context(f"typology:{name}", "confirmed")
    site.pop("code_pack", None)
    site.pop("user_limits", None)
    site["hard_constraints"] = []
    site.pop("buildable_envelope", None)
    site["boundary"] = {
        "type": "Polygon",
        "coordinates": [[list(c) for c in boundary.exterior.coords]],
    }
    site["crs"] = crs
    site["area_ha"] = round(boundary.area / 10_000, 3)
    site["repairs"] = []
    site["source_file"]["format"] = "map_pick"
    layers: tuple[str, ...] = ("streets", "land_use")
    if name in WITH_OPEN_SPACE:
        layers = (*layers, "open_space")
    items, prov = _items(db, site_bbox_wgs84(boundary.buffer(CONTEXT_BAND_M), crs), layers)
    near, _ = _items(db, site_bbox_wgs84(boundary.buffer(80.0), crs), ("streets",))
    roads = roads_from_streets(near["streets"], boundary, crs)
    site["context"] = build_context(boundary, crs, "declared_crs", roads)
    tagged = [(s, None) for s in items["streets"]]
    site["context"]["streets"] = context_streets_from(tagged, boundary, crs)
    features = context_features_from([(x, None) for x in items["land_use"]], boundary, crs)
    if name in WITH_OPEN_SPACE:
        water = [x for x in items["open_space"] if x["properties"].get("kind") == "natural=water"]
        features += context_features_from([(x, None) for x in water], boundary, crs)
        features += park_features(items["open_space"], boundary, crs)
    if features:
        site["context"]["features"] = features
    out, bprov = with_neighbours(site, db)
    return out, prov + bprov


def park_features(
    open_space: list[dict[str, Any]], boundary: Any, crs: str
) -> list[dict[str, Any]]:
    """``context.features`` of kind ``park`` (RFC-0018) from the open-space layer."""
    from pingala_site.localdata import _to_site_crs, to_geojson

    band = boundary.buffer(CONTEXT_BAND_M)
    out: list[tuple[float, str, dict[str, Any]]] = []
    for x in open_space:
        props = x.get("properties") or {}
        least = PARK_KINDS.get(str(props.get("kind") or ""))
        geom = x.get("geometry") or {}
        if least is None or geom.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        g = _to_site_crs(geom, crs)
        g = g if g.is_valid else g.buffer(0)
        if g.area < least:
            continue
        clipped = g.intersection(band)
        for k, poly in enumerate(getattr(clipped, "geoms", [clipped])):
            if poly.is_empty or poly.geom_type != "Polygon" or poly.area < 20:
                continue
            rec: dict[str, Any] = {
                "kind": "park",
                "geometry": to_geojson(poly.simplify(0.5), ndigits=3),
                "source": str(props.get("source_id") or "datahub").lower(),
            }
            if props.get("name"):
                rec["name"] = str(props["name"])[:200]
            out.append((poly.distance(boundary), f"{x.get('id')}:{k}", rec))
    out.sort(key=lambda t: (t[0], t[1]))
    return [r for _, _, r in out]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", required=True, help="a COPY of datahub.db (opened read-only)")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--only", help="build only this site (e.g. amsterdam-canals)")
    a = ap.parse_args(argv)
    if Path(a.db).resolve() == LIVE_DB.resolve():
        raise SystemExit("refusing the live Data Hub database: pass a copy")
    builders = {"mumbai-demo": lambda: mumbai(a.db)}
    builders.update({name: (lambda n=name: square(a.db, n)) for name in SQUARES})
    for name, build in builders.items():
        if a.only and name != a.only:
            continue
        site, prov = build()
        d = a.out / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "site.json").write_text(
            json.dumps(site, indent=1) + "\n", encoding="utf-8", newline="\n"
        )
        (d / "provenance.json").write_text(
            json.dumps(prov, indent=1) + "\n", encoding="utf-8", newline="\n"
        )
        ctx = site["context"]
        print(
            f"{name}: {len(ctx.get('streets', []))} context streets, "
            f"{len(ctx.get('neighbours', []))} neighbouring buildings"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
