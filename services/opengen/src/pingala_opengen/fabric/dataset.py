"""Pingala Fabric dataset: our Data Hub areas rendered in the 4-channel SDF convention.

One cache file per area (uint8 [4, N, N], the inpainter cache layout, 3.125 m/px), plus
``fabric_meta.json`` with the corpus height LUT (built from OUR heights, not theirs), per-area
provenance (share of official measured heights, measured street widths), a style label (the city)
and a deterministic train / val / test split by city (no city in two splits).

    python -m pingala_opengen.fabric.dataset <datahub-copy.db> <out_dir> [--min-buildings 200]

Differences from Urban OpenGen's v2 corpus, by design:
- street widths from the Data Hub (measured where tagged, class estimates otherwise), not 8 m;
- official measured heights (NYC, 3DBAG, Berlin, IGN) where available, Data Hub estimates
  (levels x 3 m, class defaults, tile medians) otherwise, never a flat 7 m;
- validator corrections: none exist yet (``validation_actions`` is empty); when they do, the
  builder should read the merged ``library_versions`` instead of provisional items.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
from pathlib import Path
from typing import Any

import numpy as np

from pingala_opengen.codec import ClassRaster, encode_cache
from pingala_opengen.layers import Georef, load_datahub
from pingala_opengen.rasterise import Window, render
from pingala_opengen.vendor.urban_opengen.tile_codec import HeightLUT, metres_to_grey

SPLIT_SALT = "pingala-fabric-v0"


def areas_with_data(db: str) -> list[dict[str, Any]]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    have = {k: json.loads(b) for k, b in con.execute("select key, bbox from cells")}
    out = []
    for aid, name, cells in con.execute("select id, name, cells from areas order by name"):
        cells = json.loads(cells)
        got = [have[c] for c in cells if c in have]
        if len(got) < len(cells) or not got:
            continue
        minx = min(b[0] for b in got)
        miny = min(b[1] for b in got)
        maxx = max(b[2] for b in got)
        maxy = max(b[3] for b in got)
        out.append({"id": aid, "name": name, "cells": cells, "bbox": [minx, miny, maxx, maxy]})
    con.close()
    return out


#: Areas used to evaluate the baseline (spike) and, later, Pingala Fabric: never trained on.
EVAL_HOLDOUT = {
    "Site and surroundings near 19.1200, 72.8402": "Mumbai",  # the Mumbai demo site
    "Amsterdam - Jordaan": "Amsterdam",
    "New York - Greenwich Village": "New York",
}


def style_of(name: str) -> str:
    if name in EVAL_HOLDOUT:
        return EVAL_HOLDOUT[name]
    if name.startswith("Nashik"):
        return "Nashik"
    city = name.split(" - ")[0].strip()
    return {"New York City": "New York", "Marrakesh": "Marrakech"}.get(city, city)


def assign_splits(styles: list[str], frac: float = 0.1) -> dict[str, str]:
    """Deterministic city-level split (~80 / 10 / 10, at least one city in val and test):
    styles ordered by a salted hash; the first ``frac`` go to val, the next ``frac`` to test."""
    order = sorted(set(styles), key=lambda s: hashlib.sha256(f"{SPLIT_SALT}:{s}".encode()).hexdigest())
    k = max(1, round(len(order) * frac))
    return {s: "val" if i < k else "test" if i < 2 * k else "train" for i, s in enumerate(order)}


def window_for(bbox: list[float]) -> tuple[Georef, float]:
    lon = (bbox[0] + bbox[2]) / 2
    lat = (bbox[1] + bbox[3]) / 2
    geo = Georef.at(lon, lat)
    w = (bbox[2] - bbox[0]) * 111_320 * math.cos(math.radians(lat))
    h = (bbox[3] - bbox[1]) * 110_540
    size = math.floor((min(w, h) - 30.0) / 3.125 / 8) * 8 * 3.125  # multiple of 8 px
    return geo, size


def build(db: str, out_dir: str | Path, min_buildings: int = 200) -> dict[str, Any]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rasters: list[tuple[dict[str, Any], ClassRaster, dict[str, Any]]] = []
    counts = np.zeros(256, np.int64)
    for a in areas_with_data(db):
        geo, size = window_for(a["bbox"])
        if size < 300:
            continue
        try:
            layers = load_datahub(db, geo, size)
        except LookupError:
            continue
        if len(layers.buildings) < min_buildings:
            continue
        cr = render(layers, Window(size))
        grey = metres_to_grey(np.where(cr.footprint, np.maximum(cr.height_m, 0), 4.0)).astype(int)
        counts += np.bincount(grey[cr.footprint].ravel(), minlength=256)[:256]
        rasters.append((a, cr, {"georef": geo.to_json(), "size_m": size, **layers.provenance}))
    lut = HeightLUT.from_counts(counts)
    empty = lut.mean_byte()
    meta: dict[str, Any] = {"version": 0, "res_m_per_px": 3.125, "layout": "cache",
                            "empty_height_byte": empty, "areas": []}
    splits = assign_splits([style_of(a["name"]) for a, _, _ in rasters])
    for a, cr, prov in rasters:
        raw = encode_cache(cr, lut, empty)
        fn = f"{a['id']}.npy"
        np.save(out / fn, raw)
        style = style_of(a["name"])
        meta["areas"].append({
            "id": a["id"], "name": a["name"], "file": fn, "shape": list(raw.shape),
            "style": style,
            "split": "eval" if a["name"] in EVAL_HOLDOUT else splits[style],
            "sha256": hashlib.sha256(raw.tobytes()).hexdigest(),
            "coverage": float(cr.footprint.mean()), **prov})
    styles = sorted({x["style"] for x in meta["areas"]})
    meta["styles"] = styles
    meta["splits"] = {s: sum(x["split"] == s for x in meta["areas"])
                      for s in ("train", "val", "test", "eval")}
    (out / "height_lut.json").write_text(json.dumps({"forward": lut.forward, "inverse": lut.inverse,
                                                     "counts": lut.counts}), encoding="utf-8")
    (out / "fabric_meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return meta


class FabricCache:
    """Duck-types the vendored ``CityCache`` so ``CropSampler`` can draw from our areas."""

    def __init__(self, cache_dir: str | Path, split: str | None = "train") -> None:
        from pingala_opengen.codec import load_lut
        from pingala_opengen.vendor.urban_opengen.data import byte_to_metres_table

        self.dir = Path(cache_dir)
        self.meta = json.loads((self.dir / "fabric_meta.json").read_text(encoding="utf-8"))
        rows = [a for a in self.meta["areas"] if split is None or a["split"] == split]
        self.areas = rows
        self.cities = [a["name"] for a in rows]
        self.styles = self.meta["styles"]
        self.style_ids = [self.styles.index(a["style"]) for a in rows]
        self.arrays = [np.load(self.dir / a["file"], mmap_mode="r") for a in rows]
        self.res_m = float(self.meta["res_m_per_px"])
        self.lut = load_lut(self.dir / "height_lut.json")
        self.empty_height = int(self.meta["empty_height_byte"])
        self.byte_to_m = byte_to_metres_table(self.lut)

    def __len__(self) -> int:
        return len(self.arrays)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("db")
    ap.add_argument("out")
    ap.add_argument("--min-buildings", type=int, default=200)
    a = ap.parse_args()
    meta = build(a.db, a.out, a.min_buildings)
    print(json.dumps({"areas": len(meta["areas"]), "styles": len(meta["styles"]),
                      "splits": meta["splits"], "empty_height_byte": meta["empty_height_byte"]},
                     indent=1))


if __name__ == "__main__":
    main()
