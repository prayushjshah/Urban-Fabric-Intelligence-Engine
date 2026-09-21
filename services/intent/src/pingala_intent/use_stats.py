"""Land-use and active-frontage statistics from the analysed library's layers (W2b).

Where shops, services and civic buildings are in real places, so the intent's use shares and the
kernel's use allocation come from data, not presets (audit rows #17, #24). Computed once from
every sample's ``layers.json`` and cached as ``<library_dir>/use_stats.json`` (rebuilt when the
library index or this module's format changes), next to W1's ``layer_stats.json``.

Per building of a sample (OpenStreetMap, ODbL; derived statistics only):

- **use**: ``civic`` when its ``building`` tag or an amenity mapped inside it is civic (school,
  place of worship, hospital, library, town hall ...); ``commercial`` when its tag is commercial
  (retail, office, hotel ...); ``industrial`` for industrial tags; otherwise ``mixed`` when a
  shop, food, service or lodging POI is mapped inside it or within :data:`POI_REACH_M` of it (an
  active ground floor under homes), else ``residential``. A generic ``building=yes`` inside
  mapped ``landuse=commercial|retail`` counts as commercial.
- **floor area** = footprint x floors (the layers' floors, measured or estimated).
- **street class** it fronts: the nearest analysis street within :data:`FRONT_M` (OSM class ->
  kernel class, as in ``layer_stats``); **corner**: within :data:`CORNER_M` of a junction (a
  point where three or more street ends meet).

Per sample: floor area by use, and ``[active, all]`` building counts per street class, at corners
and on all car streets (active = mixed or commercial). Samples with fewer than
:data:`MIN_POI_PER_HA` mapped POIs per hectare are marked ``poi_poor``: their shops are mostly not
mapped, so they are left out of the pooled statistics rather than read as "no shops".
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from pingala_intent.layer_stats import CAR_LEVELS, KERNEL_CLASS, LEVELS

USE_FORMAT: Final = "pingala-use-stats/0.1"
USE_FILE: Final = "use_stats.json"
FRONT_M: Final = 20.0
CORNER_M: Final = 25.0
POI_REACH_M: Final = 2.0
MIN_POI_PER_HA: Final = 2.0
USES: Final = ("residential", "mixed", "commercial", "civic", "industrial")

CIVIC_TAGS: Final = frozenset(
    {
        "school", "public", "church", "temple", "mosque", "university", "college", "hospital",
        "civic", "government", "kindergarten", "cathedral", "chapel", "shrine", "synagogue",
        "train_station", "transportation", "library", "fire_station", "police", "museum",
        "religious", "monastery", "townhall", "gurudwara",
    }
)
COMMERCIAL_TAGS: Final = frozenset(
    {"retail", "commercial", "office", "hotel", "supermarket", "kiosk", "shop", "mall", "store"}
)
INDUSTRIAL_TAGS: Final = frozenset({"industrial", "warehouse", "manufacture", "factory"})
CIVIC_AMENITIES: Final = frozenset(
    {
        "school", "college", "university", "kindergarten", "hospital", "library",
        "place_of_worship", "townhall", "community_centre", "police", "fire_station",
        "courthouse", "social_facility", "arts_centre",
    }
)
ACTIVE_AMENITIES: Final = frozenset(
    {
        "restaurant", "cafe", "fast_food", "bar", "pub", "bank", "pharmacy", "marketplace",
        "ice_cream", "food_court", "bureau_de_change", "clinic", "doctors", "dentist",
        "post_office", "cinema", "theatre", "nightclub", "biergarten", "veterinary",
    }
)
ACTIVE_TOURISM: Final = frozenset({"hotel", "guest_house", "hostel", "motel"})
COMMERCIAL_LANDUSE: Final = frozenset({"commercial", "retail"})


# ------------------------------------------------------------------------------ geometry


def _ring_area(ring: Sequence[Sequence[float]]) -> float:
    return abs(
        sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, [*ring[1:], ring[0]], strict=False))
        / 2.0
    )


def _rings(geometry: Mapping[str, Any]) -> list[Sequence[Sequence[float]]]:
    kind, coords = geometry.get("type"), geometry.get("coordinates") or []
    polys = [coords] if kind == "Polygon" else coords if kind == "MultiPolygon" else []
    return [p[0] for p in polys if p]


def _inside(x: float, y: float, ring: Sequence[Sequence[float]]) -> bool:
    inside = False
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[(i + 1) % n][0], ring[(i + 1) % n][1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1:
            inside = not inside
    return inside


def _seg_dist(px: float, py: float, a: Sequence[float], b: Sequence[float]) -> float:
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    if dx == dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _ring_dist(x: float, y: float, ring: Sequence[Sequence[float]]) -> float:
    if _inside(x, y, ring):
        return 0.0
    return min(_seg_dist(x, y, ring[i], ring[(i + 1) % len(ring)]) for i in range(len(ring)))


def _lines(geometry: Mapping[str, Any]) -> list[Sequence[Sequence[float]]]:
    kind, coords = geometry.get("type"), geometry.get("coordinates") or []
    if kind == "LineString":
        return [coords]
    if kind == "MultiLineString":
        return list(coords)
    return []


class _Grid:
    """A bucket grid over segments (or points) for nearest-within-reach queries."""

    def __init__(self, cell: float) -> None:
        self.cell = cell
        self.items: dict[tuple[int, int], list[tuple[Any, ...]]] = {}

    def _key(self, x: float, y: float) -> tuple[int, int]:
        return (math.floor(x / self.cell), math.floor(y / self.cell))

    def add_segment(self, a: Sequence[float], b: Sequence[float], tag: Any) -> None:
        keys = {self._key(a[0], a[1]), self._key(b[0], b[1])}
        steps = max(1, math.ceil(math.dist(a[:2], b[:2]) / self.cell))
        for k in range(steps + 1):
            t = k / steps
            keys.add(self._key(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        for key in keys:
            self.items.setdefault(key, []).append((a, b, tag))

    def add_point(self, x: float, y: float, tag: Any) -> None:
        self.items.setdefault(self._key(x, y), []).append((x, y, tag))

    def near(self, x: float, y: float, reach: float) -> list[tuple[Any, ...]]:
        cx, cy = self._key(x, y)
        r = math.ceil(reach / self.cell)
        out: list[tuple[Any, ...]] = []
        for i in range(cx - r, cx + r + 1):
            for j in range(cy - r, cy + r + 1):
                out += self.items.get((i, j), [])
        return out


# ------------------------------------------------------------------------------ per sample


def _poi_kind(kind: str) -> str | None:
    key, _, value = kind.partition("=")
    if key == "shop":
        return "active"
    if key == "amenity" and value in CIVIC_AMENITIES:
        return "civic"
    if key == "amenity" and value in ACTIVE_AMENITIES:
        return "active"
    if key == "tourism" and value in ACTIVE_TOURISM:
        return "active"
    return None


def _junctions(streets: Sequence[Mapping[str, Any]]) -> list[tuple[float, float]]:
    """Points where three or more street ends meet (a way passing through counts twice)."""
    degree: dict[tuple[float, float], int] = {}
    for s in streets:
        for line in _lines(s.get("geometry") or {}):
            if len(line) < 2:
                continue
            for i, c in enumerate(line):
                key = (round(float(c[0]), 1), round(float(c[1]), 1))
                degree[key] = degree.get(key, 0) + (1 if i in (0, len(line) - 1) else 2)
    return sorted(k for k, d in degree.items() if d >= 3)


def sample_use_stats(layers: Mapping[str, Any]) -> dict[str, Any]:
    """Use and active-frontage statistics of one ``layers.json`` (projected metres)."""
    streets = [
        s
        for s in layers.get("streets") or []
        if KERNEL_CLASS.get(str(s.get("class") or "").removesuffix("_link"))
        and s.get("analysis") is not False
    ]
    seg_grid = _Grid(40.0)
    for s in streets:
        level = KERNEL_CLASS[str(s.get("class") or "").removesuffix("_link")]
        for line in _lines(s.get("geometry") or {}):
            for a, b in itertools.pairwise(line):
                seg_grid.add_segment(a, b, level)
    junction_grid = _Grid(40.0)
    for x, y in _junctions(streets):
        junction_grid.add_point(x, y, None)
    poi_grid = _Grid(20.0)
    pois = 0
    for p in layers.get("pois") or []:
        kind = _poi_kind(str(p.get("kind") or ""))
        geom = p.get("geometry") or {}
        if kind is None or geom.get("type") != "Point":
            continue
        x, y = geom["coordinates"][:2]
        poi_grid.add_point(float(x), float(y), kind)
        pois += 1
    commercial_land = [
        ring
        for lu in layers.get("land_use") or []
        if str(lu.get("kind")) in COMMERCIAL_LANDUSE
        for ring in _rings(lu.get("geometry") or {})
    ]

    floor: dict[str, float] = dict.fromkeys(USES, 0.0)
    active: dict[str, list[int]] = {lv: [0, 0] for lv in LEVELS}
    corner = [0, 0]
    fronting = [0, 0]
    n = 0
    for b in layers.get("buildings") or []:
        rings = _rings(b.get("geometry") or {})
        if not rings:
            continue
        ring = max(rings, key=_ring_area)
        area = _ring_area(ring)
        if area < 10.0:
            continue
        n += 1
        xs, ys = [c[0] for c in ring], [c[1] for c in ring]
        cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
        tag = str(b.get("use") or "yes").lower()
        found = {
            kind
            for x, y, kind in poi_grid.near(cx, cy, 30.0)
            if _ring_dist(x, y, ring) <= POI_REACH_M
        }
        if tag in CIVIC_TAGS or "civic" in found:
            use = "civic"
        elif tag in COMMERCIAL_TAGS:
            use = "commercial"
        elif tag in INDUSTRIAL_TAGS:
            use = "industrial"
        elif tag == "yes" and any(_inside(cx, cy, r) for r in commercial_land):
            use = "commercial"
        elif "active" in found:
            use = "mixed"
        else:
            use = "residential"
        floors = b.get("floors")
        floors = float(floors) if isinstance(floors, int | float) and floors > 0 else 1.0
        floor[use] += area * floors
        is_active = use in ("mixed", "commercial")
        best: tuple[float, str] | None = None
        for a, bb, level in seg_grid.near(cx, cy, FRONT_M + 40.0):
            d = min(_seg_dist(c[0], c[1], a, bb) for c in ring[:: max(1, len(ring) // 12)])
            if d <= FRONT_M and (best is None or (d, level) < best):
                best = (d, level)
        if best is None:
            continue
        level = best[1]
        active[level][1] += 1
        active[level][0] += int(is_active)
        if level in CAR_LEVELS:
            fronting[1] += 1
            fronting[0] += int(is_active)
        at_corner = any(
            _ring_dist(x, y, ring) <= CORNER_M for x, y, _ in junction_grid.near(cx, cy, 60.0)
        )
        if at_corner:
            corner[1] += 1
            corner[0] += int(is_active)
    area_ha = layers.get("area_ha")
    density = pois / float(area_ha) if isinstance(area_ha, int | float) and area_ha > 0 else 0.0
    return {
        "n_buildings": n,
        "n_pois": pois,
        "poi_per_ha": round(density, 2),
        "poi_poor": density < MIN_POI_PER_HA,
        "floor_m2": {k: round(v, 1) for k, v in floor.items()},
        "active": {k: v for k, v in active.items() if v[1]},
        "corner": corner,
        "fronting": fronting,
    }


# ------------------------------------------------------------------------------ library cache


def _fingerprint(index_path: Path) -> str:
    if not index_path.is_file():
        return "none"
    return "sha256:" + hashlib.sha256(index_path.read_bytes()).hexdigest()


def build_use_stats(library_dir: Path) -> dict[str, Any]:
    """Use statistics for every indexed sample that has a ``layers.json`` (read-only on it)."""
    index_path = library_dir / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.is_file() else {}
    samples: dict[str, Any] = {}
    for key, meta in sorted((index.get("samples") or {}).items()):
        folder = library_dir / str(meta.get("dir") or f"samples/{key}")
        layers_path = folder / "layers.json"
        if not layers_path.is_file():
            continue
        samples[key] = sample_use_stats(json.loads(layers_path.read_text(encoding="utf-8")))
    return {
        "format": USE_FORMAT,
        "index_fingerprint": _fingerprint(index_path),
        "source": (
            "analysed library layers: building tags, POIs, land use and streets "
            "(OpenStreetMap, ODbL; derived statistics only)"
        ),
        "samples": samples,
    }


def load_use_stats(library_dir: Path, *, build: bool = True) -> dict[str, Any]:
    """The cached per-sample use statistics (``{key: stats}``); rebuilt when stale and
    ``build`` is on. Empty when there is nothing to read."""
    path = library_dir / USE_FILE
    cached: dict[str, Any] | None = None
    if path.is_file():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = None
    index_path = library_dir / "index.json"
    stale = cached is None or cached.get("format") != USE_FORMAT or (
        index_path.is_file() and cached.get("index_fingerprint") != _fingerprint(index_path)
    )
    if stale and build and index_path.is_file():
        cached = build_use_stats(library_dir)
        try:
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(cached, separators=(",", ":")), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            pass  # read-only library: use the statistics without caching them
    samples: dict[str, Any] = (cached or {}).get("samples") or {}
    return samples


__all__ = [
    "USE_FILE",
    "USE_FORMAT",
    "build_use_stats",
    "load_use_stats",
    "sample_use_stats",
]
