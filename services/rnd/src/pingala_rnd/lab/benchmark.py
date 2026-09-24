"""The frozen benchmark: 100 briefs and 50 sites, drawn from the held-out split, never trained on.

The consultants' Day-1 benchmark (``docs/ml/consultant/handover-2026-09-23.md``): 20 Mumbai,
20 other Indian, 20 European, 20 US and 20 edge cases, plus 50 held-out sites, stored with a hash
and frozen. Every engine or model change runs old versus new on it and the gate
(:mod:`.gate`) decides whether it ships.

Three rules hold here:

- **Held out only.** Every brief and site comes from the ``heldout`` split of the conformance set
  (20% of every tier), so nothing in the benchmark has been iterated against.
- **Never trained on.** :func:`training_exclusions` is the id list every training job must exclude;
  the sweep takes it through ``--benchmark``.
- **Deterministic and hashed.** The selection is a sorted, seed-free draw over the held-out
  scenarios (lowest scenario id per quota, after a stable shuffle), so the same scenario set always
  yields the same benchmark, and the hash proves it did not move.

Regions come from :data:`REGIONS`, the cities the collected areas actually cover. The US quota is
drawn from two cities (New York and Savannah) because those are the only US areas collected; the
benchmark records that in ``coverage_notes`` rather than pretending otherwise.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

BENCHMARK_VERSION = "benchmark/1.0.0"
#: Briefs per region bucket (the consultants' table).
QUOTAS: dict[str, int] = {
    "mumbai": 20,
    "india_other": 20,
    "europe": 20,
    "us": 20,
    "edge": 20,
}
#: Held-out sites in the benchmark.
SITE_COUNT = 50
#: The tiers that count as the consultants' "synthetic / edge cases": a brief that contradicts
#: itself, and a brief with no design words at all.
EDGE_TIERS: frozenset[str] = frozenset({"contradiction", "site_only"})

#: City -> region, over the cities the collected areas cover. A city not listed falls to "other"
#: and is used only to fill a quota that cannot otherwise be met, which the report says.
REGIONS: dict[str, str] = {
    "Mumbai": "mumbai",
    "Ahmedabad": "india_other",
    "Chandigarh": "india_other",
    "Delhi": "india_other",
    "Jaipur": "india_other",
    "Kochi": "india_other",
    "Pune": "india_other",
    "Varanasi": "india_other",
    "Amsterdam": "europe",
    "Athens": "europe",
    "Barcelona": "europe",
    "Berlin": "europe",
    "Copenhagen": "europe",
    "Helsinki": "europe",
    "Istanbul": "europe",
    "London": "europe",
    "Paris": "europe",
    "Rotterdam": "europe",
    "Siena": "europe",
    "Stockholm": "europe",
    "Zurich": "europe",
    "New York": "us",
    "Savannah": "us",
}


def region_of(scenario: Mapping[str, Any]) -> str:
    """The scenario's benchmark bucket. An edge-case tier wins over its city."""
    if str(scenario.get("tier")) in EDGE_TIERS:
        return "edge"
    return REGIONS.get(str(scenario.get("city")), "other")


def _order_key(scenario_id: str) -> str:
    """A stable order that is not simply the scenario number, so the benchmark is not the first N
    scenarios of the set."""
    return hashlib.sha256(f"benchmark:{scenario_id}".encode()).hexdigest()


def build(
    scenarios: Sequence[Mapping[str, Any]],
    *,
    split: str = "heldout",
    quotas: Mapping[str, int] | None = None,
    site_count: int = SITE_COUNT,
) -> dict[str, Any]:
    """The frozen benchmark over the held-out scenarios: 100 briefs and 50 sites, hashed."""
    quotas = dict(quotas or QUOTAS)
    pool = [s for s in scenarios if str(s.get("split")) == split]
    if not pool:
        raise ValueError(f"no scenarios in the {split!r} split")
    by_region: dict[str, list[Mapping[str, Any]]] = {}
    for scenario in sorted(pool, key=lambda s: _order_key(str(s["id"]))):
        by_region.setdefault(region_of(scenario), []).append(scenario)
    briefs: list[dict[str, Any]] = []
    notes: list[str] = []
    for bucket in sorted(quotas):
        want = int(quotas[bucket])
        have = by_region.get(bucket, [])
        if len(have) < want:
            notes.append(
                f"{bucket}: only {len(have)} held-out scenarios available for a quota of {want}"
            )
        for scenario in have[:want]:
            briefs.append(_brief_entry(scenario, bucket))
    # sites: distinct by site hash, spread across the buckets round-robin, and drawn from
    # scenarios the briefs did not use, so the benchmark holds 150 distinct held-out scenarios
    used = {str(b["scenario_id"]) for b in briefs}
    chosen_sites: dict[str, dict[str, Any]] = {}
    buckets = [b for b in sorted(quotas) if by_region.get(b)]
    index = 0
    while len(chosen_sites) < site_count and buckets:
        bucket = buckets[index % len(buckets)]
        index += 1
        if index > 20 * site_count:
            break
        for scenario in by_region.get(bucket) or []:
            if str(scenario["id"]) in used:
                continue
            entry = _site_entry(scenario, bucket)
            if entry["site_hash"] not in chosen_sites:
                chosen_sites[str(entry["site_hash"])] = entry
                used.add(str(scenario["id"]))
                break
    sites = sorted(chosen_sites.values(), key=lambda s: str(s["scenario_id"]))[:site_count]
    if len(sites) < site_count:
        notes.append(f"sites: only {len(sites)} distinct held-out sites available for {site_count}")
    payload = {
        "version": BENCHMARK_VERSION,
        "split": split,
        "quotas": quotas,
        "briefs": sorted(briefs, key=lambda b: str(b["scenario_id"])),
        "sites": sites,
        "coverage_notes": notes,
        "regions_used": sorted({str(b["region"]) for b in briefs}),
    }
    payload["hash"] = benchmark_hash(payload)
    return payload


def _brief_entry(scenario: Mapping[str, Any], bucket: str) -> dict[str, Any]:
    from pingala_rnd.lab.records import brief_hash, sha

    return {
        "scenario_id": str(scenario["id"]),
        "region": bucket,
        "city": str(scenario.get("city") or ""),
        "tier": str(scenario.get("tier") or ""),
        "mode": str(scenario.get("mode") or ""),
        "brief_text": str(scenario["brief"]["text"]),
        "stated": dict(scenario["brief"].get("stated") or {}),
        "edit_type": str(scenario["edit"]["type"]),
        "edit_text": str(scenario["edit"]["text"]),
        "brief_hash": brief_hash(str(scenario["brief"]["text"])),
        "site_hash": sha("site:conformance", scenario["area"]["key"],
                         json.dumps(scenario["site"]["geometry"], sort_keys=True)),
    }


def _site_entry(scenario: Mapping[str, Any], bucket: str) -> dict[str, Any]:
    from pingala_rnd.lab.records import sha

    return {
        "scenario_id": str(scenario["id"]),
        "region": bucket,
        "city": str(scenario.get("city") or ""),
        "area_key": str(scenario["area"]["key"]),
        "area_ha": float(scenario["site"]["area_ha"]),
        "kind": str(scenario["site"].get("kind") or ""),
        "code_pack": str(scenario["code"]["pack"]),
        "site_hash": sha("site:conformance", scenario["area"]["key"],
                         json.dumps(scenario["site"]["geometry"], sort_keys=True)),
    }


def benchmark_hash(payload: Mapping[str, Any]) -> str:
    """A hash of *what is in* the benchmark, not of the file: ids and content hashes only."""
    body = json.dumps(
        {
            "version": payload.get("version"),
            "briefs": [[b["scenario_id"], b["brief_hash"], b["site_hash"]]
                       for b in payload.get("briefs") or []],
            "sites": [[s["scenario_id"], s["site_hash"]] for s in payload.get("sites") or []],
        },
        sort_keys=True,
    )
    return hashlib.sha256(body.encode()).hexdigest()


def brief_ids(payload: Mapping[str, Any]) -> list[str]:
    return [str(b["scenario_id"]) for b in payload.get("briefs") or []]


def site_ids(payload: Mapping[str, Any]) -> list[str]:
    return [str(s["scenario_id"]) for s in payload.get("sites") or []]


def training_exclusions(payload: Mapping[str, Any]) -> list[str]:
    """Every scenario id a training job must exclude."""
    return sorted(set(brief_ids(payload)) | set(site_ids(payload)))


def describe(payload: Mapping[str, Any]) -> dict[str, Any]:
    from collections import Counter

    briefs = payload.get("briefs") or []
    return {
        "version": payload.get("version"),
        "hash": payload.get("hash"),
        "briefs": len(briefs),
        "by_region": dict(Counter(str(b["region"]) for b in briefs)),
        "by_tier": dict(Counter(str(b["tier"]) for b in briefs)),
        "by_mode": dict(Counter(str(b["mode"]) for b in briefs)),
        "cities": len({str(b["city"]) for b in briefs}),
        "sites": len(payload.get("sites") or []),
        "site_cities": len({str(s["city"]) for s in payload.get("sites") or []}),
        "excluded_from_training": len(training_exclusions(payload)),
        "coverage_notes": payload.get("coverage_notes") or [],
    }


def verify(payload: Mapping[str, Any]) -> bool:
    """True when the stored hash still matches the content (the benchmark has not moved)."""
    return str(payload.get("hash")) == benchmark_hash(payload)


def save(payload: Mapping[str, Any], path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8",
                    newline="\n")
    return str(payload.get("hash") or "")


def load(path: Path) -> dict[str, Any]:
    payload = dict(json.loads(Path(path).read_text(encoding="utf-8")))
    if not verify(payload):
        raise ValueError(f"{path}: the benchmark's hash does not match its content")
    return payload


__all__ = [
    "BENCHMARK_VERSION",
    "EDGE_TIERS",
    "QUOTAS",
    "REGIONS",
    "SITE_COUNT",
    "benchmark_hash",
    "brief_ids",
    "build",
    "describe",
    "load",
    "region_of",
    "save",
    "site_ids",
    "training_exclusions",
    "verify",
]
