"""Volume conservation, the data-backed height policy and the three previews (kernel 0.8.0).

    uv run python -m benchmarks.runner.volume_height [--seeds 1,7,42] [--tag after]
        [--images docs/research/volume-height] [--out docs/research/volume-height/after.json]

The three live-journey briefs (``w2a_briefs.BRIEFS``: towers, medieval, courtyard) on:

- ``mumbai-demo``: DCPR 2034 (Comply), zone from the mapped land use in a read-only COPY of the
  Data Hub (``--db``), as in W2a/W2b;
- ``amsterdam-canals`` and ``amsterdam-de-pijp`` (``benchmarks/typology-sites``): no code pack,
  canals and parks in ``context.features`` (the height policy's water and park context).

plus ``demo``: the confirmed Mumbai demo intent (``libs/kernel/tests/fixtures``, as in the
typology-massing study; FSI target 2.34), and ``demo-fsi1``: the same intent after a user edit
"FSI 1.0". Every brief's own target is beyond what its height caps allow, so its plots end at
capacity and the three previews nearly coincide; ``demo-fsi1`` is within reach, so they differ. The
rule reader reads each brief (no model); the intent comes from the analysed library in
``LIBRARY_DIR``. Every number is measured from the variant itself:

- FSI and built-up area (BUA) of the design and of each preview, and the goal
  (``min(FSI target, FSI cap) x site area``); heights (floors) per preview;
- spacing-floor violations, recounted per preview with the kernel's own pair check;
- the gap-to-height share (``metrics.buildable.gap_to_height_ok_share``);
- floor area lost to spacing: kernel 0.8.0 reports it (``block_metrics.volume``); for kernel
  0.7.0 (``--tag before`` with ``PYTHONPATH`` on its sources) the runner measures the floor area
  before and after 0.7.0's spacing repair (which removed floors) by wrapping
  ``pingala_kernel.validation.run``.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import os
import statistics
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from shapely.geometry import shape

from benchmarks.runner.w2a_briefs import BRIEFS, DB, SITES, constrain, data_zone, intent_for

SITE_NAMES = ("mumbai-demo", "amsterdam-canals", "amsterdam-de-pijp")
MODES = ("as_designed", "max_height", "max_footprint")
LABELS = {
    "as_designed": "As designed",
    "max_height": "Max height",
    "max_footprint": "Max footprint",
}
FLOOR_M = 3.2
DEMO_INTENT = (
    Path(__file__).resolve().parents[2] / "libs/kernel/tests/fixtures/mumbai_demo_intent.json"
)


def _sites(db: str) -> dict[str, dict[str, Any]]:
    base = json.loads((SITES / "mumbai-demo" / "site.json").read_text("utf-8"))
    zone, basis = data_zone(base, db)
    mumbai = constrain(base, "dcpr", {"area_type": "suburbs"}, zone)
    if basis:
        mumbai["code_pack"]["zone_basis"] = basis
    out = {"mumbai-demo": mumbai}
    for name in SITE_NAMES[1:]:
        out[name] = json.loads((SITES / name / "site.json").read_text("utf-8"))
    return out


def _spacing(buildings: list[dict[str, Any]]) -> int:
    from pingala_kernel import validation

    objs = [
        SimpleNamespace(
            id=b["id"],
            parcel_id=b["parcel_id"],
            footprint=shape(b["footprint"]),
            height=float(b["height_m"]),
        )
        for b in buildings
    ]
    pairs, _ = validation.spacing_pairs(objs)
    return len(pairs)


def _massing(buildings: list[dict[str, Any]], area: float) -> dict[str, Any]:
    fsi_b = [b for b in buildings if b.get("structure") != "podium" and b.get("use") != "parking"]
    bua = sum(shape(b["footprint"]).area * b["floors"] for b in fsi_b)
    floors = [b["floors"] for b in fsi_b]
    return {
        "bua": round(bua, 1),
        "fsi": round(bua / area, 3),
        "floors": [min(floors), max(floors)] if floors else [0, 0],
        "floors_median": statistics.median(floors) if floors else 0,
        "coverage": round(sum(shape(b["footprint"]).area for b in buildings) / area, 3),
        "spacing_violations": _spacing(buildings),
        "buildings": len(fsi_b),
    }


def measure(v: dict[str, Any], site: dict[str, Any], lost: float | None) -> dict[str, Any]:
    area = shape(site["boundary"]).area
    m = v["metrics"]
    bm = m.get("block_metrics") or {}
    b = m.get("buildable") or {}
    out: dict[str, Any] = {
        "kernel": v["version_stamp"]["kernel"],
        "designed": _massing(v["buildings"], area),
        "gh_ok": b.get("gap_to_height_ok_share"),
        "gap_median_m": b.get("gap_median_m"),
        "violations": len(v["constraint_report"]["violations"]),
        "types": dict(
            Counter(
                x.get("typology", "?") for x in v["buildings"] if x.get("structure") != "podium"
            )
        ),
    }
    vol = bm.get("volume")
    if vol:
        out["goal_bua"] = vol["goal_m2"]
        out["shortfall"] = vol["shortfall_m2"]
        out["plot_deviation"] = vol["max_plot_deviation"]
        out["lost_to_spacing"] = vol["lost_to_spacing_m2"]
        out["reshaped"] = vol["reshaped_for_spacing"]
        out["at_cap"] = vol["plots_at_cap"]
    else:
        out["lost_to_spacing"] = lost
    previews = v.get("previews") or {}
    if previews:
        out["previews"] = {}
        for mode in MODES[1:]:
            pb = previews[mode]["buildings"]
            uses = {x["id"]: x["use"] for x in v["buildings"]}
            rows = [{**x, "use": uses.get(x["id"], "residential")} for x in pb]
            out["previews"][mode] = _massing(rows, area)
    hp = bm.get("height_policy")
    if hp:
        out["height_policy"] = {
            "place": hp["place"],
            "gradients": [
                {k: g[k] for k in ("kind", "level", "group", "ratios", "n_places", "applied")}
                for g in hp["gradients"]
            ],
            "envelopes": hp["envelopes"],
        }
        rule = next((r for r in v["rules"] if r["id"] == "R-MAS-HEIGHT-POLICY"), None)
        if rule:
            out["why"] = rule["statement"] + " " + rule["rationale"]
    return out


# ------------------------------------------------------------------------------ images


def _roof(typology: str | None) -> tuple[int, int, int]:
    from benchmarks.runner.typology_massing import COLOURS

    return COLOURS.get(typology, COLOURS[None])


def _shade(c: tuple[int, int, int], k: float) -> tuple[int, int, int]:
    return (int(c[0] * k), int(c[1] * k), int(c[2] * k))


def axon(
    site: dict[str, Any],
    v: dict[str, Any],
    buildings: list[dict[str, Any]],
    size: tuple[int, int],
    title: str,
    z_scale: float = 1.0,
    top_m: float | None = None,
) -> Any:
    """A 3D-ish (isometric) drawing: ground, streets, water and parks, extruded buildings drawn
    far to near with shaded walls."""
    from PIL import Image, ImageDraw

    w, h = size
    img = Image.new("RGB", (w, h), (250, 249, 246))
    d = ImageDraw.Draw(img)
    boundary = shape(site["boundary"])
    cx, cy = boundary.centroid.x, boundary.centroid.y
    minx, miny, maxx, maxy = boundary.bounds
    ext = max(maxx - minx, maxy - miny) * 1.15
    c30, s30 = math.cos(math.radians(30)), math.sin(math.radians(30))
    top = top_m or max((float(b["height_m"]) for b in buildings), default=10.0)
    scale = min(w / (2 * ext * c30), (h - 40) / (ext * s30 * 2 + top * z_scale + 10))

    def p(x: float, y: float, z: float = 0.0) -> tuple[float, float]:
        x, y = x - cx, y - cy
        u = (x - y) * c30
        vv = (x + y) * s30
        return (w / 2 + u * scale, h * 0.62 - (vv + z * z_scale) * scale)

    d.polygon([p(x, y) for x, y in boundary.exterior.coords], fill=(236, 233, 225))
    for f in (site.get("context") or {}).get("features") or []:
        g = shape(f["geometry"]).intersection(boundary.buffer(60))
        fill = {"water": (170, 200, 228), "park": (205, 225, 195)}.get(f["kind"])
        if fill is None:
            continue
        for part in getattr(g, "geoms", [g]):
            if part.geom_type == "Polygon" and not part.is_empty:
                d.polygon([p(x, y) for x, y in part.exterior.coords], fill=fill)
    for o in v["open_spaces"]:
        fill = (170, 200, 228) if o["kind"] == "water" else (205, 225, 195)
        d.polygon([p(x, y) for x, y in o["geometry"]["coordinates"][0]], fill=fill)
    for e in v["network"]["edges"]:
        d.line(
            [p(x, y) for x, y in e["geometry"]["coordinates"]],
            fill=(255, 255, 255),
            width=max(1, int(e["row_width_m"] * scale * 0.8)),
        )
    typ = {x["id"]: x.get("typology") for x in v["buildings"]}

    def depth(b: dict[str, Any]) -> float:
        c = shape(b["footprint"]).centroid
        return -(c.x - cx + c.y - cy)

    for b in sorted(buildings, key=lambda b: (depth(b), b["id"])):
        rings = b["footprint"]["coordinates"]
        base = float(b.get("base_m", 0.0))
        z1 = float(b["height_m"])
        z0 = base if b.get("structure") != "podium" else 0.0
        if b.get("structure") == "podium":
            z1 = 3.2
        colour = (175, 175, 175) if b.get("structure") == "podium" else _roof(typ.get(b["id"]))
        ring = rings[0]
        walls = []
        for (x0, y0), (x1, y1) in itertools.pairwise(ring):
            nx, ny = y1 - y0, -(x1 - x0)  # outward normal for a counter-clockwise ring
            if -nx - ny <= 0:
                continue
            k = 0.62 if abs(nx) > abs(ny) else 0.78
            walls.append(
                (
                    -(x0 + x1 + y0 + y1),
                    [p(x0, y0, z0), p(x1, y1, z0), p(x1, y1, z1), p(x0, y0, z1)],
                    k,
                )
            )
        for _, quad, k in sorted(walls, key=lambda t: t[0]):
            d.polygon(quad, fill=_shade(colour, k), outline=_shade(colour, 0.5))
        d.polygon([p(x, y, z1) for x, y in ring], fill=colour, outline=_shade(colour, 0.55))
        for hole in rings[1:]:
            d.polygon(
                [p(x, y, z1) for x, y in hole], fill=(205, 225, 195), outline=_shade(colour, 0.55)
            )
    d.text((8, h - 34), title, fill=(30, 30, 30))
    return img


def plan_heights(site: dict[str, Any], v: dict[str, Any], size: int, title: str) -> Any:
    """Plan with buildings shaded by floors (light = low, dark = tall), water and parks."""
    from PIL import Image, ImageDraw

    boundary = shape(site["boundary"])
    minx, miny, maxx, maxy = boundary.buffer(60).bounds
    scale = size / max(maxx - minx, maxy - miny)

    def xy(x: float, y: float) -> tuple[float, float]:
        return ((x - minx) * scale, size - (y - miny) * scale)

    img = Image.new("RGB", (size, size + 40), (250, 249, 246))
    d = ImageDraw.Draw(img)
    for f in (site.get("context") or {}).get("features") or []:
        g = shape(f["geometry"])
        fill = {"water": (170, 200, 228), "park": (205, 225, 195)}.get(f["kind"])
        for part in getattr(g, "geoms", [g]):
            if fill and part.geom_type == "Polygon":
                d.polygon([xy(x, y) for x, y in part.exterior.coords], fill=fill)
    for n in (site.get("context") or {}).get("neighbours", []):
        d.polygon([xy(x, y) for x, y in n["footprint"]["coordinates"][0]], fill=(222, 219, 212))
    d.polygon(
        [xy(x, y) for x, y in boundary.exterior.coords], outline=(60, 60, 60), fill=(238, 236, 229)
    )
    for o in v["open_spaces"]:
        fill = (170, 200, 228) if o["kind"] == "water" else (205, 225, 195)
        d.polygon([xy(x, y) for x, y in o["geometry"]["coordinates"][0]], fill=fill)
    for e in v["network"]["edges"]:
        d.line(
            [xy(x, y) for x, y in e["geometry"]["coordinates"]],
            fill=(255, 255, 255),
            width=max(2, int(e["row_width_m"] * scale)),
        )
    fl = [b["floors"] for b in v["buildings"] if b.get("structure") != "podium"]
    lo, hi = (min(fl), max(fl)) if fl else (1, 1)
    for b in sorted(v["buildings"], key=lambda b: b.get("structure") != "podium"):
        t = 0.0 if hi == lo else (b["floors"] - lo) / (hi - lo)
        fill = (int(236 - 150 * t), int(200 - 140 * t), int(150 - 90 * t))
        if b.get("structure") == "podium":
            fill = (190, 190, 190)
        rings = b["footprint"]["coordinates"]
        d.polygon([xy(x, y) for x, y in rings[0]], fill=fill, outline=(70, 60, 50))
        for hole in rings[1:]:
            d.polygon([xy(x, y) for x, y in hole], fill=(205, 225, 195), outline=(70, 60, 50))
    d.text((8, size + 4), title, fill=(30, 30, 30))
    d.text(
        (8, size + 20),
        f"shade: {lo} (light) to {hi} floors (dark); blue water, green parks",
        fill=(90, 90, 90),
    )
    return img


def sheet(site: dict[str, Any], v: dict[str, Any], path: Path, title: str) -> None:
    """Plan (heights) + the three previews as 3D-ish panels, one PNG."""
    from PIL import Image

    area = shape(site["boundary"]).area
    panel = (520, 420)
    plan = plan_heights(site, v, 420, "Plan, as designed")
    shots = []
    previews = v.get("previews") or {}
    heights = [float(b["height_m"]) for b in v["buildings"]]
    for k in MODES[1:]:
        heights += [float(b["height_m"]) for b in (previews.get(k) or {}).get("buildings", [])]
    top = max(heights, default=10.0)
    for mode in MODES:
        if mode == "as_designed":
            bs = v["buildings"]
        elif mode in previews:
            bs = previews[mode]["buildings"]
        else:
            continue
        mm = _massing([{**b, "use": "residential"} for b in bs], area)
        cap = (
            f"{LABELS[mode]}: FSI {mm['fsi']:.2f}, BUA {mm['bua']:,.0f} m2, "
            f"{mm['floors'][0]}-{mm['floors'][1]} floors, coverage {mm['coverage']:.0%}"
        )
        shots.append(axon(site, v, bs, panel, cap, top_m=top))
    w = plan.width + sum(s.width for s in shots)
    h = max(plan.height, panel[1]) + 26
    out = Image.new("RGB", (w, h), (250, 249, 246))
    out.paste(plan, (0, 26))
    x = plan.width
    for s in shots:
        out.paste(s, (x, 26))
        x += s.width
    from PIL import ImageDraw

    ImageDraw.Draw(out).text((8, 6), title, fill=(20, 20, 20))
    path.parent.mkdir(parents=True, exist_ok=True)
    out.save(path, optimize=True)


# ------------------------------------------------------------------------------ main


def _instrument() -> dict[str, float]:
    """Kernel 0.7.0: floor area removed by its spacing repair (``validation.run``)."""
    from pingala_kernel import validation

    box: dict[str, float] = {"lost": 0.0}
    if getattr(validation, "_vh_wrapped", False):
        return box
    orig = validation.run

    def run(ctx: Any, *args: Any, **kwargs: Any) -> Any:
        def gross() -> float:
            return sum(b.gross_area for b in ctx.state["buildings"] if b.counts_in_fsi)

        before = gross()
        out = orig(ctx, *args, **kwargs)
        box["lost"] = max(0.0, before - gross())
        return out

    validation.run = run  # type: ignore[assignment]
    validation._vh_wrapped = True  # type: ignore[attr-defined]
    _instrument.box = box  # type: ignore[attr-defined]
    return box


def _mean(rows: list[dict[str, Any]], get: Any) -> float:
    vals = [float(get(r)) for r in rows if get(r) is not None]
    return statistics.fmean(vals) if vals else 0.0


def _rng(rows: list[dict[str, Any]], key: str) -> str:
    lo = min(r[key]["floors"][0] for r in rows)
    hi = max(r[key]["floors"][1] for r in rows)
    return f"{lo}-{hi}"


def table(before: dict[str, Any], after: dict[str, Any]) -> str:
    """The README table: means over the seeds (floors: the range over the seeds)."""
    head = (
        "| Site / brief | FSI target | 0.7.0 FSI | 0.7.0 lost to spacing m2 | 0.8.0 FSI | "
        "BUA as designed / max height / max footprint m2 | floors (des. / max H / max FP) | "
        "spacing violations | gap/H ok 0.7.0 -> 0.8.0 | shortfall m2 (caps) | max plot dev. |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|\n"
    )
    out = head
    for key, rows in after["runs"].items():
        old = before["runs"].get(key, [])
        pv = [r["previews"] for r in rows]
        caps: Counter[str] = Counter()
        for r in rows:
            caps.update(r.get("at_cap") or {})
        cap_txt = ", ".join(f"{k.replace('_', ' ')} {n}" for k, n in caps.most_common(2))
        viol = sum(
            r["designed"]["spacing_violations"]
            + sum(p["spacing_violations"] for p in r["previews"].values())
            for r in rows
        )
        out += (
            f"| {key} | {rows[0]['fsi_target']:.2f} | "
            f"{_mean(old, lambda r: r['designed']['fsi']):.2f} | "
            f"{_mean(old, lambda r: r['lost_to_spacing']):,.0f} | "
            f"{_mean(rows, lambda r: r['designed']['fsi']):.2f} | "
            f"{_mean(rows, lambda r: r['designed']['bua']):,.0f} / "
            f"{statistics.fmean(p['max_height']['bua'] for p in pv):,.0f} / "
            f"{statistics.fmean(p['max_footprint']['bua'] for p in pv):,.0f} | "
            f"{_rng(rows, 'designed')} / "
            f"{min(p['max_height']['floors'][0] for p in pv)}-"
            f"{max(p['max_height']['floors'][1] for p in pv)} / "
            f"{min(p['max_footprint']['floors'][0] for p in pv)}-"
            f"{max(p['max_footprint']['floors'][1] for p in pv)} | {viol} | "
            f"{_mean(old, lambda r: r['gh_ok']):.2f} -> {_mean(rows, lambda r: r['gh_ok']):.2f} | "
            f"{_mean(rows, lambda r: r.get('shortfall')):,.0f} ({cap_txt or 'none'}) | "
            f"{max(r.get('plot_deviation') or 0 for r in rows):.3f} |\n"
        )
    return out


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seeds", default="1,7,42")
    ap.add_argument("--db", default=DB)
    ap.add_argument("--images", type=Path)
    ap.add_argument("--tag", default="after")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--sites", default=",".join(SITE_NAMES))
    ap.add_argument("--briefs", default=",".join(["demo", "demo-fsi1", *BRIEFS]))
    ap.add_argument(
        "--table",
        nargs=2,
        type=Path,
        metavar=("BEFORE", "AFTER"),
        help="print the README table from two result files and exit",
    )
    args = ap.parse_args(argv)
    if args.table:
        before, after = (json.loads(x.read_text("utf-8")) for x in args.table)
        print(table(before, after))
        return 0
    os.environ["LLM_PROVIDER"] = "rules"
    from pingala_kernel import KERNEL_VERSION, generate

    box = _instrument() if KERNEL_VERSION < "0.8.0" else None
    seeds = [int(s) for s in args.seeds.split(",")]
    sites = _sites(args.db)
    out: dict[str, Any] = {"kernel": KERNEL_VERSION, "tag": args.tag, "runs": {}}
    print(f"kernel {KERNEL_VERSION}")
    for sname in args.sites.split(","):
        site = sites[sname]
        for bname in args.briefs.split(","):
            if bname.startswith("demo"):
                intent = json.loads(DEMO_INTENT.read_text("utf-8"))
                if bname == "demo-fsi1":  # a user edit: "FSI 1.0"
                    intent["massing"]["fsi_target"] = {
                        "value": 1.0,
                        "unit": "ratio",
                        "provenance": {
                            "source": "user",
                            "user_ref": {"user_id": "01J00000000000000000000000"},
                        },
                    }
            else:
                intent = intent_for(BRIEFS[bname], site)
            fsi_goal = float(intent["massing"]["fsi_target"]["value"])
            rows = []
            for seed in seeds:
                if box is not None:
                    box["lost"] = 0.0
                v = generate(intent, site, seed)
                rows.append(measure(v, site, box["lost"] if box is not None else None))
                rows[-1]["seed"] = seed
                rows[-1]["fsi_target"] = fsi_goal
                if args.images and seed == seeds[0]:
                    if v.get("previews"):
                        sheet(
                            site,
                            v,
                            args.images / f"{sname}--{bname}.png",
                            f"{sname} / {bname} (seed {seed}, kernel {KERNEL_VERSION})",
                        )
                    else:
                        img = axon(
                            site,
                            v,
                            v["buildings"],
                            (620, 480),
                            f"{sname} / {bname}, kernel {KERNEL_VERSION} (seed {seed})",
                        )
                        args.images.mkdir(parents=True, exist_ok=True)
                        img.save(args.images / f"{sname}--{bname}-{args.tag}.png", optimize=True)
            out["runs"][f"{sname}/{bname}"] = rows
            r = rows[0]
            d = r["designed"]
            line = (
                f"{sname}/{bname}: FSI {d['fsi']:.2f} (target {fsi_goal}) BUA {d['bua']:,.0f} "
                f"floors {d['floors']} spacing {d['spacing_violations']} lost "
                f"{r['lost_to_spacing']}"
            )
            for mode, pm in (r.get("previews") or {}).items():
                line += (
                    f" | {mode}: BUA {pm['bua']:,.0f} floors {pm['floors']} "
                    f"spacing {pm['spacing_violations']}"
                )
            print(line)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
