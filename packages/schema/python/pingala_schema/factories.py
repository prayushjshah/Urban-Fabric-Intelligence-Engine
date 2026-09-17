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
    "Based on provisional local data: streets, buildings and land use have not yet been checked "
    "by a professional."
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
