"""Small plan renders (PNG, Pillow only): context in grey, the design coloured by height."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from itertools import pairwise
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

from pingala_rnd.areas import Area
from pingala_rnd.geometry import RING_M, lines, polygons

SIZE = 720
MARGIN_M = RING_M + 40.0
BG = (246, 244, 239)
CONTEXT_FILL = (205, 202, 196)
CONTEXT_STREET = (255, 255, 255)
GREEN = (170, 205, 150)
DESIGN_STREET = (120, 120, 128)
BOUNDARY = (200, 40, 40)
INK = (30, 30, 30)
#: height ramp (m -> colour), low to high
RAMP = ((0, (255, 224, 160)), (12, (245, 170, 90)), (30, (215, 95, 60)), (60, (140, 40, 70)),
        (120, (60, 20, 60)))


def height_colour(h: float) -> tuple[int, int, int]:
    for (h0, c0), (h1, c1) in pairwise(RAMP):
        if h <= h1:
            t = max(0.0, min(1.0, (h - h0) / max(h1 - h0, 1e-6)))
            return tuple(int(a + (b - a) * t) for a, b in zip(c0, c1, strict=True))  # type: ignore[return-value]
    return RAMP[-1][1]


class Canvas:
    def __init__(self, window: BaseGeometry, size: int = SIZE) -> None:
        minx, miny, maxx, maxy = window.bounds
        span = max(maxx - minx, maxy - miny)
        self.x0, self.y0, self.scale = minx, miny, size / span
        self.size = size
        self.image = Image.new("RGB", (size, size + 60), BG)
        self.draw = ImageDraw.Draw(self.image)

    def xy(self, coords: Sequence[Sequence[float]]) -> list[tuple[float, float]]:
        return [((x - self.x0) * self.scale, self.size - (y - self.y0) * self.scale)
                for x, y, *_ in coords]

    def polygon(self, geom: BaseGeometry, fill: Any, outline: Any = None, width: int = 1) -> None:
        for p in polygons(geom):
            pts = self.xy(p.exterior.coords)
            if len(pts) >= 3:
                self.draw.polygon(pts, fill=fill, outline=outline, width=width)
            for hole in p.interiors:
                self.draw.polygon(self.xy(hole.coords), fill=BG)

    def line(self, geom: BaseGeometry, fill: Any, width_m: float) -> None:
        w = max(1, round(width_m * self.scale))
        for g in lines(geom):
            self.draw.line(self.xy(g.coords), fill=fill, width=w, joint="curve")

    def outline(self, geom: BaseGeometry, fill: Any, width: int = 3) -> None:
        for p in polygons(geom):
            self.draw.line(self.xy(p.exterior.coords), fill=fill, width=width)

    def caption(self, lines_: Sequence[str]) -> None:
        for i, text in enumerate(lines_):
            self.draw.text((8, self.size + 6 + 16 * i), text, fill=INK)


def render(
    area: Area,
    site: Mapping[str, Any],
    variant: Mapping[str, Any],
    path: Path,
    caption: Sequence[str] = (),
) -> Path:
    boundary = shape(site["boundary"])
    window = boundary.buffer(MARGIN_M).envelope
    c = Canvas(window)
    for s in area.streets:
        if s.geometry.intersects(window):
            c.line(s.geometry, CONTEXT_STREET, s.width_m)
    for g in area.open_space:
        if g.intersects(window):
            c.polygon(g.difference(boundary), GREEN)
    for b in area.buildings:
        if b.footprint.intersects(window) and not b.footprint.intersects(boundary):
            c.polygon(b.footprint, CONTEXT_FILL)
    c.polygon(boundary, BG)
    for o in variant["open_spaces"]:
        c.polygon(shape(o["geometry"]), GREEN)
    for e in variant["network"]["edges"]:
        c.line(shape(e["geometry"]), DESIGN_STREET, max(2.0, float(e["row_width_m"]) * 0.6))
    for b in sorted(variant["buildings"], key=lambda b: float(b["height_m"])):
        c.polygon(shape(b["footprint"]), height_colour(float(b["height_m"])), outline=(90, 60, 50))
    c.outline(boundary, BOUNDARY, 3)
    c.caption(caption)
    path.parent.mkdir(parents=True, exist_ok=True)
    c.image.save(path, optimize=True)
    return path


__all__ = ["height_colour", "render"]
