"""W2a: the three live-journey briefs on the Mumbai demo site (DCPR) and Jakarta, in process.

    uv run python -m benchmarks.runner.w2a_briefs [--seeds 1,7,42] [--no-zone]
        [--images docs/research/w2a --tag after] [--out w2a-after.json]

The web journey, without the services: the benchmark site (``benchmarks/typology-sites``) gets
its code limits the way the site service applies them (``pingala_site.constraints``); on the
Mumbai demo site the DCPR ``zone`` is derived by the site service's own ``zoning`` module from the
land use mapped around the site in a COPY of the Data Hub (``--db``, opened read-only), unless
``--no-zone`` (what the live journey did before W2a). The brief is read by the rule reader (no
model); the intent is built from the analysed precedent library the live journey reads (set
``LIBRARY_DIR`` to it, e.g. the main checkout's ``data/cache/library``; unset, only the seed
library is used and the numbers differ) and the kernel runs each seed. For the pre-W2a numbers,
run the same script with ``PYTHONPATH`` pointing at the sources of commit 2437ff8 and
``--no-zone`` (``docs/research/w2a/README.md``).
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import statistics
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
SITES = REPO / "benchmarks" / "typology-sites"
DB = "D:/pingala-data/rnd/datahub-ro-copy.db"
BRIEFS = {
    "courtyard": (
        "Low-rise courtyard housing, three floors maximum, narrow shaded lanes, pedestrian only, "
        "markets on every corner"
    ),
    "medieval": "A medieval European city with a modern twist that supports car traffic",
    "towers": (
        "Slender residential towers of 20 to 30 storeys standing in a large central park, with "
        "generous gaps between them."
    ),
}
DCPR_ZONES = (
    "residential",
    "commercial",
    "industrial",
    "sdz",
    "poz",
    "pwfdz",
    "natural_area",
    "green",
    "ndz",
)
LEGACY_UNCHECKED = "could not be checked"


def constrain(site: dict[str, Any], pack: str, inputs: dict[str, Any], zone: str | None) -> dict:
    """The site with the code limits the site service would apply (``POST /constraints``)."""
    from pingala_site import catalogue, constraints
    from pingala_site.context import widest_road_m
    from shapely.geometry import shape

    site = copy.deepcopy(site)
    for key in ("hard_constraints", "code_pack", "buildable_envelope"):
        site.pop(key, None)
    summary = catalogue.require_pack(pack)
    ins, _ = constraints.resolve_inputs(
        explicit=inputs,
        zone=zone,
        area_ha=site["area_ha"],
        widest_road_m=widest_road_m(site["context"]),
        boundary=site["boundary"],
    )
    ev = constraints.run_pack(pack, ins, site["id"])
    merged = constraints.merge(
        [*(ev.hard_constraints if ev else []), *(ev.design_constraints if ev else [])]
    )
    env = constraints.buildable_envelope(shape(site["boundary"]), merged)
    merged = constraints.with_envelope_cap(site["id"], merged, env)
    code_pack: dict[str, Any] = {"id": pack, "version": summary["version"], "inputs": ins}
    if zone:
        code_pack["zone"] = zone
    site.update(hard_constraints=merged, buildable_envelope=env, code_pack=code_pack)
    site["status"] = "constrained"
    return site


def data_zone(site: dict[str, Any], db: str) -> tuple[str | None, dict[str, Any] | None]:
    """The zone the site service derives from the mapped land use (``pingala_site.zoning``)."""
    from pingala_site import zoning
    from pingala_site.localdata import CONTEXT_BAND_M, site_bbox_wgs84
    from shapely.geometry import shape

    from benchmarks.runner.typology_sites import _items

    boundary = shape(site["boundary"])
    layers, _ = _items(
        db, site_bbox_wgs84(boundary.buffer(CONTEXT_BAND_M), site["crs"]), ("land_use",)
    )
    features = [(f, None) for f in layers.get("land_use", [])]
    got = zoning.suggest_zone(
        DCPR_ZONES, zoning.land_use(features, boundary, site["crs"], CONTEXT_BAND_M)
    )
    return (got.zone, got.basis) if got else (None, None)


def intent_for(text: str, site: dict[str, Any]) -> dict[str, Any]:
    from pingala_intent.app import knowledge_store, retrieve
    from pingala_intent.builder import Builder
    from pingala_intent.conflicts import add_code_conflicts, apply_limits, collect_limits
    from pingala_intent.signals import read_brief_rules
    from pingala_schema.factories import fid

    store = knowledge_store()
    signals = read_brief_rules(text)
    intent = Builder(
        retrieve(store, text, signals),
        signals,
        None,
        store=store,
        brief_text=text,
        site_context=site,
    ).build(
        project_id=fid("project:w2a"),
        brief_id=fid(f"brief:{text}"),
        site_context_id=site["id"],
        model_id="rules:brief-reader-v1",
        filled_by_rules=[],
        confidentiality="standard",
    )
    apply_limits(intent, collect_limits(site, None, None))
    add_code_conflicts(intent, site)
    return intent


def measure(v: dict[str, Any]) -> dict[str, Any]:
    m, cr = v["metrics"], v["constraint_report"]
    b = m.get("buildable") or {}
    types = Counter(
        x.get("typology", "?") for x in v["buildings"] if x.get("structure") != "podium"
    )
    built = {x["parcel_id"] for x in v["buildings"]}
    pockets = {s["id"] for s in v["open_spaces"]}
    empty = [p["id"] for p in v["parcels"] if p["id"] not in built]
    legacy = [x for x in cr["violations"] if LEGACY_UNCHECKED in x["message"]]
    unchecked = sum(int(u.get("rule_count", 1)) for u in cr.get("unchecked", []))
    unchecked += sum(int(x["message"].split()[0]) for x in legacy)
    return {
        "types": dict(types.most_common()),
        "n_types": len(types),
        "buildings": sum(types.values()),
        "parcels": len(v["parcels"]),
        "empty": len(empty),
        "empty_silent": sum(1 for p in empty if f"os-pocket-plot-{p}" not in pockets),
        "plots_merged": b.get("plots_merged", 0),
        "broken": len(cr["violations"]) - len(legacy),
        "unchecked": unchecked,
        "shown_as_breaks": len(cr["violations"]),
        "passed": cr["passed"],
        "gh_ok": b.get("gap_to_height_ok_share", 0.0),
        "court": b.get("courtyard_share", 0.0),
        "breath": b.get("breathability", 0.0),
        "spacing_viol": b.get("spacing_violations", 0),
        "fsi": m["fsi_achieved"],
        "adapted": sorted((m.get("block_metrics") or {}).get("typology_adapted") or {}),
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seeds", default="1,7,42")
    ap.add_argument("--db", default=DB)
    ap.add_argument("--no-zone", action="store_true")
    ap.add_argument("--images", type=Path)
    ap.add_argument("--tag", default="after")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    os.environ["LLM_PROVIDER"] = "rules"
    from pingala_kernel import KERNEL_VERSION, generate

    from benchmarks.runner.typology_massing import render

    seeds = [int(s) for s in args.seeds.split(",")]
    base = json.loads((SITES / "mumbai-demo" / "site.json").read_text("utf-8"))
    zone, basis = (None, None) if args.no_zone else data_zone(base, args.db)
    mumbai = constrain(base, "dcpr", {"area_type": "suburbs"}, zone)
    if basis:
        mumbai["code_pack"]["zone_basis"] = basis
    jakarta = json.loads((SITES / "jakarta-centre" / "site.json").read_text("utf-8"))
    out: dict[str, Any] = {"kernel": KERNEL_VERSION, "zone": zone, "zone_basis": basis, "runs": {}}
    print(f"kernel {KERNEL_VERSION}; Mumbai zone {zone} ({(basis or {}).get('shares')})")
    for sname, site in (("mumbai-demo", mumbai), ("jakarta-centre", jakarta)):
        for bname, text in BRIEFS.items():
            intent = intent_for(text, site)
            rows = []
            for seed in seeds:
                v = generate(intent, site, seed)
                rows.append(measure(v))
                if args.images and seed == seeds[0]:
                    mix = ", ".join(f"{k} {n}" for k, n in rows[-1]["types"].items())
                    render(
                        site,
                        v,
                        args.images / f"{sname}--{bname}-{args.tag}.png",
                        f"{sname} / {bname} / {args.tag} (seed {seed}): {mix}",
                        px=560,
                    )
            keys = (
                "n_types",
                "buildings",
                "parcels",
                "empty",
                "empty_silent",
                "plots_merged",
                "broken",
                "unchecked",
                "shown_as_breaks",
                "gh_ok",
                "court",
                "breath",
                "spacing_viol",
                "fsi",
            )
            mean: dict[str, Any] = {
                k: round(statistics.fmean(float(x[k]) for x in rows), 3) for k in keys
            }
            types: Counter[str] = Counter()
            for x in rows:
                types.update(x["types"])
            mean.update(
                types=dict(types.most_common()),
                pass_rate=sum(x["passed"] for x in rows) / len(rows),
                fsi_target=intent["massing"]["fsi_target"]["value"],
                adapted=sorted({a for x in rows for a in x["adapted"]}),
            )
            out["runs"][f"{sname}/{bname}"] = {"mean": mean, "seeds": rows}
            print(sname, bname, json.dumps(mean))
    if args.out:
        args.out.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
