"""User-stated values bind; named places drive form (owner, 2026-09-22), in process.

    LIBRARY_DIR=<library> uv run python -m benchmarks.runner.user_values_bind \
        [--seed 1] [--sites mumbai-demo,generic] [--modes explore,comply] \
        [--images docs/research/user-values-bind] [--tag after] [--out after.json]

The live journey without the services: the brief is read by the rule reader (no model) and the
intent is built by the intent service's own app (``pingala_intent.app.create_app``,
``POST /intents``), so the chat-edit rows go through ``POST /intents/{id}/edits`` exactly as the
web does. The kernel generates one variant per brief, site and mode.

Sites:

- ``mumbai-demo``: the Mumbai demo site (DCPR 2034, suburbs; zone from the mapped land use in a
  read-only COPY of the Data Hub, ``--db``), as ``density_modes``;
- ``generic``: a 500 m x 500 m (25 ha) site with no code pack and no limits (the schema
  factory's site, enlarged; Pune coordinates), big enough for a 3 x 3 superblock.

Run it on the sources before this change with ``PYTHONPATH`` pointing at them (``--tag before``):
it uses only APIs both versions have.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchmarks.runner.w2a_briefs import DB, SITES, constrain, data_zone

BRIEFS: dict[str, str] = {
    "fsi7-towers": "FSI 7 residential towers",
    "h200-fsi5": "max height 200 m, FSI 5",
    "barcelona": "like Barcelona",
    "barcelona-superblocks": "Barcelona superblocks",
    "paris-haussmann": "Paris Haussmann blocks",
    "manhattan-grid-towers": "Manhattan grid towers",
}
#: chat edits: (row name, brief it is applied to, edit text)
EDITS: dict[str, tuple[str, str]] = {
    "edit-fsi7-medieval": (
        "A medieval European city with a modern twist that supports car traffic",
        "make it FSI 7",
    ),
    "edit-h200-towers": (
        "Slender residential towers of 20 to 30 storeys standing in a large central park, with "
        "generous gaps between them.",
        "max height 200 m",
    ),
}


def mumbai_site(db: str) -> dict[str, Any]:
    base = json.loads((SITES / "mumbai-demo" / "site.json").read_text("utf-8"))
    zone, basis = data_zone(base, db)
    site = constrain(base, "dcpr", {"area_type": "suburbs"}, zone)
    if basis:
        site["code_pack"]["zone_basis"] = basis
    return site


def generic_site() -> dict[str, Any]:
    from pingala_schema.factories import fid, site_context

    site = copy.deepcopy(site_context(label="user-values-bind:generic"))
    x0, y0, side = 373000.0, 2046000.0, 500.0
    ring = [[x0, y0], [x0 + side, y0], [x0 + side, y0 + side], [x0, y0 + side], [x0, y0]]
    site.update(
        id=fid("site:user-values-bind:generic"),
        boundary={"type": "Polygon", "coordinates": [ring]},
        area_ha=side * side / 1e4,
        user_limits={},
        hard_constraints=[],
    )
    site.pop("code_pack", None)
    site.pop("buildable_envelope", None)
    ctx = site["context"]
    ctx["access_points"] = [
        {"type": "Point", "coordinates": [x0 + side / 2, y0]},
        {"type": "Point", "coordinates": [x0, y0 + side / 2]},
    ]
    return site


def client() -> Any:
    from fastapi.testclient import TestClient
    from pingala_intent import app

    return TestClient(app.create_app())


def _body(resp: Any) -> dict[str, Any]:
    data = resp.json()
    return data.get("payload", data) if isinstance(data, dict) else data


def intent_via_app(c: Any, text: str, site: dict[str, Any], mode: str) -> dict[str, Any]:
    from pingala_schema.factories import fid

    r = c.post(
        "/intents",
        json={
            "brief_id": fid(f"brief:{text}"),
            "site_context_id": site["id"],
            "brief_text": text,
            "site_context": site,
            "mode": mode,
        },
    )
    assert r.status_code == 201, r.text
    return _body(r)


def edit_via_app(c: Any, intent: dict[str, Any], text: str) -> tuple[dict[str, Any], str]:
    r = c.post(f"/intents/{intent['id']}/edits", json={"text": text})
    if r.status_code >= 400:  # the edit was not understood: the design stays as it was
        return intent, f"edit refused ({r.status_code}): {r.text[:200]}"
    body = _body(r)
    if "id" not in body:  # no child: a reply with notes
        return intent, json.dumps(body)
    return body, str(body.get("change_summary") or "")


def _prov(node: dict[str, Any] | None) -> str:
    return str(((node or {}).get("provenance") or {}).get("source") or "")


def measure(intent: dict[str, Any], v: dict[str, Any], site: dict[str, Any]) -> dict[str, Any]:
    m = v["metrics"]
    bm = m.get("block_metrics") or {}
    blds = [b for b in v["buildings"] if b.get("structure") != "podium"]
    heights = [float(b["height_m"]) for b in blds] or [0.0]
    types = Counter(b.get("typology", "?") for b in blds)
    vol = bm.get("volume") or {}
    edges = v["network"]["edges"]
    ped = sum(1 for e in edges if e["class"] == "pedestrian")
    im = intent["massing"]
    return {
        "mode": v.get("mode", "comply"),
        "fsi_target": im["fsi_target"]["value"],
        "fsi_source": _prov(im["fsi_target"]),
        "height_max_target_m": im["height_max"]["value"],
        "height_max_source": _prov(im["height_max"]),
        "fsi_achieved": m["fsi_achieved"],
        "height_max_m": round(max(heights), 1),
        "floors_max": max((int(b["floors"]) for b in blds), default=0),
        "buildings": len(blds),
        "mean_block_area_m2": bm.get("mean_block_area_m2"),
        "block_side_m": round(bm["mean_block_area_m2"] ** 0.5, 1)
        if bm.get("mean_block_area_m2")
        else None,
        "types": dict(types.most_common()),
        "corner_chamfer_m": bm.get("corner_chamfer_m"),
        "superblock": bm.get("superblock"),
        "pedestrian_streets": ped,
        "streets": len(edges),
        "plots_at_cap": vol.get("plots_at_cap"),
        "shortfall_m2": vol.get("shortfall_m2"),
        "shortfall": ((bm.get("fsi_shortfall") or {}).get("text")),
        "stated_fsi": bm.get("stated_fsi"),
        "passed": v["constraint_report"]["passed"],
        "spacing_violations": sum(
            1 for x in v["constraint_report"]["violations"] if x.get("kind") == "spacing"
        ),
        "precedents": [p["name"] for p in intent.get("precedents", [])],
        "intent_blocks": {
            "size_min": intent["blocks"]["size_min"]["value"],
            "size_max": intent["blocks"]["size_max"]["value"],
            "typology": (intent["blocks"].get("typology") or {}).get("value"),
            "corner_chamfer_m": (intent["blocks"].get("corner_chamfer_m") or {}).get("value"),
            "superblock": (intent["network"].get("superblock") or {}).get("value"),
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--sites", default="mumbai-demo,generic")
    ap.add_argument("--modes", default="explore,comply")
    ap.add_argument("--rows", default=",".join([*BRIEFS, *EDITS]))
    ap.add_argument("--db", default=DB)
    ap.add_argument("--images", type=Path)
    ap.add_argument("--tag", default="after")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    os.environ["LLM_PROVIDER"] = "rules"
    from pingala_kernel import KERNEL_VERSION, generate

    from benchmarks.runner.typology_massing import render

    sites = {}
    for name in args.sites.split(","):
        sites[name] = mumbai_site(args.db) if name == "mumbai-demo" else generic_site()
    c = client()
    out: dict[str, Any] = {"kernel": KERNEL_VERSION, "seed": args.seed, "tag": args.tag, "runs": {}}
    print(f"kernel {KERNEL_VERSION} ({args.tag})")
    for site_name, site in sites.items():
        for row in args.rows.split(","):
            for mode in args.modes.split(","):
                note = ""
                if row in BRIEFS:
                    text = BRIEFS[row]
                    intent = intent_via_app(c, text, site, mode)
                else:
                    brief, edit = EDITS[row]
                    parent = intent_via_app(c, brief, site, mode)
                    intent, note = edit_via_app(c, parent, edit)
                    text = f"{brief} + edit '{edit}'"
                v = generate(intent, site, args.seed)
                res = measure(intent, v, site)
                res["brief"] = text
                res["edit_summary"] = note
                key = f"{site_name}/{row}/{mode}"
                out["runs"][key] = res
                print(
                    key,
                    json.dumps(
                        {
                            k: res[k]
                            for k in (
                                "fsi_target",
                                "fsi_source",
                                "fsi_achieved",
                                "height_max_target_m",
                                "height_max_m",
                                "block_side_m",
                                "types",
                                "corner_chamfer_m",
                                "superblock",
                                "plots_at_cap",
                            )
                        }
                    ),
                    flush=True,
                )
                if args.images:
                    args.images.mkdir(parents=True, exist_ok=True)
                    render(
                        site,
                        v,
                        args.images / f"{site_name}--{row}-{mode}-{args.tag}.png",
                        f"{row} / {mode} ({args.tag}, seed {args.seed}): FSI "
                        f"{res['fsi_achieved']} of {res['fsi_target']}, up to "
                        f"{res['height_max_m']} m",
                        px=560,
                    )
    if args.out:
        args.out.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["BRIEFS", "EDITS", "generic_site", "main", "measure", "mumbai_site"]
