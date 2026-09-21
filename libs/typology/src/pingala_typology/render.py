"""Small PNG sheets of one block: plots, buildings (shaded by height) and measured setbacks.

Setback lines are the shortest segments from the plot's buildings to its front (red), side (blue)
and rear (green) edges, labelled in metres; edges are re-derived from the stored plot geometry with
the block outline as the street edge (the same rule as the extraction, see ``geometry``).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import shapely
from PIL import Image, ImageDraw, ImageFont
from shapely.geometry.base import BaseGeometry

from pingala_typology import geometry
from pingala_typology.classify import LABELS
from pingala_typology.store import Store, read_parquet

SIZE = 760
MARGIN_M = 6.0
COLOURS = {
    "front": (200, 40, 40),
    "side": (40, 90, 200),
    "rear": (30, 140, 60),
}
BG = (250, 249, 246)
PLOT_LINE = (120, 120, 120)
BLOCK_LINE = (20, 20, 20)


def _font(size: int) -> Any:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - old Pillow
        return ImageFont.load_default()


def _height_colour(h: float | None) -> tuple[int, int, int]:
    if h is None:
        return (200, 200, 200)
    t = max(0.0, min(1.0, h / 60.0))
    return (int(235 - 120 * t), int(215 - 130 * t), int(170 - 60 * t))


class _Frame:
    def __init__(self, geom: BaseGeometry) -> None:
        x0, y0, x1, y1 = geom.bounds
        self.x0, self.y1 = x0 - MARGIN_M, y1 + MARGIN_M
        span = max(x1 - x0, y1 - y0) + 2 * MARGIN_M
        self.s = (SIZE - 20) / span
        self.off = 10

    def pt(self, x: float, y: float) -> tuple[float, float]:
        return (self.off + (x - self.x0) * self.s, self.off + (self.y1 - y) * self.s + 60)


def _poly(
    draw: ImageDraw.ImageDraw, f: _Frame, g: BaseGeometry, fill: Any, outline: Any, width: int = 1
) -> None:
    for p in geometry.polygons(g):
        draw.polygon(
            [f.pt(x, y) for x, y in p.exterior.coords], fill=fill, outline=outline, width=width
        )
        for ring in p.interiors:
            draw.polygon([f.pt(x, y) for x, y in ring.coords], fill=BG, outline=outline)


def render_block(
    block: dict[str, Any],
    plots: Sequence[dict[str, Any]],
    buildings: Sequence[dict[str, Any]],
    dest: Path,
    max_labels: int = 14,
) -> Path:
    bgeom = shapely.from_wkb(block["geometry_wkb"])
    frame = _Frame(bgeom)
    img = Image.new("RGB", (SIZE, SIZE + 90), BG)
    draw = ImageDraw.Draw(img)
    street_zone = bgeom.exterior.buffer(geometry.STREET_TOL_M)
    for b in buildings:
        _poly(
            draw,
            frame,
            shapely.from_wkb(b["geometry_wkb"]),
            _height_colour(b["height_m"]),
            (90, 80, 70),
        )
    for p in plots:
        _poly(draw, frame, shapely.from_wkb(p["geometry_wkb"]), None, PLOT_LINE)
    _poly(draw, frame, bgeom, None, BLOCK_LINE, 2)

    font = _font(12)
    by_plot: dict[str, list[BaseGeometry]] = {}
    for b in buildings:
        if b.get("plot_id"):
            by_plot.setdefault(b["plot_id"], []).append(shapely.from_wkb(b["geometry_wkb"]))
    ranked = sorted(plots, key=lambda p: (-(p.get("area_m2") or 0), p["plot_id"]))[:max_labels]
    for p in ranked:
        g = shapely.from_wkb(p["geometry_wkb"])
        foot = geometry.union(by_plot.get(p["plot_id"], [])).intersection(g)
        if foot.is_empty:
            continue
        edges = geometry.classify_edges(g, street_zone, None)
        for kind, segs in (
            ("front", edges.front),
            ("side", edges.side_a + edges.side_b),
            ("rear", edges.rear),
        ):
            for group in [segs] if kind != "side" else [edges.side_a, edges.side_b]:
                if not group:
                    continue
                target = shapely.MultiLineString(group)
                line = shapely.shortest_line(foot, target)
                if line is None or line.is_empty:
                    continue
                (ax, ay), (bx, by) = line.coords[0], line.coords[-1]
                draw.line([frame.pt(ax, ay), frame.pt(bx, by)], fill=COLOURS[kind], width=2)
                if line.length >= 0.5:
                    mx, my = frame.pt((ax + bx) / 2, (ay + by) / 2)
                    draw.text((mx + 2, my - 6), f"{line.length:.1f}", fill=COLOURS[kind], font=font)
    title = _font(15)
    head = (
        f"{block['area_name']}  |  {block['block_id'].split(':')[-1]}  |  "
        f"{LABELS.get(block['typology'], block['typology'])} "
        f"({block['typology_confidence']:.2f})"
    )
    sub = (
        f"plots {len(plots)} ({block['plot_origin']}), buildings {len(buildings)}, "
        f"coverage {block['coverage']:.2f}, wall {block['frontage_continuity'] or 0:.2f}, "
        f"h {block['height_median_m'] or 0:.0f} m, data {block['data_status']}"
    )
    draw.text((10, 10), head, fill=(20, 20, 20), font=title)
    draw.text((10, 32), sub, fill=(60, 60, 60), font=font)
    legend_y = SIZE + 60
    x = 10
    for kind, colour in COLOURS.items():
        draw.line([(x, legend_y + 7), (x + 22, legend_y + 7)], fill=colour, width=3)
        draw.text((x + 28, legend_y), f"{kind} setback (m)", fill=colour, font=font)
        x += 150
    draw.text((x, legend_y), "grey lines: plots; shade: height", fill=(80, 80, 80), font=font)
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, optimize=True)
    return dest


def _area_rows(store: Store, area_key: str) -> tuple[list[dict[str, Any]], ...]:
    d = store.area_dir(area_key)
    return (
        read_parquet(d / "blocks.parquet"),
        read_parquet(d / "plots.parquet"),
        read_parquet(d / "buildings.parquet"),
    )


def pick_block(
    blocks: Sequence[dict[str, Any]], typology: str | None = None
) -> dict[str, Any] | None:
    """Most confident whole block with a few plots (smallish, so the sheet stays readable)."""
    pool = [
        b
        for b in blocks
        if not b["edge"]
        and not b["sliver"]
        and (b.get("plot_count") or 0) >= 4
        and (b.get("area_m2") or 0) <= 25000
        and b["typology"] not in ("open_or_undeveloped",)
        and (typology is None or b["typology"] == typology)
    ]
    pool.sort(key=lambda b: (-(b.get("typology_confidence") or 0), b["block_id"]))
    return pool[0] if pool else None


def render_blocks(root: Path, block_ids: Sequence[str], dest_dir: Path) -> list[Path]:
    store = Store(root)
    out = []
    for bid in block_ids:
        key = bid.split(":b")[0]
        blocks, plots, buildings = _area_rows(store, key)
        block = next((b for b in blocks if b["block_id"] == bid), None)
        if block is None:
            continue
        ps = [p for p in plots if p["block_id"] == bid]
        bs = [b for b in buildings if b["block_id"] == bid]
        name = bid.replace(":", "_")
        out.append(render_block(block, ps, bs, dest_dir / f"{name}.png"))
    return out
