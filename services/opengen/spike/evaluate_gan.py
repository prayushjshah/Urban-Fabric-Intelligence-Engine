"""GAN baseline spike: 'in the style of <city>' samples vs that city's real v1 tiles.

Run in the opengen venv::

    python services/opengen/spike/evaluate_gan.py --sheets docs/research/opengen-spike

Per city: 64 samples (truncation 1.0, like Differential's phase3 evaluation) measured with
``tile_metrics`` and compared with the city's real dataset-v1 tiles (the GAN's own training set,
re-encoded to the 128 px SDF layout with the release's height LUT) by W1 / real SD. Also measures
how far each fitted latent direction actually moves its metric (alpha -1..+1, 16 seeds).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from pingala_opengen.codec import to_rgb
from pingala_opengen.gan import GanRuntime
from pingala_opengen.isolation import scrub_environment
from pingala_opengen.metrics import tile_metrics, w1_sd
from pingala_opengen.vendor.urban_opengen.tile_codec import encode_tile, load_rgb

KEYS = ["far_proxy", "coverage_pct", "green_pct", "street_pct", "mean_height_m", "max_height_m",
        "building_count", "mean_footprint_m2", "street_length_m", "intersections", "block_count"]
REPO = Path(__file__).resolve().parents[3]


def real_tiles(v1: Path, city: str, lut) -> list[np.ndarray]:
    out = []
    folder = v1 / city
    for p in sorted(folder.glob("*.png")):
        if p.stat().st_size <= 600:  # empty tiles (sea / unmapped), as serve.py skips them
            continue
        out.append(encode_tile(load_rgb(p), lut, "sdf", size=128))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", default="D:/pingala-data/external/urban-opengen/weights/converted")
    ap.add_argument("--assets", default="D:/pingala-data/external/urban-opengen/assets")
    ap.add_argument("--stylegan3", default="D:/pingala-data/external/stylegan3")
    ap.add_argument("--v1", default="D:/pingala-data/external/urban-opengen/data/v1")
    ap.add_argument("--out", default="D:/pingala-data/external/opengen-work/spike/gan")
    ap.add_argument("--sheets", default=str(REPO / "docs" / "research" / "opengen-spike"))
    ap.add_argument("--cities", default="Barcelona,Berlin,Beijing,Addis_Ababa")
    ap.add_argument("--n", type=int, default=64)
    a = ap.parse_args()
    scrub_environment()
    g = GanRuntime.load(a.weights, a.assets, a.stylegan3)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    report: dict = {"cities": {}, "directions": {}}
    sheet: list[tuple[str, list[np.ndarray]]] = []
    for city in a.cities.split(","):
        tiles = g.generate(city, a.n, seed=7)
        gm = [tile_metrics(t["bytes"], g.lut, 400.0) for t in tiles]
        real = real_tiles(Path(a.v1), city, g.lut)
        rm = [tile_metrics(r, g.lut, 400.0) for r in real]
        dist = {}
        for k in KEYS:
            if rm:
                dist[k] = round(w1_sd(np.array([m[k] for m in rm]), np.array([m[k] for m in gm])), 3)
        report["cities"][city] = {
            "n_generated": len(gm), "n_real_v1": len(rm),
            "generated_median": {k: float(np.median([m[k] for m in gm])) for k in KEYS},
            "real_median": {k: float(np.median([m[k] for m in rm])) for k in KEYS} if rm else None,
            "w1_over_sd": dist,
            "mean_distance": float(np.mean(list(dist.values()))) if dist else None,
            "sec_per_tile_median": float(np.median([t["seconds"] for t in tiles[1:]])),
        }
        rng = np.random.RandomState(0)
        picks = [real[i] for i in rng.choice(len(real), size=min(4, len(real)), replace=False)] if real else []
        sheet.append((f"{city} GAN", [t["bytes"] for t in tiles[:6]]))
        if picks:
            sheet.append((f"{city} real v1", picks))
    # direction response (Barcelona label): measured metric vs alpha
    alphas = [-1.0, -0.5, 0.0, 0.5, 1.0]
    for key, metric in (("far", "far_proxy"), ("coverage", "coverage_pct"),
                        ("green", "green_pct"), ("street", "street_pct")):
        curve = []
        for al in alphas:
            vals = [tile_metrics(t["bytes"], g.lut, 400.0)[metric]
                    for t in g.generate("Barcelona", 16, seed=11, offsets={key: al})]
            curve.append(float(np.mean(vals)))
        slope = (curve[-1] - curve[0]) / (alphas[-1] - alphas[0])
        report["directions"][key] = {"metric": metric, "alphas": alphas,
                                     "mean_metric": [round(c, 3) for c in curve],
                                     "slope_per_alpha": round(slope, 3),
                                     "fitted_r2": g.directions["r2"][g.directions["names"].index(metric)]}
    (out / "gan_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    # contact sheet
    tile = 128
    cols = max(len(r[1]) for r in sheet)
    img = Image.new("RGB", (150 + cols * (tile + 4), len(sheet) * (tile + 4)), "white")
    d = ImageDraw.Draw(img)
    for i, (label, chans) in enumerate(sheet):
        y = i * (tile + 4)
        d.text((4, y + 58), label, fill=(20, 20, 20))
        for j, ch in enumerate(chans):
            img.paste(Image.fromarray(to_rgb(ch, g.lut)), (150 + j * (tile + 4), y))
    Path(a.sheets).mkdir(parents=True, exist_ok=True)
    img.save(Path(a.sheets) / "gan-cities.png", optimize=True)
    brief = {c: {"mean_w1_over_sd": r["mean_distance"], "n_real": r["n_real_v1"],
                 "sec_per_tile": round(r["sec_per_tile_median"], 4),
                 "far_median_gen_vs_real": [round(r["generated_median"]["far_proxy"], 2),
                                            round((r["real_median"] or {}).get("far_proxy", float("nan")), 2)],
                 "coverage_median_gen_vs_real": [round(r["generated_median"]["coverage_pct"], 1),
                                                 round((r["real_median"] or {}).get("coverage_pct", float("nan")), 1)]}
             for c, r in report["cities"].items()}
    (Path(a.sheets) / "gan-numbers.json").write_text(
        json.dumps({"cities": brief, "directions": report["directions"]}, indent=1), encoding="utf-8")
    print(json.dumps({"cities": brief, "directions": report["directions"]}, indent=1))


if __name__ == "__main__":
    main()
