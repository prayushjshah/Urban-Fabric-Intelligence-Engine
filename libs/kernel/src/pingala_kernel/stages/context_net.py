"""Context-connected street network (RFC-0012, methodology v1 step 1; ``gen.stub-extension``).

The site's surrounding streets (``SiteContext.context.streets``, UPS 1.4.0) are continued into the
site before the infill grid is laid:

(a) **stubs**: context streets that end at, or point at, the boundary within ``STUB_REACH_M``,
    each with the point where it meets the boundary (the *gate*), its inward bearing, class and
    width. Stubs closer than ``STUB_MERGE_M`` along the boundary are one entrance;
(b) **pairing**: stubs whose bearings line up across the site (each within ``PAIR_ANGLE_DEG`` of
    the chord joining them) become one through street, straightest pairs first;
(c) **extension**: an unpaired stub is extended along its bearing until it meets another street
    (a through street, an earlier extension or an infill grid line) at least ``MIN_CONTEXT_EDGE_M``
    in, else the far side of the site;
(d) **gap connectors**: where the boundary runs more than ``GAP_MAX_M`` between connection points
    (gates, access points and infill streets reaching the boundary), a connector enters mid-gap;
(e) these streets are fixed first; the infill grid is cleared where it runs parallel and close to
    them (stage 1 then fills the rest);
(f) through streets and extensions shorter than ``MIN_CONTEXT_EDGE_M`` inside the site are dropped.

Class and width come from the context street, never below the code/brief minimum for the class and
never wider than the brief's widest street. Water and rail (``context.features``) are barriers: a
street is not continued across them. Everything is ordered by boundary position and class, and the
only randomness (the organic bend of through streets) comes from a dedicated seeded stream, so the
output is deterministic per seed. With no context streets nothing here runs and stage 1 lays
exactly the network it laid before.

``street_continuity`` is the vector form of the RFC-0010 spike metric
(``pingala_opengen.metrics.street_continuity``): the share of stubs whose gate is reached by a
street of the design (within ``CONTINUED_TOL_M``, or half the stub's width) that runs at least
``CONTINUED_MIN_M`` into the site.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from shapely.geometry import LineString, Point, Polygon, shape
from shapely.geometry.base import BaseGeometry

from pingala_kernel.core import lines, overlay

STUB_REACH_M = 25.0
STUB_MERGE_M = 15.0
PAIR_ANGLE_DEG = 20.0
#: a stub must meet the boundary at least this steeply (degrees from the boundary's tangent)
MIN_ENTRY_ANGLE_DEG = 30.0
GAP_MAX_M = 250.0
MIN_CONTEXT_EDGE_M = 60.0
#: a gap already has a connection point when an infill street reaches the boundary this close
GAP_TOUCH_M = 40.0
CONTINUED_TOL_M = 12.0
CONTINUED_MIN_M = 20.0
BARRIER_BUFFER_M = 3.0
#: context classes -> kernel classes (identical today; kept explicit for future classes)
CLASSES = ("arterial", "collector", "local", "lane", "pedestrian")
RANK = {c: i for i, c in enumerate(CLASSES)}
#: independent random stream for the context network (stage 1 keeps its own stream untouched)
CONTEXT_STREAM = 101


@dataclass(frozen=True)
class Stub:
    """A context street reaching the site boundary."""

    gate: Point
    bearing: tuple[float, float]  # unit vector pointing into the site
    cls: str
    width: float
    pos: float  # position along the boundary ring (m), for a stable order
    street: int  # index of the context street it came from (sorted order)

    def to_json(self) -> dict[str, Any]:
        return {
            "gate": [round(self.gate.x, 3), round(self.gate.y, 3)],
            "bearing": [round(self.bearing[0], 4), round(self.bearing[1], 4)],
            "class": self.cls,
            "width_m": round(self.width, 2),
        }


@dataclass
class ContextLine:
    """A street of the design that continues the surroundings."""

    geom: LineString
    cls: str
    width: float  # context width, before the code/brief caps
    kind: str  # through | extension | connector
    stubs: tuple[int, ...]  # indices into the stub list


# ------------------------------------------------------------------------------ inputs


def _streets(site: dict[str, Any]) -> list[tuple[LineString, str, float]]:
    """Context streets as (line, class, width), in a canonical order (not input order)."""
    out: list[tuple[LineString, str, float]] = []
    for s in (site.get("context") or {}).get("streets") or []:
        try:
            g = shape(s["geometry"])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if not isinstance(g, LineString) or g.is_empty or g.length <= 0:
            continue
        cls = s.get("class", "local")
        if cls not in RANK:
            continue
        out.append((g, cls, float(s.get("width_m") or 8.0)))
    out.sort(key=lambda t: (RANK[t[1]], [(round(x, 2), round(y, 2)) for x, y, *_ in t[0].coords]))
    return out


def barriers(site: dict[str, Any]) -> BaseGeometry | None:
    """Water and rail features (``context.features``) as one geometry, or None."""
    parts = []
    for f in (site.get("context") or {}).get("features") or []:
        if f.get("kind") not in ("water", "rail"):
            continue
        try:
            g = shape(f["geometry"])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if not g.is_empty:
            parts.append(g.buffer(BARRIER_BUFFER_M))
    if not parts:
        return None
    from shapely import union_all

    return union_all(parts)


def has_context(site: dict[str, Any]) -> bool:
    return bool((site.get("context") or {}).get("streets"))


# ------------------------------------------------------------------------------ geometry helpers


def _unit(dx: float, dy: float) -> tuple[float, float]:
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n > 0 else (0.0, 0.0)


def _angle(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Angle between two unit vectors, degrees."""
    dot = max(-1.0, min(1.0, a[0] * b[0] + a[1] * b[1]))
    return math.degrees(math.acos(dot))


def _axis_angle(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Angle between two undirected directions, degrees (0-90)."""
    ang = _angle(a, b)
    return min(ang, 180.0 - ang)


def _direction(line: LineString) -> tuple[float, float]:
    (x0, y0), (x1, y1) = line.coords[0][:2], line.coords[-1][:2]
    return _unit(x1 - x0, y1 - y0)


def _ring_tangent(ring: BaseGeometry, pos: float) -> tuple[float, float]:
    length = ring.length
    a = ring.interpolate((pos - 2.0) % length)
    b = ring.interpolate((pos + 2.0) % length)
    return _unit(b.x - a.x, b.y - a.y)


def _points(geom: BaseGeometry) -> list[Point]:
    if geom.is_empty:
        return []
    if isinstance(geom, Point):
        return [geom]
    if hasattr(geom, "geoms"):
        return [p for g in geom.geoms for p in _points(g)]
    if isinstance(geom, LineString):
        return [Point(geom.coords[0]), Point(geom.coords[-1])]
    return []


#: a stub whose bearing is within this of a grid axis anchors a grid line (degrees)
ALIGN_DEG = 20.0


# ------------------------------------------------------------------------------ (a) stubs


def context_stubs(boundary: Polygon, site: dict[str, Any]) -> list[Stub]:
    """Context streets that reach the boundary, merged per entrance, ordered along the boundary."""
    ring = boundary.exterior
    found: list[Stub] = []
    for idx, (street, cls, width) in enumerate(_streets(site)):
        for part in lines(overlay("difference", street, boundary)):
            if part.length < 1.0:
                continue
            coords = list(part.coords)
            for at_end in (False, True):
                end = Point(coords[-1] if at_end else coords[0])
                d = end.distance(ring)
                if d > STUB_REACH_M:
                    continue
                back = part.interpolate(
                    max(0.0, part.length - 20.0) if at_end else min(part.length, 20.0)
                )
                v = _unit(end.x - back.x, end.y - back.y)
                if v == (0.0, 0.0):
                    continue
                reach = d + STUB_REACH_M
                probe = LineString([(end.x, end.y), (end.x + v[0] * reach, end.y + v[1] * reach)])
                hits = [p for p in _points(overlay("intersection", probe, ring))]
                if d < 0.5:
                    gate = ring.interpolate(ring.project(end))
                elif hits:
                    gate = min(hits, key=lambda p: (p.distance(end), p.x, p.y))
                else:
                    continue
                pos = ring.project(gate)
                # must point into the site, not along (or away from) the boundary
                inside = Point(gate.x + v[0] * 5.0, gate.y + v[1] * 5.0)
                if not boundary.contains(inside):
                    continue
                if _axis_angle(v, _ring_tangent(ring, pos)) < MIN_ENTRY_ANGLE_DEG:
                    continue
                found.append(Stub(gate, v, cls, width, pos, idx))
    return _merge(found, ring.length)


def _merge(stubs: list[Stub], ring_length: float) -> list[Stub]:
    """One stub per entrance: gates closer than STUB_MERGE_M are the same connection."""
    stubs = sorted(stubs, key=lambda s: (s.pos, RANK[s.cls], -s.width, s.street))
    groups: list[list[Stub]] = []
    for s in stubs:
        if groups and s.gate.distance(groups[-1][-1].gate) <= STUB_MERGE_M:
            groups[-1].append(s)
        else:
            groups.append([s])
    if len(groups) > 1 and groups[0][0].gate.distance(groups[-1][-1].gate) <= STUB_MERGE_M:
        groups[0] = groups.pop() + groups[0]  # wrap around the ring's start
    out = [min(g, key=lambda s: (RANK[s.cls], -s.width, s.pos, s.street)) for g in groups]
    return sorted(out, key=lambda s: (s.pos, s.street))


# ------------------------------------------------------------------------------ (b) pairing


def pair_stubs(
    stubs: Sequence[Stub],
    boundary: Polygon,
    barrier: BaseGeometry | None,
    skip: set[int] | frozenset[int] = frozenset(),
) -> list[tuple[int, int]]:
    """Near-collinear stubs facing each other across the site, straightest pairs first."""
    candidates: list[tuple[float, float, int, int]] = []
    for i, a in enumerate(stubs):
        if i in skip:
            continue
        for j in range(i + 1, len(stubs)):
            if j in skip:
                continue
            b = stubs[j]
            dx, dy = b.gate.x - a.gate.x, b.gate.y - a.gate.y
            length = math.hypot(dx, dy)
            if length < MIN_CONTEXT_EDGE_M:
                continue
            chord = (dx / length, dy / length)
            dev_a = _angle(a.bearing, chord)
            dev_b = _angle(b.bearing, (-chord[0], -chord[1]))
            if dev_a > PAIR_ANGLE_DEG or dev_b > PAIR_ANGLE_DEG:
                continue
            line = LineString([(a.gate.x, a.gate.y), (b.gate.x, b.gate.y)])
            if overlay("intersection", line, boundary).length < 0.97 * length:
                continue  # leaves a concave site
            if barrier is not None and line.intersects(barrier):
                continue
            candidates.append((round(dev_a + dev_b, 6), round(length, 3), i, j))
    used: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _, _, i, j in sorted(candidates):
        if i in used or j in used:
            continue
        used.update((i, j))
        pairs.append((i, j))
    return pairs


def _bend(a: Point, b: Point, organic: float, rng: np.random.Generator, n: int = 9) -> LineString:
    """Straight through street, gently bent by ``organicness`` (ends stay on the gates)."""
    amp = organic * 0.06 * a.distance(b) * float(rng.uniform(-1.0, 1.0))
    ux, uy = _unit(b.x - a.x, b.y - a.y)
    nx, ny = -uy, ux
    pts = []
    for t in np.linspace(0.0, 1.0, n):
        off = amp * math.sin(math.pi * float(t))
        pts.append((a.x + (b.x - a.x) * t + nx * off, a.y + (b.y - a.y) * t + ny * off))
    return LineString(pts)


# ------------------------------------------------------------------------------ (c) extension


def _first_hit(ray: LineString, others: Sequence[BaseGeometry], start: Point) -> float | None:
    """Distance along ``ray`` of the first crossing with ``others`` at least MIN_CONTEXT_EDGE_M
    from ``start`` (crossings nearer than that are passed through)."""
    best: float | None = None
    for o in others:
        for p in _points(overlay("intersection", ray, o)):
            d = ray.project(p)
            if d >= MIN_CONTEXT_EDGE_M - 1e-6 and (best is None or d < best):
                best = d
    return best


def extend(
    gate: Point,
    bearing: tuple[float, float],
    boundary: Polygon,
    others: Sequence[BaseGeometry],
    barrier: BaseGeometry | None,
) -> LineString | None:
    """The stub's street carried into the site: along its bearing to the first street it meets
    (at least MIN_CONTEXT_EDGE_M in), else to the far boundary; stopped short of barriers."""
    minx, miny, maxx, maxy = boundary.bounds
    far = 2.0 * math.hypot(maxx - minx, maxy - miny)
    ray = LineString([(gate.x, gate.y), (gate.x + bearing[0] * far, gate.y + bearing[1] * far)])
    parts = [p for p in lines(overlay("intersection", ray, boundary)) if p.distance(gate) < 0.5]
    if not parts:
        return None
    inside = min(parts, key=lambda p: p.distance(gate))
    coords = list(inside.coords)
    if Point(coords[0]).distance(gate) > Point(coords[-1]).distance(gate):
        coords.reverse()
    line = LineString([(gate.x, gate.y), coords[-1][:2]])
    cut = _first_hit(line, others, gate)
    if barrier is not None:
        for p in _points(overlay("intersection", line, barrier.boundary)):
            d = line.project(p)
            if d > 0.5:
                cut = d if cut is None else min(cut, d)
    if cut is not None:
        line = LineString([(gate.x, gate.y), line.interpolate(cut).coords[0]])
    return line if line.length >= MIN_CONTEXT_EDGE_M - 1e-6 else None


# ------------------------------------------------------------------------------ (d) gaps


def gap_points(
    ring: BaseGeometry, positions: Sequence[float], touching: Sequence[float]
) -> list[float]:
    """Boundary positions (mid-gap) where more than GAP_MAX_M of boundary has no connection.

    ``positions`` are connection points (gates, access points); ``touching`` are positions where
    an infill street already reaches the boundary. A gap containing an infill street within
    GAP_TOUCH_M of its middle is already connected (that street is the connector)."""
    length = ring.length
    pts = sorted({round(p % length, 3) for p in (*positions, *touching)})
    if not pts:
        return []
    out: list[float] = []
    for k, p in enumerate(pts):
        q = pts[(k + 1) % len(pts)]
        gap = (q - p) % length if len(pts) > 1 else length
        if gap <= GAP_MAX_M:
            continue
        n = int(gap // GAP_MAX_M)  # a connector every <= GAP_MAX_M
        for m in range(1, n + 1):
            mid = (p + gap * m / (n + 1)) % length
            out.append(round(mid, 3))
    return out


# ------------------------------------------------------------------------------ assembly


def through_streets(
    boundary: Polygon,
    stubs: Sequence[Stub],
    organic: float,
    seed_rng: np.random.Generator,
    barrier: BaseGeometry | None,
    skip: set[int] | frozenset[int] = frozenset(),
    avoid: Sequence[LineString] = (),
    spacing: float = 0.0,
) -> list[ContextLine]:
    """(b) One through street per pair of stubs facing each other across the site (stubs in
    ``skip`` are already continued, e.g. by a grid line through them). A through street that
    would run parallel to a street in ``avoid`` closer than ``spacing`` is not laid."""
    out: list[ContextLine] = []
    for i, j in pair_stubs(stubs, boundary, barrier, skip):
        a, b = stubs[i], stubs[j]
        geom = _bend(a.gate, b.gate, organic, seed_rng)
        pieces = lines(overlay("intersection", geom, boundary))
        piece = max(pieces, key=lambda p: (p.length, p.coords[0])) if pieces else None
        if piece is None or piece.length < MIN_CONTEXT_EDGE_M:
            continue
        if spacing > 0 and _crowds(piece, [*avoid, *(c.geom for c in out)], spacing):
            continue
        top = min((a, b), key=lambda s: (RANK[s.cls], -s.width))
        out.append(ContextLine(piece, top.cls, max(a.width, b.width), "through", (i, j)))
    return out


def _crowds(line: LineString, others: Sequence[LineString], spacing: float) -> bool:
    """True when ``line`` would run parallel to another street closer than ``spacing``."""
    for o in others:
        if _axis_angle(_direction(line), _direction(o)) > PAIR_ANGLE_DEG:
            continue
        shared = overlay("intersection", line, o.buffer(spacing)).length
        if shared > 0.5 * min(line.length, o.length):
            return True
    return False


def extensions(
    boundary: Polygon,
    stubs: Sequence[Stub],
    placed: Sequence[ContextLine],
    barrier: BaseGeometry | None,
    fixed: Sequence[BaseGeometry] = (),
    grid: Sequence[LineString] = (),
    spacing: float = 0.0,
    skip: set[int] | frozenset[int] = frozenset(),
) -> list[ContextLine]:
    """(c) Each stub not yet continued is extended along its bearing (major streets first).

    An extension that would run parallel to another continuation closer than ``spacing`` is not
    laid (it would cut a sliver block); that stub then stays unconnected and the continuity metric
    says so."""
    out: list[ContextLine] = []
    done = {k for c in placed for k in c.stubs} | set(skip)
    order = sorted(
        (k for k in range(len(stubs)) if k not in done),
        key=lambda k: (RANK[stubs[k].cls], -stubs[k].width, stubs[k].pos),
    )
    for k in order:
        s = stubs[k]
        so_far = [*(c.geom for c in placed), *(c.geom for c in out)]
        if any(g.distance(s.gate) <= CONTINUED_TOL_M for g in so_far):
            continue  # another continuation already starts here
        line = extend(s.gate, s.bearing, boundary, [*fixed, *so_far, *grid], barrier)
        if line is None:
            continue
        if spacing > 0 and _crowds(line, [*so_far, *grid], spacing):
            continue
        out.append(ContextLine(line, s.cls, s.width, "extension", (k,)))
    return out


def connect(
    boundary: Polygon,
    stubs: Sequence[Stub],
    organic: float,
    seed_rng: np.random.Generator,
    barrier: BaseGeometry | None,
    fixed: Sequence[BaseGeometry] = (),
    grid: Sequence[LineString] = (),
    spacing: float = 0.0,
) -> list[ContextLine]:
    """Through streets for paired stubs, then extensions for the rest."""
    through = through_streets(boundary, stubs, organic, seed_rng, barrier)
    return [*through, *extensions(boundary, stubs, through, barrier, fixed, grid, spacing)]


def connectors(
    boundary: Polygon,
    stubs: Sequence[Stub],
    access: Sequence[Point],
    network: Sequence[LineString],
    barrier: BaseGeometry | None,
) -> list[ContextLine]:
    """Connectors at mid-gap where the boundary has no connection for more than GAP_MAX_M."""
    ring = boundary.exterior
    positions = [s.pos for s in stubs] + [ring.project(p) for p in access]
    touching = []
    for ln in network:
        for end in (Point(ln.coords[0]), Point(ln.coords[-1])):
            if end.distance(ring) < 1.0:
                touching.append(ring.project(end))
    out: list[ContextLine] = []
    for pos in gap_points(ring, positions, touching):
        gate = ring.interpolate(pos)
        if any(
            abs(((t - pos + ring.length / 2) % ring.length) - ring.length / 2) <= GAP_TOUCH_M
            for t in touching
        ):
            continue
        tx, ty = _ring_tangent(ring, pos)
        normal = (-ty, tx)
        if not boundary.contains(Point(gate.x + normal[0] * 5.0, gate.y + normal[1] * 5.0)):
            normal = (ty, -tx)
        line = _connector(gate, normal, boundary, network, barrier)
        if line is not None:
            out.append(ContextLine(line, "local", 0.0, "connector", ()))
    return out


def _connector(
    gate: Point,
    normal: tuple[float, float],
    boundary: Polygon,
    network: Sequence[BaseGeometry],
    barrier: BaseGeometry | None,
) -> LineString | None:
    """From the boundary inward to the first street of the network (or the far side)."""
    minx, miny, maxx, maxy = boundary.bounds
    far = 2.0 * math.hypot(maxx - minx, maxy - miny)
    ray = LineString([(gate.x, gate.y), (gate.x + normal[0] * far, gate.y + normal[1] * far)])
    parts = [p for p in lines(overlay("intersection", ray, boundary)) if p.distance(gate) < 0.5]
    if not parts:
        return None
    end = Point(max(parts[0].coords, key=lambda c: Point(c).distance(gate))[:2])
    line = LineString([(gate.x, gate.y), (end.x, end.y)])
    best = None
    for o in network:
        for p in _points(overlay("intersection", line, o)):
            d = line.project(p)
            if d > 1.0 and (best is None or d < best):
                best = d
    if barrier is not None and line.intersects(barrier):
        return None
    if best is not None:
        line = LineString([(gate.x, gate.y), line.interpolate(best).coords[0]])
    return line if line.length >= 12.0 else None


def clear_parallel(part: LineString, fixed: Sequence[LineString], zone: float) -> list[LineString]:
    """Remove the stretches of an infill line that run parallel and close to a fixed street."""
    out = [part]
    for f in fixed:
        if _axis_angle(_direction(part), _direction(f)) > 30.0:
            continue
        buf = f.buffer(zone)
        nxt: list[LineString] = []
        for p in out:
            if not p.intersects(buf):
                nxt.append(p)
                continue
            nxt.extend(lines(overlay("difference", p, buf)))
        out = nxt
    return out


# ------------------------------------------------------------------------------ metric


def street_continuity(
    stubs: Sequence[Stub], network: Sequence[LineString], boundary: Polygon | None = None
) -> dict[str, Any]:
    """Share of context stubs the design continues (vector form of the RFC-0010 spike metric)."""
    if not stubs:
        return {"stubs": 0, "continued": 0, "continuity": None}
    continued = 0
    for s in stubs:
        tol = max(CONTINUED_TOL_M, s.width / 2.0)
        for ln in network:
            if ln.length >= CONTINUED_MIN_M and ln.distance(s.gate) <= tol:
                continued += 1
                break
    return {
        "stubs": len(stubs),
        "continued": continued,
        "continuity": round(continued / len(stubs), 3),
    }


__all__: list[str] = [
    "ContextLine",
    "Stub",
    "barriers",
    "clear_parallel",
    "connect",
    "connectors",
    "context_stubs",
    "extend",
    "extensions",
    "gap_points",
    "has_context",
    "pair_stubs",
    "street_continuity",
    "through_streets",
]
