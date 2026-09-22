"""The before/after table of ``user_values_bind`` runs (markdown).

    uv run python -m benchmarks.runner.user_values_table \
        docs/research/user-values-bind/before.json docs/research/user-values-bind/after.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from benchmarks.runner.user_values_bind import BRIEFS, EDITS

CAP_SHORT = {
    "brief_height": "stated height",
    "intent_height": "precedents' upper height",
    "code_height_limit": "code height",
    "code": "code rules",
    "typology_character": "typology character",
    "context_gradient": "context gradient",
    "street_envelope": "street envelope",
    "plate_shrinks_with_height": "gaps grow with height",
    "plot_size": "plot size (safety gaps)",
    "max_height": "300 m model cap",
}
TYPE_SHORT = {
    "closed_perimeter_block": "closed perimeter",
    "open_perimeter_block": "open perimeter",
    "terrace_row": "terrace",
    "semi_detached": "semi-detached",
    "detached_pavilion": "detached",
    "courtyard_house": "courtyard house",
    "tower_in_park": "tower",
    "slab": "slab",
    "point_block_on_podium": "point block",
    "informal_organic": "organic",
}


def _caps(r: dict[str, Any]) -> str:
    caps = r.get("plots_at_cap") or {}
    short = r.get("shortfall_m2") or 0
    if not caps and not short:
        return "none"
    parts = [f"{CAP_SHORT.get(k, k)} {n}" for k, n in sorted(caps.items(), key=lambda x: -x[1])]
    return ", ".join(parts) or "none"


def _types(r: dict[str, Any]) -> str:
    t = r.get("types") or {}
    total = sum(t.values()) or 1
    return ", ".join(f"{TYPE_SHORT.get(k, k)} {round(100 * v / total)}%" for k, v in t.items())


def _stated(r: dict[str, Any]) -> str:
    return f"{r['fsi_target']:g} ({r['fsi_source']})"


def _form(r: dict[str, Any]) -> str:
    bits = []
    if r.get("corner_chamfer_m"):
        bits.append(f"chamfer {r['corner_chamfer_m']:g} m")
    sb = r.get("superblock")
    if sb:
        bits.append(f"superblocks {sb['blocks_per_side']}x{sb['blocks_per_side']}")
    return "; ".join(bits) or "-"


def table(before: dict[str, Any], after: dict[str, Any]) -> str:
    rows = [
        "| Site | Row | Mode | FSI target (source) before -> after | FSI achieved before -> "
        "after | Height cap -> tallest (m), before / after | Block side (m) before -> after | "
        "Typology mix after | Form after | What binds after |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for key, a in after["runs"].items():
        b = before["runs"].get(key)
        site, row, mode = key.split("/")
        if b is None:
            continue
        rows.append(
            f"| {site} | {row} | {mode} | {_stated(b)} -> {_stated(a)} | "
            f"{b['fsi_achieved']:.2f} -> **{a['fsi_achieved']:.2f}** | "
            f"{b['height_max_target_m']:g} -> {b['height_max_m']:g} / "
            f"{a['height_max_target_m']:g} -> {a['height_max_m']:g} | "
            f"{b['block_side_m'] or 0:.0f} -> {a['block_side_m'] or 0:.0f} | {_types(a)} | "
            f"{_form(a)} | {_caps(a)} |"
        )
    return "\n".join(rows)


def main(argv: list[str]) -> int:
    before, after = (json.loads(Path(p).read_text("utf-8")) for p in argv[:2])
    print(table(before, after))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

__all__ = ["BRIEFS", "EDITS", "table"]
