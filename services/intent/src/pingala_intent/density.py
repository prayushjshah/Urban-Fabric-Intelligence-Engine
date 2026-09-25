"""How much is built: the data-driven density hierarchy (RFC-0018, owner direction 2026-09-22).

The FSI target comes from the first tier that has an answer; every tier considered is written to
``massing.fsi_basis.chain`` so "Why?" can show the reasoning, and a factor with no data is said,
never invented ("not considered: no data", with a quiet question for Review).

1. **primary**: an amount the brief states. FSI as such (``fsi_target``); built-up area; homes or
   dwellings per hectare (x gross floor area per dwelling); population or persons per hectare
   (x gross floor area per person); revenue (/ sale rate per m2). Conversion factors come from
   data: the CEPT case-study records (``libs/typology/data/cept_casestudies.jsonl``: published
   FSI, plot area, dwellings, du/ha, people/ha, population), pooled for the site's region, else
   all records. Sale rates would come from the IGR ready-reckoner stage of the Data Hub; none are
   loaded, so revenue is "not considered: no data".
2. **secondary**: a named place ("like New York", "Jordaan", "Barcelona-style"): the library
   places whose name matches (the neighbourhood when it is one, else every place in that city),
   reliability-weighted; else the brief's named character (style words), i.e. the ranked
   precedents' measured FSI (``Estimator.precedents_metric``).
3. **tertiary**: feel words (``BriefSignals.feel``, plus the brief's density / height levels) read
   as measurable dimensions and directions. The places of the library in the implied half of each
   dimension's measured distribution are the evidence: FSI is their reliability-weighted median
   (or the 25th / 75th percentile when intensity itself is implied), heights the 25th / 75th
   percentile of measured heights among places matching the other dimensions, and so on.
4. **context**: the site's surroundings: the measured footprint coverage of the neighbouring
   buildings in the context band x typical floors (their measured heights when enough are
   measured, else the most local library level with measured heights); else the library at the
   local -> region -> global level.
5. **statutory** (last): the code's permitted FSI, only when no data answers at all. In Comply mode
   the code also caps the target (``conflicts.apply_limits``); in Explore mode it is written to the
   chain as the baseline the design is compared against, never applied.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from typing import Any, Final, Literal

from pingala_knowledge.store import SampleRecord

from pingala_intent.estimate import (
    UPPER_HEIGHT,
    DatasetRef,
    Estimate,
    Estimator,
    Level,
    metric_value,
    short_name,
    weighted_quantiles,
)
from pingala_intent.layer_stats import SampleLayerStats

Tier = Literal["primary", "secondary", "tertiary", "context", "statutory", "none"]
Mode = Literal["explore", "comply"]

FLOOR_M: Final = 3.2
#: case-study records a conversion factor needs at a level before it is used
MIN_FACTOR_N: Final = 3
#: places a feel-word match needs, and the measured share a place's value needs to count
MIN_FEEL_PLACES: Final = 5
MIN_RELIABILITY: Final = 0.5
#: neighbouring buildings the context tier needs, and the share of measured heights that lets
#: their own heights set the floors
MIN_NEIGHBOURS: Final = 20
MIN_MEASURED_HEIGHTS: Final = 0.3
#: widest band the context reads (the site service collects neighbours within 120 m)
CONTEXT_BAND_M: Final = 120.0
FSI_RANGE: Final = (0.1, 10.0)
#: style words that are design cues or site features, not a named character of the fabric
NOT_CHARACTER: Final = frozenset(
    {"central-park", "tree-lined", "shaded", "plazas", "squares", "waterfront", "arcade"}
)
QUANTITY_ORDER: Final = (
    "built_up_area_m2",
    "homes",
    "dwellings_per_ha",
    "population",
    "persons_per_ha",
    "revenue",
)
DIMENSION_LABEL: Final[dict[str, str]] = {
    "height": "height",
    "grain": "block size (grain)",
    "spacing": "space between buildings",
    "open_space": "open-space share",
    "green": "green share",
    "pedestrian_share": "pedestrian-street share",
    "street_width": "street width",
    "intensity": "built intensity (FSI)",
    "street_pattern": "winding street pattern",
}
ARROW: Final = {"up": "↑", "down": "↓"}


# ------------------------------------------------------------------------------ results


@dataclass
class Step:
    tier: Tier
    key: str
    status: Literal["used", "cross_check", "no_data", "baseline", "cap"]
    note: str
    value: float | None = None
    unit: str | None = None
    ask: str | None = None
    data: Estimate | None = None

    def json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "tier": self.tier,
            "key": self.key,
            "status": self.status,
            "note": self.note,
        }
        if self.value is not None and math.isfinite(self.value):
            out["value"] = round(float(self.value), 4 if abs(self.value) < 10 else 1)
        if self.unit:
            out["unit"] = self.unit
        if self.ask:
            out["ask"] = self.ask
        if self.data is not None:
            out["data_ref"] = self.data.data_ref()
        return out


@dataclass
class Density:
    """The FSI target and how it was found. ``estimate`` is the data behind it (seeded within
    its IQR by the builder) or ``None`` for an FSI stated in the brief; ``source`` says whose
    number it is (the brief author = ``user``, data, the code, or nothing)."""

    tier: Tier
    value: float | None
    source: Literal["user", "data", "code", "default"]
    note: str
    chain: list[Step] = field(default_factory=list)
    estimate: Estimate | None = None
    code_ref: dict[str, Any] | None = None
    #: heights from a named place or feel words (mean, upper, spread), else empty
    heights: dict[str, Estimate] = field(default_factory=dict)
    #: other parameters the winning feel words move: key -> estimate
    overrides: dict[str, Estimate] = field(default_factory=dict)
    height_note: str = ""

    def basis(self) -> dict[str, Any]:
        return {"tier": self.tier, "chain": [s.json() for s in self.chain]}


# ------------------------------------------------------------------------------ factors (CEPT)


@cache
def case_studies() -> tuple[dict[str, Any], ...]:
    """Valid CEPT case-study records (normalised; ``()`` when the typology package or the file
    is missing)."""
    try:
        from pingala_typology.cept import load
    except ImportError:  # pragma: no cover - a workspace dependency
        return ()
    records, _ = load()
    return tuple(records)


def _mid(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    if (
        isinstance(value, list)
        and len(value) == 2
        and all(isinstance(v, int | float) for v in value)
    ):
        return (float(value[0]) + float(value[1])) / 2
    return None


def _area(m: Mapping[str, Any]) -> float | None:
    return _mid(m.get("plot_area_m2")) or _mid(m.get("site_area_m2"))


def gfa_per_dwelling(rec: Mapping[str, Any]) -> float | None:
    """Gross floor area per dwelling (m2) a record publishes: FSI x area / dwellings, else
    FSI x 10,000 / dwellings per ha."""
    m = rec.get("metrics") or {}
    fsi, area = _mid(m.get("fsi")), _area(m)
    homes = _mid(m.get("dwellings")) or _mid(m.get("flats"))
    if fsi and area and homes:
        return fsi * area / homes
    dph = _mid(m.get("du_per_ha"))
    if fsi and dph:
        return fsi * 10_000 / dph
    return None


def gfa_per_person(rec: Mapping[str, Any]) -> float | None:
    """Gross floor area per person (m2): FSI x 10,000 / people per ha, else FSI x area /
    population."""
    m = rec.get("metrics") or {}
    fsi = _mid(m.get("fsi"))
    pph = _mid(m.get("people_per_ha"))
    if fsi and pph:
        return fsi * 10_000 / pph
    area, pop = _area(m), _mid(m.get("population"))
    if fsi and area and pop:
        return fsi * area / pop
    return None


def persons_per_dwelling(rec: Mapping[str, Any]) -> float | None:
    m = rec.get("metrics") or {}
    ppu = _mid(m.get("people_per_unit"))
    if ppu:
        return ppu
    pph, dph = _mid(m.get("people_per_ha")), _mid(m.get("du_per_ha"))
    if pph and dph:
        return pph / dph
    pop, homes = _mid(m.get("population")), _mid(m.get("dwellings"))
    if pop and homes:
        return pop / homes
    return None


FACTORS: Final[dict[str, tuple[Callable[[Mapping[str, Any]], float | None], str]]] = {
    "gfa_per_dwelling": (gfa_per_dwelling, "Gross floor area per home"),
    "gfa_per_person": (gfa_per_person, "Gross floor area per person"),
    "persons_per_dwelling": (persons_per_dwelling, "People per home"),
}


def factor(
    name: str, region: str | None, records: Sequence[Mapping[str, Any]] | None = None
) -> Estimate | None:
    """A conversion factor from the case-study records: the median of the records in the site's
    region (``region``), else of all records; ``None`` with fewer than ``MIN_FACTOR_N``."""
    fn, label = FACTORS[name]
    recs = case_studies() if records is None else records
    rows = [(v, r) for r in recs if (v := fn(r)) is not None and math.isfinite(v) and v > 0]
    for level, pool in (
        ("region", [(v, r) for v, r in rows if region and r.get("region") == region]),
        ("global", rows),
    ):
        if len(pool) < MIN_FACTOR_N:
            continue
        values = [v for v, _ in pool]
        q25, med, q75 = weighted_quantiles(values, [1.0] * len(values))
        where = (region or "").replace("_", " ") if level == "region" else "all regions"
        cities = sorted({str(r.get("city")) for _, r in pool})
        note = (
            f"{label}: median of {len(pool)} CEPT case studies in {where} "
            f"({', '.join(cities[:4])}{' and others' if len(cities) > 4 else ''}; published FSI, "
            "areas, homes and residents)."
        )
        return Estimate(
            med,
            med,
            q25,
            q75,
            level,  # type: ignore[arg-type]
            "median",
            len(pool),
            tuple(DatasetRef("case_study", f"cept:{r['id'][5:]}"[:128]) for _, r in pool[:12]),
            note,
        )
    return None


# ------------------------------------------------------------------------------ helpers


def _fmt(x: float, digits: int = 2) -> str:
    text = f"{x:,.{digits}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _pct(x: float) -> str:
    return f"{x * 100:+.0f}%"


def site_area_m2(site: Mapping[str, Any] | None) -> float | None:
    if not site:
        return None
    area = site.get("area_ha")
    if isinstance(area, int | float) and area > 0:
        return float(area) * 10_000
    try:
        from shapely.geometry import shape

        geom = shape(site["boundary"])
        return (
            float(geom.area) if geom.area > 0 and str(site.get("crs", "")) != "EPSG:4326" else None
        )
    except (KeyError, TypeError, ValueError, ImportError):
        return None


def code_fsi(site: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The code's FSI for the site through the code pack's own evaluation (the RFC-0018 seam
    ``pingala_codepacks.baseline.baseline_fsi``: value, scheme, citations, conditions)."""
    from pingala_codepacks.baseline import baseline_fsi

    found: dict[str, Any] | None = baseline_fsi(site)
    return found


def _scale(est: Estimate, fn: Callable[[float], float], note: str) -> Estimate:
    return est.mapped(fn, note)


# ------------------------------------------------------------------------------ the resolver


class DensityResolver:
    def __init__(
        self,
        est: Estimator,
        signals: Any,
        site: Mapping[str, Any] | None,
        *,
        mode: Mode = "explore",
        restricted: bool = False,
        brief: str = "",
    ) -> None:
        self.est = est
        self.s = signals
        self.brief = brief
        self.site = site
        self.mode = mode
        self.restricted = restricted
        self.area = site_area_m2(site)
        self.region = est.data.site.region if est.data.site else None

    # ---------------------------------------------------------------- tier 1
    def primary(self, chain: list[Step]) -> Density | None:
        s = self.s
        if s.fsi_target:
            v = float(s.fsi_target)
            chain.append(
                Step("primary", "fsi", "used", f"The brief states FSI {_fmt(v)}.", v, "ratio")
            )
            return Density("primary", v, "user", "The brief states the target FSI.", chain)
        found: Density | None = None
        quantities = {q["kind"]: q for q in (s.quantities or [])}
        for kind in QUANTITY_ORDER:
            q = quantities.get(kind)
            if q is None:
                continue
            got = self._convert(kind, float(q["value"]), q.get("currency"), chain)
            if got is not None and found is None:
                found = got
            elif got is not None:  # a second amount: shown for comparison
                for step in chain:
                    if step.key == f"{kind}_fsi":
                        step.status = "cross_check"
        if found is not None:
            found.chain = chain
        return found

    def _convert(
        self, kind: str, value: float, currency: str | None, chain: list[Step]
    ) -> Density | None:
        area = self.area
        stated = {
            "built_up_area_m2": f"The brief asks for {_fmt(value, 0)} m² of built-up area.",
            "homes": f"The brief asks for {_fmt(value, 0)} homes.",
            "dwellings_per_ha": f"The brief asks for {_fmt(value, 0)} homes per hectare.",
            "population": f"The brief asks for homes for {_fmt(value, 0)} people.",
            "persons_per_ha": f"The brief asks for {_fmt(value, 0)} people per hectare.",
            "revenue": (
                f"The brief asks for revenue of {_fmt(value, 0)}"
                f"{' ' + currency if currency else ''}."
            ),
        }[kind]
        unit = {"built_up_area_m2": "m2", "revenue": currency or ""}.get(kind, "")
        chain.append(Step("primary", kind, "used", stated, value, unit or None))
        needs_area = kind in ("built_up_area_m2", "homes", "population", "revenue")
        if needs_area and not area:
            chain.append(
                Step(
                    "primary",
                    "site_area",
                    "no_data",
                    "Not considered: the site's area is unknown, so the amount cannot become an "
                    "FSI.",
                    ask="Confirm the site boundary so the amount can be turned into an FSI.",
                )
            )
            chain[-2].status = "no_data"
            return None
        per_ha = kind in ("dwellings_per_ha", "persons_per_ha")
        land = 10_000.0 if per_ha else float(area or 0.0)
        if kind == "built_up_area_m2":
            fsi = value / land
            note = f"FSI = {_fmt(value, 0)} m² / {_fmt(land, 0)} m² of site = {_fmt(fsi)}."
            chain.append(Step("primary", "built_up_area_m2_fsi", "used", note, fsi, "ratio"))
            return Density("primary", fsi, "user", note, chain)
        if kind == "revenue":
            chain.append(
                Step(
                    "primary",
                    "sale_rate",
                    "no_data",
                    "Not considered: no data. No sale rates are loaded for this place (the Data "
                    "Hub's IGR ready-reckoner stage has no rates collected), so revenue cannot "
                    "become floor area.",
                    ask="What sale rate per m² should we assume? With it the revenue sets "
                    "the floor area.",
                )
            )
            chain[-2].status = "no_data"
            return None
        homes_kind = kind in ("homes", "dwellings_per_ha")
        name = "gfa_per_dwelling" if homes_kind else "gfa_per_person"
        f = factor(name, self.region)
        how = ""
        if f is None and not homes_kind:
            # people -> homes -> floor area, when both of those factors have data
            per_home, ppd = (
                factor("gfa_per_dwelling", self.region),
                factor("persons_per_dwelling", self.region),
            )
            if per_home is not None and ppd is not None and ppd.median > 0:
                f = per_home.mapped(
                    lambda g: g / ppd.median,
                    f"Gross floor area per person: {per_home.note} Divided by people per home: "
                    f"{ppd.note}",
                )
                how = " (floor area per home / people per home)"
        if f is None:
            label = "floor area per home" if homes_kind else "floor area per person"
            chain.append(
                Step(
                    "primary",
                    name,
                    "no_data",
                    f"Not considered: no data for the {label} (no case studies publish it for "
                    "this region or anywhere).",
                    ask=f"What {label} (m², gross) should we assume?",
                )
            )
            chain[-2].status = "no_data"
            return None
        chain.append(Step("primary", name, "used", f.note + how, f.median, "m2", data=f))
        est = f.mapped(lambda g: value * g / land, "")
        fsi = est.median
        what = "homes" if homes_kind else "people"
        where = "per hectare" if per_ha else f"on {_fmt(land / 10_000)} ha"
        note = (
            f"FSI = {_fmt(value, 0)} {what} {where} x {_fmt(f.median, 1)} m² each = "
            f"{_fmt(fsi)} (IQR {_fmt(est.q25)}-{_fmt(est.q75)})."
        )
        est = Estimate(**{**est.__dict__, "note": note})
        chain.append(Step("primary", f"{kind}_fsi", "used", note, fsi, "ratio"))
        return Density("primary", fsi, "user", note, chain, estimate=est)

    # ---------------------------------------------------------------- tier 2
    def place_names(self) -> list[str]:
        """Places the brief names (the reader's, and names found in the brief text)."""
        from pingala_intent import places

        return places.names_in(self.brief, self.est.data.library, self.s.precedent_places or [])

    def named_places(self) -> tuple[list[SampleRecord], str, str] | None:
        """Library places a named place matches: ``(records, level, label)``. The lead place when
        one leads (``places.resolve``: the neighbourhood named, the best fit of the brief's form
        or the city's signature fabric), else every place of the city."""
        from pingala_intent import places

        names = self.place_names()
        if not names:
            return None
        named = places.resolve(names, self.est.data.library, self.s, self.brief)
        if named is None:
            return None
        if named.lead is not None:
            return [named.lead], "neighbourhood", f"{named.label} ({named.lead_label}; {named.why})"
        return list(named.records), named.level, named.label

    def place_metric(
        self, records: Sequence[SampleRecord], analysis_id: str, what: str, label: str, level: str
    ) -> Estimate | None:
        obs = [
            (got[0], got[1], r)
            for r in records
            if (got := metric_value(r, analysis_id)) is not None and got[1] > 0
        ]
        reliable = sum(rel for _, rel, _ in obs)
        if not obs or reliable < 0.5:
            return None
        q25, med, q75 = weighted_quantiles([v for v, _, _ in obs], [w for _, w, _ in obs])
        scope = "the neighbourhood" if level == "neighbourhood" else "the city"
        names = ", ".join(short_name(r.name) for _, _, r in obs[:6])
        more = f" and {len(obs) - 6} more" if len(obs) > 6 else ""
        note = (
            f"{what}: {label} ({scope}; reliability-weighted median of {len(obs)} measured "
            f"library place{'s' if len(obs) != 1 else ''}: {names}{more})."
        )
        lvl = self.est._precedent_level([r for _, _, r in obs])
        weights = [w for _, w, _ in obs]
        total = sum(weights) or 1.0
        return Estimate(
            med,
            med,
            q25,
            q75,
            lvl,
            "weighted_median",
            len(obs),
            (DatasetRef("library", f"library:place:{_slug(label)}"),),
            note,
            measured_share=reliable / len(obs),
            precedent_refs=tuple((r.id, w / total) for (_, w, r) in obs),
        )

    def secondary(self, chain: list[Step]) -> Density | None:
        named = self.named_places()
        if named is None and self.place_names():
            places = ", ".join(self.place_names())
            chain.append(
                Step(
                    "secondary",
                    "named_place",
                    "no_data",
                    f"Not considered: no data. {places} is not in the measured library yet.",
                    ask=f"Which neighbourhood of {places} do you mean, or which measured place "
                    "is closest?",
                )
            )
        if named is not None:
            records, level, label = named
            fsi = self.place_metric(records, "form.fsi", "Floor space index (FSI)", label, level)
            if fsi is not None:
                heights = {
                    key: e
                    for key, aid, what in (
                        ("mean", "form.height.mean", "Mean building height"),
                        (
                            "upper",
                            UPPER_HEIGHT,
                            "Upper height (measured mean + 2 standard deviations, at most the "
                            "tallest building)",
                        ),
                        ("std", "form.height.std", "Height spread (standard deviation)"),
                    )
                    if (e := self.place_metric(records, aid, what, label, level)) is not None
                }
                chain.append(
                    Step(
                        "secondary", "named_place", "used", fsi.note, fsi.median, "ratio", data=fsi
                    )
                )
                return Density(
                    "secondary",
                    fsi.median,
                    "data",
                    fsi.note,
                    chain,
                    estimate=fsi,
                    heights=heights,
                    height_note=f"Heights: {label} ({level}).",
                )
        character = sorted({k for k in (self.s.style_keywords or []) if k not in NOT_CHARACTER})
        if character:
            est = self.est.precedents_metric("form.fsi", "Floor space index (FSI)")
            if est is not None:
                words = ", ".join(character[:4])
                note = f"The brief's character ({words}) matched to measured places. {est.note}"
                chain.append(
                    Step("secondary", "character", "used", note, est.median, "ratio", data=est)
                )
                return Density("secondary", est.median, "data", note, chain, estimate=est)
            chain.append(
                Step(
                    "secondary",
                    "character",
                    "no_data",
                    "Not considered: the places matching the brief's character have too little "
                    "measured FSI.",
                )
            )
        return None

    # ---------------------------------------------------------------- tier 3
    def feel_dimensions(self) -> list[tuple[str, str, str]]:
        """``(dimension, direction, word)``: the reader's feel reading, plus the brief's density
        and height levels (a height level only when no storeys are stated)."""
        dims: list[tuple[str, str, str]] = []
        for f in self.s.feel or []:
            dims.append((str(f["dimension"]), str(f["direction"]), str(f.get("word") or "")))
        if self.s.density in ("high", "low"):
            dims.append(
                (
                    "intensity",
                    "up" if self.s.density == "high" else "down",
                    self.s.density + " density",
                )
            )
        if self.s.height in ("high", "low") and not (self.s.storeys_max or self.s.height_max_m):
            dims.append(
                ("height", "up" if self.s.height == "high" else "down", self.s.height + "-rise")
            )
        seen: dict[str, tuple[str, str, str]] = {}
        for d in dims:
            seen.setdefault(d[0], d)  # first reading of a dimension wins
        return list(seen.values())

    def _getter(self, dim: str) -> Callable[[SampleRecord], tuple[float, float] | None] | None:
        stats = self.est._stats_by_id

        def layer(
            fn: Callable[[SampleLayerStats], float | None],
        ) -> Callable[[SampleRecord], tuple[float, float] | None]:
            def get(r: SampleRecord) -> tuple[float, float] | None:
                st = stats.get(r.id)
                v = fn(st) if st is not None else None
                return (v, 1.0) if v is not None else None

            return get

        metric = {
            "height": "form.height.mean",
            "grain": "form.block.mean_area",
            "spacing": "form.building.coverage",
            "open_space": "form.open_space.ratio",
            "street_width": "form.street.median_width",
            "intensity": "form.fsi",
            "street_pattern": "form.network.orientation_entropy",
        }.get(dim)
        if metric is not None:
            return lambda r: metric_value(r, metric)
        if dim == "green":
            return layer(lambda st: st.green_share)
        if dim == "pedestrian_share":
            return layer(lambda st: st.share("pedestrian"))
        return None

    def _half(self, dim: str, direction: str) -> tuple[dict[str, float], float, int] | None:
        """Places in the implied half of ``dim``'s measured distribution: ``({record id:
        value}, median, n measured)``. Spacing up = coverage in the lower half."""
        get = self._getter(dim)
        if get is None:
            return None
        rows = [
            (r.id, got[0], got[1])
            for r in self.est.data.library
            if (got := get(r)) is not None and got[1] >= MIN_RELIABILITY and math.isfinite(got[0])
        ]
        if len(rows) < 2 * MIN_FEEL_PLACES:
            return None
        (med,) = weighted_quantiles([v for _, v, _ in rows], [1.0] * len(rows), (0.5,))
        want_low = (direction == "down") != (dim == "spacing")
        chosen = {rid: v for rid, v, _ in rows if (v <= med if want_low else v >= med)}
        return chosen, med, len(rows)

    def tertiary(self, chain: list[Step]) -> Density | None:
        dims = self.feel_dimensions()
        if not dims:
            return None
        halves: dict[str, dict[str, float]] = {}
        words = []
        for dim, direction, word in dims:
            said = "a feel word in the brief" if self.restricted or not word else f"'{word}'"
            words.append(f"{said} → {DIMENSION_LABEL.get(dim, dim)} {ARROW[direction]}")
            half = self._half(dim, direction)
            if half is None:
                chain.append(
                    Step(
                        "tertiary",
                        f"feel_{dim}",
                        "no_data",
                        f"Not considered: {DIMENSION_LABEL.get(dim, dim)} is not measured in "
                        "enough library places.",
                    )
                )
                continue
            halves[dim] = half[0]
        if not halves:
            return None
        lib = {r.id: r for r in self.est.data.library}
        direction_of = {d: dr for d, dr, _ in dims}

        def matching(exclude: str | None = None) -> tuple[list[SampleRecord], int, int]:
            use = [d for d in halves if d != exclude]
            if not use:
                return list(lib.values()), 0, 0
            scored = sorted(
                ((sum(1 for d in use if rid in halves[d]), rid) for rid in lib),
                key=lambda t: (-t[0], t[1]),
            )
            for need in range(len(use), 0, -1):
                got = [lib[rid] for k, rid in scored if k >= need]
                if len(got) >= MIN_FEEL_PLACES:
                    return got, need, len(use)
            return [], 0, len(use)

        def describe(k: int, of: int, exclude: str | None = None) -> str:
            parts = [
                f"{'lower' if (direction_of[d] == 'down') != (d == 'spacing') else 'upper'} half "
                f"of measured {'coverage' if d == 'spacing' else DIMENSION_LABEL.get(d, d)}"
                for d in halves
                if d != exclude
            ]
            if not parts:
                return "all measured places"
            head = "places in the " + " and the ".join(parts)
            return head if k == of else f"{head} (matching {k} of {of})"

        def pick(
            records: Sequence[SampleRecord],
            analysis_id: str | None,
            q: float,
            what: str,
            how: str,
            getter: Callable[[SampleRecord], tuple[float, float] | None] | None = None,
        ) -> Estimate | None:
            get = getter or (lambda r: metric_value(r, analysis_id or ""))
            obs = [(got[0], got[1]) for r in records if (got := get(r)) is not None and got[1] > 0]
            reliable = sum(w for _, w in obs)
            if len(obs) < MIN_FEEL_PLACES or reliable < 1.0:
                return None
            vals, ws = [v for v, _ in obs], [w for _, w in obs]
            q25, _, q75 = weighted_quantiles(vals, ws)
            (v,) = weighted_quantiles(vals, ws, (q,))
            stat = "median" if q == 0.5 else f"{round(q * 100)}th percentile"
            note = f"{what}: {stat} among {how} (n={len(obs)})."
            return Estimate(
                v,
                v,
                q25,
                q75,
                "global",
                "weighted_median" if q == 0.5 else "quantile",
                len(obs),
                (DatasetRef("library", "library:feel"),),
                note,
                measured_share=reliable / len(obs),
                quantile=None if q == 0.5 else q,
            )

        reading = "; ".join(words)
        if "intensity" in halves:
            recs, k, of = matching("intensity")
            q = 0.75 if direction_of["intensity"] == "up" else 0.25
            fsi = pick(recs, "form.fsi", q, "Floor space index (FSI)", describe(k, of, "intensity"))
        else:
            recs, k, of = matching()
            fsi = pick(recs, "form.fsi", 0.5, "Floor space index (FSI)", describe(k, of))
        if fsi is None:
            chain.append(
                Step("tertiary", "feel", "no_data", f"{reading}: too few measured places match.")
            )
            return None
        note = f"Feel words read as measurable dimensions ({reading}). {fsi.note}"
        fsi = Estimate(**{**fsi.__dict__, "note": note})
        chain.append(Step("tertiary", "feel", "used", note, fsi.median, "ratio", data=fsi))
        out = Density("tertiary", fsi.median, "data", note, chain, estimate=fsi)
        # heights: the implied quantile among places matching the other dimensions
        if "height" in halves:
            recs, k, of = matching("height")
            q = 0.75 if direction_of["height"] == "up" else 0.25
            how = describe(k, of, "height")
        else:
            recs, k, of = matching()
            q, how = 0.5, describe(k, of)
        for key, aid, what, qq in (
            ("mean", "form.height.mean", "Mean building height", q),
            ("upper", UPPER_HEIGHT, "Upper height (mean + 2 standard deviations)", q),
            ("std", "form.height.std", "Height spread (standard deviation)", 0.5),
        ):
            e = pick(recs, aid, qq, what, how)
            if e is not None:
                out.heights[key] = e
        out.height_note = f"Heights from feel words ({reading})."
        # the other dimensions the words move
        stats = self.est._stats_by_id
        moves = {
            "spacing": ("ground_coverage", "form.building.coverage", "Ground coverage", None),
            "open_space": ("open_space_ratio", "form.open_space.ratio", "Open-space share", None),
            "grain": ("block_area", "form.block.mean_area", "Typical block", None),
            "street_pattern": (
                "orientation_entropy",
                "form.network.orientation_entropy",
                "Street orientation entropy",
                None,
            ),
            "green": (
                "tree_cover_target",
                None,
                "Green ground share",
                lambda r: (
                    (v, 1.0)
                    if (st := stats.get(r.id)) is not None and (v := st.green_share) is not None
                    else None
                ),
            ),
            "pedestrian_share": (
                "pedestrian_only_share",
                None,
                "Pedestrian-street share",
                lambda r: (
                    (v, 1.0)
                    if (st := stats.get(r.id)) is not None
                    and (v := st.share("pedestrian")) is not None
                    else None
                ),
            ),
        }
        for dim, (key, metric_id, what, getter) in moves.items():
            if dim not in halves:
                continue
            recs, k, of = matching(dim)
            # the implied end of the measured value (spacing up = coverage down)
            up = (direction_of[dim] == "up") != (dim == "spacing")
            q = 0.75 if up else 0.25
            e = pick(recs, metric_id, q, what, describe(k, of, dim), getter)
            if e is not None:
                out.overrides[key] = e
        if "street_width" in halves:
            chain.append(
                Step(
                    "tertiary",
                    "feel_street_width",
                    "no_data",
                    "Street width from feel words is not applied yet: street widths follow the "
                    "measured widths per street class.",
                )
            )
        return out

    # ---------------------------------------------------------------- tier 4
    def context(self, chain: list[Step]) -> Density | None:
        got = self._surroundings(chain)
        if got is not None:
            return got
        # the site's own city first, then the places comparable with this brief and site
        # (RFC-0021: retrieval before a region-wide or global quantile), then the wider data
        for level in ("local", "comparable", "region", "global"):
            est = (
                self.est.comparable_stat("Floor space index (FSI)", 0.5, analysis_id="form.fsi")
                if level == "comparable"
                else self.est.library_metric("form.fsi", "Floor space index (FSI)", level)
            )
            if est is not None:
                where = (
                    "comparable measured places"
                    if level == "comparable"
                    else f"{level} library"
                )
                note = f"No stated amount, place or feel: the {where} data. {est.note}"
                chain.append(
                    Step("context", f"library_{level}", "used", note, est.median, "ratio", data=est)
                )
                return Density("context", est.median, "data", note, chain, estimate=est)
        return None

    def _surroundings(self, chain: list[Step]) -> Density | None:
        ctx = (self.site or {}).get("context") or {}
        neighbours = ctx.get("neighbours") or []
        if len(neighbours) < MIN_NEIGHBOURS or not self.site:
            chain.append(
                Step(
                    "context",
                    "surroundings",
                    "no_data",
                    "Not considered: too few surrounding buildings are mapped around the site.",
                )
            )
            return None
        try:
            from shapely.geometry import shape
            from shapely.ops import unary_union
        except ImportError:  # pragma: no cover
            return None
        try:
            site = shape(self.site["boundary"]).buffer(0)
            feet = [shape(n["footprint"]).buffer(0) for n in neighbours]
        except (KeyError, TypeError, ValueError):
            return None
        reach = min(CONTEXT_BAND_M, max(f.distance(site) for f in feet) + 1.0)
        band = site.buffer(reach).difference(site)
        if band.area <= 0:
            return None
        built = unary_union(feet).intersection(band).area
        coverage = built / band.area
        measured = [
            float(n["height_m"])
            for n in neighbours
            if n.get("height_m") is not None and not n.get("height_estimated", True)
        ]
        share = len(measured) / len(neighbours)
        ref = DatasetRef("site_context", f"site:{str(self.site.get('id', 'site'))[:100]}")
        cov_note = (
            f"Coverage of the surroundings: {round(coverage * 100)}% of the {_fmt(reach, 0)} m "
            f"band around the site is built ({len(neighbours)} mapped buildings)."
        )
        if share >= MIN_MEASURED_HEIGHTS and len(measured) >= 10:
            (med,) = weighted_quantiles(measured, [1.0] * len(measured), (0.5,))
            floors = max(1.0, med / FLOOR_M)
            h_note = (
                f"their measured heights: median {_fmt(med, 1)} m ({_fmt(floors, 1)} floors, "
                f"{round(share * 100)}% measured)"
            )
            level: Level = "local"
            h_est = None
        else:
            h_est = None
            for lv in ("local", "region", "global"):
                h_est = self.est.library_metric("form.height.mean", "Mean building height", lv)
                if h_est is not None and (h_est.measured_share or 0) >= MIN_MEASURED_HEIGHTS:
                    break
                h_est = None
            if h_est is None:
                chain.append(
                    Step(
                        "context",
                        "surroundings_height",
                        "no_data",
                        "Not considered: the surrounding buildings' heights are not measured "
                        f"({round(share * 100)}% measured) and no library level has measured "
                        "heights.",
                    )
                )
                return None
            floors = max(1.0, h_est.median / FLOOR_M)
            h_note = (
                f"their heights are mostly not measured ({round(share * 100)}%), so typical "
                f"floors come from the library: {h_est.note}"
            )
            level = "local" if h_est.level == "local" else h_est.level
        fsi = coverage * floors
        note = (
            f"No stated amount, named place or feel word: the site's surroundings. {cov_note} "
            f"x {_fmt(floors, 1)} floors ({h_note}) = FSI {_fmt(fsi)}."
        )
        datasets = (ref, *(h_est.datasets if h_est else ()))
        est = Estimate(
            fsi, fsi, fsi * 0.85, fsi * 1.15, level, "derived", len(neighbours), datasets, note
        )
        if h_est is not None:
            lo, hi = (
                coverage * max(1.0, h_est.q25 / FLOOR_M),
                coverage * max(1.0, h_est.q75 / FLOOR_M),
            )
            est = Estimate(**{**est.__dict__, "q25": min(lo, fsi), "q75": max(hi, fsi)})
        chain.append(Step("context", "surroundings", "used", note, fsi, "ratio", data=est))
        return Density("context", fsi, "data", note, chain, estimate=est)

    def _says_form(self) -> bool:
        s = self.s
        character = [k for k in (s.style_keywords or []) if k not in NOT_CHARACTER]
        return bool(
            character
            or s.precedent_places
            or self.place_names()
            or s.feel
            or s.storeys_max
            or s.height_max_m
            or s.height in ("high", "low", "medium")
        )

    def _plain_heights(self) -> dict[str, Estimate]:
        out: dict[str, Estimate] = {}
        for key, aid, what in (
            ("mean", "form.height.mean", "Mean building height"),
            ("upper", UPPER_HEIGHT, "Upper height (measured mean + 2 standard deviations)"),
            ("std", "form.height.std", "Height spread (standard deviation)"),
        ):
            for level in ("local", "region", "global"):
                e = self.est.library_metric(aid, what, level)
                if e is not None and (e.measured_share or 0.0) >= MIN_MEASURED_HEIGHTS:
                    out[key] = e
                    break
        return out if {"mean", "upper"} <= set(out) else {}

    # ---------------------------------------------------------------- all tiers
    def resolve(self) -> Density:
        chain: list[Step] = []
        got = (
            self.primary(chain)
            or self.secondary(chain)
            or self.tertiary(chain)
            or self.context(chain)
        )
        from pingala_codepacks.baseline import baseline_text

        code = code_fsi(self.site)
        if got is None:
            if code is not None:
                value = float(code["value"])
                note = (
                    f"No data answers: {baseline_text(code)}; used as the target (the code "
                    "comes last)."
                )
                chain.append(Step("statutory", "code_fsi", "used", note, value, "ratio"))
                refs = code.get("citations") or []
                got = Density(
                    "statutory", value, "code", note, chain, code_ref=refs[0] if refs else None
                )
            else:
                chain.append(
                    Step(
                        "none",
                        "no_data",
                        "no_data",
                        "Not considered: no data. No stated amount, place, feel word, "
                        "surroundings or library data sets the FSI.",
                        ask="What FSI (or how many homes or people) should the design aim for?",
                    )
                )
                got = Density("none", None, "default", "Not considered: no data.", chain)
        if not got.heights and not self._says_form():
            # no place, character, feel or height word: the ranked precedents are only a text
            # match, so heights come from the site's local -> region -> global library data
            got.heights = self._plain_heights()
            if got.heights:
                got.height_note = "Heights: the site's local, region or global library data."
        if code is not None and got.tier != "statutory":
            value = float(code["value"])
            target = got.value
            delta = (
                f"; the target is {_pct(target / value - 1)} against it" if target and value else ""
            )
            if self.mode == "explore":
                note = (
                    f"Explore mode: {baseline_text(code)}. Shown as the baseline, not applied"
                    f"{delta}."
                )
                status: Literal["baseline", "cap"] = "baseline"
            else:
                note = f"Comply mode: {baseline_text(code)}, and it caps the target{delta}."
                status = "cap"
            got.chain.append(Step("statutory", "code_fsi", status, note, value, "ratio"))
        got.chain = got.chain or chain
        return got


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")[:60] or "x"


def resolve_density(
    est: Estimator,
    signals: Any,
    site: Mapping[str, Any] | None,
    *,
    mode: Mode = "explore",
    restricted: bool = False,
    brief: str = "",
) -> Density:
    return DensityResolver(
        est, signals, site, mode=mode, restricted=restricted, brief=brief
    ).resolve()


__all__ = [
    "Density",
    "DensityResolver",
    "Step",
    "case_studies",
    "code_fsi",
    "factor",
    "gfa_per_dwelling",
    "gfa_per_person",
    "persons_per_dwelling",
    "resolve_density",
    "site_area_m2",
]
