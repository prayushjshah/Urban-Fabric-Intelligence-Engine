"""What a design delivers, measured from the variant JSON (and the intent it was made from).

Every number here maps to a field the kernel writes (see ``docs/rnd/conformance-spec.md``):

- ``metrics.fsi_achieved``, ``metrics.built_area_m2``, ``metrics.built_area_by_use``,
  ``metrics.open_space_ratio``;
- ``metrics.block_metrics``: ``typology``, ``fsi_shortfall`` (goal, text), ``volume.plots_at_cap``,
  ``parking.car_free``, ``ground_coverage``;
- ``buildings[]`` (not podiums, not parking): ``height_m``, ``floors``, ``typology``, footprint;
- ``network.edges[]``: ``class``, ``row_width_m``, geometry (street orientation entropy);
- ``blocks[]`` geometry (mean block area), ``parking.on_street``;
- ``previews.as_designed.spacing_violations`` and ``metrics.buildable.spacing_violations`` /
  ``street_issues``;
- ``constraint_report``: ``passed``, ``violations``, ``baseline`` (Explore: the code as a delta).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping
from typing import Any

from shapely.geometry import shape

#: street orientation entropy (normalised, Boeing): grid <= GRID_MAX < mixed < ORGANIC_MIN <=
#: organic. A perfect grid is ln4/ln36 = 0.387; order phi = 0.35 at 0.881 and 0.10 at 0.968.
GRID_MAX = 0.881
ORGANIC_MIN = 0.968
#: smallest right-of-way any street may have (a lane a fire engine can't use is not a street)
MIN_ROW_M = 3.0


def street_pattern(entropy: float) -> str:
    if entropy <= 0:
        return "none"
    if entropy <= GRID_MAX:
        return "grid"
    if entropy >= ORGANIC_MIN:
        return "organic"
    return "mixed"


def orientation_order(entropy: float) -> float:
    """Boeing's orientation order phi from the normalised entropy (1 = perfect grid)."""
    h = entropy * math.log(36)
    hg, hmax = math.log(4), math.log(36)
    return round(1 - ((h - hg) / (hmax - hg)) ** 2, 4)


def _buildings(variant: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [
        b
        for b in variant.get("buildings") or []
        if b.get("structure", "building") != "podium" and b.get("use") != "parking"
    ]


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, int | float) and not isinstance(x, bool) else None


def _pvalue(intent: Mapping[str, Any] | None, group: str, name: str) -> Any:
    node = ((intent or {}).get(group) or {}).get(name)
    return node.get("value") if isinstance(node, dict) else None


def _psource(intent: Mapping[str, Any] | None, group: str, name: str) -> str | None:
    node = ((intent or {}).get(group) or {}).get(name)
    if not isinstance(node, dict):
        return None
    return (node.get("provenance") or {}).get("source")


def site_caps(site: Mapping[str, Any]) -> dict[str, Any]:
    """The code's FSI and height caps on the site (``None`` when no code pack sets them)."""
    fsi = [float(c["value"]) for c in site.get("hard_constraints") or []
           if c["kind"] == "fsi_max" and c["provenance"]["source"] == "code"
           and isinstance(c.get("value"), int | float)]
    height = [float(c["value"]) for c in site.get("hard_constraints") or []
              if c["kind"] == "height_max" and c["provenance"]["source"] == "code"
              and isinstance(c.get("value"), int | float)]
    # a height that depends on the design (DCPR: by the width of the street a building faces)
    # is checked by the kernel per building; only a fixed code height caps the whole site
    fixed = [float(c["value"]) for c in site.get("hard_constraints") or []
             if c["kind"] == "height_max" and c["provenance"]["source"] == "code"
             and not c.get("depends_on_design") and isinstance(c.get("value"), int | float)]
    return {
        "code_fsi": min(fsi) if fsi else None,
        "code_height_m": min(height) if height else None,
        "code_height_fixed_m": min(fixed) if fixed else None,
        "pack": (site.get("code_pack") or {}).get("id"),
        "site_area_m2": float(site.get("area_ha") or 0) * 10_000,
    }


def _on_street_share(intent: Mapping[str, Any]) -> float | None:
    parking = (intent.get("mobility") or {}).get("parking")
    mix = parking.get("type_mix") if isinstance(parking, dict) else None
    node = mix.get("on_street") if isinstance(mix, dict) else None
    return _num(node.get("value")) if isinstance(node, dict) else None


def intent_facts(intent: Mapping[str, Any] | None) -> dict[str, Any]:
    if not intent:
        return {}
    basis = ((intent.get("massing") or {}).get("fsi_basis") or {})
    blocks_lo = _num(_pvalue(intent, "blocks", "size_min"))
    blocks_hi = _num(_pvalue(intent, "blocks", "size_max"))
    reading = intent.get("brief_reading") or {}
    return {
        "fsi_target": _num(_pvalue(intent, "massing", "fsi_target")),
        "fsi_source": _psource(intent, "massing", "fsi_target"),
        "fsi_tier": basis.get("tier"),
        "height_max_m": _num(_pvalue(intent, "massing", "height_max")),
        "height_max_source": _psource(intent, "massing", "height_max"),
        "height_mean_m": _num(_pvalue(intent, "massing", "height_mean")),
        "ground_coverage": _num(_pvalue(intent, "massing", "ground_coverage")),
        "open_space_ratio": _num(_pvalue(intent, "open_space", "ratio")),
        "open_space_source": _psource(intent, "open_space", "ratio"),
        "car_access": _pvalue(intent, "mobility", "car_access_level"),
        "pedestrian_only_share": _num(_pvalue(intent, "mobility", "pedestrian_only_share")),
        "on_street_share": _on_street_share(intent),
        "organicness": _num(_pvalue(intent, "network", "organicness")),
        # RFC-0020: named-place form (recorded, not scored by the oracle in version 1.0.0)
        "corner_chamfer_m": _num(_pvalue(intent, "blocks", "corner_chamfer_m")),
        "superblock": _pvalue(intent, "network", "superblock"),
        # the density hierarchy's chain (RFC-0018): which tier and key set the FSI, e.g. a
        # named place (``secondary:place=used``)
        "fsi_chain": [f"{s.get('tier')}:{s.get('key')}={s.get('status')}"
                      for s in (basis.get("chain") or [])][:8],
        "block_size_m2": (blocks_lo + blocks_hi) / 2 if blocks_lo and blocks_hi else None,
        "precedents": [p.get("name") for p in intent.get("precedents") or []][:3],
        "conflicts": [
            {"kind": c.get("kind"), "rule_kind": c.get("rule_kind"),
             "message": str(c.get("message", ""))[:240]}
            for c in intent.get("conflicts") or []
        ],
        "signals": (reading.get("signals") or {}),
        "reader": reading.get("reader"),
        "mode": intent.get("mode"),
    }


def measure_variant(
    variant: Mapping[str, Any], intent: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The delivered numbers of one variant (plain JSON)."""
    from pingala_generator.scoring.form import measure_form

    metrics = variant.get("metrics") or {}
    bm = metrics.get("block_metrics") or {}
    buildable = metrics.get("buildable") or {}
    bs = _buildings(variant)
    form = measure_form(variant)
    gross: Counter[str] = Counter()
    for b in bs:
        gross[str(b.get("typology") or "?")] += shape(b["footprint"]).area * float(
            b.get("floors") or 1
        )
    total = sum(gross.values()) or 1.0
    typology_mix = {k: round(v / total, 3) for k, v in gross.most_common()}
    dominant = next(iter(typology_mix), None) if gross else None
    edges = (variant.get("network") or {}).get("edges") or []
    narrow = [e.get("id") for e in edges if float(e.get("row_width_m") or 0) < MIN_ROW_M]
    designed = (variant.get("previews") or {}).get("as_designed") or {}
    spacing = max(
        int(designed.get("spacing_violations") or 0), int(buildable.get("spacing_violations") or 0)
    )
    cr = variant.get("constraint_report") or {}
    base = cr.get("baseline") or {}
    shortfall = bm.get("fsi_shortfall") or {}
    volume = bm.get("volume") or {}
    by_use = metrics.get("built_area_by_use") or {}
    residential = sum(float(v) for k, v in by_use.items() if k in ("residential", "mixed"))
    heights_ok = bool(bs) and all(
        float(b.get("height_m") or 0) > 0 and int(b.get("floors") or 0) >= 1 for b in bs
    )
    entropy = float(form["orientation_entropy"])
    parking = variant.get("parking") or {}
    return {
        "fsi": float(metrics.get("fsi_achieved") or 0.0),
        "built_area_m2": float(metrics.get("built_area_m2") or 0.0),
        "residential_area_m2": round(residential, 1),
        "height_max_m": float(form["height_max_m"]),
        "height_mean_m": round(float(form["height_mean_m"]), 2),
        "floors_max": int(form["floors_max"]),
        "open_share": float(metrics.get("open_space_ratio") or 0.0),
        "coverage": float(form["coverage"]),
        "block_area_m2": round(float(form["block_area_m2"]), 1),
        "blocks": len(variant.get("blocks") or []),
        "orientation_entropy": round(entropy, 4),
        "orientation_order": orientation_order(entropy) if entropy > 0 else None,
        "street_pattern": street_pattern(entropy),
        "pedestrian_share": round(float(form["pedestrian_share"]), 4),
        "on_street_parking": int(parking.get("on_street") or 0),
        "car_free_flag": bool((bm.get("parking") or {}).get("car_free")),
        "typology": bm.get("typology"),
        "typology_dominant": dominant,
        "typology_mix": typology_mix,
        "tower_share": round(float(form["tower_share"]), 3),
        "court_blocks": round(float(form["court_blocks"]), 3),
        "tree_cover": round(float(form["tree_cover"]), 3),
        "buildings": len(bs),
        "heights_ok": heights_ok,
        "spacing_violations": spacing,
        "street_issues": int(buildable.get("street_issues") or 0),
        "edges": len(edges),
        "narrow_edges": len(narrow),
        "passed": bool(cr.get("passed")),
        "violations": len(cr.get("violations") or []),
        "violation_kinds": sorted({str(v.get("kind")) for v in cr.get("violations") or []}),
        "baseline": {
            "pack": base.get("pack"),
            "status": base.get("status"),
            "fsi_permissible": base.get("fsi_permissible"),
            "items": len(base.get("items") or []),
        }
        if base
        else None,
        "fsi_goal": _num(shortfall.get("goal_fsi")),
        "shortfall_text": shortfall.get("text"),
        "plots_at_cap": dict(volume.get("plots_at_cap") or {}),
        "mode": variant.get("mode"),
        "corner_chamfer_m": _num((bm.get("blocks_detail") or {}).get("corner_chamfer_m"))
        or _num(_pvalue(intent, "blocks", "corner_chamfer_m")),
        "superblock": _pvalue(intent, "network", "superblock"),
        "content_hash": variant.get("content_hash"),
    }


__all__ = [
    "GRID_MAX",
    "MIN_ROW_M",
    "ORGANIC_MIN",
    "intent_facts",
    "measure_variant",
    "orientation_order",
    "site_caps",
    "street_pattern",
]
