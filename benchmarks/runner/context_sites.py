"""Build the context-continuity benchmark sites (RFC-0012) from a COPY of the Data Hub database.

    uv run python -m benchmarks.runner.context_sites \
        --db D:/pingala-data/external/opengen-work/datahub-copy.db

Writes ``benchmarks/context-sites/<name>/site.json``: a SiteContext whose ``context.streets`` and
``context.features`` are what the site service would hand the kernel (the same extraction,
``pingala_site.localdata.context_streets_from``), for

- ``mumbai-demo``: the Mumbai demo site (fictitious boundary, DCPR 2034, as in the kernel
  fixtures) over the real Andheri West surroundings;
- ``amsterdam-jordaan`` and ``nyc-greenwich-village``: a 240 m square at the area centre (the
  RFC-0010 spike's reconstruction windows), no code pack.

The database is opened read-only (``mode=ro``); never point this at the live ``datahub.db``.
Street data: OpenStreetMap contributors, ODbL 1.0 (the Data Hub records source, licence and date
per dataset; they are copied into ``provenance.json`` next to each site).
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
    roads_from_streets,
    site_bbox_wgs84,
)
from shapely.geometry import box, shape
from shapely.geometry.base import BaseGeometry

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "benchmarks" / "context-sites"
KERNEL_FIXTURES = REPO / "libs" / "kernel" / "tests" / "fixtures"
AREAS = {
    "amsterdam-jordaan": ("Amsterdam - Jordaan", "EPSG:32631"),
    "nyc-greenwich-village": ("New York - Greenwich Village", "EPSG:32618"),
}
SQUARE_M = 240.0


def _connect(db: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True)


def _items(
    db: str, bbox: tuple[float, float, float, float]
) -> tuple[list[tuple[dict[str, Any], None]], list[tuple[dict[str, Any], None]], list[dict]]:
    """Street and land-use features (resolved-layer shape) of the cells covering ``bbox``."""
    minx, miny, maxx, maxy = bbox
    con = _connect(db)
    try:
        cells = []
        for key, raw in con.execute("select key, bbox from cells order by key"):
            b = json.loads(raw)
            if b[0] <= maxx and b[2] >= minx and b[1] <= maxy and b[3] >= miny:
                cells.append(key)
        q = ",".join("?" * len(cells))
        rows = con.execute(
            "select i.layer, i.external_ref, i.geometry, i.attributes, d.source_id, d.licence, "
            "d.terms_url, d.attribution, d.collected_at, d.cell_key from items i "
            "join source_datasets d on d.id = i.source_dataset_id "
            f"where i.cell_key in ({q}) and i.layer in ('streets', 'land_use') "
            "and i.geometry is not null order by i.layer, i.external_ref, i.id",
            cells,
        ).fetchall()
    finally:
        con.close()
    streets: list[tuple[dict[str, Any], None]] = []
    land: list[tuple[dict[str, Any], None]] = []
    seen: set[tuple[str, str]] = set()
    datasets: dict[tuple[str, str], dict[str, Any]] = {}
    for layer, ref, geom, attrs, src, lic, terms, attribution, collected, cell in rows:
        if (layer, ref) in seen:
            continue  # items repeat across neighbouring cells
        seen.add((layer, ref))
        props = {**json.loads(attrs or "{}"), "external_ref": ref, "source_id": src}
        feat = {"type": "Feature", "id": ref, "geometry": json.loads(geom), "properties": props}
        (streets if layer == "streets" else land).append((feat, None))
        datasets.setdefault(
            (layer, src),
            {
                "layer": layer,
                "source_id": src,
                "licence": lic,
                "terms_url": terms,
                "attribution": attribution,
                "collected_at": str(collected)[:19],
            },
        )
        datasets[(layer, src)].setdefault("cells", set()).add(cell)
    prov = [
        {**{k: v for k, v in d.items() if k != "cells"}, "cells": sorted(d["cells"])}
        for _, d in sorted(datasets.items())
    ]
    return streets, land, prov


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


def _with_context(site: dict[str, Any], db: str) -> tuple[dict[str, Any], list[dict]]:
    geometry: BaseGeometry = shape(site["boundary"])
    bbox = site_bbox_wgs84(geometry.buffer(CONTEXT_BAND_M), site["crs"])
    streets, land, prov = _items(db, bbox)
    out = copy.deepcopy(site)
    out["context"]["streets"] = context_streets_from(streets, geometry, site["crs"])
    features = context_features_from(land, geometry, site["crs"])
    if features:
        out["context"]["features"] = features
    else:
        out["context"].pop("features", None)
    validate("SiteContext", out)
    return out, prov


def mumbai(db: str) -> tuple[dict[str, Any], list[dict]]:
    site = json.loads((KERNEL_FIXTURES / "mumbai_demo_site.json").read_text(encoding="utf-8"))
    return _with_context(site, db)


def square_site(db: str, name: str) -> tuple[dict[str, Any], list[dict]]:
    """A 240 m square at the area centre, adjacent roads and access points as the site service
    derives them from the local streets; no code pack."""
    from pingala_site import georef

    area, crs = AREAS[name]
    lon, lat = _area_centre(db, area)
    x, y = georef.point_transformer("EPSG:4326", crs)(lon, lat)
    half = SQUARE_M / 2
    boundary = box(round(x - half, 3), round(y - half, 3), round(x + half, 3), round(y + half, 3))
    site = f.site_context(f"context:{name}", "confirmed")
    site.pop("code_pack", None)
    site.pop("user_limits", None)
    site["boundary"] = {
        "type": "Polygon",
        "coordinates": [[list(c) for c in boundary.exterior.coords]],
    }
    site["crs"] = crs
    site["area_ha"] = round(boundary.area / 10_000, 3)
    site["repairs"] = []
    site["source_file"]["format"] = "map_pick"
    streets, _, _ = _items(db, site_bbox_wgs84(boundary.buffer(80.0), crs))
    roads = roads_from_streets([s for s, _ in streets], boundary, crs)
    site["context"] = build_context(boundary, crs, "declared_crs", roads)
    return _with_context(site, db)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", required=True, help="a COPY of datahub.db (opened read-only)")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    if Path(a.db).resolve() == Path("D:/pingala-data/datahub.db").resolve():
        raise SystemExit("refusing the live Data Hub database: pass a copy")
    builders = {"mumbai-demo": lambda: mumbai(a.db)}
    builders.update({name: (lambda n=name: square_site(a.db, n)) for name in AREAS})
    for name, build in builders.items():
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
            f"{name}: {len(ctx['streets'])} context streets, "
            f"{len(ctx.get('features', []))} features"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
