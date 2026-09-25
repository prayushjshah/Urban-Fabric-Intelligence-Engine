"""Real distributions the option ranking measures designs against (W3, audit row #23).

Every data-driven objective is a *position* of the design's measured form inside the measured
values of comparable real places: the analysed precedent library (``LIBRARY_DIR``, the same
library the intent builder reads). Per place it reads the scalar form metrics the library's
analysis catalogue measured (``samples/<key>/metrics.json``: FSI, building coverage, intersection
density, mean block area, open-space share, street orientation entropy, height mean / max / std)
with each metric's confidence (estimated heights weigh less), where the place is
(``knowledge.json``: city, region, Koppen climate zone; ``index.json``: bounding box) and, when
the layer statistics exist, its pedestrian street share (``layer_stats.json``).

Comparable places follow the data-driven plan's hierarchy (rule 1): the site's city (the nearest
library place within :data:`NEAR_CITY_KM`, the intent builder's own radius), else the same region
or climate group, else all places. A level is used for a metric only when it holds at least
:data:`MIN_PLACES` measured places (fewer cannot place a design in quartiles). Style cues
("organic", "grid") describe a kind of place anywhere, so they are positioned in the global
distribution.

Positions are reliability-weighted empirical CDFs (mid-rank for ties, linear between measured
places, 0 below the lowest and 1 above the highest); *typicality* is ``1 - |2p - 1|`` (1 at the
median, 0 outside the measured range).
"""

from __future__ import annotations

import itertools
import json
import math
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

Level = Literal["local", "region", "global"]

#: design measure -> library analysis id (``pingala_analysis`` catalogue)
METRICS: dict[str, str] = {
    "fsi": "form.fsi",
    "coverage": "form.building.coverage",
    "intersection_density": "form.network.intersection_density",
    "block_area_m2": "form.block.mean_area",
    "open_share": "form.open_space.ratio",
    "orientation_entropy": "form.network.orientation_entropy",
    "height_mean_m": "form.height.mean",
    "height_max_m": "form.height.max",
    "height_std_m": "form.height.std",
}
#: derived from the library's street layer statistics (length of pedestrian streets / all)
PEDESTRIAN = "pedestrian_share"
#: street classes that carry cars (``pingala_intent.layer_stats.CAR_LEVELS``)
CAR_LEVELS: tuple[str, ...] = ("arterial", "collector", "local", "lane")
#: quantile of the library's walk-to-car length ratios below which a zero pedestrian share is a
#: blank, not a measurement (``pingala_intent.layer_stats.WALK_COVERAGE_Q``)
WALK_COVERAGE_Q = 0.25
#: a site within this distance of a library place is in that place's city (intent builder's
#: ``estimate.NEAR_CITY_KM``)
NEAR_CITY_KM = 50.0
#: fewest measured places a level needs before a design is positioned in it
MIN_PLACES = 5
LEVELS: tuple[Level, ...] = ("local", "region", "global")
#: Code packs -> where they apply (a legal fact: DCPR 2034 is Greater Mumbai's code), used only
#: when the site has no coordinates near a library place (``estimate.CODE_PACK_PLACE``).
CODE_PACK_REGION: dict[str, tuple[str | None, str]] = {
    "dcpr": ("Mumbai", "south_asia"),
    "udcpr": (None, "south_asia"),
    "gdcr": (None, "south_asia"),
}


@dataclass(frozen=True)
class Place:
    key: str
    sample_id: str
    city: str
    region: str
    climate_zone: str
    centre: tuple[float, float] | None
    #: measure -> (value, reliability 0-1)
    values: Mapping[str, tuple[float, float]]


@dataclass(frozen=True)
class Distribution:
    """Reliability-weighted measured values of one metric over comparable places."""

    measure: str
    values: tuple[float, ...]
    weights: tuple[float, ...]
    level: Level
    where: str
    places: tuple[str, ...] = ()

    @property
    def n(self) -> int:
        return len(self.values)

    def position(self, x: float) -> float:
        """Weighted empirical CDF at ``x`` (0-1)."""
        pairs = sorted(zip(self.values, self.weights, strict=True))
        total = sum(w for _, w in pairs)
        if not pairs or total <= 0:
            return 0.5
        knots: list[tuple[float, float]] = []  # one knot per distinct value, at its mid-rank
        cum, i = 0.0, 0
        while i < len(pairs):
            v, w_sum = pairs[i][0], 0.0
            while i < len(pairs) and pairs[i][0] == v:
                w_sum += pairs[i][1]
                i += 1
            knots.append((v, (cum + 0.5 * w_sum) / total))
            cum += w_sum
        if x < knots[0][0]:
            return 0.0
        if x > knots[-1][0]:
            return 1.0
        if len(knots) == 1:
            return 0.5
        for (x0, p0), (x1, p1) in itertools.pairwise(knots):
            if x0 <= x <= x1:
                return p0 + (p1 - p0) * (x - x0) / (x1 - x0)
        return knots[-1][1]

    def quantile(self, q: float) -> float:
        """Weighted quantile ``q`` (inverse of :meth:`position`)."""
        pairs = sorted(zip(self.values, self.weights, strict=True))
        total = sum(w for _, w in pairs)
        cum = 0.0
        for v, w in pairs:
            cum += w
            if cum / total >= q:
                return v
        return pairs[-1][0]

    def typicality(self, x: float) -> float:
        return 1.0 - abs(2.0 * self.position(x) - 1.0)

    def ref(self) -> dict[str, Any]:
        """Provenance of the distribution (level, where, n, quartiles, dataset)."""
        return {
            "level": self.level,
            "where": self.where,
            "n": self.n,
            "q25": round(self.quantile(0.25), 4),
            "median": round(self.quantile(0.5), 4),
            "q75": round(self.quantile(0.75), 4),
            "dataset": "precedent library (analysed form metrics)",
        }


@dataclass
class Reference:
    """Comparable places for one site, per measure (most local level with enough places)."""

    places: tuple[Place, ...]
    city: str | None = None
    region: str | None = None
    climate: str | None = None
    located_by: str = "unknown"
    _cache: dict[tuple[str, bool], Distribution | None] = field(default_factory=dict)

    def _group(self, level: Level) -> tuple[list[Place], str]:
        if level == "global":
            return list(self.places), "all library places"
        if level == "local":
            if not self.city:
                return [], ""
            city = self.city.lower()
            return [p for p in self.places if p.city.lower() == city], self.city
        chosen = [
            p
            for p in self.places
            if (self.region and p.region == self.region)
            or (self.climate and climate_group(p.climate_zone) == self.climate)
        ]
        where = " / ".join(x.replace("_", " ") for x in (self.region, self.climate) if x)
        return chosen, where

    def distribution(self, measure: str, *, global_only: bool = False) -> Distribution | None:
        key = (measure, global_only)
        if key in self._cache:
            return self._cache[key]
        found: Distribution | None = None
        for level in ("global",) if global_only else LEVELS:
            group, where = self._group(level)
            obs = [
                (p.values[measure][0], p.values[measure][1], p.key)
                for p in sorted(group, key=lambda p: p.key)
                if measure in p.values and p.values[measure][1] > 0
            ]
            if len(obs) >= MIN_PLACES:
                found = Distribution(
                    measure,
                    tuple(v for v, _, _ in obs),
                    tuple(w for _, w, _ in obs),
                    level,
                    where,
                    tuple(k for _, _, k in obs),
                )
                break
        self._cache[key] = found
        return found

    def describe(self) -> dict[str, Any]:
        return {
            "places": len(self.places),
            "city": self.city,
            "region": self.region,
            "climate": self.climate,
            "located_by": self.located_by,
        }


def climate_group(koppen: str | None) -> str | None:
    """Koppen class -> broad group (``pingala_kernel.typology.climate_group``); None if unknown."""
    from pingala_kernel.typology import climate_group as kernel_group

    g = kernel_group(koppen)
    return None if g == "unknown" else g


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371.0 * math.asin(math.sqrt(min(1.0, h)))


def locate(places: Sequence[Place], site: Mapping[str, Any] | None) -> Reference:
    """Comparable places for ``site``: its city, region and climate group from the nearest
    library place (within :data:`NEAR_CITY_KM`), else from its code pack and climate."""
    from pingala_kernel.typology import site_climate, site_lonlat

    ref = Reference(tuple(places))
    if not site:
        return ref
    ll = site_lonlat(site)
    if ll is not None:
        near = sorted((_km(ll, p.centre), p.key, p) for p in places if p.centre is not None)
        if near and near[0][0] <= NEAR_CITY_KM:
            dist, _, p = near[0]
            ref.city, ref.region = p.city or None, p.region or None
            ref.climate = climate_group(p.climate_zone)
            ref.located_by = f"nearest library place {p.key} ({dist:.0f} km)"
            return ref
    pack = str(((site.get("code_pack") or {}).get("id")) or "")
    if pack in CODE_PACK_REGION:
        ref.city, ref.region = CODE_PACK_REGION[pack]
        ref.located_by = f"code pack {pack}"
    group = site_climate(site).group
    ref.climate = None if group == "unknown" else group
    if ref.located_by == "unknown" and ref.climate:
        ref.located_by = "climate of the nearest listed city"
    return ref


# ------------------------------------------------------------------------------ loading


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _walk_coverage_floor(layers: Mapping[str, Any]) -> float:
    """The walking-network coverage a place needs before *no* pedestrian street counts as a
    measured zero rather than a blank: the 25th percentile of the library's own walk-to-car length
    ratios (``pingala_intent.layer_stats``, format 0.3). 0.0 when the statistics do not carry it,
    which keeps the old behaviour."""
    ratios = []
    for stats in layers.values():
        lengths = stats.get("length_m") or {}
        car = sum(float(lengths.get(lv, 0.0)) for lv in CAR_LEVELS)
        walk = stats.get("walk_m")
        if car > 0 and isinstance(walk, int | float):
            ratios.append(float(walk) / car)
    if len(ratios) < 4:
        return 0.0
    ratios.sort()
    return ratios[int(WALK_COVERAGE_Q * (len(ratios) - 1))]


def places_from_library(library_dir: Path) -> tuple[Place, ...]:
    """Every analysed library place with its measured form metrics (sorted by key)."""
    index = _read(library_dir / "index.json")
    layer_path = library_dir / "layer_stats.json"
    layers = _read(layer_path).get("samples", {}) if layer_path.is_file() else {}
    walk_floor = _walk_coverage_floor(layers)
    out: list[Place] = []
    for key, entry in sorted((index.get("samples") or {}).items()):
        sample_dir = library_dir / str(entry.get("dir") or f"samples/{key}")
        metrics_path = sample_dir / "metrics.json"
        if not metrics_path.is_file():
            continue
        values: dict[str, tuple[float, float]] = {}
        by_id = {m.get("analysis_id"): m for m in _read(metrics_path) if isinstance(m, dict)}
        for measure, analysis_id in METRICS.items():
            m = by_id.get(analysis_id)
            if m is None or not isinstance(m.get("scalar"), int | float):
                continue
            conf = m.get("confidence")
            values[measure] = (float(m["scalar"]), float(conf) if conf is not None else 0.5)
        k_path = sample_dir / "knowledge.json"
        meta = _read(k_path) if k_path.is_file() else {}
        meta = meta.get("record") or meta
        stats = layers.get(key) or {}
        lengths = stats.get("length_m") or {}
        total = sum(float(v) for v in lengths.values())
        ped_m = float(lengths.get("pedestrian", 0.0))
        car_m = sum(float(lengths.get(lv, 0.0)) for lv in CAR_LEVELS)
        walk_m = stats.get("walk_m")
        # a place whose walking network was never surveyed has no measurement here: leaving it
        # out keeps a blank from being ranked as a zero, which rewarded designs with no
        # pedestrian street at all (``docs/research/data-weighting/README.md``)
        measured = ped_m > 0 or walk_floor <= 0 or (
            car_m > 0 and isinstance(walk_m, int | float) and float(walk_m) / car_m >= walk_floor
        )
        if total > 0 and measured:
            values[PEDESTRIAN] = (ped_m / total, 1.0)
        bbox = entry.get("bbox_wgs84")
        centre = (
            ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)
            if isinstance(bbox, list) and len(bbox) == 4
            else None
        )
        out.append(
            Place(
                key=key,
                sample_id=str(entry.get("sample_id") or ""),
                city=str(meta.get("city") or stats.get("city") or ""),
                region=str(meta.get("region") or stats.get("region") or ""),
                climate_zone=str(meta.get("climate_zone") or stats.get("climate_zone") or ""),
                centre=centre,
                values=values,
            )
        )
    return tuple(out)


_LOADED: dict[tuple[str, float], tuple[Place, ...]] = {}


def default_places() -> tuple[Place, ...] | None:
    """The library's places (``LIBRARY_DIR``), cached by the index's modification time; None when
    there is no analysed library or ``PINGALA_RANKING_REFERENCE=0`` (tests: never real data)."""
    if os.environ.get("PINGALA_RANKING_REFERENCE", "1") == "0":
        return None
    from pingala_common.config import get_settings

    library_dir = Path(get_settings().library_dir)
    index = library_dir / "index.json"
    try:
        stamp = index.stat().st_mtime
    except OSError:
        return None
    key = (str(library_dir.resolve()), stamp)
    if key not in _LOADED:
        _LOADED.clear()
        try:
            _LOADED[key] = places_from_library(library_dir)
        except (OSError, ValueError):
            return None
    return _LOADED[key] or None


def reference_for(
    site: Mapping[str, Any] | None, places: Iterable[Place] | None = None
) -> Reference | None:
    """Comparable places for ``site`` from ``places`` (default: the library); None = no data."""
    chosen = tuple(places) if places is not None else default_places()
    if not chosen:
        return None
    return locate(chosen, site)


__all__ = [
    "LEVELS",
    "METRICS",
    "MIN_PLACES",
    "NEAR_CITY_KM",
    "PEDESTRIAN",
    "Distribution",
    "Place",
    "Reference",
    "default_places",
    "locate",
    "places_from_library",
    "reference_for",
]
