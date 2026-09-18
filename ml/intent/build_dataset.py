"""Build the supervised fine-tuning set for the Pingala intent model (Gemma 4 12B).

Task: brief (natural language) -> BriefSignals JSON (services/intent/src/pingala_intent/signals.py).

Sources, all produced in-house (no external AI APIs, constitution VIII):
- benchmarks/briefs-300/briefs.jsonl and benchmarks/golden-sites/*/brief.md (curated briefs)
- template-composed briefs from the fabric vocabulary of the seed library (synthetic, seeded)

Labels start as *weak labels* from the deterministic rule reader and MUST be reviewed by a designer
before training (``review_status`` is written per example). Reviewed labels replace weak ones via
``--reviewed labels.jsonl`` (rows: ``{"id": ..., "signals": {...BriefSignals...}}``).

Stored readings (RFC-0003) can seed label review: ``--readings briefs.jsonl`` takes UPS ``Brief``
rows (with their ``reading``) exported from the gateway. **Restricted briefs and readings are never
used** (RFC-0003 section 2b, constitution VIII): they are skipped before anything is written.

Usage:
  uv run python ml/intent/build_dataset.py --out data/ml/intent --synthetic 2000 --seed 7
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path
from typing import Any

from pingala_intent.local_llm import SYSTEM_PROMPT
from pingala_intent.signals import BriefSignals, is_restricted, read_brief_rules, signal_values

REPO = Path(__file__).resolve().parents[2]


def stored_readings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Items from stored UPS ``Brief`` rows with a reading, restricted ones left out.

    The stored reading becomes a label *proposal* for designer review, never a verified label.
    """
    items = []
    for row in rows:
        if is_restricted(row) or not row.get("reading"):
            continue
        items.append(
            {
                "id": f"BRIEF-{row['id']}",
                "brief": row["text"],
                "source": f"stored-reading:{row['reading']['reader']}",
                "signals": row["reading"]["signals"],
            }
        )
    return items


CHARACTERS = [
    "medieval European town",
    "Ahmedabad pol cluster",
    "Pune peth with wadas",
    "Barcelona-style perimeter blocks",
    "Haussmann boulevard district",
    "Chandigarh-like garden-city sector",
    "Kyoto machiya street",
    "Marrakech medina",
    "old Delhi bazaar",
    "Singapore shophouse street",
    "Amsterdam canal ring",
    "Mumbai Fort arcaded precinct",
    "hill town with steep lanes",
    "courtyard housing quarter",
    "dense mixed-use market district",
]
MOBILITY = [
    "that supports car traffic",
    "that is completely car-free",
    "with fewer cars and calm streets",
    "with a metro station at its heart",
    "that is great for cycling and walking",
    "",
]
HEIGHTS = ["low-rise", "mid-rise", "high-rise", "{n}-storey", "no taller than {n} floors", ""]
EXTRAS = [
    "with generous green space",
    "with at least {p}% green space",
    "around a central plaza",
    "with arcades on the main streets",
    "with a modern twist",
    "along the waterfront",
    "with courtyards",
    "with FSI {f}",
    "mostly housing with shops below",
    "",
]


def synthetic_briefs(n: int, seed: int) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    out = []
    for i in range(n):
        parts = [
            rng.choice(["Design", "We want", "Create", "A brief for"]),
            "a",
            rng.choice(HEIGHTS).format(n=rng.randint(3, 20)),
            rng.choice(CHARACTERS),
            rng.choice(MOBILITY),
            rng.choice(EXTRAS).format(
                p=rng.choice([15, 20, 25, 30, 40]), f=rng.choice([1.5, 2, 2.5, 3])
            ),
        ]
        text = " ".join(p for p in parts if p).strip() + "."
        out.append({"id": f"SYN-{seed}-{i:05d}", "brief": text, "source": "synthetic-template"})
    return out


def curated_briefs() -> list[dict[str, Any]]:
    items = []
    bench = REPO / "benchmarks" / "briefs-300" / "briefs.jsonl"
    for line in bench.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            items.append({"id": row["id"], "brief": row["brief"], "source": "briefs-300"})
    for path in sorted((REPO / "benchmarks" / "golden-sites").glob("GS-*/brief.md")):
        lines = path.read_text(encoding="utf-8").splitlines()
        body = "\n".join(ln for ln in lines if not ln.startswith("#")).strip()
        items.append({"id": path.parent.name, "brief": body, "source": "golden-site"})
    return items


def to_example(item: dict[str, Any], reviewed: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if item["id"] in reviewed:
        label, status = BriefSignals.model_validate(reviewed[item["id"]]), "verified"
    elif "signals" in item:
        label, status = BriefSignals.model_validate(item["signals"]), "model_reading_needs_review"
    else:
        label, status = read_brief_rules(item["brief"]), "weak_label_needs_review"
    return {
        "id": item["id"],
        "source": item["source"],
        "review_status": status,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": item["brief"]},
            # "not said" is omitted, never null (UPS BriefSignals, RFC-0003)
            {"role": "assistant", "content": json.dumps(signal_values(label), ensure_ascii=False)},
        ],
    }


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def split(example_id: str, val_share: float) -> str:
    bucket = int(hashlib.sha256(example_id.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return "val" if bucket < val_share else "train"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=REPO / "data" / "ml" / "intent")
    ap.add_argument("--synthetic", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--val-share", type=float, default=0.1)
    ap.add_argument("--reviewed", type=Path, help="JSONL of {id, signals} reviewed by designers")
    ap.add_argument(
        "--readings", type=Path, help="JSONL of stored UPS Briefs (restricted ones are skipped)"
    )
    args = ap.parse_args()

    reviewed: dict[str, dict[str, Any]] = {}
    if args.reviewed:
        for row in read_jsonl(args.reviewed):
            if not is_restricted(row):
                reviewed[row["id"]] = row["signals"]

    items = curated_briefs() + synthetic_briefs(args.synthetic, args.seed)
    if args.readings:
        items += stored_readings(read_jsonl(args.readings))
    args.out.mkdir(parents=True, exist_ok=True)
    counts = {"train": 0, "val": 0}
    with (
        (args.out / "train.jsonl").open("w", encoding="utf-8") as train,
        (args.out / "val.jsonl").open("w", encoding="utf-8") as val,
    ):
        for item in items:
            part = split(item["id"], args.val_share)
            target = train if part == "train" else val
            target.write(json.dumps(to_example(item, reviewed), ensure_ascii=False) + "\n")
            counts[part] += 1
    manifest = {
        "task": "brief_to_signals",
        "schema": BriefSignals.model_json_schema(),
        "counts": counts,
        "seed": args.seed,
        "synthetic": args.synthetic,
        "reviewed": len(reviewed),
        "licence": "Internal: Pingala-authored briefs and templates; no third-party text.",
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({"out": str(args.out), **counts, "reviewed": len(reviewed)}))


if __name__ == "__main__":
    main()
