"""W3: old vs data-driven option ranking on the three demo briefs (Mumbai demo site, DCPR).

    LIBRARY_DIR=<main checkout>/data/cache/library \\
        uv run python -m benchmarks.runner.w3_ranking [--n 8] [--seed 1] [--out w3.json]

The same journey as ``w2a_briefs`` (DCPR limits and a data-derived zone from a read-only COPY of
the Data Hub, the rule reader, the intent from the analysed library). For each brief the options
study (``Optimiser``, NSGA-II, ``n`` options, one improvement round) runs twice:

- **old**: the pre-W3 ranking (hand-set weights; forced by ``PINGALA_RANKING_REFERENCE=0``);
- **new**: the W3 ranking (objectives positioned among comparable real places, brief weights).

Every option of both studies is scored both ways, and judged by judge v2's brief fidelity on the
measured form (``pingala_rnd.judge``: the ground-truth asks below, written from the brief text the
way ``pingala_rnd.briefs`` writes them, with the surfacing rule of the asked-vs-delivered report).
"""

from __future__ import annotations

import argparse
import copy
import json
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchmarks.runner.w2a_briefs import BRIEFS, DB, SITES, constrain, data_zone, intent_for

#: What each demo brief asked (ground truth for the judge), from its text.
ASKS: dict[str, dict[str, Any]] = {
    # "Low-rise courtyard housing, three floors maximum, narrow shaded lanes, pedestrian only,
    # markets on every corner"
    "courtyard": {
        "typology": "courtyard",
        "height": {"kind": "storeys", "value": 3},
        "cars": "none",
        "fine_grain": True,
    },
    # "A medieval European city with a modern twist that supports car traffic"
    "medieval": {"typology": "medieval_organic", "cars": "full"},
    # "Slender residential towers of 20 to 30 storeys standing in a large central park, with
    # generous gaps between them."
    "towers": {
        "typology": "towers",
        "height": {"kind": "storeys", "value": 30, "min": 20},
        "open_space": {"kind": "central_park"},
        "uses_shares": {"residential": 1.0},
    },
}


def judge_fidelity(
    brief: str, intent: dict[str, Any], variant: dict[str, Any], site: dict[str, Any], ref: Any
) -> dict[str, Any]:
    from pingala_generator.scoring.form import measure_form
    from pingala_intent.gap import brief_gap
    from pingala_rnd import judge as J

    form = measure_form(variant)
    per_ask, _records = J.score_asks_v2(J.judge_asks(ASKS[brief], intent), form, ref)
    fid, status, silent = J.fidelity(per_ask, brief_gap(intent, variant, site), J.GAP_TOPIC_V2)
    return {
        "fidelity": round(fid, 3),
        "asks": {k: round(v, 3) for k, v in per_ask.items()},
        "status": status,
        "silent": silent,
        "form": {
            k: round(form[k], 3)
            for k in (
                "fsi",
                "orientation_entropy",
                "block_area_m2",
                "floors_max",
                "tower_share",
                "court_blocks",
                "pedestrian_share",
                "open_share",
            )
        },
    }


def study(
    intent: dict[str, Any], site: dict[str, Any], n: int, seed: int, data: bool
) -> tuple[list[Any], dict[str, dict[str, Any]]]:
    from pingala_generator.optimiser import Optimiser

    os.environ["PINGALA_RANKING_REFERENCE"] = "1" if data else "0"
    try:
        return Optimiser(intent, site, n, seed).run()
    finally:
        os.environ["PINGALA_RANKING_REFERENCE"] = "1"


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--db", default=DB)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    os.environ["LLM_PROVIDER"] = "rules"
    from pingala_generator.scoring import score_option
    from pingala_generator.scoring.reference import reference_for

    base = json.loads((SITES / "mumbai-demo" / "site.json").read_text("utf-8"))
    zone, basis = data_zone(base, args.db)
    site = constrain(base, "dcpr", {"area_type": "suburbs"}, zone)
    if basis:
        site["code_pack"]["zone_basis"] = basis
    ref = reference_for(site)
    if ref is None:
        raise SystemExit("no analysed library: set LIBRARY_DIR")
    out: dict[str, Any] = {
        "reference": ref.describe(),
        "n": args.n,
        "seed": args.seed,
        "briefs": {},
    }
    for brief, text in BRIEFS.items():
        intent = intent_for(text, site)
        runs: dict[str, Any] = {}
        for mode in ("old", "new"):
            ranked, variants = study(intent, site, args.n, args.seed, mode == "new")
            rows = []
            for rank, c in enumerate(ranked):
                v = variants[c.variant_id]
                old = score_option(copy.deepcopy(v), intent, site, reference=None)
                new = score_option(copy.deepcopy(v), intent, site, reference=ref)
                rows.append(
                    {
                        "rank": rank + 1,
                        "label": (v.get("option") or {}).get("label"),
                        "genome": c.genome,
                        "passed": v["constraint_report"]["passed"],
                        "old_overall": old["scores"]["overall"],
                        "new_overall": new["scores"]["overall"],
                        "new_scores": new["ranking"]["scores"],
                        "weights": {k: w["weight"] for k, w in new["ranking"]["weights"].items()},
                        "judge": judge_fidelity(brief, intent, v, site, ref),
                    }
                )
            runs[mode] = rows
            top = rows[0]
            print(
                f"{brief:9s} {mode}: best {top['label']} old {top['old_overall']} "
                f"new {top['new_overall']} judge fidelity {top['judge']['fidelity']}",
                flush=True,
            )
        out["briefs"][brief] = {"text": text, "asks": ASKS[brief], **runs}
    if args.out:
        args.out.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
