"""Context-continuity benchmark (RFC-0012): does the design continue the surrounding streets?

    uv run python -m benchmarks.runner.context_continuity [--seeds 1,7,42] [--label latest]
        [--images docs/research/context-connection]   # images need Pillow (uv run --with pillow)

For each site in ``benchmarks/context-sites`` (built by ``context_sites.py`` from a copy of the Data
Hub) and seed, the kernel runs twice with the same intent: **before** = the site without
``context.streets`` (kernel 0.4.0 behaviour: a rotated grid that knows only access points), and
**after** = with them (methodology v1 step 1). Both networks are scored on the same stubs with
``street_continuity`` (vector form of the RFC-0010 spike metric), next to FSI, compliance, blocks
and walkability, so the gain in context fit is weighed against what it costs.
"""

from __future__ import annotations

import argparse
import copy
import json
import statistics
import sys
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pingala_kernel import KERNEL_VERSION, generate
from pingala_kernel.core import make_ctx
from pingala_kernel.stages import context_net
from shapely.geometry import shape

REPO = Path(__file__).resolve().parents[2]
SITES = REPO / "benchmarks" / "context-sites"
INTENT = REPO / "libs" / "kernel" / "tests" / "fixtures" / "mumbai_demo_intent.json"
OUT = REPO / "benchmarks" / "reports"
DEFAULT_SEEDS = (1, 7, 42)


def load_sites(root: Path = SITES) -> dict[str, dict[str, Any]]:
    return {
        p.name: json.loads((p / "site.json").read_text(encoding="utf-8"))
        for p in sorted(root.iterdir())
        if (p / "site.json").exists()
    }


def without_context(site: dict[str, Any]) -> dict[str, Any]:
    bare = copy.deepcopy(site)
    bare["context"].pop("streets", None)
    bare["context"].pop("features", None)
    return bare


def measure(variant: dict[str, Any], stubs: Sequence[context_net.Stub]) -> dict[str, Any]:
    edges = [shape(e["geometry"]) for e in variant["network"]["edges"]]
    c = context_net.street_continuity(stubs, edges)
    bm = variant["metrics"]["block_metrics"]
    return {
        "street_continuity": c["continuity"],
        "stubs": c["stubs"],
        "continued": c["continued"],
        "fsi": variant["metrics"]["fsi_achieved"],
        "passed": variant["constraint_report"]["passed"],
        "violations": len(variant["constraint_report"]["violations"]),
        "blocks": bm["blocks"],
        "mean_block_area_m2": bm["mean_block_area_m2"],
        "intersections_per_km2": bm["intersections_per_km2"],
        "walkability": variant["scores"]["walkability"],
        "edges": len(variant["network"]["edges"]),
        "context_edges": sum(
            "R-NET-CONTEXT" in e["rule_refs"] for e in variant["network"]["edges"]
        ),
    }


def run_site(site: dict[str, Any], intent: dict[str, Any], seeds: Sequence[int]) -> dict[str, Any]:
    ctx = make_ctx(intent, site, seeds[0])
    stubs = context_net.context_stubs(ctx.boundary, site)
    rows: dict[str, list[dict[str, Any]]] = {"before": [], "after": []}
    variants: dict[str, dict[int, dict[str, Any]]] = {"before": {}, "after": {}}
    for seed in seeds:
        for tag, s in (("before", without_context(site)), ("after", site)):
            t = time.perf_counter()
            v = generate(intent, s, seed=seed)
            row = measure(v, stubs)
            row["seconds"] = round(time.perf_counter() - t, 2)
            row["seed"] = seed
            rows[tag].append(row)
            variants[tag][seed] = v
    return {
        "stubs": len(stubs),
        "context_streets": len(site["context"].get("streets", [])),
        "rows": rows,
        "summary": {tag: _summary(r) for tag, r in rows.items()},
        "_variants": variants,
        "_stubs": stubs,
    }


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def mean(k: str) -> float:
        return round(statistics.fmean(float(r[k]) for r in rows), 3)

    return {
        "street_continuity": mean("street_continuity"),
        "street_continuity_min": min(r["street_continuity"] for r in rows),
        "fsi": mean("fsi"),
        "pass_rate": round(sum(r["passed"] for r in rows) / len(rows), 3),
        "blocks": mean("blocks"),
        "mean_block_area_m2": mean("mean_block_area_m2"),
        "walkability": mean("walkability"),
        "seconds": mean("seconds"),
    }


def to_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Context-continuity benchmark (RFC-0012)",
        "",
        f"- Generated: {report['generated_at']} | kernel {report['kernel']} | seeds "
        f"{', '.join(map(str, report['seeds']))}",
        "- Before = same site without `context.streets` (rotated grid + access points only); "
        "after = context-connected network (methodology v1 step 1).",
        "- `street_continuity` = share of context street ends at the boundary that a street of "
        "the design continues (vector form of the RFC-0010 spike metric).",
        "",
        "| Site | Stubs | | Continuity (mean / min) | FSI | DCPR/limits pass | Blocks | "
        "Mean block m² | Walkability | s/variant |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, r in report["sites"].items():
        for tag in ("before", "after"):
            s = r["summary"][tag]
            lines.append(
                f"| {name if tag == 'before' else ''} | {r['stubs'] if tag == 'before' else ''} | "
                f"{tag} | {s['street_continuity']:.2f} / {s['street_continuity_min']:.2f} | "
                f"{s['fsi']:.2f} | {s['pass_rate']:.0%} | {s['blocks']:.0f} | "
                f"{s['mean_block_area_m2']:.0f} | {s['walkability']:.2f} | {s['seconds']:.1f} |"
            )
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------ images


def render(
    site: dict[str, Any],
    variant: dict[str, Any],
    stubs: Sequence[context_net.Stub],
    path: Path,
    title: str,
    px: int = 560,
) -> None:
    """Small plan: context streets (grey), site (outline), design streets (dark; continuations
    orange), stub gates (green = continued, red = not)."""
    from PIL import Image, ImageDraw

    boundary = shape(site["boundary"])
    minx, miny, maxx, maxy = boundary.buffer(160).bounds
    scale = px / max(maxx - minx, maxy - miny)

    def xy(x: float, y: float) -> tuple[float, float]:
        return ((x - minx) * scale, px - (y - miny) * scale)

    img = Image.new("RGB", (px, px + 22), (250, 249, 246))
    d = ImageDraw.Draw(img)
    for s in site["context"].get("streets", []):
        pts = [xy(x, y) for x, y in s["geometry"]["coordinates"]]
        d.line(pts, fill=(190, 188, 182), width=max(1, int(s["width_m"] * scale)))
    d.polygon(
        [xy(x, y) for x, y in boundary.exterior.coords], outline=(60, 60, 60), fill=(238, 236, 229)
    )
    for b in variant["buildings"]:
        ring = b["footprint"]["coordinates"][0]
        d.polygon([xy(x, y) for x, y in ring], fill=(214, 206, 190))
    for e in variant["network"]["edges"]:
        pts = [xy(x, y) for x, y in e["geometry"]["coordinates"]]
        ctx_edge = "R-NET-CONTEXT" in e["rule_refs"]
        colour = (222, 110, 30) if ctx_edge else (70, 70, 80)
        d.line(pts, fill=colour, width=max(2, int(e["row_width_m"] * scale * 0.8)))
    edges = [shape(e["geometry"]) for e in variant["network"]["edges"]]
    for s in stubs:
        ok = context_net.street_continuity([s], edges)["continued"] == 1
        x, y = xy(s.gate.x, s.gate.y)
        d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(40, 150, 70) if ok else (200, 40, 40))
    d.text((6, px + 5), title, fill=(30, 30, 30))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, optimize=True)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run the context-continuity benchmark.")
    ap.add_argument("--seeds", default=",".join(map(str, DEFAULT_SEEDS)))
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--label", default="latest")
    ap.add_argument("--images", type=Path, default=None, help="write before/after PNGs here")
    a = ap.parse_args(argv)
    seeds = [int(s) for s in a.seeds.split(",")]
    intent = json.loads(INTENT.read_text(encoding="utf-8"))
    sites = load_sites()
    report: dict[str, Any] = {
        "suite": "context-continuity",
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "kernel": KERNEL_VERSION,
        "seeds": seeds,
        "sites": {},
    }
    for name, site in sites.items():
        r = run_site(site, intent, seeds)
        if a.images is not None:
            seed = seeds[0]
            for tag in ("before", "after"):
                v = r["_variants"][tag][seed]
                cont = measure(v, r["_stubs"])
                render(
                    site,
                    v,
                    r["_stubs"],
                    a.images / f"{name}-{tag}.png",
                    f"{name} | {tag} | seed {seed} | continuity {cont['street_continuity']:.2f} "
                    f"({cont['continued']}/{cont['stubs']}) | FSI {cont['fsi']:.2f}",
                )
        report["sites"][name] = {k: v for k, v in r.items() if not k.startswith("_")}
        s = r["summary"]
        print(
            f"{name}: stubs {r['stubs']} | continuity {s['before']['street_continuity']:.2f} -> "
            f"{s['after']['street_continuity']:.2f} | FSI {s['before']['fsi']:.2f} -> "
            f"{s['after']['fsi']:.2f} | pass {s['before']['pass_rate']:.0%} -> "
            f"{s['after']['pass_rate']:.0%}"
        )
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / f"context-continuity-{a.label}.json").write_text(
        json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    (a.out / f"context-continuity-{a.label}.md").write_text(
        to_markdown(report), encoding="utf-8", newline="\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
