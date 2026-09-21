"""The measured form of a finished design (W3): the same quantities the library measures on real
places, taken from the variant's own geometry, so a design and a real place are compared like
for like.

- ``fsi``, ``coverage`` (footprints / site), ``open_share`` (UPS metrics);
- ``intersection_density`` (per km², kernel) and ``block_area_m2`` (mean block area);
- ``orientation_entropy``: Boeing's street orientation entropy with the library's own function
  (``pingala_analysis.form.network.orientation_entropy``, analysis 0.2.0) on the design's streets;
- the height distribution of the buildings (not podiums, not parking): mean, max, standard
  deviation, floors mean / max;
- ``pedestrian_share``: pedestrian street length / all street length;
- ``tower_share``: floor-area share in tower typologies (towers in a park, point blocks);
- ``court_blocks``: share of blocks with a courtyard (a courtyard block, a court open space or a
  courtyard house in it);
- ``uses``: floor-area share per use; plus parking on the street, central park, tree cover,
  public open and court shares, and the typology mix.
"""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Mapping
from typing import Any

from shapely.geometry import LineString, MultiLineString, shape

#: tower typologies (``pingala_kernel.typology``; a slab is tall but not a tower)
TOWER_TYPOLOGIES = ("tower_in_park", "point_block_on_podium")
COURTYARD_TYPOLOGIES = ("courtyard_house", "closed_perimeter_block")


def _lines(geom: Any) -> list[LineString]:
    if isinstance(geom, LineString):
        return [geom]
    if isinstance(geom, MultiLineString):
        return list(geom.geoms)
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, LineString)]


def _buildings(variant: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [
        b
        for b in variant.get("buildings", [])
        if b.get("structure", "building") != "podium" and b.get("use") != "parking"
    ]


def street_lines(variant: Mapping[str, Any]) -> list[LineString]:
    return [g for e in variant["network"]["edges"] for g in _lines(shape(e["geometry"]))]


def orientation_entropy(variant: Mapping[str, Any]) -> float:
    from pingala_analysis.form.network import orientation_entropy as library_entropy

    return float(library_entropy(street_lines(variant)))


def measure_form(variant: Mapping[str, Any]) -> dict[str, Any]:
    """Measured form of ``variant`` (numbers, plus ``uses`` and ``typology_mix`` dicts)."""
    metrics = variant["metrics"]
    bm = metrics.get("block_metrics") or {}
    bs = _buildings(variant)
    heights = [float(b["height_m"]) for b in bs] or [0.0]
    floors = [float(b.get("floors") or 1) for b in bs] or [0.0]
    gross: Counter[str] = Counter()
    tall = 0.0
    total_gross = 0.0
    for b in bs:
        area = shape(b["footprint"]).area * float(b.get("floors") or 1)
        gross[str(b.get("use"))] += area
        total_gross += area
        if b.get("typology") in TOWER_TYPOLOGIES:
            tall += area
    edges = variant["network"]["edges"]
    lengths = [(e.get("class"), sum(g.length for g in _lines(shape(e["geometry"])))) for e in edges]
    street_total = sum(v for _, v in lengths) or 1.0
    blocks = variant.get("blocks") or []
    parcel_block = {p["id"]: p.get("block_id") for p in variant.get("parcels") or []}
    court_blocks = {b["id"] for b in blocks if b.get("courtyard")}
    for b in bs:
        if b.get("typology") in COURTYARD_TYPOLOGIES and parcel_block.get(b.get("parcel_id")):
            court_blocks.add(str(parcel_block[b["parcel_id"]]))
    courts_by_space = [
        shape(s["geometry"])
        for s in variant.get("open_spaces") or []
        if str(s.get("id", "")).startswith("os-court-")
    ]
    if courts_by_space:
        for blk in blocks:
            g = shape(blk["geometry"])
            if any(g.intersects(c) for c in courts_by_space):
                court_blocks.add(blk["id"])
    open_detail = bm.get("open_space") or {}
    buildable = metrics.get("buildable") or {}
    mix = buildable.get("typology_mix") or {}
    if not mix and bs:
        count = Counter(str(b.get("typology") or "?") for b in bs)
        mix = {k: round(v / len(bs), 3) for k, v in sorted(count.items())}
    block_area = (
        statistics.fmean(shape(b["geometry"]).area for b in blocks)
        if blocks
        else float(bm.get("mean_block_area_m2") or 0.0)
    )
    return {
        "fsi": float(metrics["fsi_achieved"]),
        "coverage": float(bm.get("ground_coverage") or 0.0),
        "open_share": float(metrics["open_space_ratio"]),
        "intersection_density": float(bm.get("intersections_per_km2") or 0.0),
        "block_area_m2": float(block_area),
        "orientation_entropy": orientation_entropy(variant),
        "height_mean_m": statistics.fmean(heights),
        "height_max_m": max(heights),
        "height_std_m": statistics.pstdev(heights) if len(heights) > 1 else 0.0,
        "floors_mean": statistics.fmean(floors),
        "floors_max": max(floors),
        "pedestrian_share": sum(v for c, v in lengths if c == "pedestrian") / street_total,
        "on_street_parking": float((variant.get("parking") or {}).get("on_street", 0)),
        "central_park_m2": float(bm.get("central_park_m2") or 0.0),
        "tree_cover": float(bm.get("tree_cover_ratio") or 0.0),
        "public_share": float(open_detail.get("public_share", metrics["open_space_ratio"])),
        "court_share": float(open_detail.get("court_share") or 0.0),
        "court_blocks": len(court_blocks) / len(blocks) if blocks else 0.0,
        "tower_share": tall / total_gross if total_gross else 0.0,
        "buildings": float(len(bs)),
        "uses": {k: v / total_gross for k, v in sorted(gross.items())} if total_gross else {},
        "typology_mix": dict(sorted(mix.items())),
    }


__all__ = [
    "COURTYARD_TYPOLOGIES",
    "TOWER_TYPOLOGIES",
    "measure_form",
    "orientation_entropy",
    "street_lines",
]
