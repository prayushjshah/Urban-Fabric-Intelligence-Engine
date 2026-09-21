"""Evaluation spike (task 3): the Urban OpenGen inpainter as a BASELINE on our data.

Run in the opengen venv (reads a COPY of datahub.db and the kernel options dumped by
``kernel_options.py``)::

    python services/opengen/spike/evaluate_inpainter.py --out D:/pingala-data/external/opengen-work/spike \
        --sheets docs/research/opengen-spike

For each site: rasterise the real surroundings from the Data Hub in Urban OpenGen's convention
(real street widths, official heights), mask the site, draw 8 samples withheld-target
("continue what is around") and 8 with targets, and measure the six region metrics, street
continuity and building count against (a) the real fabric that was in the hole, (b) the 60 m ring
of real fabric around it and, for the Mumbai demo site, (c) our kernel's 10 design options
rasterised the same way. Samples, metrics and timings go to --out (D:); small contact sheets to
--sheets.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from shapely.geometry import box, shape

from pingala_opengen.codec import WORK_PX, cache_to_bytes, to_rgb
from pingala_opengen.inpaint import InpainterRuntime
from pingala_opengen.isolation import scrub_environment
from pingala_opengen.layers import Georef, load_datahub
from pingala_opengen.metrics import (
    REGION_METRICS,
    building_count,
    fit_error,
    region_metrics,
    ring,
    street_continuity,
)
from pingala_opengen.rasterise import Window, encode, kernel_variant_layers, mask_px
from pingala_opengen.vectorise import vectorise

REPO = Path(__file__).resolve().parents[3]
N = 8


def area_centre(db: str, name: str) -> tuple[float, float]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    cells = json.loads(con.execute("select cells from areas where name=?", (name,)).fetchone()[0])
    bbs = [json.loads(con.execute("select bbox from cells where key=?", (c,)).fetchone()[0])
           for c in cells]
    con.close()
    return ((min(b[0] for b in bbs) + max(b[2] for b in bbs)) / 2,
            (min(b[1] for b in bbs) + max(b[3] for b in bbs)) / 2)


def summarise(rows: list[dict[str, float]]) -> dict[str, dict[str, float]]:
    out = {}
    for k in rows[0]:
        vals = [r[k] for r in rows if r[k] == r[k]]
        out[k] = {"mean": float(np.mean(vals)) if vals else float("nan"),
                  "sd": float(np.std(vals)) if vals else float("nan")}
    return out


def measure(ch: np.ndarray, m: np.ndarray, band: np.ndarray, lut, mpp: float,
            truth: dict, ctx: dict) -> dict[str, float]:
    rm = region_metrics(ch, m, lut, mpp)
    sc = street_continuity(ch, m)
    return {**rm, "continuity": sc["continuity"], "buildings": building_count(ch, m),
            "fit_err_ring": fit_error(rm, ctx), "fit_err_truth": fit_error(rm, truth)}


def contact_sheet(rows: list[tuple[str, list[np.ndarray]]], lut, path: Path, scale: int = 1) -> None:
    tile = WORK_PX * scale
    cols = max(len(r[1]) for r in rows)
    lab_w = 150
    img = Image.new("RGB", (lab_w + cols * (tile + 4), len(rows) * (tile + 4)), (255, 255, 255))
    d = ImageDraw.Draw(img)
    for i, (label, chans) in enumerate(rows):
        y = i * (tile + 4)
        d.text((4, y + tile // 2 - 6), label, fill=(20, 20, 20))
        for j, ch in enumerate(chans):
            im = Image.fromarray(ch if ch.shape[-1] == 3 else to_rgb(ch, lut))
            if scale != 1:
                im = im.resize((tile, tile), Image.NEAREST)
            img.paste(im, (lab_w + j * (tile + 4), y))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, optimize=True)


def hole_view(ch: np.ndarray, m: np.ndarray, lut) -> np.ndarray:
    rgb = to_rgb(ch, lut).copy()
    rgb[m > 0.5] = (rgb[m > 0.5] * 0.35 + np.array([70, 70, 140]) * 0.65).astype(np.uint8)
    return rgb


def run_site(rt: InpainterRuntime, name: str, geo: Georef, win: Window, region, db: str,
             out: Path, targets: dict[str, float], kernel: tuple[list, str] | None,
             seed: int) -> dict:
    layers = load_datahub(db, geo, win.size_m)
    enc = encode(layers, win, rt.lut, rt.empty_height)
    m = mask_px(region, win)
    mpp = win.work_m_per_px
    band = ring(m, max(2, int(round(60.0 / mpp))))
    ctx_b = cache_to_bytes(enc.raw, WORK_PX)
    truth = region_metrics(ctx_b, m, rt.lut, mpp)
    ctx = region_metrics(ctx_b, band, rt.lut, mpp)
    truth_row = measure(ctx_b, m, band, rt.lut, mpp, truth, ctx)
    res: dict = {"site": name, "window_m": win.size_m, "m_per_px": mpp,
                 "mask_fraction": float(m.mean()), "data": layers.provenance,
                 "truth_in_hole": truth_row, "ring_60m": ctx, "georef": geo.to_json()}
    sheet_rows = [("context | truth", [hole_view(ctx_b, m, rt.lut), ctx_b])]
    site_dir = out / name
    site_dir.mkdir(parents=True, exist_ok=True)
    np.save(site_dir / "context_cache.npy", enc.raw)
    np.save(site_dir / "mask128.npy", m)
    for tag, tg in (("withheld", {}), ("targets", targets)):
        cands = rt.inpaint(enc.raw, m, tg, N, seed)
        rows = [measure(c["bytes"], m, band, rt.lut, mpp, truth, ctx) for c in cands]
        for c in cands:
            np.save(site_dir / f"{tag}_{c['k']}.npy", c["bytes"])
        res[f"inpaint_{tag}"] = {
            "targets": tg, "summary": summarise(rows), "per_sample": rows,
            "seconds": [c["seconds"] for c in cands],
            "raster_sha256": [c["raster_sha256"] for c in cands],
            "achieved": [c["achieved"] for c in cands]}
        sheet_rows.append((f"inpaint {tag}", [c["bytes"] for c in cands]))
        if tag == "withheld":
            fc = vectorise(cands[0]["bytes"], rt.lut, win.size_m, georef=geo, region=region,
                           only="fit")
            (site_dir / "withheld_0.vector.geojson").write_text(json.dumps(fc), encoding="utf-8")
            res["vectorised_sample0"] = {
                "features": len(fc["features"]),
                "buildings": sum(f["properties"]["layer"] == "building" for f in fc["features"]),
                "streets": sum(f["properties"]["layer"] == "street_centreline" for f in fc["features"]),
                "blocks": sum(f["properties"]["layer"] == "block" for f in fc["features"]),
                "axis_deg": fc["axis_deg"]}
    if kernel is not None:
        variants, crs = kernel
        outside = layers.minus(region)
        rows, chans = [], []
        for v in variants:
            kl = kernel_variant_layers(v, crs, layers).clip(region)
            e = encode(outside.merged(kl), win, rt.lut, rt.empty_height)
            b = cache_to_bytes(e.raw, WORK_PX)
            chans.append(b)
            r = measure(b, m, band, rt.lut, mpp, truth, ctx)
            r["fsi_kernel"] = float(v["metrics"].get("fsi_achieved") or 0)
            r["compliant"] = bool(v["constraint_report"].get("passed"))
            rows.append(r)
        res["kernel_options"] = {"summary": summarise(rows), "per_option": rows,
                                 "labels": [(v.get("option") or {}).get("label") for v in variants]}
        sheet_rows.append(("kernel options", chans[:N]))
    (site_dir / "metrics.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    return res, sheet_rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="D:/pingala-data/external/opengen-work/datahub-copy.db")
    ap.add_argument("--weights", default="D:/pingala-data/external/urban-opengen/weights/converted")
    ap.add_argument("--kernel", default="D:/pingala-data/external/opengen-work/kernel")
    ap.add_argument("--out", default="D:/pingala-data/external/opengen-work/spike")
    ap.add_argument("--sheets", default=str(REPO / "docs" / "research" / "opengen-spike"))
    ap.add_argument("--seed", type=int, default=2026)
    a = ap.parse_args()
    scrub_environment()
    rt = InpainterRuntime.load(a.weights)
    out, sheets = Path(a.out), Path(a.sheets)
    results = {}

    # 1. Mumbai demo site (fictitious boundary over real surroundings) + our kernel's options
    fc = json.loads((REPO / "samples" / "mumbai-demo-site.geojson").read_text(encoding="utf-8"))
    site_ll = shape(fc["features"][0]["geometry"])
    c = site_ll.centroid
    geo = Georef.at(c.x, c.y)
    region = geo.to_local(site_ll)
    site = json.loads((Path(a.kernel) / "site.json").read_text(encoding="utf-8"))
    variants = json.loads((Path(a.kernel) / "options.json").read_text(encoding="utf-8"))
    fsi = statistics.mean(float(v["metrics"]["fsi_achieved"]) for v in variants)
    r, rows = run_site(rt, "mumbai-demo", geo, Window(800), region, a.db, out,
                       {"far": round(fsi, 2)}, (variants, site["crs"]), a.seed)
    results["mumbai-demo"] = r
    contact_sheet(rows, rt.lut, sheets / "mumbai-demo.png")

    # 2. Reference areas with official measured heights: a 240 m square at the area centre
    for name, area in (("amsterdam-jordaan", "Amsterdam - Jordaan"),
                       ("nyc-greenwich-village", "New York - Greenwich Village")):
        lon, lat = area_centre(a.db, area)
        geo = Georef.at(lon, lat)
        region = box(-120, -120, 120, 120)
        # targets = the truth in the hole (reconstruction test)
        layers = load_datahub(a.db, geo, 600)
        enc = encode(layers, Window(600), rt.lut, rt.empty_height)
        tm = region_metrics(cache_to_bytes(enc.raw), mask_px(region, Window(600)), rt.lut,
                            600 / WORK_PX)
        tg = {k: round(tm[k], 3) for k in ("far", "coverage", "green", "street")}
        r, rows = run_site(rt, name, geo, Window(600), region, a.db, out, tg, None, a.seed)
        results[name] = r
        contact_sheet(rows, rt.lut, sheets / f"{name}.png")

    (out / "summary.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    brief = {}
    for k, r in results.items():
        b = {"truth": {m: round(r["truth_in_hole"][m], 3) for m in REGION_METRICS + ("continuity", "buildings")},
             "ring": {m: round(r["ring_60m"][m], 3) for m in REGION_METRICS}}
        for tag in ("inpaint_withheld", "inpaint_targets", "kernel_options"):
            if tag in r:
                s = r[tag]["summary"]
                b[tag] = {m: round(s[m]["mean"], 3) for m in s}
        b["sec_per_sample"] = round(float(np.median(r["inpaint_withheld"]["seconds"])), 3)
        brief[k] = b
    (sheets / "spike-numbers.json").write_text(json.dumps(brief, indent=1), encoding="utf-8")
    json.dump(brief, sys.stdout, indent=1)


if __name__ == "__main__":
    main()
