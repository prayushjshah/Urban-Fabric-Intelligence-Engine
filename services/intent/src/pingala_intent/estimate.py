"""Parameter estimation from data: brief + precedents + site -> DesignIntent numbers (wave W1).

Every number the builder writes comes from one of our datasets, never from a typed-in preset
(``docs/integration/data-driven-plan.md``). Each estimate is a median with its interquartile range
(IQR) and a UPS ``Provenance`` with ``source: "data"`` and a ``data_ref`` (RFC-0014): the level
of the hierarchy it came from, the datasets, the statistic and how many observations it rests on.

Datasets
--------
- **Precedent library** (``pingala_knowledge``): each sample's measured ``form.*`` metrics (FSI,
  height mean / max / std, coverage, intersection density, orientation entropy, block area and
  compactness, open space, street H/W), with their confidence; heights count by the share of
  buildings whose height was measured.
- **Typology profiles** (``pingala_typology``, ``profiles.jsonl``): median and IQR of plot
  frontage and depth, building depth, front setback, coverage, frontage continuity, courtyard
  share, block area and height per typology x (region | climate group | all).
- **Layer statistics** (``layer_stats.py``): measured street widths and carriageway splits per
  street class, pedestrian / one-way / cycleway shares, street hierarchy depth and green share,
  per library sample.

Hierarchy (first that has enough evidence wins)
-----------------------------------------------
1. **The ranked precedents** (the brief chose them): a weighted median, weights = rank weight x
   reliability. Used when the reliable weight is at least ``MIN_MASS``. Its level is ``local``
   when every contributing precedent is in the site's city, ``region`` when all share its region
   or climate group, otherwise ``global``.
2. ``local``: library samples in the site's city.
3. ``region``: the profile of the typology the kernel will choose (``choose_typology`` reuses
   ``pingala_kernel.typology``'s evidence) for the site's region, then its climate group;
   library samples in the site's region or climate group.
4. ``global``: the typology's ``all`` profile; every library sample.

Brief asks override data (``user`` provenance, the brief author; RFC-0003), user edits and code
caps come later (``edits.py``, ``conflicts.py``). Qualitative brief cues ("green", "strict grid",
"car-free") move a value to a stated quantile of the library's measured distribution, so the
number still comes from data (the provenance carries both the brief note and the ``data_ref``).

Values are varied deterministically within the IQR by a seed (``VARIATION`` of the half-IQR on
the drawn side), so two briefs with the same data are not forced onto one number.

When no level has any data the value is a ``NO_DATA`` placeholder with ``source: "default"`` and
the note "not considered: no data" (shown to the user).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal

from pingala_knowledge.store import Filters, SampleRecord, VectorStore

from pingala_intent import evidence
from pingala_intent.layer_stats import LayerStats, SampleLayerStats
from pingala_intent.precedents import (
    display_name,
    sample_form,
)

Level = Literal["local", "region", "global"]

#: Reliable precedent weight (sum of rank weight x reliability) needed before the precedents set
#: a value; below it the precedents' numbers are mostly modelled and the next level is used.
MIN_MASS: Final = 0.2
#: a place whose built blocks have at least this share of their street corners cut, over at least
#: CHAMFER_CORNERS corners, counts as chamfered (RFC-0020; measured: the Eixample 0.49-0.55,
#: Paris Haussmannian 9th 0.41; Hanoi Old Quarter 0.39, Berlin Prenzlauer Berg 0.29, Poblenou
#: 0.22, Le Marais 0.11, Mumbai Fort 0.10, Manhattan, Siena, Amsterdam 0-0.02)
CHAMFERED_SHARE: Final = 0.4
CHAMFER_CORNERS: Final = 20


def chamfer_of(corners: Mapping[str, Any] | None) -> float:
    """A place's corner cut (m) from its measured block corners: the median cut when its corners
    are mostly cut (:data:`CHAMFERED_SHARE`), else 0 (square corners)."""
    if not corners or int(corners.get("corners") or 0) < CHAMFER_CORNERS:
        return 0.0
    if float(corners.get("chamfer_share") or 0.0) < CHAMFERED_SHARE:
        return 0.0
    return float(corners.get("chamfer_m") or 0.0)
#: Library samples needed at a level (city, region / climate, global), and the reliable evidence
#: they must add up to (sum of reliabilities: 1.0 = one fully measured place).
MIN_SAMPLES: Final[dict[str, int]] = {"local": 2, "region": 3, "global": 3}
MIN_RELIABLE: Final[dict[str, float]] = {"local": 1.0, "region": 1.5, "global": 2.0}
#: Observations a typology profile metric needs before it is used.
MIN_PROFILE_N: Final = 10
#: Measured street segments a class needs at a level.
MIN_SEGMENTS: Final = 8
#: Share of the half-IQR the seeded draw may move a value away from the median.
VARIATION: Final = 0.5
#: Brief cues -> the quantile of the library's measured distribution they ask for.
CUE_QUANTILE: Final[dict[str, float]] = {
    "green": 0.75,
    "central-park": 0.9,
    "tree-lined": 0.75,
    "shaded": 0.5,
    "grid": 0.1,
    "car-free": 0.9,
    "pedestrian": 0.75,
}
NOT_CONSIDERED: Final = "Not considered: no data."

#: Archetype labels survive only as names for data-backed typologies (``pingala_typology``).
ARCHETYPE_TYPOLOGY: Final[dict[str, str]] = {
    "organic": "informal_organic",
    "courtyard_cluster": "courtyard_house",
    "perimeter_grid": "closed_perimeter_block",
    "garden_city": "open_perimeter_block",
    "dense_mixed": "terrace_row",
    "towers": "point_block_on_podium",
}
#: Code packs -> where they apply (a legal fact: DCPR 2034 is Greater Mumbai's code).
CODE_PACK_PLACE: Final[dict[str, tuple[str | None, str, str | None]]] = {
    "dcpr": ("Mumbai", "south_asia", "Aw"),
    "udcpr": (None, "south_asia", None),
    "gdcr": (None, "south_asia", "BSh"),
}
NEAR_CITY_KM: Final = 50.0
_BUILDINGS: Final = re.compile(r"\((\d[\d,]*) buildings")


# ------------------------------------------------------------------------------ statistics


def weighted_quantiles(
    values: Sequence[float], weights: Sequence[float], qs: Sequence[float] = (0.25, 0.5, 0.75)
) -> list[float]:
    """Weighted quantiles (linear between the weight midpoints; equal weights = the usual
    Hazen quantiles). Deterministic."""
    pairs = sorted((float(v), max(0.0, float(w))) for v, w in zip(values, weights, strict=True))
    pairs = [(v, w) for v, w in pairs if w > 0]
    if not pairs:
        raise ValueError("no weighted values")
    total = sum(w for _, w in pairs)
    mids, acc = [], 0.0
    for _, w in pairs:
        mids.append((acc + w / 2) / total)
        acc += w
    out = []
    for q in qs:
        if q <= mids[0]:
            out.append(pairs[0][0])
        elif q >= mids[-1]:
            out.append(pairs[-1][0])
        else:
            i = next(j for j in range(1, len(mids)) if mids[j] >= q)
            t = (q - mids[i - 1]) / (mids[i] - mids[i - 1])
            out.append(pairs[i - 1][0] + t * (pairs[i][0] - pairs[i - 1][0]))
    return out


def seeded_unit(seed: int, key: str) -> float:
    """Deterministic draw in [-1, 1] for one parameter."""
    digest = hashlib.sha256(f"{seed}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64 * 2.0 - 1.0


# ------------------------------------------------------------------------------ records


@dataclass(frozen=True)
class DatasetRef:
    kind: Literal[
        "precedent",
        "library",
        "typology_profile",
        "layer_stats",
        "use_stats",
        "methods",
        "case_study",
        "site_context",
    ]
    id: str
    weight: float | None = None

    def json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"kind": self.kind, "id": self.id}
        if self.weight is not None:
            out["weight"] = round(self.weight, 4)
        return out


@dataclass(frozen=True)
class Estimate:
    """One data-backed value: median, IQR, where it came from and a plain-language note."""

    value: float
    median: float
    q25: float
    q75: float
    level: Level
    statistic: Literal["median", "weighted_median", "quantile", "share", "derived"]
    n: int
    datasets: tuple[DatasetRef, ...]
    note: str
    measured_share: float | None = None
    quantile: float | None = None
    precedent_refs: tuple[tuple[str, float], ...] = ()
    #: the evidence weighting behind this value (``evidence.weights_ref``); None when it was not
    #: weighted place by place (a typology profile, the methods dataset)
    weighting: Mapping[str, Any] | None = None

    def data_ref(self) -> dict[str, Any]:
        ref: dict[str, Any] = {
            "level": self.level,
            "statistic": self.statistic,
            "n": int(self.n),
            "datasets": [d.json() for d in self.datasets],
            "median": _r(self.median),
            "q25": _r(self.q25),
            "q75": _r(self.q75),
        }
        if self.measured_share is not None:
            ref["measured_share"] = round(max(0.0, min(1.0, self.measured_share)), 3)
        if self.quantile is not None:
            ref["quantile"] = self.quantile
        if self.weighting is not None:
            ref["weighting"] = dict(self.weighting)
        return ref

    def provenance(self, note: str | None = None) -> dict[str, Any]:
        prov: dict[str, Any] = {"source": "data", "data_ref": self.data_ref()}
        if self.precedent_refs:
            prov["precedent_refs"] = _refs(self.precedent_refs)
        prov["note"] = note or self.note
        return prov

    def with_value(self, value: float) -> Estimate:
        return Estimate(**{**self.__dict__, "value": value})

    def mapped(
        self, fn: Callable[[float], float], note: str, statistic: str = "derived"
    ) -> Estimate:
        """The same evidence through a formula (monotone ``fn``); IQR mapped end to end."""
        lo, hi = sorted((fn(self.q25), fn(self.q75)))
        return Estimate(
            **{
                **self.__dict__,
                "value": fn(self.value),
                "median": fn(self.median),
                "q25": lo,
                "q75": hi,
                "statistic": statistic,  # type: ignore[typeddict-item]
                "note": note,
            }
        )


def _r(v: float) -> float:
    return round(float(v), 4 if abs(v) < 10 else 2)


def _refs(pairs: Sequence[tuple[str, float]]) -> list[dict[str, Any]]:
    """Precedent refs whose weights sum to exactly 1 (UPS invariant 1)."""
    total = sum(w for _, w in pairs) or 1.0
    weights = [round(w / total, 4) for _, w in pairs]
    weights[0] = round(weights[0] + 1.0 - sum(weights), 4)
    return [{"sample_id": sid, "weight": w} for (sid, _), w in zip(pairs, weights, strict=True)]


def no_data(detail: str = "") -> dict[str, Any]:
    """Provenance for a value with no data at any level (shown as "not considered: no data")."""
    return {"source": "default", "note": f"{NOT_CONSIDERED} {detail}".strip()}


# ------------------------------------------------------------------------------ where the site is


@dataclass(frozen=True)
class SiteWhere:
    city: str | None
    region: str | None
    climate_group: str | None
    how: str

    def describe(self, level: Level) -> str:
        if level == "local" and self.city:
            return self.city
        if level == "region":
            return (self.region or self.climate_group or "the region").replace("_", " ")
        return "all our places"


def climate_group(koppen: str | None) -> str | None:
    try:
        from pingala_typology.places import climate_group as group
    except ImportError:  # pragma: no cover - typology is a dependency
        return None
    g = group(koppen)
    return None if g == "unknown" else g


def utm_to_wgs84(x: float, y: float, zone: int, south: bool) -> tuple[float, float]:
    """Inverse transverse Mercator (WGS84 / UTM, Snyder 1987); lon, lat in degrees."""
    a, f = 6378137.0, 1 / 298.257223563
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    k0 = 0.9996
    x -= 500000.0
    if south:
        y -= 10000000.0
    m = y / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    phi1 = (
        mu
        + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu)
        + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
        + (151 * e1**3 / 96) * math.sin(6 * mu)
    )
    n1 = a / math.sqrt(1 - e2 * math.sin(phi1) ** 2)
    t1 = math.tan(phi1) ** 2
    c1 = ep2 * math.cos(phi1) ** 2
    r1 = a * (1 - e2) / (1 - e2 * math.sin(phi1) ** 2) ** 1.5
    d = x / (n1 * k0)
    lat = phi1 - (n1 * math.tan(phi1) / r1) * (
        d**2 / 2
        - (5 + 3 * t1 + 10 * c1 - 4 * c1**2 - 9 * ep2) * d**4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1**2 - 252 * ep2 - 3 * c1**2) * d**6 / 720
    )
    lon0 = math.radians((zone - 1) * 6 - 180 + 3)
    lon = lon0 + (
        d
        - (1 + 2 * t1 + c1) * d**3 / 6
        + (5 - 2 * c1 + 28 * t1 - 3 * c1**2 + 8 * ep2 + 24 * t1**2) * d**5 / 120
    ) / math.cos(phi1)
    return math.degrees(lon), math.degrees(lat)


def site_lonlat(site: Mapping[str, Any] | None) -> tuple[float, float] | None:
    if not site:
        return None
    crs = str(site.get("crs") or "")
    boundary = site.get("boundary") or {}
    coords = boundary.get("coordinates") or []
    ring = coords[0] if boundary.get("type") == "Polygon" else coords[0][0] if coords else []
    if not ring:
        return None
    cx = sum(p[0] for p in ring) / len(ring)
    cy = sum(p[1] for p in ring) / len(ring)
    m = re.fullmatch(r"EPSG:(\d+)", crs)
    if not m:
        return None
    code = int(m.group(1))
    if code == 4326:
        return cx, cy
    if 32601 <= code <= 32660 or 32701 <= code <= 32760:
        return utm_to_wgs84(cx, cy, code % 100, code >= 32701)
    return None


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 6371.0 * 2 * math.asin(math.sqrt(min(1.0, h)))


def locate_site(site: Mapping[str, Any] | None, stats: LayerStats) -> SiteWhere | None:
    """The site's city / region / climate group: the nearest library place within
    ``NEAR_CITY_KM`` of the boundary, else where its code pack applies; ``None`` when unknown."""
    where = site_lonlat(site)
    if where is not None:
        near = [
            (_km(where, s.centre_wgs84), s.key, s)
            for s in stats.samples.values()
            if s.centre_wgs84 is not None
        ]
        if near:
            dist, _, s = min(near)
            if dist <= NEAR_CITY_KM:
                return SiteWhere(
                    s.city or None,
                    s.region or None,
                    climate_group(s.climate_zone),
                    f"nearest library place ({dist:.0f} km)",
                )
    pack = str(((site or {}).get("code_pack") or {}).get("id") or "")
    if pack in CODE_PACK_PLACE:
        city, region, koppen = CODE_PACK_PLACE[pack]
        return SiteWhere(city, region, climate_group(koppen), f"code pack {pack}")
    return None


# ------------------------------------------------------------------------------ evidence


def short_name(name: str) -> str:
    clean = display_name(name)
    for sep in (" \N{EM DASH} ", " \N{EN DASH} ", " - "):
        if sep in clean:
            return clean.partition(sep)[2].strip()
    return clean


def _metric(record: SampleRecord, analysis_id: str) -> tuple[float, float] | None:
    for m in record.metadata.get("metrics", []) or []:
        if isinstance(m, Mapping) and m.get("analysis_id") == analysis_id:
            if m.get("scalar") is None:
                return None
            return float(m["scalar"]), float(m.get("confidence", 0.5))
    return None


def height_reliability(record: SampleRecord) -> float:
    return sample_form(record).heights_measured


def buildings(record: SampleRecord) -> int | None:
    m = _BUILDINGS.search(record.description or "")
    return int(m.group(1).replace(",", "")) if m else None


#: Upper building height of a place: mean + 2 standard deviations (about the 98th percentile),
#: never above its measured tallest building, so one landmark tower does not set the district's cap.
UPPER_HEIGHT: Final = "derived.height.upper"
HEIGHT_METRICS: Final = frozenset(
    {"form.height.mean", "form.height.max", "form.height.std", UPPER_HEIGHT}
)


def _upper_height(record: SampleRecord) -> tuple[float, float] | None:
    mean, std, top = (
        _metric(record, "form.height.mean"),
        _metric(record, "form.height.std"),
        _metric(record, "form.height.max"),
    )
    if mean is None or std is None:
        return None
    value = mean[0] + 2.0 * std[0]
    return (min(value, top[0]) if top else value), mean[1]


def metric_value(
    record: SampleRecord, analysis_id: str, transform: Callable[[float], float] | None = None
) -> tuple[float, float] | None:
    """``(value, reliability)`` of one measured metric (heights: the measured share)."""
    got = _upper_height(record) if analysis_id == UPPER_HEIGHT else _metric(record, analysis_id)
    if got is None:
        return None
    value, conf = got
    if not math.isfinite(value):
        return None
    rel = height_reliability(record) if analysis_id in HEIGHT_METRICS else conf
    if transform is not None:
        try:
            value = transform(value)
        except (ValueError, ZeroDivisionError):
            return None
    return value, max(0.0, min(1.0, rel))


@dataclass
class DataContext:
    """Everything the estimator reads for one intent."""

    precedents: list[tuple[SampleRecord, float]] = field(default_factory=list)
    library: list[SampleRecord] = field(default_factory=list)
    layers: LayerStats = field(default_factory=LayerStats)
    profiles: list[dict[str, Any]] = field(default_factory=list)
    site: SiteWhere | None = None
    #: the places comparable with this brief and site (``retrieval.comparables``), best first.
    #: Statistics are taken from these before any global quantile.
    comparables: list[Any] = field(default_factory=list)
    #: the brief names a place we hold (``places.resolve``). Then the precedents *are* the ask and
    #: a share is read off them however few they are; otherwise they are only the three closest
    #: matches, which is thin evidence for a share, and the comparable pool is asked first.
    named_place: bool = False
    typology: str | None = None
    typology_why: str = ""
    seed: int = 0

    @property
    def has_data(self) -> bool:
        return bool(
            any(r.metadata.get("metrics") for r, _ in self.precedents)
            or any(r.metadata.get("metrics") for r in self.library)
            or self.layers.samples
            or self.profiles
        )


def library_records(store: VectorStore) -> list[SampleRecord]:
    out = []
    for sid in store.list_ids(Filters()):
        record = store.get(sid)
        if record is not None and record.metadata.get("metrics"):
            out.append(record)
    return sorted(out, key=lambda r: r.key)


def load_profiles(root: Path | None = None) -> list[dict[str, Any]]:
    """Typology profiles (``<typology dir>/profiles.jsonl``); ``[]`` when there are none."""
    try:
        from pingala_typology.store import default_root
    except ImportError:  # pragma: no cover
        return []
    path = (root or default_root()) / "profiles.jsonl"
    if not path.is_file():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return sorted(rows, key=lambda p: str(p["id"]))


# ------------------------------------------------------------------------------ typology choice


def choose_typology(
    profiles: Sequence[Mapping[str, Any]],
    intent: Mapping[str, Any],
    climate: str | None,
) -> tuple[str | None, str]:
    """The typology whose profiles back the plot-scale numbers, chosen the way the kernel chooses
    it (``pingala_kernel.typology``, kernel 0.6.0), so the intent's plot numbers and the kernel's
    per-block typology agree: the kernel's own evidence functions (brief words and places, brief
    height / courtyard signals, fit of the intent's data-derived coverage / heights / FSI to each
    typology's profile, climate prior) with its weights and its height rules. The site-geometry
    terms (surrounding buildings, the code's party walls) are the kernel's alone: it re-chooses per
    block and steers these values into its choice's range. ``intent`` is the intent built so far.

    Single source of truth (W2a): the scores are ``pingala_kernel.typology.evidence_scores``, the
    same function the kernel scores its blocks with, so measured form (coverage, block size, street
    pattern) outweighs modelled heights in both.
    """
    available = {str(p["typology"]) for p in profiles if p.get("metrics")}
    if not available:
        return None, ""
    from pingala_kernel import typology as kt

    ev = kt.evidence_scores(
        intent,
        climate or "unknown",
        typologies=[t for t in kt.TYPOLOGIES if t in available],
    )
    scores, reasons = ev.scores, ev.reasons
    if not scores:
        return None, ""
    typ = min(scores, key=lambda t: (-scores[t], t))
    return typ, "; ".join(reasons[typ]) or "the kernel's typology evidence"


# ------------------------------------------------------------------------------ the estimator


@dataclass(frozen=True)
class Obs:
    value: float
    weight: float
    ref: DatasetRef


#: one layer-statistic observation: value, weight, the place it came from
Obs3 = list[tuple[float, float, str]]


@dataclass(frozen=True)
class Pool:
    """One candidate pool of layer-statistic observations (``Estimator._pool_values``)."""

    level: Level
    where: str
    obs: Obs3
    refs: list[DatasetRef]
    records: list[SampleRecord]
    #: places in the pool that measured nothing (reported as ``weighting.not_mapped``)
    blank: int = 0


class Estimator:
    def __init__(self, data: DataContext) -> None:
        self.data = data
        self._stats_by_id = data.layers.by_sample_id()

    # ---------------------------------------------------------------- helpers
    def draw(self, est: Estimate, key: str) -> Estimate:
        u = seeded_unit(self.data.seed, key)
        span = (est.q75 - est.median) if u > 0 else (est.median - est.q25)
        return est.with_value(est.median + VARIATION * u * span)

    def _precedent_level(self, records: Iterable[SampleRecord]) -> Level:
        site = self.data.site
        if site is None:
            return "global"
        recs = list(records)
        if site.city and recs and all(r.city.lower() == site.city.lower() for r in recs):
            return "local"
        if recs and all(
            (site.region and r.region == site.region)
            or (site.climate_group and climate_group(r.climate_zone) == site.climate_group)
            for r in recs
        ):
            return "region"
        return "global"

    def _in_group(self, record_city: str, region: str, koppen: str, level: Level) -> bool:
        site = self.data.site
        if level == "global":
            return True
        if site is None:
            return False
        if level == "local":
            return bool(site.city) and record_city.lower() == str(site.city).lower()
        return bool(
            (site.region and region == site.region)
            or (site.climate_group and climate_group(koppen) == site.climate_group)
        )

    @staticmethod
    def _names(records: Sequence[SampleRecord]) -> str:
        names = [short_name(r.name) for r in records]
        return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]

    # ---------------------------------------------------------------- precedent metrics
    def precedents_metric(
        self, analysis_id: str, what: str, transform: Callable[[float], float] | None = None
    ) -> Estimate | None:
        obs, used, mass, measured = [], [], 0.0, []
        for record, weight in self.data.precedents:
            got = metric_value(record, analysis_id, transform)
            if got is None:
                continue
            value, rel = got
            ev = evidence.metric_weight(record, analysis_id, rel)
            if weight * ev <= 0:
                continue
            obs.append(Obs(value, weight * ev, DatasetRef("precedent", record.id, weight)))
            used.append(record)
            mass += weight * rel
            measured.append((rel, weight))
        if not obs or mass < MIN_MASS:
            return None
        q25, med, q75 = weighted_quantiles([o.value for o in obs], [o.weight for o in obs])
        share = sum(r * w for r, w in measured) / sum(w for _, w in measured)
        n_buildings = [b for r in used if (b := buildings(r))]
        extra = f", {sum(n_buildings):,} buildings" if len(n_buildings) == len(used) else ""
        if analysis_id in HEIGHT_METRICS:
            extra += f", {round(share * 100)}% of heights measured"
        note = (
            f"{what}: weighted median of the measured values of {self._names(used)} "
            f"({len(used)} precedent{'s' if len(used) > 1 else ''}{extra})."
        )
        return Estimate(
            med,
            med,
            q25,
            q75,
            self._precedent_level(used),
            "weighted_median",
            len(used),
            tuple(o.ref for o in obs),
            note,
            measured_share=share,
            precedent_refs=tuple((o.ref.id, o.weight) for o in obs),
        )

    def precedents_chamfer(self) -> Estimate | None:
        """Chamfered block corners (RFC-0020): the precedents' measured corner cuts (layer
        statistics, ``layer_stats.block_corners``). A place whose block corners are mostly cut
        (:data:`CHAMFERED_SHARE`) counts its median cut length, the others 0 m; the weighted
        median of those. None when no precedent's buildings were measured, or the result is
        square corners (absent = square)."""
        obs: list[Obs] = []
        used: list[tuple[SampleRecord, Mapping[str, Any]]] = []
        for record, weight in self.data.precedents:
            st = self._stats_by_id.get(record.id)
            if st is None or not st.block_corners or weight <= 0:
                continue
            corners = st.block_corners
            cut = chamfer_of(corners)
            obs.append(Obs(cut, weight, DatasetRef("layer_stats", f"layer_stats:{st.key}")))
            used.append((record, corners))
        if not obs:
            return None
        q25, med, q75 = weighted_quantiles([o.value for o in obs], [o.weight for o in obs])
        if med < 1.0:
            return None
        parts = ", ".join(
            f"{short_name(r.name)} {round(float(c.get('chamfer_share') or 0) * 100)}% of "
            f"{int(c.get('corners') or 0)} block corners cut, median "
            f"{float(c.get('chamfer_m') or 0):g} m"
            for r, c in used
        )
        note = (
            "Chamfered block corners: the 45-degree corner cut measured on the precedents' "
            f"buildings ({parts})."
        )
        return Estimate(
            med,
            med,
            q25,
            q75,
            self._precedent_level([r for r, _ in used]),
            "weighted_median",
            len(obs),
            tuple(o.ref for o in obs),
            note,
            precedent_refs=tuple((r.id, o.weight) for (r, _), o in zip(used, obs, strict=True)),
        )

    def library_metric(
        self,
        analysis_id: str,
        what: str,
        level: Level,
        transform: Callable[[float], float] | None = None,
    ) -> Estimate | None:
        obs = []
        for record in self.data.library:
            if not self._in_group(record.city, record.region, record.climate_zone, level):
                continue
            got = metric_value(record, analysis_id, transform)
            if got is None or got[1] <= 0:
                continue
            ev = evidence.metric_weight(record, analysis_id, got[1])
            if ev <= 0:
                continue
            obs.append((got[0], got[1], ev, record.id))
        reliable = sum(r for _, r, _, _ in obs)
        if len(obs) < MIN_SAMPLES[level] or reliable < MIN_RELIABLE[level]:
            return None
        q25, med, q75 = weighted_quantiles([v for v, _, _, _ in obs], [w for _, _, w, _ in obs])
        site = self.data.site
        where = site.describe(level) if site else "all our places"
        scope = "global" if level == "global" else f"{level}:{_slug(where)}"
        share = reliable / len(obs)
        measured = (
            f", {round(share * 100)}% of heights measured" if analysis_id in HEIGHT_METRICS else ""
        )
        note = (
            f"{what}: evidence-weighted median of {len(obs)} library places in {where}"
            f"{measured}."
        )
        return Estimate(
            med,
            med,
            q25,
            q75,
            level,
            "weighted_median",
            len(obs),
            (DatasetRef("library", f"library:{scope}"),),
            note,
            measured_share=share,
            weighting=evidence.weights_ref([(rid, w) for _, _, w, rid in obs]),
        )

    def library_quantile(
        self,
        analysis_id: str | None,
        what: str,
        q: float,
        getter: Callable[[SampleLayerStats], float | None] | None = None,
        transform: Callable[[float], float] | None = None,
    ) -> Estimate | None:
        """The ``q`` quantile of every library place (a metric, or a layer statistic)."""
        if getter is not None:
            values = [v for s in self.data.layers.samples.values() if (v := getter(s)) is not None]
            ref = DatasetRef("layer_stats", "layer_stats:global")
        else:
            assert analysis_id is not None
            values = [
                got[0]
                for r in self.data.library
                if (got := metric_value(r, analysis_id, transform)) is not None
            ]
            ref = DatasetRef("library", "library:global")
        if len(values) < MIN_SAMPLES["global"]:
            return None
        ones = [1.0] * len(values)
        q25, _, q75 = weighted_quantiles(values, ones)
        (v,) = weighted_quantiles(values, ones, (q,))
        note = f"{what}: the {_ordinal(q)} percentile of {len(values)} measured library places."
        return Estimate(v, v, q25, q75, "global", "quantile", len(values), (ref,), note, quantile=q)

    # ---------------------------------------------------------------- comparable places
    def comparable_stat(
        self,
        what: str,
        q: float,
        getter: Callable[[SampleLayerStats], float | None] | None = None,
        analysis_id: str | None = None,
        transform: Callable[[float], float] | None = None,
    ) -> Estimate | None:
        """The ``q`` quantile of the *comparable* places (``retrieval.comparables``) instead of a
        global one, weighted by evidence. ``None`` when too few of them measured it, so the caller
        can fall back to the wider hierarchy or say "not considered: no data"."""
        from pingala_intent import retrieval

        pool = self.data.comparables
        if not pool:
            return None
        by_id = self._stats_by_id

        def value_of(record: SampleRecord) -> float | None:
            if getter is not None:
                st = by_id.get(record.id)
                return None if st is None else getter(st)
            assert analysis_id is not None
            got = metric_value(record, analysis_id, transform)
            return None if got is None or got[1] <= 0 else got[0]

        obs, blank = retrieval.pool_values(pool, value_of)
        if len(obs) < retrieval.MIN_POOL:
            return None
        values = [v for v, _, _ in obs]
        weights = [w for _, w, _ in obs]
        q25, _, q75 = weighted_quantiles(values, weights)
        (v,) = weighted_quantiles(values, weights, (q,))
        stat = "median" if q == 0.5 else f"{_ordinal(q)} percentile"
        note = (
            f"{what}: evidence-weighted {stat} of "
            f"{retrieval.describe(pool, len(obs), blank)}."
        )
        kind = "layer_stats" if getter is not None else "library"
        level: Level = "local" if all(c.context >= retrieval.SAME_CITY for c in pool[:3]) else (
            "region" if any(c.context >= retrieval.SAME_CLIMATE for c in pool[:3]) else "global"
        )
        return Estimate(
            v,
            v,
            q25,
            q75,
            level,
            "weighted_median" if q == 0.5 else "quantile",
            len(obs),
            (DatasetRef(kind, f"{kind}:comparable"),),  # type: ignore[arg-type]
            note,
            quantile=None if q == 0.5 else q,
            weighting=evidence.weights_ref(
                [(sid, w) for _, w, sid in obs], not_mapped=blank
            ),
        )

    # ---------------------------------------------------------------- typology
    def _profile(self, level_kind: str, value: str | None) -> Mapping[str, Any] | None:
        if not self.data.typology:
            return None
        pid = f"typ:{self.data.typology}:{level_kind}" + ("" if value is None else f":{value}")
        return next((p for p in self.data.profiles if p["id"] == pid), None)

    def typology_metric(
        self,
        key: str,
        what: str,
        *,
        block: bool = False,
        levels: Sequence[Level] = ("region", "global"),
    ) -> Estimate | None:
        site = self.data.site
        groups: list[tuple[Level, str, str | None]] = []
        if "region" in levels and site is not None:
            if site.region:
                groups.append(("region", "region", site.region))
            if site.climate_group:
                groups.append(("region", "climate", site.climate_group))
        if "global" in levels:
            groups.append(("global", "all", None))
        for level, kind, value in groups:
            profile = self._profile(kind, value)
            if profile is None:
                continue
            src = profile["block_metrics"] if block else profile["metrics"]
            d = src.get(key)
            if not d or int(d.get("n", 0)) < MIN_PROFILE_N:
                continue
            where = (value or "all regions").replace("_", " ")
            label = profile.get("label", self.data.typology)
            unit = "blocks" if block else "plots"
            note = (
                f"{what}: median of {int(d['n']):,} measured {label} {unit} in {where} "
                f"(typology dataset)."
            )
            return Estimate(
                float(d["median"]),
                float(d["median"]),
                float(d["q25"]),
                float(d["q75"]),
                level,
                "median",
                int(d["n"]),
                (DatasetRef("typology_profile", profile["id"]),),
                note,
            )
        return None

    def typology_share(self, what: str, typology: str | None = None) -> Estimate | None:
        """The profile's courtyard share (blocks with a courtyard), most local group first."""
        typ = typology or self.data.typology
        site = self.data.site
        keys = []
        if site and site.region:
            keys.append(("region", f"typ:{typ}:region:{site.region}"))
        if site and site.climate_group:
            keys.append(("region", f"typ:{typ}:climate:{site.climate_group}"))
        keys.append(("global", f"typ:{typ}:all"))
        for level, pid in keys:
            p = next((x for x in self.data.profiles if x["id"] == pid), None)
            if p is None or p.get("courtyard_share") is None or p["n_blocks"] < MIN_PROFILE_N:
                continue
            v = float(p["courtyard_share"])
            note = (
                f"{what}: share of {p['n_blocks']:,} measured {p['label']} blocks with a courtyard."
            )
            return Estimate(
                v,
                v,
                v,
                v,
                level,
                "share",
                int(p["n_blocks"]),  # type: ignore[arg-type]
                (DatasetRef("typology_profile", pid),),
                note,
            )
        return None

    # ---------------------------------------------------------------- the metric hierarchy
    def metric(
        self,
        analysis_id: str,
        what: str,
        *,
        transform: Callable[[float], float] | None = None,
        typology_key: str | None = None,
        typology_block: bool = False,
        typology_transform: Callable[[float], float] | None = None,
    ) -> Estimate | None:
        """Precedents -> local library -> typology (region) -> library (region) -> typology
        (all) -> library (global)."""
        est = self.precedents_metric(analysis_id, what, transform)
        est = est or self.library_metric(analysis_id, what, "local", transform)
        if est is None and typology_key:
            est = self.typology_metric(typology_key, what, block=typology_block, levels=("region",))
            if est is not None and typology_transform:
                est = est.mapped(typology_transform, est.note, est.statistic)
        est = est or self.library_metric(analysis_id, what, "region", transform)
        if est is None and typology_key:
            est = self.typology_metric(typology_key, what, block=typology_block, levels=("global",))
            if est is not None and typology_transform:
                est = est.mapped(typology_transform, est.note, est.statistic)
        return est or self.library_metric(analysis_id, what, "global", transform)

    # ---------------------------------------------------------------- layer statistics
    def _pool_values(
        self, pick: Callable[[SampleLayerStats], Sequence[float]]
    ) -> list[Pool]:
        """Candidate pools, most specific first: precedents, comparable places, city, region,
        global. Each observation carries the place it came from, so the weighting reaches
        provenance; ``blank`` counts the places in the pool that measured nothing."""
        pools: list[Pool] = []
        obs: Obs3 = []
        refs, recs = [], []
        for record, weight in self.data.precedents:
            s = self._stats_by_id.get(record.id)
            vals = list(pick(s)) if s else []
            if vals and weight > 0:
                obs += [(v, weight / len(vals), record.id) for v in vals]
                refs.append(DatasetRef("precedent", record.id, weight))
                recs.append(record)
        pools.append(Pool(self._precedent_level(recs), "precedents", obs, refs, recs, 0))
        # the comparable places for this brief and site, before any city / region / global pool
        cobs: Obs3 = []
        blank = 0
        for c in self.data.comparables:
            s = self._stats_by_id.get(c.record.id)
            vals = list(pick(s)) if s else []
            if not vals:
                blank += 1
            elif c.weight > 0:
                cobs += [(v, c.weight / len(vals), c.record.id) for v in vals]
        if cobs:
            pools.append(
                Pool(
                    self._precedent_level([c.record for c in self.data.comparables]),
                    "comparables",
                    cobs,
                    [DatasetRef("layer_stats", "layer_stats:comparable")],
                    [],
                    blank,
                )
            )
        for level in ("local", "region", "global"):
            got: Obs3 = [
                (v, 1.0, s.sample_id or s.key)
                for s in self.data.layers.samples.values()
                if self._in_group(s.city, s.region, s.climate_zone, level)  # type: ignore[arg-type]
                for v in pick(s)
            ]
            where = self.data.site.describe(level) if self.data.site else "all our places"
            scope = "global" if level == "global" else f"{level}:{_slug(where)}"
            pools.append(
                Pool(level, where, got, [DatasetRef("layer_stats", f"layer_stats:{scope}")], [], 0)
            )
        return pools

    def streets(
        self,
        level_cls: str,
        what: str,
        kind: Literal["widths", "splits"],
        *,
        skip_precedents: bool = False,
    ) -> Estimate | None:
        pick = (
            (lambda s: s.widths.get(level_cls, ()))
            if kind == "widths"
            else (lambda s: s.splits.get(level_cls, ()))
        )
        for pool in self._pool_values(pick):
            level, where, recs = pool.level, pool.where, pool.records
            obs, refs = pool.obs, pool.refs
            if skip_precedents and where == "precedents":
                continue
            if len(obs) < MIN_SEGMENTS:
                continue
            q25, med, q75 = weighted_quantiles([v for v, _, _ in obs], [w for _, w, _ in obs])
            src = (
                f"the precedents {self._names(recs)}"
                if where == "precedents"
                else "comparable measured places"
                if where == "comparables"
                else where
            )
            note = f"{what}: median of {len(obs):,} measured {level_cls} streets in {src}."
            return Estimate(
                med,
                med,
                q25,
                q75,
                level,
                "weighted_median" if recs else "median",
                len(obs),
                tuple(refs),
                note,
                precedent_refs=_prefs(recs, refs),
                weighting=evidence.weights_ref(
                    [(sid, w) for _, w, sid in obs], not_mapped=pool.blank
                ),
            )
        return None

    def layer_share(
        self,
        getter: Callable[[SampleLayerStats], float | None],
        what: str,
    ) -> Estimate | None:
        """A per-place layer statistic: precedents (weighted) -> comparable places -> city ->
        region -> global. A place that did not measure the thing asked for is left out, never
        counted as a zero (``layer_stats.py``, "measured zero vs not mapped")."""

        def pick(s: SampleLayerStats) -> Sequence[float]:
            v = getter(s)
            return () if v is None else (v,)

        from pingala_intent import retrieval

        pools = self._pool_values(pick)
        thin_precedents = not self.data.named_place and any(
            p.where == "comparables" and len(p.obs) >= retrieval.MIN_POOL for p in pools
        )
        for pool in pools:
            level, where, recs = pool.level, pool.where, pool.records
            obs, refs = pool.obs, pool.refs
            if where == "precedents" and thin_precedents:
                continue  # three close matches are thinner evidence for a share than the pool
            need = retrieval.MIN_POOL if where == "comparables" else (
                1 if where == "precedents" else MIN_SAMPLES[level]
            )
            if len(obs) < need or (where == "precedents" and sum(w for _, w, _ in obs) < MIN_MASS):
                continue
            q25, med, q75 = weighted_quantiles([v for v, _, _ in obs], [w for _, w, _ in obs])
            gap = f", {pool.blank} did not measure it" if pool.blank else ""
            src = (
                self._names(recs)
                if where == "precedents"
                else f"{len(obs)} comparable measured places{gap}"
                if where == "comparables"
                else f"{len(obs)} library places in {where}"
            )
            kind = "weighted median" if recs or where == "comparables" else "median"
            note = f"{what}: {kind} of {src} (measured street and open-space layers)."
            return Estimate(
                med,
                med,
                q25,
                q75,
                level,
                "weighted_median" if recs or where == "comparables" else "median",
                len(obs),
                tuple(refs),
                note,
                precedent_refs=_prefs(recs, refs),
                weighting=evidence.weights_ref(
                    [(sid, w) for _, w, sid in obs], not_mapped=pool.blank
                ),
            )
        return None


# ------------------------------------------------------------------------------ methods dataset


def methods_catchment() -> Estimate | None:
    """A park's walking catchment (m) from the methods dataset (``libs/methods``): the radius
    ranges (``*_r_m``) of its open-space set-cover records, which place parks so every home is
    covered. ``None`` when the dataset has none."""
    try:
        from pingala_methods import load_records
    except ImportError:  # pragma: no cover - the dataset ships with the workspace
        return None
    values: list[float] = []
    ids: list[str] = []
    for r in load_records():
        if r.get("stage") != "open_space" or r.get("family") != "set-cover":
            continue
        for key, span in sorted((r.get("params") or {}).items()):
            if key.endswith("_r_m") and isinstance(span, list) and len(span) == 2:
                values += [float(span[0]), float(span[1])]
                if r["id"] not in ids:
                    ids.append(r["id"])
    if not values:
        return None
    q25, med, q75 = weighted_quantiles(values, [1.0] * len(values))
    note = (
        f"Park catchment: median of the catchment radii ({min(values):.0f}-{max(values):.0f} m) "
        f"of the methods dataset's open-space set-cover records ({', '.join(ids)})."
    )
    return Estimate(
        med,
        med,
        q25,
        q75,
        "global",
        "median",
        len(ids),
        tuple(DatasetRef("methods", f"methods:{i}") for i in ids),
        note,
    )


# ------------------------------------------------------------------------------ use statistics

#: an active-frontage share needs at least this many buildings behind it
MIN_USE_BUILDINGS: Final = 30

UsePool = tuple[
    Level, str, list[tuple[Mapping[str, Any], float]], list[DatasetRef], list[SampleRecord]
]


def _use_pools(est: Estimator) -> list[UsePool]:
    """Places with use statistics (POIs mapped well enough), most specific first: the
    precedents (weighted), the site's city, its region, all places."""
    pools: list[UsePool] = []
    got: list[tuple[Mapping[str, Any], float]] = []
    refs: list[DatasetRef] = []
    recs: list[SampleRecord] = []
    for record, weight in est.data.precedents:
        s = est._stats_by_id.get(record.id)
        u = s.uses if s is not None else None
        if u and not u.get("poi_poor") and weight > 0:
            got.append((u, weight))
            refs.append(DatasetRef("precedent", record.id, weight))
            recs.append(record)
    pools.append((est._precedent_level(recs), "precedents", got, refs, recs))
    for level in ("local", "region", "global"):
        places = [
            (s.uses, 1.0)
            for s in est.data.layers.samples.values()
            if s.uses
            and not s.uses.get("poi_poor")
            and est._in_group(s.city, s.region, s.climate_zone, level)  # type: ignore[arg-type]
        ]
        where = est.data.site.describe(level) if est.data.site else "all our places"
        scope = "global" if level == "global" else f"{level}:{_slug(where)}"
        ref = DatasetRef("use_stats", f"use_stats:{scope}")
        pools.append((level, where, places, [ref], []))  # type: ignore[arg-type]
    return pools


def use_estimate(
    est: Estimator,
    what: str,
    counts: Callable[[Mapping[str, Any]], tuple[float, float] | None],
    unit: Literal["buildings", "places"],
) -> Estimate | None:
    """A share from the places' use statistics: ``counts(stats)`` gives ``(part, whole)`` per
    place (buildings, or floor area). The value is the pooled share of the parts (weighted by
    precedent weight in the precedent pool); the IQR is the spread of the places' own shares;
    ``n`` is the number of buildings (``unit="buildings"``) or places behind it."""
    for level, where, places, refs, recs in _use_pools(est):
        rows = [(c, w) for u, w in places if (c := counts(u)) is not None and c[1] > 0]
        if not rows:
            continue
        whole = sum(c[1] for c, _ in rows)
        if unit == "buildings" and whole < MIN_USE_BUILDINGS:
            continue
        need = 1 if where == "precedents" else MIN_SAMPLES[level]
        if len(rows) < need or (where == "precedents" and sum(w for _, w in rows) < MIN_MASS):
            continue
        shares = [c[0] / c[1] for c, _ in rows]
        weights = [w * (c[1] if unit == "buildings" else 1.0) for c, w in rows]
        q25, _, q75 = weighted_quantiles(shares, [w for _, w in rows])
        pooled = sum(s * w for s, w in zip(shares, weights, strict=True)) / sum(weights)
        n = int(whole) if unit == "buildings" else len(rows)
        src = (
            f"the precedents {est._names(recs)}"
            if where == "precedents"
            else f"{len(rows)} places in {where}"
        )
        per = f"{n:,} buildings" if unit == "buildings" else f"{n} place{'s' if n != 1 else ''}"
        note = (
            f"{what}: {round(pooled * 100)}% in {src} ({per}; mapped shops, services and "
            "building uses)."
        )
        return Estimate(
            pooled,
            pooled,
            min(q25, pooled),
            max(q75, pooled),
            level,
            "share",
            n,
            tuple(refs),
            note,
            precedent_refs=_prefs(recs, refs),
        )
    return None


def _prefs(
    recs: Sequence[SampleRecord], refs: Sequence[DatasetRef]
) -> tuple[tuple[str, float], ...]:
    """Precedent refs of a precedent pool (refs and records pair up one to one there)."""
    if not recs:
        return ()
    return tuple((r.id, ref.weight or 0.0) for r, ref in zip(recs, refs, strict=True))


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "x"


def _ordinal(q: float) -> str:
    n = round(q * 100)
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def combined(
    parts: Sequence[Estimate], value: float, note: str, statistic: str = "derived"
) -> Estimate:
    """An estimate derived from several (e.g. perimeter from area and compactness): the widest
    level, all datasets, the smallest n."""
    order = {"local": 0, "region": 1, "global": 2}
    level = max((p.level for p in parts), key=lambda lv: order[lv])
    datasets = tuple(dict.fromkeys(d for p in parts for d in p.datasets))
    refs = next((p.precedent_refs for p in parts if p.precedent_refs), ())
    return Estimate(
        value,
        value,
        value,
        value,
        level,
        statistic,
        min(p.n for p in parts),  # type: ignore[arg-type]
        datasets,
        note,
        precedent_refs=refs,
    )
