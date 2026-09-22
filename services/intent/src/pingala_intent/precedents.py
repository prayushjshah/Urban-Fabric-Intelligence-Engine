"""Brief-faithful precedent ranking: the brief's explicit form wins over word overlap.

Every library sample gets one score in [0, 1] (``PrecedentMatch.similarity`` on the intent), the
weighted mean of the components the brief gives a target for:

=============  ======  ===================================================================
component      weight  compares
=============  ======  ===================================================================
``height``     0.35    measured mean and max height (``form.height.*``) with the brief's
                       storeys / tall / low-rise ask, on a log scale
``fsi``        0.12    built intensity (``form.fsi``) with dense / low-density / FSI asks
``layout``     0.15    street-grid regularity (``form.network.orientation_entropy``): grid
                       vs winding
``streets``    0.08    intersections per km² (``form.network.intersection_density``): big
                       tower blocks vs fine lanes
``cues``       0.15    the brief's cues (towers, low-rise, courtyards, markets, car-free,
                       winding lanes, grid) in the sample's tags or shown by its
                       measurements (``measured_cues``)
``place``      0.30    only when the brief names a place ("like Barcelona")
``region``     0.15    only when the brief names a region ("a medieval European city")
``text``       0.12    word overlap of the brief with the sample's description
                       (``pingala_knowledge`` hashed text vectors)
=============  ======  ===================================================================

A component the brief says nothing about is left out (weights are renormalised). Measured
metrics count by how much of them was measured: a height fit counts in full when all heights were
measured (Data Hub official heights) and falls back to the sample's tags otherwise; tag-only
evidence is shrunk towards a neutral 0.5 so it can never out-rank a measured match. Seed
samples without metrics are ranked on their tags alone.

Results are deterministic (score, then key) and diverse: the same place never appears twice
(seed and Data Hub copies of one neighbourhood) and at most two samples come from one city.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from pingala_knowledge.analysed import PROVISIONAL_LABEL
from pingala_knowledge.embedding import text_embedding
from pingala_knowledge.store import Filters, SampleRecord, VectorStore

from pingala_intent.signals import BriefSignals, SignalView, stated_height_max

FLOOR_M: Final = 3.2
#: A lead precedent at or above this score is a close match: the summary names it and the Review
#: screen shows no "no close match" hint (``apps/web`` PrecedentCards uses the same 0.6).
CLOSE_MATCH: Final = 0.6
#: Hashed text cosine at which word overlap counts as a full text match.
TEXT_FULL: Final = 0.45
MAX_PER_CITY: Final = 2
#: Measured-cue thresholds: share measured, mean height of a tower district / low-rise fabric (m).
MEASURED_ENOUGH: Final = 0.5
TOWER_MEAN_M: Final = 25.0
LOW_RISE_MEAN_M: Final = 12.0

WEIGHTS: Final[dict[str, float]] = {
    "height": 0.35,
    "fsi": 0.12,
    "layout": 0.15,
    "streets": 0.08,
    "cues": 0.15,
    "place": 0.30,
    "region": 0.15,
    "text": 0.12,
}

#: Region words in a brief ("a medieval European city") -> CitySample regions.
REGION_WORDS: Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    (r"\b(latin|south|central) american?\b", ("latin_america",)),
    (r"\bnorth american?\b|\bamerican\b", ("north_america",)),
    (r"\beurop(e|ean)\b|\bmediterranean\b|\bscandinavian\b|\bnordic\b", ("europe",)),
    (r"\bsouth asian?\b|\bindian?\b", ("south_asia",)),
    (r"\bsouth[- ]?east asian?\b", ("southeast_asia",)),
    (r"\beast asian?\b|\bchinese\b|\bjapanese\b", ("east_asia",)),
    (r"\bmiddle[- ]eastern\b|\barab(ic)?\b|\bpersian\b", ("west_asia",)),
    (r"\bafrican?\b", ("africa",)),
)

#: Tag families a brief cue looks for in a sample's style tags.
CUE_TAGS: Final[dict[str, frozenset[str]]] = {
    "towers": frozenset({"towers", "high-rise", "hdb", "skyscraper"}),
    "low-rise": frozenset({"low-rise", "row-house", "terraces"}),
    "courtyard": frozenset(
        {"courtyard", "pol", "hutong", "siheyuan", "haveli", "wada", "medina", "casa-chorizo"}
    ),
    "organic": frozenset(
        {"medieval", "organic", "hill-town", "narrow-lanes", "dead-end-lanes", "stone-town"}
    ),
    "grid": frozenset({"grid", "planned", "wards", "chamfered"}),
    "car-free": frozenset({"car-free", "pedestrian"}),
    "market": frozenset({"market", "bazaar", "souk", "katra"}),
    "superblock": frozenset({"superblock"}),
}
#: Tags that contradict a cue (a tower brief should not lean on a low-rise place, and so on).
CUE_CONTRA: Final[dict[str, frozenset[str]]] = {
    "towers": frozenset({"low-rise"}),
    "low-rise": frozenset({"towers", "high-rise", "hdb"}),
    "grid": frozenset({"organic", "hill-town", "dead-end-lanes"}),
    "organic": frozenset({"planned", "perimeter-block", "radial", "superblock"}),
}
ORGANIC_WORDS: Final = frozenset({"medieval", "organic", "hill-town", "laneways"})

#: Tag-derived form priors (used where nothing was measured): height mean / max (m), FSI,
#: organicness (0 grid .. 1 winding), intersections per km².
_PRIOR_HEIGHT: Final[dict[str, tuple[float, float]]] = {
    "high-rise": (35.0, 110.0),
    "towers": (35.0, 110.0),
    "hdb": (35.0, 90.0),
    "mid-rise": (17.0, 30.0),
    "low-rise": (9.0, 13.0),
}
_PRIOR_RELIABILITY: Final = 0.35
_MEASURED_HEIGHTS: Final = re.compile(r"(\d{1,3})% with measured heights")


# ------------------------------------------------------------------------------ brief targets


@dataclass(frozen=True)
class FormTarget:
    """What the brief asks of the fabric; ``None`` = not said."""

    height_mean_m: float | None = None
    height_max_m: float | None = None
    fsi: float | None = None
    organicness: float | None = None
    intersections_per_km2: float | None = None
    cues: tuple[str, ...] = ()
    places: tuple[str, ...] = ()
    regions: tuple[str, ...] = ()

    @property
    def says_form(self) -> bool:
        return any(
            v is not None
            for v in (self.height_max_m, self.fsi, self.organicness, self.intersections_per_km2)
        ) or bool(self.cues or self.places or self.regions)


def _typical_mean(height_max: float) -> float:
    """Mean height of a district whose tallest buildings reach ``height_max`` (towers stand among
    lower buildings; low-rise fabric is nearly uniform)."""
    return min(0.85 * height_max, 12.0 + 0.2 * height_max)


def brief_regions(brief: str) -> tuple[str, ...]:
    """CitySample regions a brief names ("European" -> ``europe``), in a fixed order."""
    text = brief.lower()
    found: list[str] = []
    for pattern, regions in REGION_WORDS:
        if re.search(pattern, text):
            found.extend(r for r in regions if r not in found)
            text = re.sub(pattern, " ", text)  # "latin american" is not also "american"
    return tuple(found)


def form_target(signals: BriefSignals, brief: str = "") -> FormTarget:
    """The brief's explicit form signals as fabric targets (``brief`` adds named regions)."""
    s = SignalView(signals)
    kw = set(s.style_keywords)
    hmax: float | None = None
    stated = stated_height_max(s, FLOOR_M)
    if stated is not None:
        hmax = stated[0]
    elif s.height == "high" or "high-rise" in kw:
        hmax = 90.0
    elif s.height == "low" or "low-rise" in kw:
        hmax = 12.0
    elif s.height == "medium" or "mid-rise" in kw:
        hmax = 24.0
    towers = hmax is not None and hmax >= 36.0
    low = hmax is not None and hmax <= 15.0

    fsi: float | None = s.fsi_target
    if fsi is None and s.density == "high":
        fsi = 4.0 if towers else 2.8
    elif fsi is None and s.density == "low":
        fsi = 0.9
    elif fsi is None and low:
        fsi = 0.45 * hmax / FLOOR_M if hmax else None

    organicness: float | None = None
    streets: float | None = None
    winding = bool(kw & ORGANIC_WORDS)
    if "grid" in kw and not winding:
        organicness, streets = 0.0, 90.0 if towers else 130.0
    elif winding:
        organicness, streets = 0.9, 350.0
    elif "narrow-lanes" in kw:
        organicness, streets = 0.7, 260.0

    cues: list[str] = []
    if towers:
        cues.append("towers")
    if low:
        cues.append("low-rise")
    if s.courtyards or "courtyard" in kw:
        cues.append("courtyard")
    if winding or "narrow-lanes" in kw:
        cues.append("organic")
    if "grid" in kw and not winding:
        cues.append("grid")
    if s.car_access == "none":
        cues.append("car-free")
    if kw & {"market", "bazaar"}:
        cues.append("market")
    if "superblock" in kw:
        cues.append("superblock")
    return FormTarget(
        height_mean_m=_typical_mean(hmax) if hmax else None,
        height_max_m=hmax,
        fsi=fsi,
        organicness=organicness,
        intersections_per_km2=streets,
        cues=tuple(cues),
        places=tuple(p.lower() for p in s.precedent_places),
        regions=brief_regions(brief),
    )


# ------------------------------------------------------------------------------ sample form


@dataclass(frozen=True)
class Measured:
    value: float
    reliability: float  # 0 = modelled / unknown .. 1 = fully measured


@dataclass(frozen=True)
class SampleForm:
    height_mean: Measured | None = None
    height_max: Measured | None = None
    fsi: Measured | None = None
    organicness: Measured | None = None
    intersections: Measured | None = None
    prior_height: tuple[float, float] | None = None
    tags: frozenset[str] = field(default_factory=frozenset)

    @property
    def heights_measured(self) -> float:
        return self.height_mean.reliability if self.height_mean else 0.0


def _metrics(record: SampleRecord) -> dict[str, Mapping[str, Any]]:
    return {
        str(m["analysis_id"]): m
        for m in record.metadata.get("metrics", []) or []
        if isinstance(m, Mapping) and m.get("scalar") is not None
    }


def measured_height_share(record: SampleRecord) -> float | None:
    """Share of buildings whose height was measured (not modelled), when the sample says.

    UPS 1.3.0 has no field for it: the Data Hub writes it into the description ("98% with
    measured heights"); a ``height_measured_share`` metadata value wins when present."""
    raw = record.metadata.get("height_measured_share")
    if isinstance(raw, int | float):
        return max(0.0, min(1.0, float(raw)))
    m = _MEASURED_HEIGHTS.search(record.description)
    return int(m.group(1)) / 100 if m else None


def sample_form(record: SampleRecord) -> SampleForm:
    metrics = _metrics(record)
    tags = frozenset(record.style_tags)

    def metric(analysis_id: str, reliability: float | None = None) -> Measured | None:
        m = metrics.get(analysis_id)
        if m is None:
            return None
        rel = float(m.get("confidence", 0.5)) if reliability is None else reliability
        return Measured(float(m["scalar"]), max(0.0, min(1.0, rel)))

    share = measured_height_share(record)
    if share is None:  # height confidence 0.5 = all modelled, 1.0 = all measured
        conf = metrics.get("form.height.mean", {}).get("confidence")
        share = max(0.0, (float(conf) - 0.5) / 0.5) if conf is not None else 0.0
    entropy = metric("form.network.orientation_entropy")
    organic = (
        Measured(max(0.0, min(1.0, (entropy.value - 0.35) / 0.6)), entropy.reliability)
        if entropy
        else None
    )
    prior = next((_PRIOR_HEIGHT[t] for t in ("high-rise", "towers", "hdb") if t in tags), None)
    prior = prior or next((_PRIOR_HEIGHT[t] for t in ("low-rise", "mid-rise") if t in tags), None)
    return SampleForm(
        height_mean=metric("form.height.mean", share),
        height_max=metric("form.height.max", share),
        fsi=metric("form.fsi"),
        organicness=organic,
        intersections=metric("form.network.intersection_density"),
        prior_height=prior,
        tags=tags,
    )


# ------------------------------------------------------------------------------ scoring


def log_fit(value: float, target: float, tolerance: float = math.log(2)) -> float:
    """1 at the target, exp(-1) ≈ 0.37 a factor ``e**tolerance`` away (log scale)."""
    if value <= 0 or target <= 0:
        return 0.0
    return math.exp(-((math.log(value / target) / tolerance) ** 2))


def _blend(measured: float | None, reliability: float, prior: float | None) -> float:
    """Measured evidence by its reliability; the rest from the tag prior shrunk towards 0.5."""
    fallback = 0.5 + _PRIOR_RELIABILITY * ((prior if prior is not None else 0.5) - 0.5)
    if measured is None:
        return fallback
    return reliability * measured + (1.0 - reliability) * fallback


def _height_fit(mean: float, top: float, target: FormTarget) -> float:
    assert target.height_mean_m is not None and target.height_max_m is not None
    # Taller than asked is a milder miss for a tower brief than shorter (and vice versa).
    towers = target.height_max_m >= 36.0
    above = math.log(4) if towers else math.log(2)
    tol = above if top > target.height_max_m else math.log(2)
    return 0.6 * log_fit(mean, target.height_mean_m) + 0.4 * log_fit(top, target.height_max_m, tol)


def measured_cues(form: SampleForm) -> frozenset[str]:
    """Cues the measurements show even where the tags are silent (Data Hub samples often carry
    few tags): towers / low-rise from mostly measured heights, grid / winding from the street
    orientation."""
    cues: set[str] = set()
    h = form.height_mean
    if h is not None and h.reliability >= MEASURED_ENOUGH:
        if h.value >= TOWER_MEAN_M:
            cues.add("towers")
        elif h.value < LOW_RISE_MEAN_M:
            cues.add("low-rise")
    o = form.organicness
    if o is not None and o.reliability >= MEASURED_ENOUGH:
        if o.value <= 0.2:
            cues.add("grid")
        elif o.value >= 0.6:
            cues.add("organic")
    return frozenset(cues)


def _cue_fit(cues: Sequence[str], form: SampleForm) -> float:
    tags, shown = form.tags, measured_cues(form)
    hits = []
    for cue in cues:  # the curated tags speak first, then the measurements
        if tags & CUE_TAGS[cue]:
            hits.append(1.0)
        elif tags & CUE_CONTRA.get(cue, frozenset()):
            hits.append(0.0)
        elif cue in shown:
            hits.append(1.0)
        else:
            hits.append(0.3)
    return sum(hits) / len(hits)


def score_components(
    target: FormTarget, form: SampleForm, text_similarity: float, record: SampleRecord
) -> dict[str, float]:
    """Per-component fit in [0, 1] for the components the brief gives a target for."""
    comps: dict[str, float] = {"text": min(1.0, max(0.0, text_similarity) / TEXT_FULL)}
    if target.height_max_m is not None:
        measured = (
            _height_fit(form.height_mean.value, form.height_max.value, target)
            if form.height_mean and form.height_max
            else None
        )
        prior = _height_fit(*form.prior_height, target) if form.prior_height else None
        comps["height"] = _blend(measured, form.heights_measured, prior)
    if target.fsi is not None:
        fsi = form.fsi
        comps["fsi"] = _blend(
            log_fit(fsi.value, target.fsi) if fsi else None, fsi.reliability if fsi else 0.0, None
        )
    if target.organicness is not None:
        org = form.organicness
        prior_org = (
            0.1
            if form.tags & CUE_TAGS["grid"] and not form.tags & CUE_TAGS["organic"]
            else 0.85
            if form.tags & CUE_TAGS["organic"]
            else None
        )
        prior_fit = (
            math.exp(-(((prior_org - target.organicness) / 0.35) ** 2))
            if prior_org is not None
            else None
        )
        comps["layout"] = _blend(
            math.exp(-(((org.value - target.organicness) / 0.35) ** 2)) if org else None,
            org.reliability if org else 0.0,
            prior_fit,
        )
    if target.intersections_per_km2 is not None:
        inter = form.intersections
        comps["streets"] = _blend(
            log_fit(inter.value, target.intersections_per_km2) if inter and inter.value else None,
            inter.reliability if inter and inter.value else 0.0,
            None,
        )
    if target.cues:
        comps["cues"] = _cue_fit(target.cues, form)
    if target.places:
        where = f"{record.name} {record.city}".lower()
        comps["place"] = 1.0 if any(p in where for p in target.places) else 0.0
    if target.regions:
        comps["region"] = 1.0 if record.region in target.regions else 0.0
    return comps


def combine(components: Mapping[str, float]) -> float:
    total = sum(WEIGHTS[k] for k in components)
    return sum(WEIGHTS[k] * v for k, v in components.items()) / total if total else 0.0


@dataclass(frozen=True)
class RankedSample:
    record: SampleRecord
    score: float
    components: Mapping[str, float]

    @property
    def provisional(self) -> bool:
        return is_provisional(self.record)


def is_provisional(record: SampleRecord) -> bool:
    return record.metadata.get("data_status") == "provisional" or record.name.endswith(
        PROVISIONAL_LABEL
    )


def display_name(name: str) -> str:
    """A precedent's name for prose: without the provisional label (that belongs on the card)."""
    return name[: -len(PROVISIONAL_LABEL)] if name.endswith(PROVISIONAL_LABEL) else name


def place_phrase(name: str) -> str:
    """ "New York — Hudson Yards / Chelsea" -> "Hudson Yards / Chelsea, New York"."""
    clean = display_name(name)
    for sep in (" \u2014 ", " \u2013 ", " - "):  # em dash, en dash, hyphen
        if sep in clean:
            city, _, place = clean.partition(sep)
            return f"{place.strip()}, {city.strip()}"
    return clean


def _place_key(record: SampleRecord) -> str:
    """Seed and Data Hub copies of one neighbourhood share this key."""
    name = display_name(record.name).lower()
    return re.sub(r"[^a-z0-9]+", " ", name).strip()


def query_text(brief: str, signals: BriefSignals) -> str:
    view = SignalView(signals)
    extra = " ".join([*view.style_keywords, *view.precedent_places])
    return f"{brief} {extra}".strip() or "mixed-use walkable neighbourhood"


def rank_precedents(
    store: VectorStore, brief: str, signals: BriefSignals, k: int = 3
) -> list[RankedSample]:
    """The ``k`` library samples that best fit the brief, best first (deterministic).

    A named place the library has (``places.resolve``) narrows the choice to that place: its lead
    place alone when one leads (the design reproduces its measured form), else the best ``k`` of
    its places."""
    from pingala_intent import places as place_names

    ids = store.list_ids(Filters())
    if not ids or k <= 0:
        return []
    texts = store.similarities("text", text_embedding(query_text(brief, signals), True), ids)
    target = form_target(signals, brief)
    records = [r for sid in ids if (r := store.get(sid)) is not None]
    named = place_names.resolve(
        place_names.names_in(brief, records, SignalView(signals).precedent_places),
        records,
        signals,
        brief,
    )
    if named is not None:
        records = [named.lead] if named.lead is not None else list(named.records)
    ranked: list[RankedSample] = []
    for record in records:
        comps = score_components(target, sample_form(record), texts.get(record.id, 0.0), record)
        if named is not None:
            comps["place"] = 1.0  # the named place, however the brief spelt it
        ranked.append(RankedSample(record, round(combine(comps), 6), comps))
    ranked.sort(key=lambda r: (-r.score, r.record.key))
    if named is not None:
        return ranked[:k]
    chosen: list[RankedSample] = []
    places: set[str] = set()
    cities: dict[str, int] = {}
    for r in ranked:
        city = r.record.city.lower()
        if _place_key(r.record) in places or cities.get(city, 0) >= MAX_PER_CITY:
            continue
        chosen.append(r)
        places.add(_place_key(r.record))
        cities[city] = cities.get(city, 0) + 1
        if len(chosen) == k:
            break
    return chosen
