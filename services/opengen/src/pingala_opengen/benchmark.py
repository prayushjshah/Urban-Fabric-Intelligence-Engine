"""Urban OpenGen dataset v2 as an external benchmark distribution (task 5; no product wiring).

``build`` cuts every downloaded ``<City>_raster.png`` (3200 px, 10 km, 3.125 m/px) into its 25 x 25
grid of 400 m tiles (the published tiles are exactly these crops), measures each with their
``tile_metrics`` and writes one row per tile (city, idx, row, col, tile centre lon/lat, metrics)
to Parquet + CSV on D:. ``load`` reads it back; ``distribution`` gives one metric's values, e.g.
to place a precedent's coverage or FAR proxy against 60-city (currently 10-city) fabric.

    python -m pingala_opengen.benchmark build D:/pingala-data/external/urban-opengen/data/v2 \
        D:/pingala-data/external/urban-opengen/index/v2_tile_metrics.parquet

Note: their heights are OSM ``height`` / ``levels`` x 3 m / 7 m default, streets all 8 m wide, so
their FAR proxy and street share are not our measured quantities; compare shapes, not levels.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from pingala_opengen.vendor.urban_opengen.tile_codec import HeightLUT, rgb_to_channels, tile_metrics

Image.MAX_IMAGE_PIXELS = None


def identity_lut() -> HeightLUT:
    fwd = [0] * 100 + list(range(100, 256))
    return HeightLUT(forward=fwd, inverse=[100] * 100 + list(range(100, 256)),
                     counts=[0] * 100 + [1] * 156)


def city_rows(city_dir: Path) -> list[dict[str, Any]]:
    city = city_dir.name
    grid = json.loads((city_dir / f"{city}_grid.json").read_text(encoding="utf-8"))
    rgb = np.asarray(Image.open(city_dir / f"{city}_raster.png").convert("RGB"))
    px = int(grid.get("px", 128))
    lut = identity_lut()
    rows = []
    for t in grid["tiles"]:
        r, c = int(t["row"]), int(t["col"])
        tile = rgb[r * px:(r + 1) * px, c * px:(c + 1) * px]
        if tile.shape[:2] != (px, px):
            continue
        ch = rgb_to_channels(tile, lut)
        empty = not (ch[0].any() or ch[2].any() or ch[3].any())
        m = tile_metrics(ch, lut, float(grid.get("tile_m", 400.0)))
        rows.append({"city": city, "idx": int(t["idx"]), "row": r, "col": c,
                     "lon": float(t["lon"]), "lat": float(t["lat"]), "empty": empty, **m})
    return rows


def build(v2_dir: str | Path, out: str | Path) -> int:
    v2 = Path(v2_dir)
    rows: list[dict[str, Any]] = []
    for d in sorted(p for p in v2.iterdir() if p.is_dir()):
        if (d / f"{d.name}_raster.png").exists() and (d / f"{d.name}_grid.json").exists():
            rows += city_rows(d)
            print(f"  {d.name}: {sum(r['city'] == d.name for r in rows)} tiles", file=sys.stderr)
    outp = Path(out)
    outp.parent.mkdir(parents=True, exist_ok=True)
    keys = list(rows[0])
    with open(outp.with_suffix(".csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq

        pq.write_table(pa.Table.from_pylist(rows), outp)
    except ImportError:  # CSV is always written
        pass
    return len(rows)


def load(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path)
    if p.suffix == ".parquet" and p.exists():
        import pyarrow.parquet as pq

        return pq.read_table(p).to_pylist()
    csv_path = p.with_suffix(".csv")
    with open(csv_path, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        for k, v in r.items():
            if k in ("city",):
                continue
            if v in ("True", "False"):
                r[k] = v == "True"
            else:
                try:
                    r[k] = float(v) if "." in v or "e" in v else int(v)
                except ValueError:
                    pass
    return rows


def distribution(rows: list[dict[str, Any]], metric: str, *, cities: set[str] | None = None,
                 include_empty: bool = False) -> np.ndarray:
    return np.array([float(r[metric]) for r in rows
                     if (include_empty or not r["empty"]) and (cities is None or r["city"] in cities)])


def percentile_of(rows: list[dict[str, Any]], metric: str, value: float, **kw: Any) -> float:
    d = distribution(rows, metric, **kw)
    return float((d <= value).mean() * 100.0) if d.size else float("nan")


if __name__ == "__main__":
    if sys.argv[1] == "build":
        n = build(sys.argv[2], sys.argv[3])
        print(f"{n} tiles -> {sys.argv[3]}")
