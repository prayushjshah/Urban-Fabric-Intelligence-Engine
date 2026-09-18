"""Deterministic DesignIntent builder: precedents + brief signals → UPS DesignIntent.

1. Each matched precedent maps to a fabric archetype from its style tags.
2. Archetype parameter presets are blended by precedent weight (numbers: weighted mean; enums:
   heaviest vote). These values carry *precedent* provenance with the blend weights.
3. Explicit brief signals override (``user`` provenance: the brief author said it). Design cues
   the rule reader writes as style keywords move their parameters: ``central-park`` (more open
   space, led by a central green), ``tree-lined`` / ``shaded`` (tree cover), ``grid`` (a straight
   grid); ``car_access: none`` keeps parking off the streets.
4. Hard limits from the site are applied later by ``conflicts.py``.
5. The reading behind the intent is recorded as ``brief_reading`` (RFC-0003); its ``reader`` is
   the same string as ``version_stamp.intent_model``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pingala_schema import UPS_VERSION, new_id
from pingala_schema.factories import fid

from pingala_intent.signals import BriefSignals, Confidentiality, SignalView, reading

FLOOR_M = 3.2
#: brief cues -> parameter targets (the brief's own numbers always win)
GREEN_OPEN_SPACE = 0.3  # "green", "parks", "garden"
CENTRAL_PARK_OPEN_SPACE = 0.38  # "big central park": the kernel carves 60% of it at the centre
TREE_RICH_COVER = 0.45  # "lots of trees", "tree-lined", "leafy"
SHADED_COVER = 0.25  # "shaded lanes"
GRID_ORGANICNESS = 0.05  # "strict grid"
CAR_FREE_PEDESTRIAN_SHARE = 0.75  # "no cars", "pedestrian only"
KERNEL_CHOOSES: dict[str, Any] = {
    "source": "default",
    "note": "Pingala chooses per plot where the local code permits more floor area.",
}

#: Archetype presets. Numbers are typical values for the fabric, not code limits.
ARCHETYPES: dict[str, dict[str, Any]] = {
    "organic": {
        "hierarchy_levels": 4,
        "row": {"arterial": 20, "collector": 12, "local": 7.5, "lane": 4.5, "pedestrian": 3.5},
        "intersection_spacing": 55,
        "block_perimeter_max": 260,
        "connectivity_index": 0.7,
        "organicness": 0.75,
        "dead_end_ratio": 0.12,
        "car_access_level": "limited",
        "one_way_ratio": 0.5,
        "pedestrian_only_share": 0.45,
        "cycle_network": "shared",
        "parking_ratio": 0.5,
        "size_min": 600,
        "size_max": 3200,
        "shape_irregularity": 0.7,
        "parcel_frontage": 7,
        "parcel_depth": 18,
        "grain": "fine",
        "courtyard_presence": 0.5,
        "fsi_target": 1.8,
        "ground_coverage": 0.65,
        "height_min": 6,
        "height_max": 18,
        "height_mean": 11,
        "height_variance": 3,
        "height_field_type": "attractor",
        "building_depth": 13,
        "wall_continuity": 0.9,
        "setback": 0,
        "hw_ratio": 1.8,
        "arcade": "partial",
        "active_frontage_share": 0.7,
        "wwr_ground": 0.45,
        "wwr_middle": 0.25,
        "wwr_top": 0.2,
        "bay_width": 4.0,
        "vertical_rhythm": "varied",
        "roof_form": "mixed",
        "open_space_ratio": 0.1,
        "tree_cover_target": 0.12,
        "nmt_network": "continuous",
        "feel": {
            "enclosure": 0.85,
            "complexity": 0.8,
            "legibility": 0.5,
            "human_scale": 0.9,
            "transparency": 0.45,
            "liveliness": 0.8,
        },
        "summary": "narrow, winding lanes and small squares with continuous street walls",
    },
    "perimeter_grid": {
        "hierarchy_levels": 3,
        "row": {"arterial": 30, "collector": 20, "local": 15, "lane": 8, "pedestrian": 6},
        "intersection_spacing": 115,
        "block_perimeter_max": 460,
        "connectivity_index": 0.9,
        "organicness": 0.05,
        "dead_end_ratio": 0.0,
        "car_access_level": "full",
        "one_way_ratio": 0.3,
        "pedestrian_only_share": 0.1,
        "cycle_network": "segregated",
        "parking_ratio": 1.0,
        "size_min": 7000,
        "size_max": 13000,
        "shape_irregularity": 0.1,
        "parcel_frontage": 14,
        "parcel_depth": 24,
        "grain": "medium",
        "courtyard_presence": 0.9,
        "fsi_target": 3.0,
        "ground_coverage": 0.6,
        "height_min": 15,
        "height_max": 28,
        "height_mean": 22,
        "height_variance": 2,
        "height_field_type": "uniform",
        "building_depth": 15,
        "wall_continuity": 0.95,
        "setback": 0,
        "hw_ratio": 1.2,
        "arcade": "none",
        "active_frontage_share": 0.6,
        "wwr_ground": 0.55,
        "wwr_middle": 0.4,
        "wwr_top": 0.3,
        "bay_width": 5.0,
        "vertical_rhythm": "regular",
        "roof_form": "flat",
        "open_space_ratio": 0.12,
        "tree_cover_target": 0.2,
        "nmt_network": "continuous",
        "feel": {
            "enclosure": 0.75,
            "complexity": 0.45,
            "legibility": 0.9,
            "human_scale": 0.65,
            "transparency": 0.6,
            "liveliness": 0.75,
        },
        "summary": "a regular grid of perimeter blocks with courtyards and consistent street walls",
    },
    "courtyard_cluster": {
        "hierarchy_levels": 4,
        "row": {"arterial": 20, "collector": 12, "local": 8, "lane": 4, "pedestrian": 3},
        "intersection_spacing": 60,
        "block_perimeter_max": 300,
        "connectivity_index": 0.55,
        "organicness": 0.6,
        "dead_end_ratio": 0.25,
        "car_access_level": "limited",
        "one_way_ratio": 0.4,
        "pedestrian_only_share": 0.5,
        "cycle_network": "shared",
        "parking_ratio": 0.5,
        "size_min": 900,
        "size_max": 4000,
        "shape_irregularity": 0.6,
        "parcel_frontage": 8,
        "parcel_depth": 20,
        "grain": "fine",
        "courtyard_presence": 0.85,
        "fsi_target": 1.6,
        "ground_coverage": 0.6,
        "height_min": 6,
        "height_max": 15,
        "height_mean": 10,
        "height_variance": 2,
        "height_field_type": "attractor",
        "building_depth": 12,
        "wall_continuity": 0.85,
        "setback": 0,
        "hw_ratio": 2.0,
        "arcade": "none",
        "active_frontage_share": 0.5,
        "wwr_ground": 0.3,
        "wwr_middle": 0.25,
        "wwr_top": 0.2,
        "bay_width": 3.5,
        "vertical_rhythm": "varied",
        "roof_form": "terrace",
        "open_space_ratio": 0.12,
        "tree_cover_target": 0.15,
        "nmt_network": "continuous",
        "feel": {
            "enclosure": 0.9,
            "complexity": 0.75,
            "legibility": 0.4,
            "human_scale": 0.9,
            "transparency": 0.3,
            "liveliness": 0.65,
        },
        "summary": "inward-looking courtyard houses along shaded lanes that open into small community squares",
    },
    "garden_city": {
        "hierarchy_levels": 4,
        "row": {"arterial": 45, "collector": 24, "local": 12, "lane": 7, "pedestrian": 5},
        "intersection_spacing": 220,
        "block_perimeter_max": 900,
        "connectivity_index": 0.5,
        "organicness": 0.1,
        "dead_end_ratio": 0.2,
        "car_access_level": "full",
        "one_way_ratio": 0.1,
        "pedestrian_only_share": 0.1,
        "cycle_network": "segregated",
        "parking_ratio": 1.5,
        "size_min": 15000,
        "size_max": 40000,
        "shape_irregularity": 0.15,
        "parcel_frontage": 20,
        "parcel_depth": 35,
        "grain": "coarse",
        "courtyard_presence": 0.1,
        "fsi_target": 1.2,
        "ground_coverage": 0.35,
        "height_min": 9,
        "height_max": 24,
        "height_mean": 14,
        "height_variance": 4,
        "height_field_type": "gradient",
        "building_depth": 14,
        "wall_continuity": 0.3,
        "setback": 6,
        "hw_ratio": 0.5,
        "arcade": "partial",
        "active_frontage_share": 0.25,
        "wwr_ground": 0.4,
        "wwr_middle": 0.35,
        "wwr_top": 0.35,
        "bay_width": 6.0,
        "vertical_rhythm": "regular",
        "roof_form": "flat",
        "open_space_ratio": 0.3,
        "tree_cover_target": 0.4,
        "nmt_network": "partial",
        "feel": {
            "enclosure": 0.3,
            "complexity": 0.35,
            "legibility": 0.85,
            "human_scale": 0.5,
            "transparency": 0.5,
            "liveliness": 0.4,
        },
        "summary": "generous green superblocks with setback buildings and a clear hierarchy of wide roads",
    },
    "dense_mixed": {
        "hierarchy_levels": 4,
        "row": {"arterial": 27, "collector": 18, "local": 12, "lane": 6, "pedestrian": 4},
        "intersection_spacing": 90,
        "block_perimeter_max": 380,
        "connectivity_index": 0.75,
        "organicness": 0.3,
        "dead_end_ratio": 0.08,
        "car_access_level": "full",
        "one_way_ratio": 0.4,
        "pedestrian_only_share": 0.2,
        "cycle_network": "shared",
        "parking_ratio": 1.0,
        "size_min": 2500,
        "size_max": 8000,
        "shape_irregularity": 0.35,
        "parcel_frontage": 10,
        "parcel_depth": 22,
        "grain": "medium",
        "courtyard_presence": 0.3,
        "fsi_target": 2.5,
        "ground_coverage": 0.6,
        "height_min": 12,
        "height_max": 32,
        "height_mean": 20,
        "height_variance": 5,
        "height_field_type": "attractor",
        "building_depth": 15,
        "wall_continuity": 0.8,
        "setback": 3,
        "hw_ratio": 1.5,
        "arcade": "partial",
        "active_frontage_share": 0.75,
        "wwr_ground": 0.6,
        "wwr_middle": 0.35,
        "wwr_top": 0.3,
        "bay_width": 4.5,
        "vertical_rhythm": "syncopated",
        "roof_form": "flat",
        "open_space_ratio": 0.12,
        "tree_cover_target": 0.15,
        "nmt_network": "partial",
        "feel": {
            "enclosure": 0.75,
            "complexity": 0.7,
            "legibility": 0.65,
            "human_scale": 0.6,
            "transparency": 0.65,
            "liveliness": 0.9,
        },
        "summary": "busy mixed-use streets with shopfronts and arcades under mid-rise buildings",
    },
}

ARCHETYPE_TAGS: list[tuple[str, set[str]]] = [
    (
        "courtyard_cluster",
        {"pol", "hutong", "siheyuan", "courtyard", "haveli", "wada", "medina", "souk"},
    ),
    (
        "organic",
        {
            "medieval",
            "organic",
            "narrow-lanes",
            "hill-town",
            "peth",
            "stone-town",
            "laneways",
            "dead-end-lanes",
            "steep-streets",
        },
    ),
    (
        "perimeter_grid",
        {"perimeter-block", "chamfered", "grid", "boulevard", "planned", "row-house", "canal"},
    ),
    ("garden_city", {"garden-city", "modernist", "superblock", "sector", "coarse-grain"}),
    (
        "dense_mixed",
        {
            "bazaar",
            "market",
            "shophouse",
            "five-foot-way",
            "shopfronts",
            "high-density",
            "mixed-use",
            "arcade",
            "chawl",
            "katra",
            "tube-house",
        },
    ),
]


def archetype_for(tags: list[str] | tuple[str, ...]) -> str:
    scores = {name: len(set(tags) & members) for name, members in ARCHETYPE_TAGS}
    best = max(ARCHETYPE_TAGS, key=lambda item: (scores[item[0]], -ARCHETYPE_TAGS.index(item)))
    return best[0] if scores[best[0]] else "dense_mixed"


@dataclass(frozen=True)
class Precedent:
    sample_id: str
    name: str
    similarity: float
    weight: float
    style_tags: tuple[str, ...]


def normalise_weights(matches: list[Precedent]) -> list[Precedent]:
    total = sum(max(m.similarity, 1e-6) for m in matches)
    raw = [round(max(m.similarity, 1e-6) / total, 4) for m in matches]
    raw[0] = round(raw[0] + (1.0 - sum(raw)), 4)  # exact sum to 1 for provenance invariant
    return [
        Precedent(m.sample_id, m.name, m.similarity, w, m.style_tags)
        for m, w in zip(matches, raw, strict=True)
    ]


class Builder:
    def __init__(
        self, precedents: list[Precedent], signals: BriefSignals, user_id: str | None
    ) -> None:
        self.precedents = precedents
        self.brief_signals = signals
        self.signals = SignalView(signals)
        self.user_id = user_id or fid("user:brief-author")
        self.archetypes = [(ARCHETYPES[archetype_for(p.style_tags)], p.weight) for p in precedents]

    # provenance ---------------------------------------------------------------------------
    def precedent_prov(self) -> dict[str, Any]:
        if not self.precedents:
            return {"source": "default", "note": "No precedent matched; Pingala defaults"}
        return {
            "source": "precedent",
            "precedent_refs": [
                {"sample_id": p.sample_id, "weight": p.weight} for p in self.precedents
            ],
        }

    def user_prov(self, note: str) -> dict[str, Any]:
        return {"source": "user", "user_ref": {"user_id": self.user_id}, "note": note}

    # blending -----------------------------------------------------------------------------
    def num(self, key: str, sub: str | None = None) -> float:
        if not self.archetypes:
            preset = ARCHETYPES["dense_mixed"]
            return float(preset[key][sub] if sub else preset[key])
        total = sum(w for _, w in self.archetypes)
        return sum(float(a[key][sub] if sub else a[key]) * w for a, w in self.archetypes) / total

    def enum(self, key: str) -> str:
        if not self.archetypes:
            return str(ARCHETYPES["dense_mixed"][key])
        votes: dict[str, float] = {}
        for a, w in self.archetypes:
            votes[a[key]] = votes.get(a[key], 0.0) + w
        return max(sorted(votes), key=lambda v: votes[v])

    def pn(
        self, value: float, unit: str, prov: dict[str, Any] | None = None, digits: int = 2
    ) -> dict[str, Any]:
        return {
            "value": round(float(value), digits),
            "unit": unit,
            "provenance": prov or self.precedent_prov(),
            "locked": False,
        }

    def pe(self, value: str, prov: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"value": value, "provenance": prov or self.precedent_prov(), "locked": False}

    # build --------------------------------------------------------------------------------
    def build(
        self,
        *,
        project_id: str,
        brief_id: str,
        site_context_id: str,
        model_id: str,
        filled_by_rules: list[str] | tuple[str, ...] = (),
        confidentiality: Confidentiality = "standard",
    ) -> dict[str, Any]:
        s = self.signals
        levels = ["arterial", "collector", "local", "lane", "pedestrian"]
        row = {lv: self.pn(self.num("row", lv), "m", digits=1) for lv in levels}
        car = self.pe(self.enum("car_access_level"))
        ped_share = self.pn(self.num("pedestrian_only_share"), "share")
        if s.car_access:
            car = self.pe(s.car_access, self.user_prov("The brief sets how cars use the district."))
        if s.through_traffic:
            # "supports car traffic": widen the carrying streets, keep inner lanes narrow (PRD §1 example)
            prov = self.user_prov("The brief asks the district to carry car traffic.")
            row["collector"] = self.pn(max(row["collector"]["value"], 15.0), "m", prov, 1)
            row["arterial"] = self.pn(max(row["arterial"]["value"], 24.0), "m", prov, 1)
            ped_share = self.pn(min(ped_share["value"], 0.3), "share", prov)
        if s.car_access == "none" or s.pedestrian_priority:
            ped_share = self.pn(
                max(
                    ped_share["value"], CAR_FREE_PEDESTRIAN_SHARE if s.car_access == "none" else 0.6
                ),
                "share",
                self.user_prov("The brief puts people first."),
            )
        keywords = set(s.style_keywords)
        grid = "grid" in keywords
        organicness = self.pn(self.num("organicness"), "share")
        irregularity = self.pn(self.num("shape_irregularity"), "share")
        if grid:
            prov = self.user_prov("The brief asks for a grid.")
            organicness = self.pn(min(organicness["value"], GRID_ORGANICNESS), "share", prov)
            irregularity = self.pn(min(irregularity["value"], 0.1), "share", prov)
        parking_mix = {
            "on_street": self.pn(0.1, "share"),
            "podium": self.pn(0.3, "share"),
            "basement": self.pn(0.6, "share"),
        }
        if s.car_access == "none":
            # Parking the code still requires goes underground and into podiums, off the streets.
            prov = self.user_prov("The brief keeps cars off the streets.")
            parking_mix = {
                "on_street": self.pn(0.0, "share", prov),
                "podium": self.pn(0.35, "share", prov),
                "basement": self.pn(0.65, "share", prov),
            }

        hmin, hmax, hmean = self.num("height_min"), self.num("height_max"), self.num("height_mean")
        fsi = self.num("fsi_target")
        height_prov = None
        if s.modern_twist:
            hmax, hmean, fsi = hmax * 1.25, hmean * 1.15, fsi * 1.15
        if s.height == "high":
            hmin, hmax, hmean = max(hmin, 18), max(hmax, 60), max(hmean, 36)
            height_prov = self.user_prov("The brief asks for tall buildings.")
        elif s.height == "low":
            hmin, hmax, hmean = min(hmin, 6), min(hmax, 12), min(hmean, 9)
            height_prov = self.user_prov("The brief asks for low buildings.")
        if s.storeys_max:
            hmax = s.storeys_max * FLOOR_M
            hmean, hmin = min(hmean, hmax * 0.75), min(hmin, hmax * 0.5)
            height_prov = self.user_prov(f"The brief caps buildings at {s.storeys_max} storeys.")
        hmin, hmean = max(3.0, min(hmin, hmean)), max(hmin, min(hmean, hmax))
        fsi_prov = None
        if s.density == "high":
            fsi, fsi_prov = fsi * 1.3, self.user_prov("The brief asks for a dense district.")
        elif s.density == "low":
            fsi, fsi_prov = fsi * 0.7, self.user_prov("The brief asks for a low-density district.")
        if s.fsi_target:
            fsi, fsi_prov = s.fsi_target, self.user_prov("The brief states the target FSI.")

        os_ratio, tree = self.num("open_space_ratio"), self.num("tree_cover_target")
        os_prov = tree_prov = None
        central_park = "central-park" in keywords
        if s.green:
            prov = self.user_prov("The brief asks for green space.")
            os_ratio, tree, os_prov, tree_prov = (
                max(os_ratio, GREEN_OPEN_SPACE),
                max(tree, 0.3),
                prov,
                prov,
            )
        if central_park:
            prov = self.user_prov("The brief asks for a big central park.")
            os_ratio, tree, os_prov = max(os_ratio, CENTRAL_PARK_OPEN_SPACE), max(tree, 0.35), prov
            tree_prov = tree_prov or prov
        if "tree-lined" in keywords:
            tree, tree_prov = (
                max(tree, TREE_RICH_COVER),
                self.user_prov("The brief asks for lots of trees."),
            )
        elif "shaded" in keywords:
            tree, tree_prov = max(tree, SHADED_COVER), self.user_prov("The brief asks for shade.")
        if s.open_space_share is not None:
            os_ratio, os_prov = (
                s.open_space_share,
                self.user_prov("The brief states the open-space share."),
            )
        hierarchy = ["plaza", "pocket"] + (["green"] if s.green else [])
        if central_park:  # "green" first: the kernel carves a central park (stage 3)
            hierarchy = ["green", "plaza", "pocket"]

        wwr_ground, wwr_mid = self.num("wwr_ground"), self.num("wwr_middle")
        if s.modern_twist:
            wwr_ground, wwr_mid = min(0.8, wwr_ground + 0.1), min(0.7, wwr_mid + 0.1)
        arcade = (
            self.pe("partial", self.user_prov("The brief asks for arcades."))
            if s.arcades
            else self.pe(self.enum("arcade"))
        )
        courtyard = (
            self.pn(
                max(self.num("courtyard_presence"), 0.7),
                "share",
                self.user_prov("The brief asks for courtyards."),
            )
            if s.courtyards
            else self.pn(self.num("courtyard_presence"), "share")
        )

        attractor_types = list(s.attractors) or ["plaza"]
        attractors = []
        for i, kind in enumerate(attractor_types[:4]):
            rule = {"transit": "access", "water": "edge", "view_axis": "axis"}.get(
                kind, "centroid" if i == 0 else "explicit"
            )
            if rule == "explicit":
                rule = "centroid"
            attractors.append(
                {
                    "id": fid(f"attractor:{brief_id}:{kind}:{i}"),
                    "type": kind,
                    "location_rule": rule,
                    "influence_radius": self.pn(150 if kind == "transit" else 120, "m"),
                    "falloff_curve": {
                        "shape": "gaussian",
                        "params": {"sigma": 75 if kind == "transit" else 60},
                    },
                    "provenance": self.user_prov("Named in the brief.")
                    if s.attractors
                    else self.precedent_prov(),
                    "locked": False,
                }
            )

        density = "high" if fsi >= 2.5 else "low" if fsi < 1.3 else "medium"
        height = "high" if hmax >= 40 else "low" if hmax <= 12 else "mid"
        lane = row["lane"]["value"]
        street = (
            "intimate"
            if lane <= 5 and self.num("hw_ratio") >= 1.5
            else "generous"
            if lane >= 7
            else "balanced"
        )

        summary = self._summary()
        feel = {
            k: self.pn(self.num("feel", k), "score", digits=3)
            for k in ARCHETYPES["organic"]["feel"]
        }
        intent: dict[str, Any] = {
            "id": new_id(),
            "project_id": project_id,
            "brief_id": brief_id,
            "site_context_id": site_context_id,
            "status": "awaiting_review",
            "summary": summary,
            "headline": {
                "density": self.pe(density, fsi_prov),
                "height": self.pe(height, height_prov),
                "street_character": self.pe(street),
            },
            "precedents": [
                {
                    "sample_id": p.sample_id,
                    "name": p.name,
                    "similarity": round(p.similarity, 3),
                    "weight": p.weight,
                }
                for p in self.precedents
            ],
            "network": {
                "hierarchy_levels": self.pn(round(self.num("hierarchy_levels")), "count", digits=0),
                "row_width_by_level": row,
                "carriageway_split": {
                    "arterial": self.pn(0.65, "share"),
                    "collector": self.pn(0.6, "share"),
                    "local": self.pn(0.5, "share"),
                },
                "intersection_spacing": self.pn(self.num("intersection_spacing"), "m", digits=0),
                "block_perimeter_max": self.pn(self.num("block_perimeter_max"), "m", digits=0),
                "connectivity_index": self.pn(self.num("connectivity_index"), "share"),
                "organicness": organicness,
                "dead_end_ratio": self.pn(self.num("dead_end_ratio"), "share"),
            },
            "mobility": {
                "car_access_level": car,
                "one_way_ratio": self.pn(self.num("one_way_ratio"), "share"),
                "pedestrian_only_share": ped_share,
                "cycle_network": self.pe(
                    "segregated", self.user_prov("The brief mentions cycling.")
                )
                if s.cycling
                else self.pe(self.enum("cycle_network")),
                "transit_stops": self.pn(
                    2 if s.transit else 0,
                    "count",
                    self.user_prov("The brief mentions transit.") if s.transit else None,
                    0,
                ),
                "parking": {
                    "ratio_per_100m2": self.pn(self.num("parking_ratio"), "spaces_per_100m2"),
                    "type_mix": parking_mix,
                },
            },
            "blocks": {
                "size_min": self.pn(self.num("size_min"), "m2", digits=0),
                "size_max": self.pn(self.num("size_max"), "m2", digits=0),
                "shape_irregularity": irregularity,
                "parcel_frontage": self.pn(self.num("parcel_frontage"), "m", digits=1),
                "parcel_depth": self.pn(self.num("parcel_depth"), "m", digits=1),
                "grain": self.pe(self.enum("grain")),
                "courtyard_presence": courtyard,
            },
            "massing": {
                "fsi_target": self.pn(min(10.0, max(0.1, fsi)), "ratio", fsi_prov),
                "ground_coverage": self.pn(self.num("ground_coverage"), "share"),
                "height_min": self.pn(hmin, "m", height_prov, 1),
                "height_max": self.pn(min(300.0, hmax), "m", height_prov, 1),
                "height_mean": self.pn(hmean, "m", height_prov, 1),
                "height_variance": self.pn(self.num("height_variance"), "m", digits=1),
                "height_field_type": self.pe(self.enum("height_field_type")),
                "stepback_rules": [{"above_m": 24, "depth_m": 3}] if hmax > 30 else [],
                "building_depth": self.pn(self.num("building_depth"), "m", digits=1),
                # RFC-0007: the kernel decides per plot where the code pack permits more.
                "plot_amalgamation": self.pe("auto", dict(KERNEL_CHOOSES)),
                "podium": self.pe("auto", dict(KERNEL_CHOOSES)),
            },
            "attractors": attractors,
            "street_edge": {
                "wall_continuity": self.pn(self.num("wall_continuity"), "share"),
                "build_to_line": self.pn(0, "m"),
                "setback": self.pn(self.num("setback"), "m", digits=1),
                "hw_ratio": self.pn(self.num("hw_ratio"), "ratio"),
                "arcade": arcade,
                "active_frontage_share": self.pn(self.num("active_frontage_share"), "share"),
            },
            "facade": {
                "wwr_ground": self.pn(wwr_ground, "share"),
                "wwr_middle": self.pn(wwr_mid, "share"),
                "wwr_top": self.pn(self.num("wwr_top"), "share"),
                "bay_width": self.pn(self.num("bay_width"), "m", digits=1),
                "vertical_rhythm": self.pe(self.enum("vertical_rhythm")),
                "base_floors": self.pn(1, "floors", digits=0),
                "top_floors": self.pn(1, "floors", digits=0),
                "roof_form": self.pe(self.enum("roof_form")),
                "material_palette": ["brick", "lime plaster", "stone"]
                if not s.modern_twist
                else ["brick", "glass", "steel", "stone"],
            },
            "open_space": {
                "ratio": self.pn(min(0.9, os_ratio), "share", os_prov),
                "hierarchy": hierarchy,
                "tree_cover_target": self.pn(min(1.0, tree), "share", tree_prov),
                "nmt_network": self.pe("continuous", self.user_prov("The brief puts people first."))
                if s.pedestrian_priority
                else self.pe(self.enum("nmt_network")),
            },
            "feel_targets": feel,
            "conflicts": [],
            "locks": [],
            "assumptions": list(s.notes),
            "version_stamp": {"schema": UPS_VERSION, "intent_model": model_id},
            "brief_reading": reading(
                brief_id,
                self.brief_signals,
                model_id,
                filled_by_rules=filled_by_rules,
                confidentiality=confidentiality,
            ),
        }
        return intent

    def _summary(self) -> str:
        s = self.signals
        if not self.precedents:
            return "A balanced mixed-use district with walkable streets."
        lead = self.precedents[0]
        character = ARCHETYPES[archetype_for(lead.style_tags)]["summary"]
        parts = [f"Inspired by {lead.name}: {character}"]
        if s.modern_twist:
            parts.append("with a contemporary layer of taller, more glazed buildings")
        if s.through_traffic:
            parts.append(
                "and wider main streets that carry car traffic while inner lanes stay quiet"
            )
        elif s.car_access == "none":
            parts.append("and streets kept free of cars")
        if "central-park" in s.style_keywords:
            parts.append("around a big central park")
        elif s.green:
            parts.append("and generous green space")
        if "tree-lined" in s.style_keywords:
            parts.append("and tree-lined streets")
        return (
            ", ".join(parts[:1]) + (" " + " ".join(parts[1:]) if len(parts) > 1 else "")
        ).rstrip(".") + "."
