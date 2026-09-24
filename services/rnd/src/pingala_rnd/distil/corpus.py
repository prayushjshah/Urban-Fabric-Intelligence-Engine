"""The label corpus: what the teacher is asked, and which half the students may learn from.

Three item kinds, all generated deterministically from :data:`~pingala_rnd.distil.DISTIL_SEED`:

``reading`` (student 1)
    A brief text alone. The teacher returns the structured intent (the UPS ``BriefSignals``
    fields). The brief grammar also carries its **ground truth** (``stated``, ``place``, ``feel``),
    so the teacher itself can be scored against a measurement rather than trusted.

``expectation`` (student 2)
    A brief plus a numeric site summary. The teacher returns the expected form: FSI, height range,
    block size and aspect, typology mix, street pattern, open-space share, pedestrian share and car
    access, each with one line of rationale.

``paraphrase`` (self-consistency)
    A brief text alone; the teacher returns ten paraphrases. Ten paraphrases of one brief must read
    to the same density tier and style class, whichever reader is used.

**Splits.** The conformance held-out split is the judge for the engine, so nothing derived from a
conformance held-out site may ever be trained on: an expectation item inherits the split of the
scenario whose site summary it uses. Reading and paraphrase items carry no site, so they take a
seeded 20% held-out split of their own.

**Privacy.** Only synthetic brief text and the numeric site summary are ever sent (the same summary
the conformance oracle sends: city, size, shape, surroundings as numbers, the code baseline as
numbers, the mode). The source scenario id stays local, in ``site_ref``, and is never in a prompt.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from pingala_rnd.conformance.build import stable_seed
from pingala_rnd.conformance.grammar import TIER_COUNTS, make_brief
from pingala_rnd.distil import DISTIL_SEED, DISTIL_VERSION

HELDOUT_EVERY = 5
#: site area handed to the brief grammar when an item has no site (reading / paraphrase briefs)
NOMINAL_HA = 3.0


def _tier_plan(n: int, what: str) -> list[str]:
    """Tiers in the conformance proportions, summing to ``n``, **interleaved** (seeded shuffle).

    Interleaved, not grouped, so that any prefix of the corpus is tier-balanced: a teacher pass
    that stops halfway (budget, quota) still has every tier, and a batch of 20 is a mixture rather
    than twenty briefs of one kind.
    """
    total = sum(TIER_COUNTS.values())
    counts = {t: round(c * n / total) for t, c in TIER_COUNTS.items()}
    counts["numbers"] += n - sum(counts.values())
    plan = [t for t in sorted(counts) for _ in range(max(0, counts[t]))]
    mix = stable_seed(what, n) & 0xFFFF
    rng = np.random.default_rng(np.random.SeedSequence([DISTIL_SEED, mix]))
    rng.shuffle(plan)
    return list(plan)


def _brief_for(tier: str, key: str, site_ha: float) -> dict[str, Any]:
    rng = np.random.default_rng(np.random.SeedSequence([stable_seed(DISTIL_SEED, "brief", key)]))
    return make_brief(tier, rng, site_ha).to_json()


def _split_for(key: str) -> str:
    return "heldout" if stable_seed(DISTIL_SEED, "split", key) % HELDOUT_EVERY == 0 else "train"


def reading_items(n: int) -> list[dict[str, Any]]:
    """``n`` brief-only items with their ground truth and a seeded 20% held-out split."""
    plan = _tier_plan(n, "reading")
    out = []
    for i, tier in enumerate(plan):
        rid = f"R{i + 1:05d}"
        brief = _brief_for(tier, rid, NOMINAL_HA)
        out.append({"id": rid, "task": "reading", "split": _split_for(rid), "tier": tier,
                    "brief": brief})
    return out


def paraphrase_items(n: int, source: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """``n`` briefs to paraphrase, drawn from ``source`` (reading items) skipping empty briefs.

    Held-out items are preferred: self-consistency is measured, never trained on.
    """
    usable = [s for s in source if str(s["brief"]["text"]).strip()]
    order = sorted(usable, key=lambda s: (s["split"] != "heldout",
                                          stable_seed(DISTIL_SEED, "para", s["id"])))
    out = []
    for i, item in enumerate(order[:n]):
        pid = f"P{i + 1:05d}"
        out.append({"id": pid, "task": "paraphrase", "split": item["split"],
                    "tier": item["tier"], "source_id": item["id"], "brief": item["brief"]})
    return out


def expectation_items(
    scenarios: Sequence[Mapping[str, Any]], n_extra: int = 0
) -> list[dict[str, Any]]:
    """One item per conformance scenario (so the existing oracle answers can be imported free),
    then ``n_extra`` fresh briefs paired with those same site summaries.

    A pairing inherits the split of the scenario whose site summary it uses, so an item built on a
    held-out site can never reach the training half.
    """
    usable = [s for s in scenarios if (s.get("site_summary") or {}).get("error") is None]
    out: list[dict[str, Any]] = []
    for s in usable:
        out.append({
            "id": f"E{s['id']}", "task": "expectation", "split": s["split"], "tier": s["tier"],
            "brief": dict(s["brief"]), "site": dict(s["site_summary"]),
            "site_ref": s["id"], "from_conformance": True,
        })
    if not usable or n_extra <= 0:
        return out
    plan = _tier_plan(n_extra, "expectation")
    for i, tier in enumerate(plan):
        eid = f"EX{i + 1:05d}"
        site = usable[stable_seed(DISTIL_SEED, "site", eid) % len(usable)]
        brief = _brief_for(tier, eid, float(site["site_summary"].get("area_ha") or NOMINAL_HA))
        out.append({
            "id": eid, "task": "expectation", "split": site["split"], "tier": tier,
            "brief": brief, "site": dict(site["site_summary"]),
            "site_ref": site["id"], "from_conformance": False,
        })
    return out


def build(
    scenarios: Sequence[Mapping[str, Any]], *, reading: int = 3000, expectation: int = 2500,
    paraphrase: int = 120,
) -> dict[str, Any]:
    """The whole corpus as one plain-JSON document."""
    reads = reading_items(reading)
    return {
        "version": DISTIL_VERSION,
        "seed": DISTIL_SEED,
        "items": {
            "reading": reads,
            "expectation": expectation_items(scenarios, expectation),
            "paraphrase": paraphrase_items(paraphrase, reads),
        },
    }


def save(corpus: Mapping[str, Any], path: Path) -> str:
    import hashlib

    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(corpus, ensure_ascii=False, sort_keys=True, indent=1)
    path.write_text(body + "\n", encoding="utf-8", newline="\n")
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def load(path: Path) -> dict[str, Any]:
    return dict(json.loads(path.read_text(encoding="utf-8")))


def describe(corpus: Mapping[str, Any]) -> dict[str, Any]:
    from collections import Counter

    out: dict[str, Any] = {"version": corpus.get("version")}
    for task, items in (corpus.get("items") or {}).items():
        out[task] = {
            "count": len(items),
            "splits": dict(Counter(i["split"] for i in items)),
            "tiers": dict(Counter(i["tier"] for i in items)),
        }
        if task == "expectation":
            out[task]["from_conformance"] = sum(1 for i in items if i.get("from_conformance"))
    return out


__all__ = [
    "build",
    "describe",
    "expectation_items",
    "load",
    "paraphrase_items",
    "reading_items",
    "save",
]
