"""Stage 2 — attractor points (plazas, landmarks, transit, water, view axes).

Locked or explicit attractors keep their position. Others are placed by their location rule and
nudged by a small seeded offset (a fraction of their influence radius) that stays inside the site.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from shapely.geometry import Point, shape
from shapely.ops import nearest_points

from pingala_kernel.core import Ctx, point_json, pval, stage_rng

STAGE = 2


@dataclass
class Attractor:
    id: str
    type: str
    position: Point
    radius: float
    falloff: dict[str, Any]
    locked: bool
    source: dict[str, Any]

    def influence(self, d: float) -> float:
        shape_ = self.falloff.get("shape", "gaussian")
        if shape_ == "linear":
            return max(0.0, 1.0 - d / self.radius)
        if shape_ == "step":
            return 1.0 if d <= self.radius else 0.0
        sigma = float(self.falloff.get("params", {}).get("sigma", self.radius / 2))
        return math.exp(-(d * d) / (2 * sigma * sigma))

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "position": point_json(self.position),
            "locked": self.locked,
        }


def _inside(ctx: Ctx, pt: Point, margin: float) -> Point:
    inner = ctx.boundary.buffer(-margin)
    if inner.is_empty:
        inner = ctx.boundary
    if inner.contains(pt):
        return pt
    return nearest_points(inner, pt)[0]


def run(ctx: Ctx) -> None:
    rng = stage_rng(ctx.seed, STAGE)
    access: list[Point] = ctx.state["access_points"]
    out: list[Attractor] = []
    for i, a in enumerate(sorted(ctx.intent.get("attractors", []), key=lambda x: x["id"])):
        radius = float(pval(a.get("influence_radius"), 120.0))
        rule = a.get("location_rule", "centroid")
        locked = bool(a.get("locked", False))
        if (locked or rule == "explicit") and a.get("position"):
            pos = shape(a["position"])
            out.append(
                Attractor(
                    f"a-{i:03d}", a["type"], pos, radius, a.get("falloff_curve", {}), locked, a
                )
            )
            continue
        if rule == "access" and access:
            base = access[i % len(access)]
        elif rule == "edge":
            base = Point(ctx.boundary.exterior.coords[0])
        else:  # centroid, axis
            base = (
                ctx.boundary.representative_point()
                if not ctx.boundary.centroid.within(ctx.boundary)
                else ctx.boundary.centroid
            )
        angle = float(rng.uniform(0, 2 * math.pi))
        dist = float(rng.uniform(0, 0.25)) * radius
        nudged = Point(base.x + dist * math.cos(angle), base.y + dist * math.sin(angle))
        pos = _inside(ctx, nudged, margin=min(30.0, radius / 3))
        out.append(
            Attractor(
                f"a-{i:03d}",
                a["type"],
                Point(round(pos.x, 3), round(pos.y, 3)),
                radius,
                a.get("falloff_curve", {}),
                locked,
                a,
            )
        )
    ctx.state["attractors"] = out
