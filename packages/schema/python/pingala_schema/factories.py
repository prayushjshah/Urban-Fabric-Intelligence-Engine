"""Deterministic factories producing schema-valid UPS objects.

Used for canonical fixtures, module mocks and tests. Geometry is in a projected CRS (metres):
EPSG:32643 (UTM 43N, covers Pune / Maharashtra) unless stated.
"""

from __future__ import annotations

import hashlib
import json
import random
from typing import Any

CRS = "EPSG:32643"
ORIGIN = (373_000.0, 2_046_000.0)  # Pune (Kasba Peth area), UTM 43N

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def fid(label: str) -> str:
    """Stable ULID-shaped id derived from a label (fixtures only)."""
    n = int.from_bytes(hashlib.sha256(label.encode()).digest()[:16], "big")  # 128 bits, like a ULID
    chars = []
    for _ in range(26):
        n, r = divmod(n, 32)
        chars.append(_CROCKFORD[r])
    return "".join(reversed(chars))


def sha(label: str) -> str:
    return "sha256:" + hashlib.sha256(label.encode()).hexdigest()


def _rect(x: float, y: float, w: float, h: float) -> dict[str, Any]:
    ring = [[x, y], [x + w, y], [x + w, y + h], [x, y + h], [x, y]]
    return {"type": "Polygon", "coordinates": [[[round(a, 3), round(b, 3)] for a, b in ring]]}


def _line(*pts: tuple[float, float]) -> dict[str, Any]:
    return {"type": "LineString", "coordinates": [[round(a, 3), round(b, 3)] for a, b in pts]}


def prov_default(note: str = "UPS default") -> dict[str, Any]:
    return {"source": "default", "note": note}


def prov_precedent(weights: dict[str, float]) -> dict[str, Any]:
    return {
        "source": "precedent",
        "precedent_refs": [{"sample_id": fid(k), "weight": v} for k, v in weights.items()],
    }


def prov_code(pack: str, clause: str) -> dict[str, Any]:
    return {"source": "code", "code_ref": {"pack": pack, "clause": clause}}


BLEND = {"sample:siena": 0.7, "sample:barcelona-eixample": 0.3}


def pn(value: float, unit: str, prov: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"value": value, "unit": unit, "provenance": prov or prov_precedent(BLEND), "locked": False}


def pe(value: str, prov: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"value": value, "provenance": prov or prov_precedent(BLEND), "locked": False}


def version_stamp() -> dict[str, Any]:
    return {
        "schema": "1.0.0",
        "kernel": "0.1.0",
        "analysis_catalogue": "0.1.0",
        "perception_model": "mock",
        "intent_model": "mock",
        "codepack": "udcpr-2020.1",
    }


# ---------------------------------------------------------------------------------------------
# Knowledge objects


def dataset_record(label: str, kind: str = "streets") -> dict[str, Any]:
    return {
        "id": fid(f"dataset:{label}:{kind}"),
        "source_id": "osm",
        "kind": kind,
        "access_mode": "bulk_download",
        "licence": "ODbL-1.0",
        "terms_url": "https://www.openstreetmap.org/copyright",
        "attribution": "© OpenStreetMap contributors",
        "acquired_at": "2026-09-01T00:00:00Z",
        "checksum": sha(f"dataset:{label}:{kind}"),
        "storage_uri": f"s3://pingala/raw/{label}/{kind}.parquet",
        "derived_only": False,
    }


SEED_SAMPLES: list[dict[str, Any]] = [
    {"key": "siena", "name": "Siena — Terzo di Città", "city": "Siena", "country": "IT", "region": "europe",
     "climate": "Csa", "styles": ["medieval", "organic", "hill-town"], "era": ["medieval"]},
    {"key": "barcelona-eixample", "name": "Barcelona — Eixample", "city": "Barcelona", "country": "ES",
     "region": "europe", "climate": "Csa", "styles": ["grid", "perimeter-block", "chamfered"], "era": ["19th-century"]},
    {"key": "pune-kasba", "name": "Pune — Kasba Peth", "city": "Pune", "country": "IN", "region": "south_asia",
     "climate": "Aw", "styles": ["peth", "wada", "organic", "fine-grain"], "era": ["maratha", "colonial"]},
    {"key": "ahmedabad-pol", "name": "Ahmedabad — Pol houses", "city": "Ahmedabad", "country": "IN",
     "region": "south_asia", "climate": "BSh", "styles": ["pol", "courtyard", "organic"], "era": ["sultanate", "mughal"]},
    {"key": "kyoto-machiya", "name": "Kyoto — Machiya district", "city": "Kyoto", "country": "JP",
     "region": "east_asia", "climate": "Cfa", "styles": ["grid", "machiya", "fine-grain"], "era": ["edo"]},
    {"key": "marrakech-medina", "name": "Marrakech — Medina", "city": "Marrakech", "country": "MA",
     "region": "africa", "climate": "BSh", "styles": ["medina", "courtyard", "organic"], "era": ["medieval"]},
]


def city_sample(key: str = "siena") -> dict[str, Any]:
    meta = next(s for s in SEED_SAMPLES if s["key"] == key)
    return {
        "id": fid(f"sample:{key}"),
        "name": meta["name"],
        "city": meta["city"],
        "country": meta["country"],
        "region": meta["region"],
        "climate_zone": meta["climate"],
        "era_tags": meta["era"],
        "style_tags": meta["styles"],
        "tile": _rect(0, 0, 500, 500),
        "local_crs": CRS,
        "area_ha": 25.0,
        "datasets": [dataset_record(key, k) for k in ("streets", "footprints", "heights")],
        "coverage": {"height_pct": 0.93, "imagery_pct": 0.8, "pricing_available": False,
                     "heights_estimated_flagged": True},
        "status": "indexed",
    }


def analysis(analysis_id: str = "form.block.mean_area", unit: str = "m2") -> dict[str, Any]:
    return {
        "id": analysis_id,
        "version": "0.1.0",
        "category": "form",
        "title": "Mean block area",
        "inputs": ["blocks"],
        "output_kind": "scalar",
        "unit": unit,
        "normalisation": {"method": "log_minmax", "params": {"min": 100, "max": 100000}},
        "cost_class": "cpu_light",
    }


def metric_value(subject: str = "sample:siena", value: float = 2400.0) -> dict[str, Any]:
    return {
        "subject_id": fid(subject),
        "analysis_id": "form.block.mean_area",
        "analysis_version": "0.1.0",
        "scalar": value,
        "estimated": False,
        "confidence": 0.95,
    }


def form_vector(subject: str = "sample:siena", n: int = 16) -> dict[str, Any]:
    rng = random.Random(subject)
    return {
        "subject_id": fid(subject),
        "features": [round(rng.random(), 4) for _ in range(n)],
        "feature_index_version": "0.1.0",
        "estimated_mask": [False] * n,
        "version_stamp": version_stamp(),
    }


def feel_vector(subject: str = "sample:siena") -> dict[str, Any]:
    rng = random.Random("feel:" + subject)
    keys = ["enclosure", "complexity", "legibility", "human_scale", "transparency", "imageability",
            "safety", "liveliness"]
    return {
        "subject_id": fid(subject),
        "scores": {k: round(rng.uniform(0.3, 0.95), 3) for k in keys},
        "facade": {"wwr_by_level": [0.35, 0.25, 0.2], "bay_width": 4.5, "rhythm": "syncopated",
                   "materials": ["brick", "stone", "plaster"], "ground_floor_activity": 0.7},
        "description": "Tightly enclosed, winding streets with continuous brick street walls and small piazzas.",
        "confidence": 0.8,
        "version_stamp": version_stamp(),
    }


def fabric_fingerprint(key: str = "siena") -> dict[str, Any]:
    subject = f"sample:{key}"
    return {
        "subject_id": fid(subject),
        "name": next(s["name"] for s in SEED_SAMPLES if s["key"] == key),
        "headline_metrics": [
            {"analysis_id": "form.block.mean_area", "label": "Typical block", "value": 2400, "unit": "m²", "estimated": False},
            {"analysis_id": "form.street.median_width", "label": "Typical street width", "value": 6.5, "unit": "m", "estimated": False},
            {"analysis_id": "form.height.mean", "label": "Average height", "value": 14, "unit": "m", "estimated": True},
            {"analysis_id": "form.fsi", "label": "Built intensity (FSI)", "value": 2.1, "unit": "", "estimated": False},
        ],
        "groups": {"form": [metric_value(subject)]},
        "form": form_vector(subject),
        "feel": feel_vector(subject),
    }


# ---------------------------------------------------------------------------------------------
# Site


SITE_W, SITE_H = 400.0, 300.0  # 12 ha


def site_context(label: str = "GS-01", status: str = "constrained") -> dict[str, Any]:
    x0, y0 = ORIGIN
    ctx: dict[str, Any] = {
        "id": fid(f"site:{label}"),
        "project_id": fid("project:demo"),
        "source_file": {"format": "dxf", "uri": f"s3://pingala/uploads/{label}/boundary.dxf",
                        "checksum": sha(f"upload:{label}")},
        "boundary": _rect(x0, y0, SITE_W, SITE_H),
        "crs": CRS,
        "area_ha": round(SITE_W * SITE_H / 10_000, 3),
        "repairs": [{"type": "closed_ring", "description": "Closed a 0.4 m gap at the north-east corner."}],
        "confirmed_by_user": status in ("confirmed", "constrained"),
        "context": {
            "adjacent_roads": [
                {"geometry": _line((x0 - 50, y0 - 9), (x0 + SITE_W + 50, y0 - 9)), "width_m": 18.0,
                 "width_estimated": False, "class": "arterial", "name": "Bajirao Road"},
                {"geometry": _line((x0 - 6, y0), (x0 - 6, y0 + SITE_H)), "width_m": 12.0,
                 "width_estimated": True, "class": "collector"},
            ],
            "access_points": [
                {"type": "Point", "coordinates": [x0 + SITE_W / 2, y0]},
                {"type": "Point", "coordinates": [x0, y0 + SITE_H / 2]},
            ],
            "neighbours": [],
            "trees": [],
            "easements": [],
        },
        "code_pack": {"id": "udcpr", "version": "2020.1", "zone": "residential", "inputs": {"road_width_m": 18}},
        "user_limits": {"height_max_m": 45},
        "hard_constraints": [
            {"id": fid(f"hc:{label}:fsi"), "kind": "fsi_max", "value": 2.5, "unit": "ratio",
             "applies_to": {"scope": "site"}, "provenance": prov_code("udcpr", "Table 6-G (road width 18–24 m)")},
            {"id": fid(f"hc:{label}:height"), "kind": "height_max", "value": 45, "unit": "m",
             "applies_to": {"scope": "site"},
             "provenance": {"source": "user", "user_ref": {"user_id": fid("user:designer")}},
             "strictest_of": [fid(f"hc:{label}:height:code")]},
            {"id": fid(f"hc:{label}:setback"), "kind": "setback_front", "value": 3.0, "unit": "m",
             "applies_to": {"scope": "road_class", "road_class": "arterial"},
             "provenance": prov_code("udcpr", "Reg. 6.4.1")},
        ],
        "buildable_envelope": {
            "footprint": {"type": "MultiPolygon", "coordinates": [_rect(x0 + 3, y0 + 3, SITE_W - 6, SITE_H - 6)["coordinates"]]},
            "height_cap_m": 45,
        },
        "status": status,
    }
    if status not in ("constrained",):
        for k in ("hard_constraints",):
            ctx[k] = []
        ctx.pop("buildable_envelope")
    return ctx


# ---------------------------------------------------------------------------------------------
# Intent


def design_intent(label: str = "GS-01", status: str = "awaiting_review") -> dict[str, Any]:
    levels = {"arterial": 24.0, "collector": 15.0, "local": 9.0, "lane": 5.0, "pedestrian": 4.0}
    return {
        "id": fid(f"intent:{label}"),
        "project_id": fid("project:demo"),
        "brief_id": fid(f"brief:{label}"),
        "site_context_id": fid(f"site:{label}"),
        "status": status,
        "summary": ("A medieval-feeling core of narrow, winding lanes and small squares, stitched to a "
                    "wider modern street that carries cars along the edge."),
        "headline": {"density": pe("medium"), "height": pe("mid"), "street_character": pe("intimate")},
        "precedents": [
            {"sample_id": fid("sample:siena"), "name": "Siena — Terzo di Città", "similarity": 0.86, "weight": 0.7},
            {"sample_id": fid("sample:barcelona-eixample"), "name": "Barcelona — Eixample", "similarity": 0.71, "weight": 0.3},
            {"sample_id": fid("sample:ahmedabad-pol"), "name": "Ahmedabad — Pol houses", "similarity": 0.64, "weight": 0.0},
        ],
        "network": {
            "hierarchy_levels": pn(4, "count"),
            "row_width_by_level": {k: pn(v, "m") for k, v in levels.items()},
            "carriageway_split": {"arterial": pn(0.65, "share"), "local": pn(0.5, "share")},
            "intersection_spacing": pn(70, "m"),
            "block_perimeter_max": pn(320, "m"),
            "connectivity_index": pn(0.72, "share"),
            "organicness": pn(0.6, "share"),
            "dead_end_ratio": pn(0.05, "share"),
        },
        "mobility": {
            "car_access_level": pe("limited"),
            "one_way_ratio": pn(0.4, "share"),
            "pedestrian_only_share": pn(0.3, "share"),
            "cycle_network": pe("shared"),
            "transit_stops": pn(2, "count"),
            "parking": {"ratio_per_100m2": pn(1.0, "spaces_per_100m2", prov_code("udcpr", "Table 8-A")),
                        "type_mix": {"on_street": pn(0.1, "share"), "podium": pn(0.2, "share"),
                                     "basement": pn(0.7, "share")}},
        },
        "blocks": {
            "size_min": pn(900, "m2"), "size_max": pn(4800, "m2"),
            "shape_irregularity": pn(0.55, "share"),
            "parcel_frontage": pn(9, "m"), "parcel_depth": pn(22, "m"),
            "grain": pe("fine"), "courtyard_presence": pn(0.4, "share"),
        },
        "massing": {
            "fsi_target": pn(2.3, "ratio"), "ground_coverage": pn(0.55, "share"),
            "height_min": pn(9, "m"), "height_max": pn(24, "m"), "height_mean": pn(15, "m"),
            "height_variance": pn(4, "m"), "height_field_type": pe("attractor"),
            "stepback_rules": [{"above_m": 18, "depth_m": 3}],
            "building_depth": pn(14, "m"),
        },
        "attractors": [{
            "id": fid(f"attractor:{label}:plaza"), "type": "plaza", "location_rule": "centroid",
            "influence_radius": pn(120, "m"), "falloff_curve": {"shape": "gaussian", "params": {"sigma": 60}},
            "provenance": prov_precedent(BLEND), "locked": False,
        }],
        "street_edge": {
            "wall_continuity": pn(0.85, "share"), "build_to_line": pn(0, "m"), "setback": pn(3, "m", prov_code("udcpr", "Reg. 6.4.1")),
            "hw_ratio": pn(1.6, "ratio"), "arcade": pe("partial"), "active_frontage_share": pn(0.6, "share"),
        },
        "facade": {
            "wwr_ground": pn(0.55, "share"), "wwr_middle": pn(0.3, "share"), "wwr_top": pn(0.25, "share"),
            "bay_width": pn(4.5, "m"), "vertical_rhythm": pe("syncopated"),
            "base_floors": pn(1, "floors"), "top_floors": pn(1, "floors"), "roof_form": pe("mixed"),
            "material_palette": ["brick", "lime plaster", "stone"],
        },
        "open_space": {
            "ratio": pn(0.15, "share"), "hierarchy": ["plaza", "pocket"],
            "tree_cover_target": pn(0.2, "share"), "nmt_network": pe("continuous"),
        },
        "feel_targets": {k: pn(v, "score") for k, v in {
            "enclosure": 0.8, "complexity": 0.7, "legibility": 0.6, "human_scale": 0.85,
            "transparency": 0.5, "liveliness": 0.75}.items()},
        "conflicts": [{
            "id": fid(f"conflict:{label}:lane"), "kind": "brief_vs_code",
            "message": ("Medieval lanes in the precedents are about 3 m wide, but local code needs at least "
                        "4.5 m for access. Lanes will be 5 m wide."),
            "affected_params": ["/network/row_width_by_level/lane"],
            "resolution": "auto_resolved_by_constraint",
        }],
        "locks": [],
        "assumptions": ["Mostly residential with shops on the main streets.",
                        "Cars reach every block edge but not the inner lanes."],
        "version_stamp": version_stamp(),
    }


# ---------------------------------------------------------------------------------------------
# Variant


def design_variant(label: str = "GS-01", seed: int = 42) -> dict[str, Any]:
    """A small, deterministic grid-with-plaza layout on the fixture site (mock geometry)."""
    rng = random.Random(seed)
    x0, y0 = ORIGIN
    edges: list[dict[str, Any]] = [{
        "id": "e-arterial", "geometry": _line((x0, y0 + 12), (x0 + SITE_W, y0 + 12)), "class": "arterial",
        "row_width_m": 24.0, "carriageway_m": 15.6, "footpath_m": 4.2, "one_way": False, "locked": False,
        "rule_refs": ["R-NET-1"],
    }]
    cols, rows = 4, 3
    cw, rh = SITE_W / cols, (SITE_H - 24) / rows
    for i in range(1, cols):
        edges.append({"id": f"e-local-v{i}", "geometry": _line((x0 + i * cw, y0 + 24), (x0 + i * cw, y0 + SITE_H)),
                      "class": "local" if i != 2 else "lane", "row_width_m": 9.0 if i != 2 else 5.0,
                      "carriageway_m": 4.5 if i != 2 else 0.0, "footpath_m": 2.25 if i != 2 else 2.5,
                      "one_way": i == 1, "locked": False, "rule_refs": ["R-NET-2"]})
    for j in range(1, rows):
        edges.append({"id": f"e-local-h{j}", "geometry": _line((x0, y0 + 24 + j * rh), (x0 + SITE_W, y0 + 24 + j * rh)),
                      "class": "local", "row_width_m": 9.0, "carriageway_m": 4.5, "footpath_m": 2.25,
                      "one_way": False, "locked": False, "rule_refs": ["R-NET-2"]})

    blocks, parcels, buildings, open_spaces = [], [], [], []
    built_by_use: dict[str, float] = {}
    plaza_cell = (1, 1)
    for i in range(cols):
        for j in range(rows):
            bx, by = x0 + i * cw + 5, y0 + 24 + j * rh + 5
            bw, bh = cw - 10, rh - 10
            bid = f"b-{i}-{j}"
            blocks.append({"id": bid, "geometry": _rect(bx, by, bw, bh), "courtyard": (i + j) % 2 == 0})
            if (i, j) == plaza_cell:
                open_spaces.append({"id": "os-plaza", "geometry": _rect(bx, by, bw, bh), "kind": "plaza"})
                continue
            for k in range(4):
                pid = f"p-{i}-{j}-{k}"
                px, py = bx + (k % 2) * bw / 2, by + (k // 2) * bh / 2
                pw, ph = bw / 2, bh / 2
                parcels.append({"id": pid, "block_id": bid, "geometry": _rect(px, py, pw, ph),
                                "frontage_m": round(pw, 2), "depth_m": round(ph, 2)})
                dist = abs(i - plaza_cell[0]) + abs(j - plaza_cell[1])
                floors = max(2, 6 - dist + rng.randint(-1, 1))
                use = "mixed" if j == 0 else "residential"
                fw, fh = pw - 4, ph - 4
                buildings.append({
                    "id": f"bl-{i}-{j}-{k}", "parcel_id": pid, "footprint": _rect(px + 2, py + 2, fw, fh),
                    "height_m": floors * 3.2, "floors": floors, "use": use,
                    "stepbacks": [{"above_m": 18, "depth_m": 3}] if floors * 3.2 > 18 else [],
                    "arcade": j == 0,
                    "facade": {"wwr_ground": 0.55, "wwr_middle": 0.3, "wwr_top": 0.25, "bay_width_m": 4.5,
                               "base_floors": 1, "top_floors": 1, "roof_form": "flat" if floors > 5 else "pitched"},
                    "rule_refs": ["R-MAS-1", "R-FAC-1"],
                })
                built_by_use[use] = built_by_use.get(use, 0.0) + fw * fh * floors

    built = round(sum(built_by_use.values()), 1)
    site_area = SITE_W * SITE_H
    variant: dict[str, Any] = {
        "id": fid(f"variant:{label}:{seed}"),
        "intent_id": fid(f"intent:{label}"),
        "site_context_id": fid(f"site:{label}"),
        "seed": seed,
        "version_stamp": version_stamp(),
        "status": "ready",
        "stage": 8,
        "network": {"edges": edges},
        "blocks": blocks,
        "parcels": parcels,
        "buildings": buildings,
        "open_spaces": open_spaces,
        "attractors": [{"id": "a-plaza", "type": "plaza", "position": {"type": "Point", "coordinates": [
            round(x0 + 1.5 * cw, 3), round(y0 + 24 + 1.5 * rh, 3)]}, "locked": False}],
        "parking": {"on_street": 40, "podium": 120, "basement": 380},
        "rules": [
            {"id": "R-NET-1", "group": "network", "statement": "The edge street is 24 m wide: 15.6 m for traffic, 4.2 m footpaths each side.",
             "rationale": "The brief asks for car traffic; the widest street stays on the site edge so inner lanes stay quiet.",
             "provenance": prov_precedent(BLEND), "applies_to": ["e-arterial"]},
            {"id": "R-NET-2", "group": "network", "statement": "Inner streets are 9 m; one lane is pedestrian-only at 5 m.",
             "rationale": "Keeps the enclosure of the medieval precedents while meeting minimum access width.",
             "provenance": prov_code("udcpr", "Reg. 3.3.1"), "applies_to": ["e-local-v2"]},
            {"id": "R-MAS-1", "group": "massing", "statement": "Buildings rise towards the central plaza, from 3 to 7 floors.",
             "rationale": "Height follows the plaza attractor, as in Siena's Campo.",
             "provenance": prov_precedent(BLEND)},
            {"id": "R-FAC-1", "group": "facade", "statement": "Ground floors are 55% glazed; upper floors 30%.",
             "rationale": "Active, transparent street level with solid upper walls typical of the precedents.",
             "provenance": prov_precedent(BLEND)},
        ],
        "scores": {"yield": 0.74, "walkability": 0.82, "character_match": 0.81, "daylight_proxy": 0.66, "overall": 0.77},
        "metrics": {
            "fsi_achieved": round(built / site_area, 3),
            "built_area_m2": built,
            "built_area_by_use": {k: round(v, 1) for k, v in built_by_use.items()},
            "open_space_ratio": round((cw - 10) * (rh - 10) / site_area, 3),
            "parking_provided": 540,
            "block_metrics": {"blocks": len(blocks), "parcels": len(parcels)},
        },
        "constraint_report": {"passed": True, "violations": []},
        "content_hash": "sha256:" + "0" * 64,
    }
    fsi_limit = next(hc for hc in site_context(label)["hard_constraints"] if hc["kind"] == "fsi_max")
    if variant["metrics"]["fsi_achieved"] > fsi_limit["value"]:
        variant["constraint_report"] = {"passed": False, "violations": [{
            "constraint_id": fsi_limit["id"], "message": "Built intensity is above the allowed FSI.",
            "actual": variant["metrics"]["fsi_achieved"], "limit": fsi_limit["value"]}]}
    variant["content_hash"] = content_hash(variant)
    return variant


def content_hash(variant: dict[str, Any]) -> str:
    """Hash of geometry-bearing fields in canonical JSON form."""
    keys = ("network", "blocks", "parcels", "buildings", "open_spaces", "attractors", "parking")
    canonical = json.dumps({k: variant[k] for k in keys}, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


PROVISIONAL_NOTICE = (
    "Based on local data validated for use: streets, buildings and land use come from open "
    "sources, with their source and date recorded. It has not been through our own "
    "two-person review."
)


def local_data(status: str = "provisional", label: str = "GS-01") -> dict[str, Any]:
    """``SiteContext.local_data`` (RFC-0002)."""
    collection = fid(f"collection:{label}")
    version = f"provisional:{collection}" if status != "verified" else fid(f"libver:{label}")
    layer_status = status if status in ("collecting", "provisional", "verified") else "provisional"
    out: dict[str, Any] = {
        "status": status,
        "layers": [
            {"layer": layer, "status": layer_status, "version_id": version}
            for layer in ("streets", "buildings", "land_use")
        ],
        "cells": [{"cell_key": key, "version_id": version} for key in ("g5:3700:14761", "g5:3700:14762")],
        "collection_id": collection,
    }
    if status != "verified":
        out["notice"] = PROVISIONAL_NOTICE
    return out


def export_bundle(label: str = "GS-01") -> dict[str, Any]:
    return {
        "id": fid(f"export:{label}"),
        "variant_id": fid(f"variant:{label}:42"),
        "formats": ["3dm", "pdf_book"],
        "files": [
            {"format": "3dm", "uri": f"s3://pingala/exports/{label}/model.3dm", "size_bytes": 1_204_332, "checksum": sha("3dm")},
            {"format": "pdf_book", "uri": f"s3://pingala/exports/{label}/guidelines.pdf", "size_bytes": 3_811_020, "checksum": sha("pdf")},
        ],
        "attributions": ["© OpenStreetMap contributors"],
        "simplifications": [],
        "compliant": True,
        "status": "ready",
    }


def problem(code: str = "BOUNDARY_UNREADABLE") -> dict[str, Any]:
    return {"code": code, "message": "We couldn't read this file. Try exporting the boundary as DXF or GeoJSON.",
            "retryable": False}


# ---------------------------------------------------------------------------------------------
# UPS 1.3.0 (RFC-0003 .. RFC-0008)

GEMINI_READER = "gemini:gemini-flash-latest+rules:brief-reader-v1"
RULES_READER = "rules:brief-reader-v1"
#: RFC-0011: the local Claude Code CLI reader (owner's machine only, constitution 2.1.0 VIII)
CLAUDE_CODE_READER = "claude-code:default+rules:brief-reader-v1"
BRIEF_TEXT = ("A medieval European city with a modern twist that supports car traffic, with small squares "
              "and shops on the main streets.")


def brief_signals(notes: bool = True) -> dict[str, Any]:
    """``BriefSignals`` (RFC-0003): omitted fields mean 'the brief did not say'."""
    out: dict[str, Any] = {
        "style_keywords": ["medieval", "organic"],
        "precedent_places": [],
        "car_access": "full",
        "through_traffic": True,
        "density": "medium",
        "modern_twist": True,
        "uses": ["residential", "commercial"],
        "attractors": ["plaza"],
        "language": "en",
    }
    if notes:
        out["notes"] = ["Read 'modern twist' as taller, more glazed buildings on the main streets."]
    return out


def brief_reading(label: str = "GS-01", reader: str = GEMINI_READER,
                  confidentiality: str = "standard") -> dict[str, Any]:
    """``BriefReading`` (RFC-0003). Restricted readings omit free-text fields."""
    return {
        "brief_id": fid(f"brief:{label}"),
        "signals": brief_signals(notes=confidentiality != "restricted"),
        "reader": reader,
        "filled_by_rules": ["attractors"] if reader.startswith(("gemini:", "claude-code:", "local:")) else [],
        "read_at": "2026-09-18T09:30:00Z",
        "confidentiality": confidentiality,
    }


def brief(label: str = "GS-01", confidentiality: str = "standard", with_reading: bool = True) -> dict[str, Any]:
    """``Brief`` (RFC-0003)."""
    out: dict[str, Any] = {
        "id": fid(f"brief:{label}"),
        "project_id": fid("project:demo"),
        "text": BRIEF_TEXT,
        "language": "en",
        "reference_sample_ids": [fid("sample:siena")],
        "user_limits": {"height_max_m": 45},
        "created_at": "2026-09-18T09:29:00Z",
        "confidentiality": confidentiality,
        "reference_images": [],
    }
    if with_reading:
        out["reading"] = brief_reading(label, confidentiality=confidentiality)
    return out


def intent_with_brief_reading(label: str = "GS-01", reader: str = GEMINI_READER) -> dict[str, Any]:
    """RFC-0003: the intent keeps a snapshot of the reading it was built from."""
    intent = design_intent(label)
    intent["version_stamp"]["intent_model"] = reader
    intent["brief_reading"] = brief_reading(label, reader)
    return intent


def intent_with_rfc_1_3_fields(label: str = "GS-02") -> dict[str, Any]:
    """RFC-0006 conflict fields and RFC-0007 typology switches (plots kept small, no podiums)."""
    intent = design_intent(label, "confirmed")
    intent["massing"]["plot_amalgamation"] = pe("off", {"source": "user", "user_ref": {"user_id": fid("user:designer")},
                                                        "note": "Keep the plots small."})
    intent["massing"]["podium"] = pe("auto", prov_default("Kernel chooses where the code pack permits"))
    conflict = intent["conflicts"][0]
    conflict["rule_kind"] = "road_width_min"
    conflict["code_ref"] = {"pack": "udcpr", "clause": "Reg. 3.3.1", "rule_id": "udcpr.3.3.1.min_access_width"}
    return intent


def headline_metric(analysis_id: str, label: str, value: float, unit: str, estimated: bool = False) -> dict[str, Any]:
    return {"analysis_id": analysis_id, "label": label, "value": value, "unit": unit, "estimated": estimated}


def precedent_match(key: str = "siena", modalities: tuple[str, ...] = ("text",), similarity: float = 0.82,
                    include_metrics: bool = False, feel_origin: str = "synthetic-seed") -> dict[str, Any]:
    """``PrecedentMatch`` (RFC-0004): a compact headline always, full metrics only on request."""
    meta = next(s for s in SEED_SAMPLES if s["key"] == key)
    components = {"text": 0.78, "feel": 0.66, "form": 0.9}
    match: dict[str, Any] = {
        "sample_id": fid(f"sample:{key}"),
        "name": meta["name"],
        "similarity": similarity,
        "key": key,
        "region": meta["region"],
        "climate_zone": meta["climate"],
        "components": {m: components[m] for m in modalities},
        "vector_origins": {"form": "analysed", "feel": feel_origin},
        "headline": {
            "metrics": [
                headline_metric("form.block.mean_area", "Typical block", 2400, "m²"),
                headline_metric("form.street.median_width", "Typical street width", 6.5, "m"),
                headline_metric("form.height.mean", "Average height", 14, "m", estimated=True),
            ],
            "analysis_versions": {"form.block.mean_area": "0.1.0", "form.street.median_width": "0.1.0",
                                  "form.height.mean": "0.1.0"},
            "indexed_at": "2026-09-18T08:00:00Z",
        },
    }
    if include_metrics:
        match["metrics"] = [metric_value(f"sample:{key}")]
    return match


def precedent_search_result(modalities: tuple[str, ...] = ("text",), include_metrics: bool = False) -> dict[str, Any]:
    """``PrecedentSearchResult`` (RFC-0004): one /search answer, no brief text."""
    out: dict[str, Any] = {
        "modalities": list(modalities),
        "matches": [precedent_match(k, modalities, s, include_metrics)
                    for k, s in (("siena", 0.82), ("barcelona-eixample", 0.71), ("kyoto-machiya", 0.64))],
        "searched_at": "2026-09-18T09:31:00Z",
    }
    if include_metrics:
        out["include"] = ["metrics"]
    return out


def blend_result(weights: dict[str, float] | None = None) -> dict[str, Any]:
    """``BlendResult`` (RFC-0004): partial form/feel shapes, no invented subject ids."""
    form = form_vector("sample:siena")
    return {
        "form": {"features": form["features"], "feature_index_version": form["feature_index_version"],
                 "estimated_mask": form["estimated_mask"]},
        "feel": {"scores": feel_vector("sample:siena")["scores"]},
        "provenance": prov_precedent(weights or BLEND),
        "vector_origins": {"form": ["analysed", "synthetic-seed"], "feel": ["synthetic-seed"]},
    }


def layer_manifest(key: str = "siena") -> dict[str, Any]:
    """``CitySample.layers`` (RFC-0005): a manifest of the layer bundle, not inline geometry."""
    return {
        "format": "pingala-layers/0.1",
        "uri": f"s3://pingala/library/samples/{key}/layers.json",
        "checksum": sha(f"layers:{key}"),
        "crs": CRS,
        "pipeline_version": "0.1.0",
        "counts": {"streets_all": 84, "streets_analysis": 63, "buildings": 770, "blocks": 41, "blocks_interior": 29,
                   "open_space": 6, "land_use": 12, "trees": 0, "pois": 25, "repaired_geometries": 3},
        "dataset_ids": [fid(f"dataset:{key}:{k}") for k in ("streets", "footprints")],
    }


def city_sample_with_layers(key: str = "pune-kasba") -> dict[str, Any]:
    """RFC-0005: a sample with its layer manifest and a source version on every dataset."""
    sample = city_sample(key)
    for record in sample["datasets"]:
        record["source_version"] = "osm@0.1.0/osm-overpass-q1/osm_base=2026-09-17T10:03:12Z"
    sample["layers"] = layer_manifest(key)
    return sample


def analysed_form_vector(subject: str = "sample:pune-kasba") -> dict[str, Any]:
    """RFC-0005: a measured form vector stamped with the analysis versions that ran."""
    vec = form_vector(subject)
    vec["version_stamp"]["analysis_versions"] = {
        "form.block.mean_area": "0.1.0", "form.network.orientation_entropy": "0.2.0"}
    vec["origin"] = "analysed"
    return vec


def synthetic_feel_vector(subject: str = "sample:pune-kasba") -> dict[str, Any]:
    """RFC-0005: placeholder feel; the knowledge service caps its confidence at 0.3 (not a schema rule)."""
    vec = feel_vector(subject)
    vec["origin"] = "synthetic-seed"
    vec["confidence"] = 0.3
    return vec


def violation(kind: str = "setback_side", source: str = "code", label: str = "GS-01") -> dict[str, Any]:
    """A ``constraint_report.violations[]`` item with the RFC-0006 fields."""
    item: dict[str, Any] = {
        "constraint_id": fid(f"hc:{label}:{kind}"),
        "message": "Reg. 41 Table A: 2 buildings are closer to the side boundary than allowed.",
        "actual": 2.4, "limit": 3.6, "element_ids": ["bl-0-0-0", "bl-0-0-1"],
        "kind": kind, "outcome": "below_min", "unit": "m", "source": source,
    }
    if source == "code":
        item["code_ref"] = {"pack": "udcpr", "clause": "Reg. 41 Table A", "rule_id": "udcpr.41.table_a.side"}
        item["review_status"] = "needs_expert_review"
    return item


def site_with_design_rules(label: str = "GS-01") -> dict[str, Any]:
    """RFC-0006: design-dependent rules and the envelope height cap get real HardConstraint ids."""
    site = site_context(label)
    site["hard_constraints"].append({
        "id": fid(f"hc:{label}:setback_side"), "kind": "setback_side", "value": 3.0, "unit": "m",
        "applies_to": {"scope": "site"},
        "provenance": {"source": "code", "code_ref": {"pack": "udcpr", "clause": "Reg. 41 Table A",
                                                      "rule_id": "udcpr.41.table_a.side"}},
        "depends_on_design": True, "review_status": "needs_expert_review",
    })
    site["hard_constraints"].append({
        "id": fid(f"hc:{label}:envelope_height"), "kind": "height_max", "value": 45, "unit": "m",
        "applies_to": {"scope": "site"},
        "provenance": {"source": "code", "code_ref": {"pack": "udcpr", "clause": "Reg. 43 (buildable envelope)"},
                       "note": "Height cap of the buildable envelope"},
        "review_status": "extracted",
    })
    return site


def failed_variant(violations: list[dict[str, Any]], label: str = "GS-01", seed: int = 42) -> dict[str, Any]:
    variant = design_variant(label, seed)
    variant["constraint_report"] = {"passed": False, "violations": violations}
    return variant


def design_option(label: str = "Option 7", index: int = 7, params: dict[str, float] | None = None) -> dict[str, Any]:
    """``DesignVariant.option`` (RFC-0008)."""
    return {
        "set_id": fid("options:GS-01"),
        "label": label,
        "index": index,
        "base_seed": 42,
        "origin": "offspring" if params else "explore",
        "genome": {"block": 0.42, "height": 0.61} if params else {},
        "params": params if params is not None else {},
        "front": 1,
        "method": "nsga2",
    }


def podium_variant(label: str = "GS-01", seed: int = 42) -> dict[str, Any]:
    """RFC-0007: a tower standing on a parking podium, plus FSI-exempt area and kernel options."""
    variant = design_variant(label, seed)
    tower = variant["buildings"][0]
    tower.update(base_m=3.2, structure="building", height_m=round(tower["height_m"] + 3.2, 3))  # height above ground
    parcel = next(p for p in variant["parcels"] if p["id"] == tower["parcel_id"])
    xs = [pt[0] for pt in parcel["geometry"]["coordinates"][0]]
    ys = [pt[1] for pt in parcel["geometry"]["coordinates"][0]]
    outer = _rect(min(xs) + 1, min(ys) + 1, max(xs) - min(xs) - 2, max(ys) - min(ys) - 2)["coordinates"][0]
    hole = list(reversed(tower["footprint"]["coordinates"][0]))
    variant["buildings"].append({  # footprints never overlap: the podium rings its tower
        "id": f"{tower['id']}-podium", "parcel_id": tower["parcel_id"],
        "footprint": {"type": "Polygon", "coordinates": [outer, hole]},
        "height_m": 3.2, "floors": 1, "use": "parking", "structure": "podium", "rule_refs": [],
    })
    variant["metrics"]["fsi_exempt_area_m2"] = 812.5
    variant["metrics"]["fsi_permissible"] = 2.5
    variant["version_stamp"]["kernel_options"] = {"amalgamate": True, "podium": True}
    variant["content_hash"] = content_hash(variant)
    return variant


# ---------------------------------------------------------------------------------------------
# UPS 1.4.0 (RFC-0012): surrounding context streets and features


def context_streets(label: str = "GS-01") -> list[dict[str, Any]]:
    """``SiteContext.context.streets`` around the 400 x 300 m factory site: a north/south pair that
    lines up across the site, a collector from the west, a local street from the east and the
    arterial along the south edge (all outside the boundary, as the site service supplies them)."""
    x0, y0 = ORIGIN
    osm = {"source": "osm_overpass", "width_estimated": True}
    return [
        {"geometry": _line((x0 + 150, y0 + SITE_H + 220), (x0 + 150, y0 + SITE_H)), "class": "local",
         "width_m": 9.0, **osm},
        {"geometry": _line((x0 + 158, y0 - 230), (x0 + 158, y0 - 18)), "class": "local", "width_m": 9.0, **osm},
        {"geometry": _line((x0 - 260, y0 + 140), (x0 - 12, y0 + 142)), "class": "collector", "width_m": 15.0,
         "name": "Shaniwar Road", **osm},
        {"geometry": _line((x0 + SITE_W + 240, y0 + 200), (x0 + SITE_W + 6, y0 + 196)), "class": "local",
         "width_m": 8.0, **osm},
        {"geometry": _line((x0 - 50, y0 - 9), (x0 + SITE_W + 50, y0 - 9)), "class": "arterial", "width_m": 18.0,
         "name": "Bajirao Road", "source": "osm_overpass", "width_estimated": False},
    ]


def context_features(label: str = "GS-01") -> list[dict[str, Any]]:
    x0, y0 = ORIGIN
    return [
        {"kind": "water", "geometry": _rect(x0 + SITE_W + 40, y0 + SITE_H + 40, 120, 80), "source": "osm_overpass",
         "name": "Tank"},
        {"kind": "rail", "geometry": _line((x0 + SITE_W + 300, y0 - 300), (x0 + SITE_W + 300, y0 + SITE_H + 300)),
         "source": "osm_overpass"},
        {"kind": "protected_tree", "geometry": {"type": "Point", "coordinates": [x0 + 60.0, y0 + 250.0]},
         "source": "user"},
    ]


def site_with_context_streets(
    label: str = "GS-01", status: str = "constrained", features: bool = False
) -> dict[str, Any]:
    """RFC-0012: a site whose context carries the surrounding streets (and optionally features)."""
    site = site_context(label, status)
    site["context"]["streets"] = context_streets(label)
    if features:
        site["context"]["features"] = context_features(label)
    return site


# UPS 1.5.0 (RFC-0013): block typologies and the buildable area per plot
def prov_user(note: str) -> dict[str, Any]:
    return {"source": "user", "user_ref": {"user_id": fid("user:designer")}, "note": note}


def intent_with_typology(
    label: str = "GS-01", typology: str = "courtyard_house", mix: bool = False
) -> dict[str, Any]:
    """An intent asking for a block typology (``blocks.typology``), or a weighted mix."""
    intent = design_intent(label, "confirmed")
    intent["blocks"]["typology"] = pe(typology, prov_user("Courtyard houses, as in the brief."))
    if mix:
        intent["blocks"]["typology_mix"] = {
            "weights": [
                {"typology": "courtyard_house", "weight": 0.6},
                {"typology": "terrace_row", "weight": 0.4},
            ],
            "provenance": prov_user("Mostly courtyard houses, some terraces."),
            "locked": False,
        }
    return intent


def buildable_metrics(breathability: float = 0.82) -> dict[str, Any]:
    """``DesignVariant.metrics.buildable`` (RFC-0013)."""
    return {
        "coverage": 0.48, "setback_front_m": 2.1, "setback_side_m": 0.05, "setback_rear_m": 3.4,
        "gap_median_m": 0.1, "gap_p10_m": 0.1, "attached_share": 0.72, "frontage_continuity": 0.91,
        "courtyard_share": 0.07, "gap_to_height_median": 0.52, "gap_to_height_min": 0.5,
        "gap_to_height_ok_share": 0.74, "light_well_needed": 12, "light_well_missing": 1,
        "light_well_share": 0.08, "typology_mix": {"courtyard_house": 0.62, "terrace_row": 0.38},
        "climate": "hot_humid", "breathability": breathability, "spacing_violations": 0,
        "spacing_repaired": 3, "street_issues": 0, "heights_estimated": 0, "plots_open": 1,
        "plots_fallback": 2,
    }


def typology_variant(label: str = "GS-01", seed: int = 42) -> dict[str, Any]:
    """RFC-0013: blocks and buildings carry their typology; buildable metrics and breathability."""
    variant = design_variant(label, seed)
    for block in variant["blocks"]:
        block["typology"] = "courtyard_house"
    for building in variant["buildings"]:
        building["typology"] = "courtyard_house"
    variant["metrics"]["buildable"] = buildable_metrics()
    variant["scores"]["breathability"] = 0.82
    return variant


def spacing_violation(label: str = "GS-01") -> dict[str, Any]:
    """RFC-0013: Pingala's own spacing floor broken (``source: default``), a hard warning."""
    return {
        "constraint_id": fid(f"constraint:{label}:spacing"),
        "message": "2 pairs of buildings stand too close for light, air and fire access (Pingala "
        "spacing floor): the closest stand 1.0 m apart but need 10.5 m.",
        "actual": 1.0, "limit": 10.5, "element_ids": ["bl-0-0-0", "bl-0-0-1"],
        "kind": "setback_side", "outcome": "below_min", "unit": "m", "source": "default",
    }


# UPS 1.6.0 (RFC-0014): data provenance (level, datasets, statistic, n)
def prov_data(level: str = "global", statistic: str = "weighted_median", n: int = 3,
              note: str = "Weighted median of the measured values of the ranked precedents.") -> dict[str, Any]:
    """A value estimated from our data; precedent refs when the ranked precedents set it."""
    datasets = [{"kind": "precedent", "id": fid(k), "weight": w} for k, w in BLEND.items()]
    return {
        "source": "data",
        "data_ref": {"level": level, "statistic": statistic, "n": n, "datasets": datasets,
                     "median": 22.0, "q25": 18.5, "q75": 27.0, "measured_share": 0.98},
        "precedent_refs": [{"sample_id": fid(k), "weight": w} for k, w in BLEND.items()],
        "note": note,
    }


def intent_with_data_provenance(
    label: str = "GS-03", level: str | None = None, capped_only: bool = False
) -> dict[str, Any]:
    """RFC-0014: intent values estimated from data at each level of the hierarchy, a brief cue
    measured against the library, and a code cap that keeps what the data suggested
    (``level``: every data value at that level; ``capped_only``: only the code cap)."""
    intent = design_intent(label)
    m = intent["massing"]
    if capped_only:
        m["height_max"]["provenance"] = {**prov_code("udcpr", "Reg. 6.6"), "data_ref": prov_data()["data_ref"],
                                         "note": "Data suggested 44 m. Weighted median of the measured values."}
        return intent
    if level is not None:
        for key in ("fsi_target", "ground_coverage", "height_mean", "height_variance"):
            m[key]["provenance"] = prov_data(level)
        return intent
    m["height_mean"]["provenance"] = prov_data()
    m["ground_coverage"]["provenance"] = {
        "source": "data",
        "data_ref": {"level": "region", "statistic": "median", "n": 1834,
                     "datasets": [{"kind": "typology_profile", "id": "typ:closed_perimeter_block:climate:mediterranean"}],
                     "median": 0.845, "q25": 0.74, "q75": 0.91},
        "note": "Ground coverage: median of 1,834 measured closed perimeter block plots in mediterranean.",
    }
    intent["network"]["row_width_by_level"]["local"]["provenance"] = {
        "source": "data",
        "data_ref": {"level": "local", "statistic": "median", "n": 212,
                     "datasets": [{"kind": "layer_stats", "id": "layer_stats:local:pune"}],
                     "median": 9.0, "q25": 7.5, "q75": 12.0},
        "note": "Local street right-of-way: median of 212 measured local streets in Pune.",
    }
    intent["open_space"]["ratio"]["provenance"] = {
        "source": "user", "user_ref": {"user_id": fid("user:brief-author")},
        "note": "The brief asks for green space. Open-space share: the 75th percentile of 102 measured library places.",
        "data_ref": {"level": "global", "statistic": "quantile", "quantile": 0.75, "n": 102,
                     "datasets": [{"kind": "library", "id": "library:global"}]},
    }
    m["height_max"]["provenance"] = {**prov_code("udcpr", "Reg. 6.6"),
                                     "data_ref": prov_data()["data_ref"],
                                     "note": "Data suggested 34 m. Weighted median of the measured values."}
    intent["facade"]["bay_width"]["provenance"] = prov_default("Not considered: no data. Facades are not measured.")
    return intent
