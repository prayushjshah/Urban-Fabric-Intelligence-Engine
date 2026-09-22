"""The conformance scenario set: 500 deterministic scenarios, versioned JSON, 20% held out.

Sites are the R&D loop's own (the 500 sites of ``scenarios.jsonl``, cut from the Data Hub areas
via the read-only copy), with the Mumbai demo site (``benchmarks/typology-sites/mumbai-demo``)
swapped in for :data:`DEMO_COUNT` of them. Briefs and edits come from :mod:`.grammar`; checks from
:mod:`.checks`. Mumbai sites keep the DCPR 2034 pack; about 15% of all scenarios run in Comply on
them, the rest in Explore. Other sites have no code pack and **no** user limits (the R&D loop's
generic FSI 4 / 90 m designer limits are dropped: they would cap the owner's FSI-8 / 250 m asks
with a limit no user set).

A scenario::

    {"id": "C0001", "version", "seed", "tier", "split": "train" | "heldout", "mode",
     "city", "area": {...}, "site": {...}, "code": {...}, "source_scenario": "S0123",
     "brief": {"tier", "text", "stated", "place", "place_name", "feel", "contradiction"},
     "edit": {"type", "text", "params"},
     "site_summary": {...},        # what the oracle is told about the site
     "checks": {"hard": [...], "edit_hard": [...], "oracle": [...]}}
"""

from __future__ import annotations

import hashlib
import json
import statistics
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from shapely.geometry import LineString, Polygon, shape

from pingala_rnd.areas import Area, Building, Street, load_area
from pingala_rnd.conformance import CONFORMANCE_VERSION, MASTER_SEED
from pingala_rnd.conformance.checks import edit_hard_checks, hard_checks, oracle_families
from pingala_rnd.conformance.grammar import TIER_COUNTS, make_brief, make_edit

DEMO_KEY = "mumbai-demo"
DEMO_COUNT = 12
COMPLY_SHARE = 0.15
HELDOUT_EVERY = 5
RING_M = 150.0


def stable_seed(*parts: object) -> int:
    digest = hashlib.sha256(":".join(map(str, parts)).encode()).digest()
    return int.from_bytes(digest[:8], "little") & 0x7FFF_FFFF_FFFF_FFFF


def repo_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "benchmarks" / "typology-sites").is_dir():
            return parent
    raise FileNotFoundError("repository root (benchmarks/typology-sites) not found")


def demo_site_json() -> dict[str, Any]:
    path = repo_root() / "benchmarks" / "typology-sites" / "mumbai-demo" / "site.json"
    return json.loads(path.read_text(encoding="utf-8"))


def demo_area() -> Area:
    """The Mumbai demo site's surroundings (its stored context: OSM streets and buildings) as an
    R&D area, so it goes through the same site pipeline as every other site."""
    site = demo_site_json()
    boundary = shape(site["boundary"])
    tile = boundary.envelope.buffer(400.0, join_style="mitre")
    area = Area(key=DEMO_KEY, name="Mumbai - demo site", city="Mumbai", crs=site["crs"],
                tile=tile, data_status="provisional", treated_as_validated=True)
    ctx = site.get("context") or {}
    # stored as UPS street classes; the R&D site pipeline reads OSM highway classes
    osm = {"arterial": "primary", "collector": "secondary", "local": "residential",
           "lane": "service", "pedestrian": "footway"}
    for s in [*(ctx.get("adjacent_roads") or []), *(ctx.get("streets") or [])]:
        geom = shape(s["geometry"])
        if isinstance(geom, LineString) and not geom.is_empty:
            cls = str(s.get("class") or "local")
            area.streets.append(Street(geom, float(s.get("width_m") or 6.0), osm.get(cls, cls)))
    for n in ctx.get("neighbours") or []:
        fp = shape(n["footprint"])
        if isinstance(fp, Polygon) and not fp.is_empty:
            area.buildings.append(Building(fp if fp.is_valid else fp.buffer(0),
                                           float(n.get("height_m") or 6.0),
                                           bool(n.get("height_estimated"))))
    return area


def area_loader(areas_dir: Path) -> Callable[[str], Area]:
    cache: dict[str, Area] = {}

    def load(key: str) -> Area:
        if key not in cache:
            cache[key] = demo_area() if key == DEMO_KEY else load_area(areas_dir / f"{key}.json")
        return cache[key]

    return load


def _geojson(poly: Any) -> dict[str, Any]:
    rings = [poly.exterior, *poly.interiors]
    return {"type": "Polygon",
            "coordinates": [[[round(x, 2), round(y, 2)] for x, y, *_ in r.coords] for r in rings]}


def code_for(city: str) -> dict[str, Any]:
    if city.strip().lower() == "mumbai":
        return {"pack": "dcpr", "zone": "residential",
                "note": "DCPR 2034 (Greater Mumbai); area type from the site's location"}
    return {"pack": "generic", "user_limits": {},
            "note": "No local code pack and no user limits (conformance: stated values rule)"}


def _demo_site_record() -> dict[str, Any]:
    site = demo_site_json()
    poly = shape(site["boundary"])
    return {"geometry": _geojson(poly), "crs": site["crs"], "area_ha": round(poly.area / 1e4, 3),
            "kind": "demo", "ring_coverage": 1.0}


def generate(base: Sequence[Mapping[str, Any]], *, master_seed: int = MASTER_SEED,
             n: int = 500) -> list[dict[str, Any]]:
    """The scenario set (without site summaries: :func:`add_summaries`)."""
    if len(base) < n:
        raise ValueError(f"need {n} base sites, got {len(base)}")
    rng = np.random.default_rng(np.random.SeedSequence([master_seed, 0xC0F]))
    sites = [dict(b) for b in base[:n]]
    others = [i for i, b in enumerate(sites) if str(b["city"]).lower() != "mumbai"]
    demo_idx = set(int(i) for i in rng.choice(others, size=min(DEMO_COUNT, len(others)),
                                              replace=False))
    counts = {t: round(c * n / 500) for t, c in TIER_COUNTS.items()}
    counts["numbers"] += n - sum(counts.values())
    tiers = [t for t, c in counts.items() for _ in range(c)]
    rng.shuffle(tiers)
    scenarios: list[dict[str, Any]] = []
    for i, b in enumerate(sites):
        sid = f"C{i + 1:04d}"
        srng = np.random.default_rng(np.random.SeedSequence([master_seed, i + 1, 0xB1F]))
        if i in demo_idx:
            area = {"key": DEMO_KEY, "name": "Mumbai - demo site", "data_status": "provisional",
                    "treated_as_validated": True}
            city, site = "Mumbai", _demo_site_record()
        else:
            area, city = dict(b["area"]), str(b["city"])
            site = {k: b["site"][k] for k in ("geometry", "crs", "area_ha", "kind",
                                               "ring_coverage")}
        brief = make_brief(tiers[i], srng, float(site["area_ha"]))
        edit = make_edit(srng, brief)
        scenarios.append({
            "id": sid,
            "version": CONFORMANCE_VERSION,
            "seed": stable_seed(master_seed, sid),
            "tier": brief.tier,
            "split": "train",
            "mode": "explore",
            "city": city,
            "area": area,
            "site": site,
            "code": code_for(city),
            "source_scenario": None if i in demo_idx else b["id"],
            "brief": brief.to_json(),
            "edit": edit.to_json(),
        })
    dcpr = [s for s in scenarios if s["code"]["pack"] == "dcpr"]
    want = min(len(dcpr), round(COMPLY_SHARE * n))
    order = sorted(dcpr, key=lambda s: stable_seed(master_seed, "comply", s["id"]))
    for s in order[:want]:
        s["mode"] = "comply"
    assign_splits(scenarios, master_seed=master_seed)
    for s in scenarios:
        s["checks"] = {"hard": hard_checks(s), "edit_hard": edit_hard_checks(s),
                       "oracle": oracle_families(s)}
    return scenarios


def assign_splits(scenarios: list[dict[str, Any]], *, master_seed: int = MASTER_SEED) -> None:
    """Held out: every fifth scenario per tier after a seeded shuffle (20%, every tier)."""
    by_tier: dict[str, list[dict[str, Any]]] = {}
    for s in scenarios:
        by_tier.setdefault(s["tier"], []).append(s)
    for tier in sorted(by_tier):
        group = sorted(by_tier[tier], key=lambda s: stable_seed(master_seed, "split", s["id"]))
        for k, s in enumerate(group):
            s["split"] = "heldout" if k % HELDOUT_EVERY == 0 else "train"


# ------------------------------------------------------------------------------ site summaries


def surroundings(area: Area, poly: Polygon) -> dict[str, Any]:
    """Buildings and streets within :data:`RING_M` of the site (from the area's data)."""
    from pingala_analysis.form.network import orientation_entropy

    from pingala_rnd.conformance.measure import street_pattern

    ring = poly.buffer(RING_M).difference(poly).intersection(area.tile)
    heights: list[float] = []
    covered = 0.0
    for b in area.buildings:
        if b.footprint.intersects(ring):
            heights.append(b.height_m)
            covered += b.footprint.intersection(ring).area
    window = poly.buffer(2 * RING_M)
    lines = []
    for s in area.streets:
        if s.geometry.intersects(window):
            part = s.geometry.intersection(window)
            lines += [g for g in getattr(part, "geoms", [part]) if isinstance(g, LineString)]
    entropy = float(orientation_entropy(lines)) if lines else 0.0
    return {
        "buildings": len(heights),
        "mean_height_m": round(statistics.fmean(heights), 1) if heights else None,
        "tallest_m": round(max(heights), 1) if heights else None,
        "coverage": round(covered / ring.area, 2) if ring.area > 0 else None,
        "street_pattern": street_pattern(entropy) if lines else "unknown",
    }


def summarise_site(
    scenario: Mapping[str, Any], area: Area, site: Mapping[str, Any]
) -> dict[str, Any]:
    """What the oracle is told: city, size, shape, surroundings, code baseline, mode (numbers
    and plain words only: no ids, files or clause text)."""
    from pingala_rnd.conformance.measure import site_caps
    from pingala_rnd.geometry import largest

    poly = largest(shape(site["boundary"]))
    rect = poly.minimum_rotated_rectangle if poly is not None else None
    dims = None
    if rect is not None and hasattr(rect, "exterior"):
        xs = list(rect.exterior.coords)
        sides = sorted({round(LineString([xs[k], xs[k + 1]]).length) for k in range(2)})
        dims = f"about {sides[0]} m x {sides[-1]} m"
    caps = site_caps(site)
    roads = site["context"].get("adjacent_roads") or []
    if caps["pack"] == "dcpr":
        parts = ["DCPR 2034 (Mumbai) applies"]
        if caps["code_fsi"] is not None:
            parts.append(f"base permissible FSI about {caps['code_fsi']:g}")
        if caps["code_height_m"] is not None:
            parts.append(f"height limited to about {caps['code_height_m']:g} m by street widths")
        code = "; ".join(parts)
    else:
        code = "no local code pack and no user limits"
    mode = scenario["mode"]
    return {
        "city": scenario["city"],
        "area_ha": round(float(site["area_ha"]), 2),
        "shape": {"parcel": "a single parcel", "lshape": "an L-shaped parcel",
                  "blocks": "several existing blocks", "demo": "an irregular parcel"}.get(
                      scenario["site"].get("kind"), "a parcel"),
        "dimensions": dims,
        "adjacent_roads": len(roads),
        "widest_adjacent_road_m": max((float(r.get("width_m") or 0) for r in roads), default=None),
        "surroundings": surroundings(area, poly) if poly is not None else {},
        "code": code,
        "mode": mode,
        "mode_meaning": "code limits are binding" if mode == "comply"
        else "the code is reported as a baseline, not applied",
    }


def add_summaries(scenarios: list[dict[str, Any]], areas_dir: Path,
                  progress: Callable[[str], None] | None = None) -> None:
    from pingala_rnd.pipeline import build_site

    load = area_loader(areas_dir)
    for s in scenarios:
        if s.get("site_summary"):
            continue
        area = load(s["area"]["key"])
        try:
            site = build_site(s, area)
            s["site_summary"] = summarise_site(s, area, site)
        except Exception as exc:  # recorded; the runner will report the same failure
            s["site_summary"] = {"city": s["city"], "area_ha": s["site"]["area_ha"],
                                 "error": f"{type(exc).__name__}: {exc}"[:200]}
        if progress:
            progress(s["id"])


def save(scenarios: Sequence[Mapping[str, Any]], path: Path) -> str:
    """Write the set (one JSON document, sorted keys); returns its sha256."""
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"version": CONFORMANCE_VERSION, "count": len(scenarios),
                       "scenarios": list(scenarios)}, ensure_ascii=False, sort_keys=True,
                      indent=1)
    path.write_text(body + "\n", encoding="utf-8", newline="\n")
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def load(path: Path) -> list[dict[str, Any]]:
    return list(json.loads(path.read_text(encoding="utf-8"))["scenarios"])


def describe(scenarios: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    return {
        "count": len(scenarios),
        "tiers": dict(Counter(s["tier"] for s in scenarios)),
        "splits": dict(Counter(s["split"] for s in scenarios)),
        "modes": dict(Counter(s["mode"] for s in scenarios)),
        "codes": dict(Counter(s["code"]["pack"] for s in scenarios)),
        "cities": len({s["city"] for s in scenarios}),
        "demo_site": sum(1 for s in scenarios if s["area"]["key"] == DEMO_KEY),
        "edits": dict(Counter(s["edit"]["type"] for s in scenarios)),
        "places": dict(Counter(s["brief"]["place"] for s in scenarios if s["brief"]["place"])),
        "hard_checks": sum(len(s["checks"]["hard"]) + len(s["checks"]["edit_hard"])
                           for s in scenarios),
    }


__all__ = [
    "DEMO_KEY",
    "add_summaries",
    "area_loader",
    "assign_splits",
    "demo_area",
    "describe",
    "generate",
    "load",
    "save",
    "summarise_site",
]
