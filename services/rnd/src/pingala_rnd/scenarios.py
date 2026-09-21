"""Development scenarios (deterministic by master seed): site + surroundings + brief + code context.

A scenario is plain JSON::

    {"id": "S0001", "seed": int, "city", "area": {key, name, data_status, treated_as_validated},
     "site": {"geometry": GeoJSON (area CRS, metres), "crs", "area_ha", "kind", "ring_coverage"},
     "brief": {"text", "language", "typology", "asks", "tags"},
     "code": {"pack": "dcpr" | "generic", ...},
     "split": "train" | "eval", "round": 1..4 (train) | 0 (eval), "tags": [...]}

Code context: DCPR 2034 for Greater Mumbai sites (the pack decides the limits); everywhere else
"no code pack" with generic sensible limits entered as the designer's own limits (never presented
as a code). The held-out evaluation set is fixed: every fifth scenario after a seeded shuffle,
stratified by typology so each typology is evaluated.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from pingala_rnd.areas import Area
from pingala_rnd.briefs import TYPOLOGIES, make_brief
from pingala_rnd.geometry import cut_site, ring_of

MASTER_SEED = 20260921
#: generic limits for sites without a code pack (the designer's own limits; not a code)
GENERIC_LIMITS: dict[str, float] = {
    "fsi_max": 4.0,
    "height_max_m": 90.0,
    "ground_coverage_max": 0.7,
}
MUMBAI_SHARE = 0.2
EVAL_SHARE = 0.2
LANGUAGE_WEIGHTS = {"en": 0.9, "hi": 0.055, "mr": 0.045}
CONTRADICTORY_SHARE = 0.1
OVER_AMBITIOUS_SHARE = 0.08
SITE_KINDS = ("blocks", "parcel", "parcel", "lshape")


def stable_seed(*parts: object) -> int:
    digest = hashlib.sha256(":".join(map(str, parts)).encode()).digest()
    return int.from_bytes(digest[:8], "little") & 0x7FFF_FFFF_FFFF_FFFF


def is_mumbai(area: Area) -> bool:
    return area.city.strip().lower() == "mumbai"


def code_context(area: Area) -> dict[str, Any]:
    if is_mumbai(area):
        return {
            "pack": "dcpr",
            "zone": "residential",
            "note": "DCPR 2034 (Greater Mumbai); area type from the site's location",
        }
    return {
        "pack": "generic",
        "user_limits": dict(GENERIC_LIMITS),
        "note": "No local code pack: generic R&D limits entered as the designer's own limits",
    }


def _geojson(poly: Any) -> dict[str, Any]:
    """Plain-list GeoJSON (centimetre coordinates) of a polygon."""
    rings = [poly.exterior, *poly.interiors]
    return {
        "type": "Polygon",
        "coordinates": [[[round(x, 2), round(y, 2)] for x, y, *_ in r.coords] for r in rings],
    }


def _site_size(rng: np.random.Generator) -> float:
    # log-uniform 2-15 ha, most sites 3-10 ha
    return float(np.exp(rng.uniform(np.log(2.2), np.log(14.0))))


def make_scenario(
    index: int, area: Area, typology: str, rng: np.random.Generator
) -> dict[str, Any] | None:
    site = None
    kind = SITE_KINDS[int(rng.integers(len(SITE_KINDS)))]
    for attempt in range(12):
        target = _site_size(rng)
        use_kind = kind if attempt < 8 else "parcel"
        site = cut_site(area, rng, target, use_kind)
        if site is not None:
            kind = use_kind
            break
    if site is None:
        return None
    _, ring_coverage = ring_of(site, area.tile)
    r = rng.random()
    language = "en"
    acc = 0.0
    for lang, w in LANGUAGE_WEIGHTS.items():
        acc += w
        if r < acc:
            language = lang
            break
    if language == "mr" and not is_mumbai(area) and area.city.lower() != "pune":
        language = "hi"
    contradictory = bool(rng.random() < CONTRADICTORY_SHARE)
    over = bool(not contradictory and rng.random() < OVER_AMBITIOUS_SHARE)
    brief = make_brief(
        rng, typology, language=language, contradictory=contradictory, over_ambitious=over
    )
    code = code_context(area)
    sid = f"S{index:04d}"
    tags = [*brief.tags, f"city:{area.city}", f"code:{code['pack']}", f"site:{kind}"]
    return {
        "id": sid,
        "seed": stable_seed(MASTER_SEED, sid),
        "city": area.city,
        "area": {
            "key": area.key,
            "name": area.name,
            "data_status": area.data_status,
            "treated_as_validated": area.treated_as_validated,
        },
        "site": {
            "geometry": _geojson(site),
            "crs": area.crs,
            "area_ha": round(site.area / 10_000, 3),
            "kind": kind,
            "ring_coverage": round(ring_coverage, 3),
        },
        "brief": brief.to_json(),
        "code": code,
        "split": "train",
        "round": 0,
        "tags": tags,
    }


def generate(
    areas: Sequence[Area],
    n: int = 500,
    *,
    master_seed: int = MASTER_SEED,
    rounds: int = 4,
) -> list[dict[str, Any]]:
    """``n`` scenarios over ``areas`` (Mumbai oversampled), split into eval + training rounds."""
    if not areas:
        raise ValueError("no areas to cut sites from")
    rng = np.random.default_rng(np.random.SeedSequence([master_seed, 0x5CE]))
    mumbai = [a for a in areas if is_mumbai(a)]
    others = [a for a in areas if not is_mumbai(a)]
    scenarios: list[dict[str, Any]] = []
    index = 1
    tries = 0
    while len(scenarios) < n and tries < n * 5:
        tries += 1
        pool = mumbai if mumbai and (not others or rng.random() < MUMBAI_SHARE) else others
        area = pool[int(rng.integers(len(pool)))]
        typology = TYPOLOGIES[len(scenarios) % len(TYPOLOGIES)]
        srng = np.random.default_rng(np.random.SeedSequence([master_seed, index, 0xA11]))
        scenario = make_scenario(index, area, typology, srng)
        if scenario is None:
            continue
        scenarios.append(scenario)
        index += 1
    assign_splits(scenarios, master_seed=master_seed, rounds=rounds)
    return scenarios


def assign_splits(
    scenarios: list[dict[str, Any]], *, master_seed: int = MASTER_SEED, rounds: int = 4
) -> None:
    """Fixed held-out set (every fifth per typology after a seeded shuffle); training rounds."""
    by_typology: dict[str, list[dict[str, Any]]] = {}
    for s in scenarios:
        by_typology.setdefault(s["brief"]["typology"], []).append(s)
    train: list[dict[str, Any]] = []
    for typology in sorted(by_typology):
        group = sorted(
            by_typology[typology], key=lambda s: stable_seed(master_seed, "split", s["id"])
        )
        for i, s in enumerate(group):
            if i % round(1 / EVAL_SHARE) == 0:
                s["split"], s["round"] = "eval", 0
            else:
                train.append(s)
    train.sort(key=lambda s: stable_seed(master_seed, "round", s["id"]))
    for i, s in enumerate(train):
        s["split"], s["round"] = "train", 1 + (i * rounds) // max(1, len(train))


def save(scenarios: Sequence[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for s in scenarios:
            fh.write(json.dumps(s, ensure_ascii=False, sort_keys=True) + "\n")


def load(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


__all__ = [
    "GENERIC_LIMITS",
    "MASTER_SEED",
    "assign_splits",
    "code_context",
    "generate",
    "is_mumbai",
    "load",
    "make_scenario",
    "save",
    "stable_seed",
]
