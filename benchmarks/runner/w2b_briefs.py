"""W2b: the three live-journey briefs on the Mumbai demo site (DCPR) and Jakarta, in process.

    uv run python -m benchmarks.runner.w2b_briefs [--seeds 1,7,42] [--tag after]
        [--images docs/research/w2b] [--out w2b-after.json]

The same journey as ``w2a_briefs`` (the site gets its DCPR limits and a data-derived zone from a
read-only COPY of the Data Hub; the rule reader reads the brief; the intent is built from the
analysed library in ``LIBRARY_DIR``), measured for W2b from the variant geometry itself, so the
numbers mean the same for kernels before and after W2b:

- FSI and its target; the floor-area share of each use;
- the public open-space share (squares, parks, pockets; not block courts or water), the court
  share, and the share of the homes' floor area (residential and mixed buildings) within
  :data:`CATCHMENT_M` of a public open space that fronts a street;
- parking on the street / in podiums / underground;
- plots without a building that are not an open space (silent) and bare block land (block area no
  plot or open space covers);
- the typology mix, broken rules and rules not checked.

For the "before" numbers run this script with ``PYTHONPATH`` pointing at the kernel and intent
sources of the W2a commit (``docs/research/w2b/README.md``).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from shapely.geometry import shape
from shapely.ops import unary_union

from benchmarks.runner.w2a_briefs import BRIEFS, DB, SITES, constrain, data_zone, intent_for

#: catchment the table measures against (m): the methods dataset's set-cover median, the same for
#: every kernel so before and after compare
CATCHMENT_M = 300.0
PUBLIC = ("plaza", "square", "pocket", "green")


def measure(v: dict[str, Any], site: dict[str, Any]) -> dict[str, Any]:
    area = shape(site["boundary"]).area
    roads = unary_union(
        [shape(e["geometry"]).buffer(e["row_width_m"] / 2) for e in v["network"]["edges"]]
    )
    public = [
        shape(s["geometry"])
        for s in v["open_spaces"]
        if s["kind"] in PUBLIC and not s["id"].startswith("os-court-")
    ]
    fronting = [g for g in public if g.distance(roads) <= 1.5]
    courts = sum(
        shape(s["geometry"]).area for s in v["open_spaces"] if s["id"].startswith("os-court-")
    )
    floor: Counter[str] = Counter()
    for b in v["buildings"]:
        if b.get("structure") == "podium" or b["use"] == "parking":
            continue
        floor[b["use"]] += shape(b["footprint"]).area * b["floors"]
    total = sum(floor.values()) or 1.0
    union = unary_union(fronting) if fronting else None
    homes = [
        (shape(b["footprint"]), shape(b["footprint"]).area * b["floors"])
        for b in v["buildings"]
        if b["use"] in ("residential", "mixed") and b.get("structure") != "podium"
    ]
    home_total = sum(w for _, w in homes)
    served = (
        sum(w for g, w in homes if union is not None and g.distance(union) <= CATCHMENT_M)
        / home_total
        if home_total
        else None
    )
    built = {b["parcel_id"] for b in v["buildings"]}
    spaces = {s["id"] for s in v["open_spaces"]}
    empty = [p["id"] for p in v["parcels"] if p["id"] not in built]
    blocks = unary_union([shape(b["geometry"]) for b in v["blocks"]])
    covered = unary_union(
        [shape(p["geometry"]) for p in v["parcels"]]
        + [shape(s["geometry"]) for s in v["open_spaces"]]
    )
    bare = blocks.difference(covered.buffer(0.05))
    bare_m2 = sum(g.area for g in getattr(bare, "geoms", [bare]) if g.area >= 40.0)
    cr = v["constraint_report"]
    types = Counter(
        x.get("typology", "?") for x in v["buildings"] if x.get("structure") != "podium"
    )
    return {
        "fsi": v["metrics"]["fsi_achieved"],
        "uses": {k: round(n / total, 3) for k, n in sorted(floor.items())},
        "public": round(sum(g.area for g in public) / area, 3),
        "courts": round(courts / area, 3),
        "served": round(served, 3) if served is not None else None,
        "parking": v["parking"],
        "empty_silent": sum(1 for p in empty if f"os-pocket-plot-{p}" not in spaces),
        "bare_m2": round(bare_m2, 1),
        "types": dict(types.most_common()),
        "broken": len(cr["violations"]),
        "unchecked": sum(int(u.get("rule_count", 1)) for u in cr.get("unchecked", [])),
        "kernel": v["version_stamp"]["kernel"],
    }


def _mean(rows: list[dict[str, Any]], key: str) -> float | None:
    vals = [float(r[key]) for r in rows if r[key] is not None]
    return round(statistics.fmean(vals), 3) if vals else None


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seeds", default="1,7,42")
    ap.add_argument("--db", default=DB)
    ap.add_argument("--images", type=Path)
    ap.add_argument("--tag", default="after")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    os.environ["LLM_PROVIDER"] = "rules"
    from pingala_kernel import KERNEL_VERSION, generate

    from benchmarks.runner.typology_massing import render

    seeds = [int(s) for s in args.seeds.split(",")]
    base = json.loads((SITES / "mumbai-demo" / "site.json").read_text("utf-8"))
    zone, basis = data_zone(base, args.db)
    mumbai = constrain(base, "dcpr", {"area_type": "suburbs"}, zone)
    if basis:
        mumbai["code_pack"]["zone_basis"] = basis
    jakarta = json.loads((SITES / "jakarta-centre" / "site.json").read_text("utf-8"))
    out: dict[str, Any] = {"kernel": KERNEL_VERSION, "catchment_m": CATCHMENT_M, "runs": {}}
    print(f"kernel {KERNEL_VERSION}; Mumbai zone {zone}")
    for sname, site in (("mumbai-demo", mumbai), ("jakarta-centre", jakarta)):
        for bname, text in BRIEFS.items():
            intent = intent_for(text, site)
            rows = []
            for seed in seeds:
                v = generate(intent, site, seed)
                rows.append(measure(v, site))
                if args.images and seed == seeds[0]:
                    fsi = rows[-1]["fsi"]
                    render(
                        site,
                        v,
                        args.images / f"{sname}--{bname}-{args.tag}.png",
                        f"{sname} / {bname} / {args.tag} (seed {seed}): FSI {fsi}",
                        px=560,
                    )
            uses: Counter[str] = Counter()
            types: Counter[str] = Counter()
            parking: Counter[str] = Counter()
            for r in rows:
                uses.update(r["uses"])
                types.update(r["types"])
                parking.update(r["parking"])
            mean = {
                k: _mean(rows, k)
                for k in ("fsi", "public", "courts", "served", "empty_silent", "bare_m2",
                          "broken", "unchecked")
            }
            mean.update(
                uses={k: round(v / len(rows), 3) for k, v in sorted(uses.items())},
                types=dict(types.most_common()),
                parking={k: round(v / len(rows)) for k, v in sorted(parking.items())},
                fsi_target=intent["massing"]["fsi_target"]["value"],
            )
            out["runs"][f"{sname}/{bname}"] = {"mean": mean, "seeds": rows}
            print(sname, bname, json.dumps(mean))
    if args.out:
        args.out.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
