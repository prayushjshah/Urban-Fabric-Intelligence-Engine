"""Scaling the conformance set from 500 to 10,000 scenarios, with the 500 kept as an exact subset.

The 500-scenario set (``conformance/1.0.0``) is the baseline every earlier number was measured on,
so it must not move. :func:`generate_extended` therefore calls :func:`.build.generate` unchanged for
``C0001``-``C0500`` and appends ``C0501``... built from a second, independent seed stream and from a
larger pool of site cuts. A test asserts the first 500 are byte-identical to the standalone set.

What grows:

- **Sites.** The 500 used 500 cuts from 135 of the 141 collected areas. :func:`extra_sites` cuts
  another 9,500 from **all 141 areas in 55 cities**, with Mumbai oversampled as the R&D loop does
  and the Mumbai demo site kept at the same share. No new *cities* appear, because no new area has
  been collected: adding cities is a data-ingestion job, not a harness job, and the harness must not
  pretend to coverage it does not have.
- **Briefs and edits.** The same six tiers at the same proportions, the same grammar, one edit each.
- **The held-out split.** 20% of every tier. The 500's own split is left exactly as it was and the
  new scenarios are split among themselves, so the overall share is 20% and the old numbers stay
  comparable.
- **Comply.** The same share of the DCPR-pack scenarios as the 500 set has (0.743 of them,
  which is 15% of the whole set), drawn per scenario.

Site summaries (what the Claude oracle is told) are *not* built for all 10,000: they cost a site
build each. :func:`summary_ids` picks the ones that need one — the original 500 (already built) plus
whatever the oracle is about to be asked about.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from pingala_rnd.areas import Area
from pingala_rnd.conformance import MASTER_SEED
from pingala_rnd.conformance.build import (
    DEMO_COUNT,
    DEMO_KEY,
    HELDOUT_EVERY,
    _demo_site_record,
    _geojson,
    code_for,
    generate,
    stable_seed,
)
from pingala_rnd.conformance.checks import edit_hard_checks, hard_checks, oracle_families
from pingala_rnd.conformance.grammar import TIER_COUNTS, make_brief, make_edit

#: The extended set's own version. The scenarios it shares with 1.0.0 are unchanged.
EXTENDED_VERSION = "conformance/2.0.0"
#: The seed stream for everything beyond the first 500 (a different stream, so the 500 cannot move).
EXTENDED_SEED = 20260925
#: The set that must survive as an exact prefix.
BASE_COUNT = 500
#: Mumbai is oversampled, as the R&D loop does, so the DCPR pack keeps its share.
MUMBAI_SHARE = 0.2
SITE_KINDS = ("blocks", "parcel", "parcel", "lshape")
#: Share of the DCPR-pack scenarios that run in Comply. The 500-scenario set has 101 DCPR sites and
#: 75 of them in Comply (0.743), which is its 15% of the whole set; keeping the *DCPR* share fixed
#: rather than the overall share is what makes the extension append-only.
COMPLY_OF_DCPR = 0.743


def _site_size(rng: np.random.Generator) -> float:
    """Log-uniform 2.2-14 ha, as the R&D scenarios use."""
    return float(np.exp(rng.uniform(np.log(2.2), np.log(14.0))))


def extra_sites(
    areas: Sequence[Area],
    n: int,
    *,
    master_seed: int = EXTENDED_SEED,
    progress: Callable[[int], None] | None = None,
) -> list[dict[str, Any]]:
    """``n`` new site cuts over ``areas`` (deterministic), as ``{"id", "city", "area", "site"}``."""
    from pingala_rnd.geometry import cut_site, ring_of

    if not areas:
        raise ValueError("no areas to cut sites from")
    mumbai = [a for a in areas if a.city.strip().lower() == "mumbai"]
    others = [a for a in areas if a.city.strip().lower() != "mumbai"]
    rng = np.random.default_rng(np.random.SeedSequence([master_seed, 0x51E5]))
    out: list[dict[str, Any]] = []
    index = 1
    tries = 0
    while len(out) < n and tries < 8 * n + 100:
        tries += 1
        pool = mumbai if mumbai and (not others or rng.random() < MUMBAI_SHARE) else others
        area = pool[int(rng.integers(len(pool)))]
        srng = np.random.default_rng(np.random.SeedSequence([master_seed, index, 0x5117]))
        kind = SITE_KINDS[int(srng.integers(len(SITE_KINDS)))]
        site = None
        for attempt in range(12):
            use = kind if attempt < 8 else "parcel"
            site = cut_site(area, srng, _site_size(srng), use)
            if site is not None:
                kind = use
                break
        if site is None:
            index += 1
            continue
        _, coverage = ring_of(site, area.tile)
        out.append({
            "id": f"X{len(out) + 1:05d}",
            "city": area.city,
            "area": {"key": area.key, "name": area.name, "data_status": area.data_status,
                     "treated_as_validated": area.treated_as_validated},
            "site": {"geometry": _geojson(site), "crs": area.crs,
                     "area_ha": round(site.area / 10_000, 3), "kind": kind,
                     "ring_coverage": round(coverage, 3)},
        })
        index += 1
        if progress and len(out) % 500 == 0:
            progress(len(out))
    if len(out) < n:
        raise ValueError(f"could only cut {len(out)} of {n} sites from {len(areas)} areas")
    return out


#: Tier shares, from the 500-scenario set's own counts.
TIER_SHARES: dict[str, float] = {
    tier: count / sum(TIER_COUNTS.values()) for tier, count in TIER_COUNTS.items()
}
_TIER_ORDER: tuple[str, ...] = tuple(sorted(TIER_SHARES))
_TIER_EDGES: tuple[float, ...] = tuple(
    np.cumsum([TIER_SHARES[t] for t in _TIER_ORDER]).tolist()
)
#: Resolution of the hash draws below. Every per-scenario decision is a hash of its own id, so the
#: set is **append-only**: growing it from 10,000 to 20,000 never moves a scenario already in it.
_BUCKETS = 1_000_000


def _draw(*parts: object) -> float:
    return (stable_seed(*parts) % _BUCKETS) / _BUCKETS


def tier_for(sid: str, *, extended_seed: int = EXTENDED_SEED) -> str:
    """The scenario's tier, from a hash of its own id, at the 500-set's tier shares."""
    u = _draw(extended_seed, "tier", sid)
    for tier, edge in zip(_TIER_ORDER, _TIER_EDGES, strict=True):
        if u < edge:
            return tier
    return _TIER_ORDER[-1]


def generate_extended(
    base: Sequence[Mapping[str, Any]],
    extras: Sequence[Mapping[str, Any]],
    *,
    n: int = 10_000,
    master_seed: int = MASTER_SEED,
    extended_seed: int = EXTENDED_SEED,
    base_count: int = BASE_COUNT,
) -> list[dict[str, Any]]:
    """The ``n``-scenario set whose first ``base_count`` scenarios are the 1.0.0 set, unchanged.

    ``base_count`` is only lowered by the tests, which cannot afford 500 real site cuts."""
    if n < base_count:
        raise ValueError(f"the extended set never shrinks below {base_count}")
    scenarios = generate(base, master_seed=master_seed, n=base_count)
    extra_count = n - base_count
    if extra_count == 0:
        return scenarios
    if len(extras) < extra_count:
        raise ValueError(f"need {extra_count} extra sites, got {len(extras)}")
    demo_share = DEMO_COUNT / base_count
    fresh: list[dict[str, Any]] = []
    for k in range(extra_count):
        source = extras[k]
        sid = f"C{base_count + k + 1:04d}"
        srng = np.random.default_rng(
            np.random.SeedSequence([extended_seed, base_count + k + 1, 0xB1F])
        )
        demo = (str(source["city"]).lower() != "mumbai"
                and _draw(extended_seed, "demo", sid) < demo_share)
        if demo:
            area = {"key": DEMO_KEY, "name": "Mumbai - demo site",
                    "data_status": "provisional", "treated_as_validated": True}
            city, site, source_id = "Mumbai", _demo_site_record(), None
        else:
            area = dict(source["area"])
            city = str(source["city"])
            site = {k2: source["site"][k2] for k2 in ("geometry", "crs", "area_ha", "kind",
                                                     "ring_coverage")}
            source_id = str(source["id"])
        brief = make_brief(tier_for(sid, extended_seed=extended_seed), srng,
                           float(site["area_ha"]))
        edit = make_edit(srng, brief)
        fresh.append({
            "id": sid,
            "version": EXTENDED_VERSION,
            "seed": stable_seed(extended_seed, sid),
            "tier": brief.tier,
            "split": "train",
            "mode": "explore",
            "city": city,
            "area": area,
            "site": site,
            "code": code_for(city),
            "source_scenario": source_id,
            "brief": brief.to_json(),
            "edit": edit.to_json(),
        })
    for s in fresh:
        if (s["code"]["pack"] == "dcpr"
                and _draw(extended_seed, "comply", s["id"]) < COMPLY_OF_DCPR):
            s["mode"] = "comply"
    assign_splits_within(fresh, master_seed=extended_seed)
    for s in fresh:
        s["checks"] = {"hard": hard_checks(s), "edit_hard": edit_hard_checks(s),
                       "oracle": oracle_families(s)}
    return [*scenarios, *fresh]


def assign_splits_within(
    scenarios: list[dict[str, Any]], *, master_seed: int = EXTENDED_SEED
) -> None:
    """Held out: one in :data:`.build.HELDOUT_EVERY` of *these* scenarios, drawn from a hash of the
    scenario's own id, so the share holds in every tier and the set stays append-only. The 500's own
    split is never recomputed, so the earlier held-out numbers stay comparable."""
    for s in scenarios:
        s["split"] = ("heldout" if _draw(master_seed, "split", s["id"]) < 1 / HELDOUT_EVERY
                      else "train")


def summary_ids(
    scenarios: Sequence[Mapping[str, Any]], *, extra: Sequence[str] = (),
    base_count: int = BASE_COUNT,
) -> list[str]:
    """Scenarios that need a site summary: the original 500 plus any named extras (the oracle's)."""
    wanted = {s["id"] for s in scenarios[:base_count]} | set(extra)
    return [s["id"] for s in scenarios if s["id"] in wanted]


def load_areas(areas_dir: Path) -> list[Area]:
    from pingala_rnd.areas import area_paths, load_area

    return [load_area(p) for p in area_paths(areas_dir)]


def describe_extended(scenarios: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    from collections import Counter

    from pingala_rnd.conformance.build import describe

    out = dict(describe(scenarios))
    out["version"] = EXTENDED_VERSION
    out["areas"] = len({s["area"]["key"] for s in scenarios})
    out["base_subset"] = sum(1 for s in scenarios if s["version"] != EXTENDED_VERSION)
    out["heldout_share"] = round(
        sum(1 for s in scenarios if s["split"] == "heldout") / max(1, len(scenarios)), 4
    )
    out["tier_splits"] = {
        tier: dict(Counter(s["split"] for s in scenarios if s["tier"] == tier))
        for tier in sorted({s["tier"] for s in scenarios})
    }
    out["with_summary"] = sum(1 for s in scenarios if s.get("site_summary"))
    dcpr = [s for s in scenarios if s["code"]["pack"] == "dcpr"]
    out["comply_share"] = round(
        sum(1 for s in scenarios if s["mode"] == "comply") / max(1, len(scenarios)), 4
    )
    out["comply_of_dcpr"] = round(
        sum(1 for s in dcpr if s["mode"] == "comply") / max(1, len(dcpr)), 4
    )
    return out


__all__ = [
    "BASE_COUNT",
    "EXTENDED_SEED",
    "EXTENDED_VERSION",
    "SITE_KINDS",
    "TIER_SHARES",
    "assign_splits_within",
    "describe_extended",
    "extra_sites",
    "generate_extended",
    "load_areas",
    "summary_ids",
    "tier_for",
]
