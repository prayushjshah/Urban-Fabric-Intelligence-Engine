"""RFC-0018: the density hierarchy and Explore vs Comply on the Mumbai demo site, in process.

    uv run python -m benchmarks.runner.density_modes [--seed 1] [--modes explore,comply]
        [--images docs/research/density-hierarchy] [--out density-modes.json]

The live journey without the services, as ``w2a_briefs``: the Mumbai demo site gets its DCPR
limits and the zone the site service derives from the land use mapped around it (a read-only COPY
of the Data Hub, ``--db``); the rule reader reads the brief; the intent is built from the analysed
library in ``LIBRARY_DIR`` in the given mode, then limits and code conflicts are applied as the
intent service does; the kernel generates one variant per mode. For each brief and mode the table
gives the FSI target with the tier that set it and its provenance chain, the FSI achieved, the
building heights, the typology mix, and against DCPR: the baseline deltas (Explore) or the
violations (Comply).
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchmarks.runner.w2a_briefs import BRIEFS as DEMO_BRIEFS
from benchmarks.runner.w2a_briefs import DB, SITES, constrain, data_zone

BRIEFS: dict[str, str] = {
    **DEMO_BRIEFS,
    "cozy": "cozy walkable neighbourhood",
    "luxurious": "luxurious and expensive, feels one of a kind",
    "new-york": "like New York",
    "5000-people": "housing for 5,000 people",
    "fsi-3.5": "FSI 3.5 mixed-use",
}


def intent_for(text: str, site: dict[str, Any], mode: str) -> dict[str, Any]:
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
        project_id=fid("project:density-modes"),
        brief_id=fid(f"brief:{text}"),
        site_context_id=site["id"],
        model_id="rules:brief-reader-v1",
        mode=mode,
    )
    apply_limits(intent, collect_limits(site, None, fid("user:density-modes")))
    add_code_conflicts(intent, site)
    return intent


def chain_text(intent: dict[str, Any]) -> str:
    basis = intent["massing"].get("fsi_basis") or {}
    parts = []
    for step in basis.get("chain", []):
        v = step.get("value")
        val = (
            f" {v:g}{(' ' + step['unit']) if step.get('unit') and step['unit'] != 'ratio' else ''}"
            if isinstance(v, int | float)
            else ""
        )
        parts.append(f"{step['tier']}:{step['key']}={step['status']}{val}")
    return " > ".join(parts)


def measure(intent: dict[str, Any], v: dict[str, Any], site: dict[str, Any]) -> dict[str, Any]:
    from pingala_codepacks.baseline import baseline_fsi

    m, cr = v["metrics"], v["constraint_report"]
    code = baseline_fsi(site)
    allowed = float(code["value"]) if code else None
    blds = [b for b in v["buildings"] if b.get("structure") != "podium"]
    heights = [float(b["height_m"]) for b in blds] or [0.0]
    types = Counter(b.get("typology", "?") for b in blds)
    base = cr.get("baseline") or {}
    fsi_item = next((i for i in base.get("items", []) if i.get("kind") == "fsi_max"), None)
    return {
        "mode": v.get("mode", "comply"),
        "fsi_target": intent["massing"]["fsi_target"]["value"],
        "fsi_tier": (intent["massing"].get("fsi_basis") or {}).get("tier"),
        "chain": chain_text(intent),
        "fsi_note": intent["massing"]["fsi_target"]["provenance"].get("note", ""),
        "fsi_achieved": m["fsi_achieved"],
        "height_min_m": round(min(heights), 1),
        "height_max_m": round(max(heights), 1),
        "floors_max": max((int(b["floors"]) for b in blds), default=0),
        "buildings": len(blds),
        "types": dict(types.most_common()),
        "passed": cr["passed"],
        "violations": [
            {
                "kind": x.get("kind"),
                "source": x.get("source"),
                "clause": (x.get("code_ref") or {}).get("clause"),
            }
            for x in cr["violations"]
        ],
        "baseline_status": base.get("status"),
        "baseline_items": [
            {
                "kind": i.get("kind"),
                "clause": (i.get("code_ref") or {}).get("clause"),
                "actual": i["actual"],
                "limit": i["limit"],
                "delta_share": i.get("delta_share"),
            }
            for i in base.get("items", [])
        ],
        "baseline_fsi": base.get("fsi_permissible"),
        "baseline_fsi_delta": fsi_item.get("delta_share") if fsi_item else None,
        # the target and the design against the code's FSI (the seam), in both modes
        "code_fsi": allowed,
        "target_vs_code": round(intent["massing"]["fsi_target"]["value"] / allowed - 1, 3)
        if allowed
        else None,
        "achieved_vs_code": round(m["fsi_achieved"] / allowed - 1, 3) if allowed else None,
        "shortfall": ((m.get("block_metrics") or {}).get("fsi_shortfall") or {}).get("text"),
        "height_mean_target_m": intent["massing"]["height_mean"]["value"],
        "height_max_target_m": intent["massing"]["height_max"]["value"],
        "unchecked": sum(int(u.get("rule_count", 1)) for u in cr.get("unchecked", [])),
        "conflicts": [c["message"] for c in intent["conflicts"]],
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--modes", default="explore,comply")
    ap.add_argument("--briefs", default=",".join(BRIEFS))
    ap.add_argument("--db", default=DB)
    ap.add_argument("--images", type=Path)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    os.environ["LLM_PROVIDER"] = "rules"
    from pingala_kernel import KERNEL_VERSION, generate

    from benchmarks.runner.typology_massing import render

    base = json.loads((SITES / "mumbai-demo" / "site.json").read_text("utf-8"))
    zone, basis = data_zone(base, args.db)
    site = constrain(base, "dcpr", {"area_type": "suburbs"}, zone)
    if basis:
        site["code_pack"]["zone_basis"] = basis
    out: dict[str, Any] = {"kernel": KERNEL_VERSION, "zone": zone, "seed": args.seed, "runs": {}}
    print(f"kernel {KERNEL_VERSION}; Mumbai zone {zone}")
    for name in args.briefs.split(","):
        text = BRIEFS[name]
        for mode in args.modes.split(","):
            intent = intent_for(text, site, mode)
            v = generate(intent, site, args.seed)
            row = measure(intent, v, site)
            out["runs"][f"{name}/{mode}"] = {"brief": text, **row}
            print(
                name,
                mode,
                json.dumps(
                    {
                        k: row[k]
                        for k in (
                            "fsi_target",
                            "fsi_tier",
                            "fsi_achieved",
                            "height_min_m",
                            "height_max_m",
                            "passed",
                            "baseline_status",
                            "baseline_fsi_delta",
                        )
                    }
                ),
            )
            if args.images:
                args.images.mkdir(parents=True, exist_ok=True)
                render(
                    site,
                    v,
                    args.images / f"mumbai-demo--{name}-{mode}.png",
                    f"{name} / {mode} (seed {args.seed}): FSI {row['fsi_achieved']} of "
                    f"{row['fsi_target']} ({row['fsi_tier']})",
                    px=560,
                )
    if args.out:
        args.out.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
