"""Street and green statistics from the analysed library's layers (Data Hub / ingest tiles).

The intent's street widths per class, carriageway split, pedestrian and one-way shares, street
hierarchy depth and green share come from these statistics (``estimate.py``), never from typed-in
presets. They are computed once from every sample's ``layers.json`` and cached as a small file,
``<library_dir>/layer_stats.json``; it is rebuilt when the library index changes.

What counts (``pingala_ingest.normalise`` writes the layers):

- **Street widths** per kernel class: analysis streets whose right-of-way was *measured or read
  from tags* (``tag:width``, ``tag:width+assumed_footpaths``, ``tag:lanes x 3.25 m + footpaths``,
  ``geometry:separate_sidewalks``; not for lanes and pedestrian streets, whose "sidewalks" are
  those of the street next door). Class-default widths (``estimate:class_default:*``) are never
  counted: they are the ingest's own assumption, not data.
- **Carriageway split** per class: streets whose right-of-way was measured from the mapped
  sidewalks and that carry a ``lanes`` tag: ``lanes x 3.25 m / right-of-way``. This is the moving-
  lane share, a lower bound (parking lanes are not mapped). Right-of-ways derived from the lanes
  tag itself are not used: their split would only repeat the ingest's assumed footpath widths.
- **Lengths** per class (all analysis streets), one-way car length, cycleway length.
- **Walking network** (format 0.3): the length of ways that carry no cars at all — ``footway``,
  ``path``, ``steps``, ``corridor`` and ``pedestrian``. This is not a design statistic: it says
  whether the tile's walking network was surveyed at all, which is what makes a *zero* pedestrian
  share a measurement rather than a blank (see below).
- **Green share**: area of vegetated open-space polygons (parks, gardens, grass, woods) over the
  tile area. Tree crowns are not mapped in our data; this is the measured green ground. ``None``
  when the tile maps no open space of any kind: nothing was surveyed, so 0 would be an invention.

Measured zero vs not mapped (format 0.3)
----------------------------------------

A share is only a measurement where the layer it counts was surveyed. Forty-four of our 105 places
have no way tagged ``highway=pedestrian``; in about a sixth of them (the Ahmedabad pols, Mumbai's
Fort and Kalbadevi, Pune's peths, Hanoi's Old Quarter) the walking network is barely mapped at all,
so "0% pedestrian street" is a blank, not a zero. :attr:`SampleLayerStats.ped_measured` separates
the two, on the library's own evidence and nothing else: a place counts as measured when it has
*some* pedestrian street length (a positive measurement is evidence in itself), or when its walking
network reaches at least :data:`WALK_COVERAGE_Q` of the library's own walk-to-car length ratio.
Places below it report "not mapped" and are left out of the statistic, with the sample size and the
number left out recorded in provenance (``estimate.py``).

Scale (format 0.3)
------------------

A 2-5 ha site's own network is local streets, lanes and walkways: it has no arterials and at most
one collector at an access point. Comparing it with a whole 1 km tile — arterials included — is a
scale mismatch, so :meth:`SampleLayerStats.share` also offers ``pedestrian_fine``: pedestrian
length over the *fine* network (local + lane + pedestrian) of the same place, the part of a measured
city that a site-sized design is comparable with.
- **Block corners** (format 0.2, RFC-0020): the buildings are merged into built blocks (1 m
  closing) and every convex corner of a built block (two edges of at least 20 m meeting at about
  a right angle) is checked for a 45-degree cut of 3-35 m between them. ``chamfer_share`` is the
  share of those corners cut, ``chamfer_m`` the median cut length (Barcelona's Eixample: 49-55% of
  corners, 19.7-19.9 m; Paris's Haussmannian 9th: 41%, 4.7 m; Poblenou 22%; Manhattan, Siena and
  Amsterdam's canal ring: 0-2%).

OSM class -> kernel class: ``motorway/trunk/primary`` arterial, ``secondary/tertiary/busway``
collector, ``residential/unclassified/road`` local, ``service/living_street`` lane,
``pedestrian`` pedestrian. Source data: OpenStreetMap (ODbL), derived statistics only.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

STATS_FORMAT: Final = "pingala-layer-stats/0.3"
#: a street corner of a built block: two edges of at least this length (m) about 90 degrees apart
CORNER_EDGE_M: Final = 20.0
#: a corner cut (chamfer) is 3-35 m long and turns 30-60 degrees at both ends
CHAMFER_M: Final = (3.0, 35.0)
STATS_FILE: Final = "layer_stats.json"
LEVELS: Final = ("arterial", "collector", "local", "lane", "pedestrian")
CAR_LEVELS: Final = ("arterial", "collector", "local", "lane")
#: the street classes a site-sized design actually builds (no arterials, at most one collector)
FINE_LEVELS: Final = ("local", "lane", "pedestrian")
#: OSM classes of ways that carry no cars: mapping them at all is what makes a zero pedestrian
#: share a measurement (module doc). ``pedestrian`` is included: it is part of the walking network.
WALK_CLASSES: Final = frozenset({"footway", "path", "steps", "corridor", "pedestrian"})
#: a place's walking network counts as surveyed when its walk-to-car length ratio reaches this
#: quantile of the library's own ratios. Not a typed-in threshold: it is read off the same data
#: every time the statistics are parsed, so it moves with the library.
WALK_COVERAGE_Q: Final = 0.25
KERNEL_CLASS: Final[dict[str, str]] = {
    "motorway": "arterial",
    "trunk": "arterial",
    "primary": "arterial",
    "secondary": "collector",
    "tertiary": "collector",
    "busway": "collector",
    "residential": "local",
    "unclassified": "local",
    "road": "local",
    "service": "lane",
    "living_street": "lane",
    "pedestrian": "pedestrian",
}
LANE_WIDTH_M: Final = 3.25  # the ingest's lane width (pingala_ingest.normalise.LANE_WIDTH_M)
GREEN_KINDS: Final = frozenset(
    {
        "leisure=park",
        "leisure=garden",
        "leisure=nature_reserve",
        "landuse=grass",
        "landuse=forest",
        "landuse=meadow",
        "landuse=recreation_ground",
        "landuse=village_green",
        "natural=wood",
        "natural=scrub",
        "natural=grassland",
    }
)


def _measured_width(street: Mapping[str, Any], level: str) -> bool:
    source = str(street.get("width_source") or "")
    if level in ("lane", "pedestrian") and source.startswith("geometry:separate_sidewalks"):
        return False  # sidewalks belong to the carriageway next door, not to a lane or walkway
    return bool(source) and not source.startswith("estimate")


def _length(coords: Sequence[Sequence[float]]) -> float:
    return sum(math.dist(a[:2], b[:2]) for a, b in itertools.pairwise(coords))


def _ring_area(ring: Sequence[Sequence[float]]) -> float:
    return abs(
        sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, [*ring[1:], ring[0]], strict=False))
        / 2.0
    )


def _polygon_area(geometry: Mapping[str, Any]) -> float:
    kind, coords = geometry.get("type"), geometry.get("coordinates") or []
    polygons = [coords] if kind == "Polygon" else coords if kind == "MultiPolygon" else []
    total = 0.0
    for rings in polygons:
        if rings:
            total += _ring_area(rings[0]) - sum(_ring_area(h) for h in rings[1:])
    return max(0.0, total)


def _lines(geometry: Mapping[str, Any]) -> list[Sequence[Sequence[float]]]:
    kind, coords = geometry.get("type"), geometry.get("coordinates") or []
    if kind == "LineString":
        return [coords]
    if kind == "MultiLineString":
        return list(coords)
    return []


def _turn(a: Sequence[float], b: Sequence[float], c: Sequence[float], d: Sequence[float]) -> float:
    """Turn (degrees, 0-180) between the directions a->b and c->d."""
    t1 = math.atan2(b[1] - a[1], b[0] - a[0])
    t2 = math.atan2(d[1] - c[1], d[0] - c[0])
    return abs((math.degrees(t2 - t1) + 180.0) % 360.0 - 180.0)


def block_corners(layers: Mapping[str, Any]) -> dict[str, Any] | None:
    """Corner cuts of the built blocks (module doc): ``{corners, chamfer_share, chamfer_m}``;
    None when the layers carry no buildings or no block corner."""
    from shapely import union_all
    from shapely.geometry import shape
    from shapely.geometry.polygon import orient

    geoms = []
    for b in layers.get("buildings") or []:
        try:
            g = shape(b["geometry"])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if g.is_valid and not g.is_empty:
            geoms.append(g.buffer(1.0, join_style="mitre"))
    if not geoms:
        return None
    merged = union_all(geoms).buffer(-1.0, join_style="mitre")
    polys = [p for p in getattr(merged, "geoms", [merged]) if p.geom_type == "Polygon"]
    corners, cuts = 0, []
    lo, hi = CHAMFER_M

    def left(
        p: Sequence[float], q: Sequence[float], r: Sequence[float], s: Sequence[float]
    ) -> bool:
        """p->q then r->s turns left: a convex (street) corner of a counter-clockwise ring."""
        return (q[0] - p[0]) * (s[1] - r[1]) - (q[1] - p[1]) * (s[0] - r[0]) > 0

    for poly in polys:
        if poly.area < 1500.0:
            continue
        ring = list(orient(poly.simplify(1.0), 1.0).exterior.coords)[:-1]
        n = len(ring)
        for i in range(n):
            a, b, c, d = ring[i - 1], ring[i], ring[(i + 1) % n], ring[(i + 2) % n]
            seg = math.dist(b, c)
            long_in = math.dist(a, b) >= CORNER_EDGE_M
            if long_in and seg >= CORNER_EDGE_M and 75 < _turn(a, b, b, c) < 105:
                if left(a, b, b, c):
                    corners += 1  # a square street corner at b
                continue
            if not lo <= seg <= hi or not long_in or math.dist(c, d) < CORNER_EDGE_M:
                continue
            if (
                left(a, b, c, d)
                and 75 < _turn(a, b, c, d) < 105
                and 30 < _turn(a, b, b, c) < 60
                and 30 < _turn(b, c, c, d) < 60
            ):
                corners += 1  # a cut corner between b and c
                cuts.append(seg)
    if corners == 0:
        return None
    cuts.sort()
    mid = len(cuts) // 2
    median = (cuts[mid] if len(cuts) % 2 else (cuts[mid - 1] + cuts[mid]) / 2) if cuts else 0.0
    return {
        "corners": corners,
        "chamfer_share": round(len(cuts) / corners, 3),
        "chamfer_m": round(median, 1),
    }


def sample_stats(layers: Mapping[str, Any]) -> dict[str, Any]:
    """Per-sample street and green statistics from one ``layers.json`` (projected metres)."""
    widths: dict[str, list[float]] = {lv: [] for lv in LEVELS}
    splits: dict[str, list[float]] = {lv: [] for lv in LEVELS}
    length: dict[str, float] = {lv: 0.0 for lv in LEVELS}
    oneway_m = cycle_m = walk_m = 0.0
    for street in layers.get("streets") or []:
        osm_class = str(street.get("class") or "").removesuffix("_link")
        seg = sum(_length(c) for c in _lines(street.get("geometry") or {}))
        if osm_class == "cycleway":
            cycle_m += seg
        if osm_class in WALK_CLASSES:
            walk_m += seg  # surveyed walking network (module doc), analysis flag or not
        level = KERNEL_CLASS.get(osm_class)
        if level is None or street.get("analysis") is False:
            continue
        length[level] += seg
        if level in CAR_LEVELS and street.get("oneway"):
            oneway_m += seg
        width = street.get("width_m")
        if not isinstance(width, int | float) or width <= 0 or not _measured_width(street, level):
            continue
        widths[level].append(round(float(width), 2))
        lanes = street.get("lanes")
        measured_row = str(street.get("width_source") or "").startswith("geometry:")
        if measured_row and level != "pedestrian" and isinstance(lanes, int | float) and lanes > 0:
            splits[level].append(round(max(0.2, min(1.0, lanes * LANE_WIDTH_M / width)), 3))
    area_ha = layers.get("area_ha")
    tile_m2 = float(area_ha) * 1e4 if isinstance(area_ha, int | float) and area_ha > 0 else None
    open_space = layers.get("open_space") or []
    green_m2 = sum(
        _polygon_area(o.get("geometry") or {})
        for o in open_space
        if str(o.get("kind")) in GREEN_KINDS
    )
    # no open space of any kind mapped: nothing was surveyed, so the green share is not measured
    green = (
        round(min(1.0, green_m2 / tile_m2), 4) if tile_m2 is not None and open_space else None
    )
    return {
        "widths": {k: v for k, v in widths.items() if v},
        "splits": {k: v for k, v in splits.items() if v},
        "length_m": {k: round(v, 1) for k, v in length.items()},
        "oneway_m": round(oneway_m, 1),
        "cycleway_m": round(cycle_m, 1),
        "walk_m": round(walk_m, 1),
        "open_space_features": len(open_space),
        "green_share": green,
        "trees_mapped": len(layers.get("trees") or []),
        "area_ha": area_ha,
        "block_corners": block_corners(layers),
    }


def _fingerprint(index_path: Path) -> str:
    if not index_path.is_file():
        return "none"
    return "sha256:" + hashlib.sha256(index_path.read_bytes()).hexdigest()


def build_layer_stats(library_dir: Path) -> dict[str, Any]:
    """Statistics for every indexed sample that has a ``layers.json`` (read-only on the layers)."""
    index_path = library_dir / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.is_file() else {}
    samples: dict[str, Any] = {}
    for key, meta in sorted((index.get("samples") or {}).items()):
        folder = library_dir / str(meta.get("dir") or f"samples/{key}")
        layers_path, entry_path = folder / "layers.json", folder / "knowledge.json"
        if not layers_path.is_file():
            continue
        entry = json.loads(entry_path.read_text(encoding="utf-8")) if entry_path.is_file() else {}
        bbox = meta.get("bbox_wgs84")
        centre = (
            [round((bbox[0] + bbox[2]) / 2, 5), round((bbox[1] + bbox[3]) / 2, 5)]
            if isinstance(bbox, list) and len(bbox) == 4
            else None
        )
        stats = sample_stats(json.loads(layers_path.read_text(encoding="utf-8")))
        samples[key] = {
            "sample_id": meta.get("sample_id") or entry.get("id"),
            "city": entry.get("city"),
            "region": entry.get("region"),
            "climate_zone": entry.get("climate_zone"),
            "centre_wgs84": centre,
            **stats,
        }
    return {
        "format": STATS_FORMAT,
        "index_fingerprint": _fingerprint(index_path),
        "source": "analysed library layers (OpenStreetMap, ODbL; derived statistics only)",
        "samples": samples,
    }


@dataclass(frozen=True)
class SampleLayerStats:
    key: str
    sample_id: str | None
    city: str
    region: str
    climate_zone: str
    centre_wgs84: tuple[float, float] | None
    widths: Mapping[str, Sequence[float]]
    splits: Mapping[str, Sequence[float]]
    length_m: Mapping[str, float]
    oneway_m: float
    cycleway_m: float
    green_share: float | None
    #: land use and active frontage of the place (``use_stats.py``, W2b); None = not computed
    uses: Mapping[str, Any] | None = None
    #: corner cuts of the built blocks (format 0.2): corners, chamfer_share, chamfer_m
    block_corners: Mapping[str, Any] | None = None
    #: length of ways that carry no cars (format 0.3): how well the walking network is surveyed
    walk_m: float = 0.0
    #: open-space polygons of any kind (format 0.3); 0 = open space was not surveyed
    open_space_features: int = 0
    #: the pedestrian-street share of this place is a measurement, not a blank (module doc). Set
    #: by :func:`parse_layer_stats` from the whole library; True on its own says nothing.
    ped_measured: bool = True

    @property
    def street_m(self) -> float:
        return sum(self.length_m.values())

    @property
    def car_m(self) -> float:
        return sum(self.length_m.get(lv, 0.0) for lv in CAR_LEVELS)

    @property
    def fine_m(self) -> float:
        """Local streets, lanes and walkways: the part of the place a site-sized design builds."""
        return sum(self.length_m.get(lv, 0.0) for lv in FINE_LEVELS)

    @property
    def walk_coverage(self) -> float | None:
        """Walking-network length over car-street length; ``None`` when no car street is mapped."""
        return self.walk_m / self.car_m if self.car_m > 0 else None

    def share(self, what: str) -> float | None:
        """``pedestrian`` (pedestrian street length / all streets), ``pedestrian_fine`` (over the
        local-and-finer network only, the scale a site is comparable with), ``oneway`` (one-way /
        car streets), ``cycleway`` (cycle tracks / all streets).

        The pedestrian shares are ``None`` where this place's walking network was not surveyed
        (:attr:`ped_measured`): a blank is never reported as a zero."""
        if what in ("pedestrian", "pedestrian_fine") and not self.ped_measured:
            return None
        total = {"oneway": self.car_m, "pedestrian_fine": self.fine_m}.get(what, self.street_m)
        if total <= 0:
            return None
        part = {
            "pedestrian": self.length_m.get("pedestrian", 0.0),
            "pedestrian_fine": self.length_m.get("pedestrian", 0.0),
            "oneway": self.oneway_m,
            "cycleway": self.cycleway_m,
        }[what]
        return max(0.0, min(1.0, part / total))

    def levels_present(self, min_share: float = 0.05) -> int | None:
        """Street classes that make up at least ``min_share`` of the street length."""
        total = self.street_m
        if total <= 0:
            return None
        return sum(1 for v in self.length_m.values() if v / total >= min_share)


@dataclass(frozen=True)
class LayerStats:
    samples: Mapping[str, SampleLayerStats] = field(default_factory=dict)
    source: str = ""

    def by_sample_id(self) -> dict[str, SampleLayerStats]:
        return {s.sample_id: s for s in self.samples.values() if s.sample_id}

    def where(self, keys: Iterable[str]) -> list[SampleLayerStats]:
        return [self.samples[k] for k in keys if k in self.samples]

    def not_mapped(self, what: str) -> int:
        """Places whose ``what`` share is a blank rather than a zero (shown in provenance)."""
        return sum(1 for s in self.samples.values() if s.share(what) is None)


def walk_coverage_floor(samples: Iterable[SampleLayerStats]) -> float:
    """The walking-network coverage a place needs before a *zero* pedestrian share counts as a
    measurement: the :data:`WALK_COVERAGE_Q` quantile of the library's own walk-to-car ratios
    (module doc). 0.0 when too few places have one, which keeps every place measured."""
    ratios = sorted(c for s in samples if (c := s.walk_coverage) is not None)
    if len(ratios) < 4:
        return 0.0
    return ratios[int(WALK_COVERAGE_Q * (len(ratios) - 1))]


def parse_layer_stats(raw: Mapping[str, Any]) -> LayerStats:
    samples = {}
    for key, s in (raw.get("samples") or {}).items():
        centre = s.get("centre_wgs84")
        samples[key] = SampleLayerStats(
            key=key,
            sample_id=s.get("sample_id"),
            city=str(s.get("city") or ""),
            region=str(s.get("region") or ""),
            climate_zone=str(s.get("climate_zone") or ""),
            centre_wgs84=(float(centre[0]), float(centre[1])) if centre else None,
            widths={k: tuple(v) for k, v in (s.get("widths") or {}).items()},
            splits={k: tuple(v) for k, v in (s.get("splits") or {}).items()},
            length_m=dict(s.get("length_m") or {}),
            oneway_m=float(s.get("oneway_m") or 0.0),
            cycleway_m=float(s.get("cycleway_m") or 0.0),
            green_share=s.get("green_share"),
            uses=s.get("uses"),
            block_corners=s.get("block_corners"),
            walk_m=float(s.get("walk_m") or 0.0),
            open_space_features=int(s.get("open_space_features") or 0),
        )
    floor = walk_coverage_floor(samples.values())
    from dataclasses import replace

    samples = {
        k: replace(
            s,
            ped_measured=(
                s.length_m.get("pedestrian", 0.0) > 0
                or (s.walk_coverage is not None and s.walk_coverage >= floor)
            ),
        )
        for k, s in samples.items()
    }
    return LayerStats(samples, str(raw.get("source") or ""))


def with_uses(stats: LayerStats, uses: Mapping[str, Mapping[str, Any]]) -> LayerStats:
    """``stats`` with each sample's use statistics attached (``use_stats.json``, by key)."""
    if not uses:
        return stats
    from dataclasses import replace

    samples = {k: replace(s, uses=uses.get(k, s.uses)) for k, s in stats.samples.items()}
    return LayerStats(samples, stats.source)


def load_layer_stats(library_dir: Path, *, build: bool = True) -> LayerStats:
    """The cached statistics; rebuilt (and rewritten) when the library index changed and
    ``build`` is on. An empty ``LayerStats`` when there is nothing to read."""
    path = library_dir / STATS_FILE
    cached: dict[str, Any] | None = None
    if path.is_file():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = None
    index_path = library_dir / "index.json"
    stale = (
        cached is None
        or cached.get("format") != STATS_FORMAT
        or (index_path.is_file() and cached.get("index_fingerprint") != _fingerprint(index_path))
    )
    if stale and build and index_path.is_file():
        cached = build_layer_stats(library_dir)
        try:
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(cached, separators=(",", ":")), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            pass  # read-only library: use the statistics without caching them
    return parse_layer_stats(cached or {})
