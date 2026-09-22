"""Typology-massing benchmark (RFC-0013): plot vs buildable area, before and after.

    uv run python -m benchmarks.runner.typology_massing [--seeds 1,7,42] [--label latest]
        [--images docs/research/typology-massing]

For each site in ``benchmarks/typology-sites`` (built by ``typology_sites.py`` from a copy of the
Data Hub) and each brief, the kernel runs twice per seed with the same intent: **before** =
``blocks.typology: off`` (kernel 0.5.0 massing: buildings fill their plots to the intent's
coverage and depth), **after** = block typologies (kernel 0.6.0). Both are measured with the same
``metrics.buildable`` (coverage, set-backs, gaps, frontage continuity, courts, gap-to-height, light
wells, breathability) next to FSI and code compliance.

Briefs: the Mumbai demo intent as confirmed (``demo``), and three briefs applied to it: the brief
text is read by the rule reader (``pingala_intent.signals.read_brief_rules``, no model) into
``brief_reading``, and the brief's own numbers (heights, FSI, coverage, plot size) replace the
precedent values, marked ``default`` with a note, so the kernel still steers them within each
typology's range.
"""

from __future__ import annotations

import argparse
import copy
import json
import statistics
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pingala_kernel import KERNEL_VERSION, KernelOptions, generate
from pingala_schema import validate
from shapely.geometry import shape

REPO = Path(__file__).resolve().parents[2]
SITES = REPO / "benchmarks" / "typology-sites"
INTENT = REPO / "libs" / "kernel" / "tests" / "fixtures" / "mumbai_demo_intent.json"
OUT = REPO / "benchmarks" / "reports"
DEFAULT_SEEDS = (1, 7, 42)
BEFORE = KernelOptions(typology=False)
AFTER = KernelOptions()

#: brief -> (text, {group/name: value})
BRIEFS: dict[str, tuple[str | None, dict[str, Any]]] = {
    "demo": (None, {}),
    "medieval-organic": (
        "A medieval, organic quarter of winding lanes and small squares, fine grain, three to "
        "four storeys.",
        {
            "massing/height_min": 6.0,
            "massing/height_max": 14.0,
            "massing/height_mean": 10.5,
            "massing/height_variance": 2.0,
            "massing/fsi_target": 1.8,
            "massing/ground_coverage": 0.62,
            "street_edge/wall_continuity": 0.85,
            "blocks/parcel_frontage": 7.0,
            "blocks/parcel_depth": 16.0,
            "blocks/shape_irregularity": 0.7,
        },
    ),
    "towers-park": (
        "Slender residential towers of 20 to 30 storeys standing in a large central park, with "
        "generous gaps between them.",
        {
            "massing/height_min": 12.0,
            "massing/height_max": 90.0,
            "massing/height_mean": 60.0,
            "massing/height_variance": 12.0,
            "massing/fsi_target": 2.4,
            "massing/ground_coverage": 0.25,
            "street_edge/wall_continuity": 0.2,
            "open_space/ratio": 0.35,
        },
    ),
    "courtyard-lowrise": (
        "Dense low-rise courtyard houses around shaded chowks, two to four storeys, dense but not "
        "tall.",
        {
            "massing/height_min": 6.0,
            "massing/height_max": 13.0,
            "massing/height_mean": 10.0,
            "massing/height_variance": 2.0,
            "massing/fsi_target": 1.6,
            "massing/ground_coverage": 0.65,
            "blocks/courtyard_presence": 0.8,
            "blocks/parcel_frontage": 12.0,
            "blocks/parcel_depth": 20.0,
        },
    ),
}


def load_sites(root: Path = SITES) -> dict[str, dict[str, Any]]:
    return {
        p.name: json.loads((p / "site.json").read_text(encoding="utf-8"))
        for p in sorted(root.iterdir())
        if (p / "site.json").exists()
    }


def brief_intent(base: dict[str, Any], name: str) -> dict[str, Any]:
    text, values = BRIEFS[name]
    intent = copy.deepcopy(base)
    if text is None:
        return intent
    from pingala_intent.signals import read_brief_rules, signal_values

    intent["summary"] = text
    intent["precedents"] = []
    intent["brief_reading"] = {
        "brief_id": intent["brief_id"],
        "signals": signal_values(read_brief_rules(text)),
        "reader": "rules:brief-reader-v1",
    }
    for path, value in values.items():
        group, key = path.split("/")
        node = intent[group][key]
        node["value"] = value
        node["provenance"] = {"source": "default", "note": f"Benchmark brief '{name}'."}
    if name == "towers-park":
        intent["open_space"]["hierarchy"] = ["green", "pocket"]
    validate("DesignIntent", intent)
    return intent


def measure(variant: dict[str, Any]) -> dict[str, Any]:
    m = variant["metrics"]
    b = m.get("buildable") or {}
    return {
        "fsi": m["fsi_achieved"],
        "passed": variant["constraint_report"]["passed"],
        "violations": len(variant["constraint_report"]["violations"]),
        "buildings": sum(1 for x in variant["buildings"] if x.get("structure") != "podium"),
        "coverage": b.get("coverage", 0.0),
        "gap_median_m": b.get("gap_median_m", 0.0),
        "attached_share": b.get("attached_share", 0.0),
        "continuity": b.get("frontage_continuity", 0.0),
        "courtyard_share": b.get("courtyard_share", 0.0),
        "gh_ok": b.get("gap_to_height_ok_share", 0.0),
        "light_missing": b.get("light_well_missing", 0),
        "breathability": b.get("breathability", 0.0),
        "mix": b.get("typology_mix", {}),
        "too_close": b.get("spacing_violations", 0),
        "repaired": b.get("spacing_repaired", 0),
        "street_issues": b.get("street_issues", 0),
        "heights_estimated": b.get("heights_estimated", 0),
        "plots_open": b.get("plots_open", 0),
        "plots_fallback": b.get("plots_fallback", 0),
        "max_height_m": max((x["height_m"] for x in variant["buildings"]), default=0.0),
    }


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def mean(k: str) -> float:
        return round(statistics.fmean(float(r[k]) for r in rows), 3)

    mix: dict[str, float] = {}
    for r in rows:
        for t, s in r["mix"].items():
            mix[t] = mix.get(t, 0.0) + s / len(rows)
    return {
        **{
            k: mean(k)
            for k in (
                "fsi",
                "coverage",
                "gap_median_m",
                "attached_share",
                "continuity",
                "courtyard_share",
                "gh_ok",
                "light_missing",
                "breathability",
                "max_height_m",
                "too_close",
                "repaired",
                "street_issues",
                "heights_estimated",
                "plots_open",
                "plots_fallback",
            )
        },
        "pass_rate": round(sum(r["passed"] for r in rows) / len(rows), 3),
        "mix": {k: round(v, 2) for k, v in sorted(mix.items(), key=lambda kv: -kv[1])},
    }


def run(
    sites: dict[str, dict[str, Any]], intent: dict[str, Any], seeds: Sequence[int]
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for site_name, site in sites.items():
        for brief in BRIEFS:
            it = brief_intent(intent, brief)
            rows: dict[str, list[dict[str, Any]]] = {"before": [], "after": []}
            variants: dict[str, dict[int, dict[str, Any]]] = {"before": {}, "after": {}}
            for seed in seeds:
                for tag, opt in (("before", BEFORE), ("after", AFTER)):
                    v = generate(it, site, seed=seed, options=opt)
                    rows[tag].append({**measure(v), "seed": seed})
                    variants[tag][seed] = v
            out[f"{site_name}/{brief}"] = {
                "site": site_name,
                "brief": brief,
                "rows": rows,
                "summary": {tag: _summary(r) for tag, r in rows.items()},
                "_variants": variants,
                "_site": site,
            }
    return out


def _mix_text(mix: dict[str, float]) -> str:
    short = {
        "closed_perimeter_block": "perimeter",
        "open_perimeter_block": "open perimeter",
        "terrace_row": "terrace",
        "semi_detached": "semi-detached",
        "detached_pavilion": "detached",
        "courtyard_house": "courtyard house",
        "tower_in_park": "tower in park",
        "slab": "slab",
        "point_block_on_podium": "point block + podium",
        "informal_organic": "informal fine grain",
    }
    return ", ".join(f"{short.get(t, t)} {round(s * 100)}%" for t, s in mix.items()) or "-"


def to_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Typology-massing benchmark (RFC-0013)",
        "",
        f"- Generated: {report['generated_at']} | kernel {report['kernel']} | seeds "
        f"{', '.join(map(str, report['seeds']))} (means)",
        "- Before = `blocks.typology: off` (buildings fill their plots to the intent's coverage "
        "and depth, kernel 0.5.0); after = block typologies and a buildable area per plot.",
        "- Coverage = footprints over their plots; gap = median distance to the nearest building "
        "(0.1 = party wall); attached = share sharing a wall; wall = frontage continuity; "
        "gap/H ok = floor-area share whose clear distance to the next building is >= k x height "
        "(k = 0.5, hot-humid); wells missing = deep / courtyard buildings without a court.",
        "",
        "- Too close = building pairs under the global spacing floor after massing (3 m / 0.25 x H "
        "up to 15 m, 6 m / 0.3 x H above; party walls up to 24 m exempt); repaired = pairs "
        "massing brought up to it; streets = streets under the class minimums; open / fallback "
        "plots = plots left open / given a lower typology. Pass = no violation at all (code, "
        "user limits, spacing floor, streets).",
        "",
        "| Site / brief | | Typologies | FSI | Coverage | Gap m | Attached | Wall | Court | "
        "Gap/H ok | Wells missing | Too close | Repaired | Streets | Open / fallback plots | "
        "Breathability | Pass |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for key, r in report["runs"].items():
        for tag in ("before", "after"):
            s = r["summary"][tag]
            lines.append(
                f"| {key if tag == 'before' else ''} | {tag} | "
                f"{_mix_text(s['mix']) if tag == 'after' else 'plot = building'} | "
                f"{s['fsi']:.2f} | {s['coverage']:.2f} | {s['gap_median_m']:.1f} | "
                f"{s['attached_share']:.2f} | {s['continuity']:.2f} | {s['courtyard_share']:.3f} | "
                f"{s['gh_ok']:.2f} | {s['light_missing']:.0f} | {s['too_close']:.0f} | "
                f"{s['repaired']:.0f} | {s['street_issues']:.0f} | "
                f"{s['plots_open']:.0f} / {s['plots_fallback']:.0f} | {s['breathability']:.2f} | "
                f"{s['pass_rate']:.0%} |"
            )
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------ images

COLOURS: dict[str | None, tuple[int, int, int]] = {
    None: (196, 188, 172),
    "closed_perimeter_block": (196, 120, 90),
    "open_perimeter_block": (214, 160, 110),
    "terrace_row": (170, 110, 140),
    "semi_detached": (150, 150, 200),
    "detached_pavilion": (110, 150, 200),
    "courtyard_house": (205, 150, 60),
    "tower_in_park": (80, 100, 170),
    "slab": (100, 140, 115),
    "point_block_on_podium": (70, 80, 140),
    "informal_organic": (160, 115, 85),
}


def render(
    site: dict[str, Any], variant: dict[str, Any], path: Path, title: str, px: int = 720
) -> None:
    """Plan: surrounding streets and buildings (grey), streets, plots (thin), open space (green),
    buildings coloured by typology with courts and light wells cut out, podiums grey."""
    from PIL import Image, ImageDraw

    boundary = shape(site["boundary"])
    minx, miny, maxx, maxy = boundary.buffer(40).bounds
    scale = px / max(maxx - minx, maxy - miny)

    def xy(x: float, y: float) -> tuple[float, float]:
        return ((x - minx) * scale, px - (y - miny) * scale)

    bg = (250, 249, 246)
    img = Image.new("RGB", (px, px + 24), bg)
    d = ImageDraw.Draw(img)
    for s in site["context"].get("streets", []):
        d.line(
            [xy(x, y) for x, y in s["geometry"]["coordinates"]],
            fill=(222, 220, 214),
            width=max(1, int(s["width_m"] * scale)),
        )
    for n in site["context"].get("neighbours", []):
        d.polygon([xy(x, y) for x, y in n["footprint"]["coordinates"][0]], fill=(214, 211, 204))
    d.polygon(
        [xy(x, y) for x, y in boundary.exterior.coords], outline=(60, 60, 60), fill=(238, 236, 229)
    )
    for o in variant["open_spaces"]:
        fill = (170, 200, 228) if o["kind"] == "water" else (200, 222, 190)
        d.polygon([xy(x, y) for x, y in o["geometry"]["coordinates"][0]], fill=fill)
    for e in variant["network"]["edges"]:
        d.line(
            [xy(x, y) for x, y in e["geometry"]["coordinates"]],
            # pedestrian streets (and superblock interiors, RFC-0020) in a warm tint
            fill=(240, 228, 196) if e.get("class") == "pedestrian" else (255, 255, 255),
            width=max(2, int(e["row_width_m"] * scale)),
        )
    for p in variant["parcels"]:
        d.polygon([xy(x, y) for x, y in p["geometry"]["coordinates"][0]], outline=(212, 208, 198))
    order = sorted(variant["buildings"], key=lambda b: b.get("structure") != "podium")
    for b in order:
        rings = b["footprint"]["coordinates"]
        fill = (
            (175, 175, 175)
            if b.get("structure") == "podium"
            else COLOURS.get(b.get("typology"), COLOURS[None])
        )
        d.polygon([xy(x, y) for x, y in rings[0]], fill=fill, outline=(70, 60, 50))
        for h in rings[1:]:
            d.polygon([xy(x, y) for x, y in h], fill=(238, 236, 229), outline=(70, 60, 50))
    for o in variant["open_spaces"]:  # courts inside courtyard blocks (W2b) stay green
        if o["id"].startswith("os-court-"):
            ring = o["geometry"]["coordinates"][0]
            d.polygon([xy(x, y) for x, y in ring], fill=(200, 222, 190), outline=(70, 60, 50))
    d.text((6, px + 6), title, fill=(30, 30, 30))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, optimize=True)


#: (site/brief) runs drawn by default: the Mumbai demo with every brief, one hot-humid site
IMAGE_RUNS = (
    "mumbai-demo/demo",
    "mumbai-demo/medieval-organic",
    "mumbai-demo/towers-park",
    "mumbai-demo/courtyard-lowrise",
    "jakarta-centre/demo",
    "jakarta-centre/medieval-organic",
)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run the typology-massing benchmark.")
    ap.add_argument("--seeds", default=",".join(map(str, DEFAULT_SEEDS)))
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--label", default="latest")
    ap.add_argument("--images", type=Path, default=None, help="write before/after PNGs here")
    a = ap.parse_args(argv)
    seeds = [int(s) for s in a.seeds.split(",")]
    intent = json.loads(INTENT.read_text(encoding="utf-8"))
    runs = run(load_sites(), intent, seeds)
    report = {
        "suite": "typology-massing",
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "kernel": KERNEL_VERSION,
        "seeds": seeds,
        "runs": {k: {x: y for x, y in r.items() if not x.startswith("_")} for k, r in runs.items()},
    }
    if a.images is not None:
        seed = seeds[0]
        for key in IMAGE_RUNS:
            r = runs.get(key)
            if r is None:
                continue
            for tag in ("before", "after"):
                v = r["_variants"][tag][seed]
                s = measure(v)
                render(
                    r["_site"],
                    v,
                    a.images / f"{key.replace('/', '--')}-{tag}.png",
                    f"{key} | {tag} | seed {seed} | FSI {s['fsi']:.2f} | cover {s['coverage']:.2f}"
                    f" | gap/H ok {s['gh_ok']:.2f} | breath {s['breathability']:.2f}"
                    f" | {'pass' if s['passed'] else 'VIOLATIONS'}",
                )
    for key, r in runs.items():
        b, f_ = r["summary"]["before"], r["summary"]["after"]
        print(
            f"{key}: FSI {b['fsi']:.2f}->{f_['fsi']:.2f} | cover {b['coverage']:.2f}->"
            f"{f_['coverage']:.2f} | gap/H ok {b['gh_ok']:.2f}->{f_['gh_ok']:.2f} | breath "
            f"{b['breathability']:.2f}->{f_['breathability']:.2f} | too close "
            f"{b['too_close']:.0f}->{f_['too_close']:.0f} | pass {b['pass_rate']:.0%}->"
            f"{f_['pass_rate']:.0%} | {_mix_text(f_['mix'])}"
        )
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / f"typology-massing-{a.label}.json").write_text(
        json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    (a.out / f"typology-massing-{a.label}.md").write_text(
        to_markdown(report), encoding="utf-8", newline="\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
