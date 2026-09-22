"""Model-suggested height policy from measured places (kernel 0.8.0; replaces the attractor
Gaussian of audit row #16).

The policy is a maximum height and a suggested ("as designed") height per plot. It is NOT a
statutory limit: explicit brief or user heights override it, the code clamps it in Comply mode and
the global safety floors (spacing by height, workable streets) always apply.

Where the numbers come from (the committed snapshot ``data/height_context.json``, built by
``pingala typology export-height-context`` from a read-only copy of the Data Hub):

- **Context gradients** (water, parks, squares, transit stops): in real places with OFFICIAL
  measured heights (NYC building footprints, 3DBAG, IGN BD TOPO, Berlin), the median height of
  buildings 0-25, 25-50, 50-100 and 100-150 m from the nearest feature over the median 150-250 m
  away, per place; the policy uses the median of those per-place ratios. Levels, in order:
  the site's city (``local``, at least :data:`MIN_PLACES` ``["local"]`` places within
  :data:`LOCAL_KM` km), its region, then all places (``global``). A kind is used only where the
  site has such a feature: water from ``context.features`` and mapped water in the site, parks
  and squares from the site's own public open spaces (and ``context.features`` parks), squares and
  transit stops from the intent's attractors of those types. Attractors of other types
  (landmarks, view axes) have no measured profile and are "not considered: no data".
- **Street envelope** (daylight to the street): building height over the face-to-face width of
  the street it fronts, measured on official heights; the envelope is the upper quartile for the
  block's typology and region (then the typology, the region, all), per street class. The
  intent's ``street_edge.hw_ratio`` is wired to it: a user value is the envelope; a value from the
  precedents is scaled by the measured upper-quartile / median spread of the matching group.
- **Terrain**: not considered, no terrain data (no DEM is collected in this package).

A context profile is a multiplier on the plot's height cap (never above 1: the cap is already
the top) and on its suggested height. The envelope limits the height of each candidate footprint
at its actual distance from the street (so a tower plate set further back may be taller).
"""

from __future__ import annotations

import itertools
import json
import math
from dataclasses import dataclass, field
from functools import cache
from importlib import resources
from typing import Any

from shapely import union_all
from shapely.geometry import Point, shape
from shapely.geometry.base import BaseGeometry

from pingala_kernel import typology as typ
from pingala_kernel.core import FLOOR_HEIGHT_M, Ctx, pval

#: the site's own city: library places within this distance (km)
LOCAL_KM = 30.0
#: least places a level needs before its profile is used
MIN_PLACES = {"local": 2, "region": 3, "global": 3}
#: least fronting buildings a street-envelope group needs (smaller typology groups, e.g. 33
#: informal buildings, give unstable quartiles)
MIN_STREET_N = 100
#: a profile whose ratios all stay within this of 1 is "no measured step"
FLAT = 0.03
#: feature kinds with measured profiles, and the in-site open spaces that count as them
KINDS = ("water", "park", "square", "transit")
#: open-space areas (m2) that count as a park / square (the extraction's definitions)
PARK_MIN_M2 = 2000.0
SQUARE_MIN_M2 = 400.0
#: attractor type -> measured profile kind (others: no data)
ATTRACTOR_KIND = {"plaza": "square", "transit": "transit", "water": "water"}
TERRAIN_NOTE = "Terrain not considered: no terrain data (no elevation model collected)."
KIND_LABEL = {
    "water": "water",
    "park": "parks",
    "square": "squares",
    "transit": "transit stops",
}
STREET_CLASSES = ("arterial", "collector", "local", "lane", "pedestrian")


# ------------------------------------------------------------------------------ data


@cache
def snapshot() -> dict[str, Any]:
    """The committed measured height-context snapshot (empty when it is absent)."""
    try:
        text = (
            resources.files("pingala_kernel")
            .joinpath("data/height_context.json")
            .read_text(encoding="utf-8")
        )
    except (FileNotFoundError, OSError):
        return {}
    data: dict[str, Any] = json.loads(text)
    return data


def provenance_note() -> str:
    s = snapshot()
    if not s:
        return "No measured height-context snapshot in this kernel."
    srcs = sorted(
        {str(x.get("source_id")) for x in s.get("sources", []) if x.get("layer") == "heights"}
    )
    return (
        f"Height context: {s.get('dataset')} {s.get('extraction_version')} built "
        f"{str(s.get('built_at') or '')[:10]} from official measured heights ({', '.join(srcs)}) "
        f"in {len(s.get('places', []))} places."
    )


@dataclass(frozen=True)
class Place:
    city: str | None
    region: str | None
    km: float | None


def site_place(ctx: Ctx) -> Place:
    """The site's city (a library place within :data:`LOCAL_KM`) and region (of the nearest
    library place), from the snapshot's place index."""
    ll = typ.site_lonlat(ctx.site)
    index = snapshot().get("place_index") or []
    if ll is None or not index:
        return Place(None, None, None)
    best = min(index, key=lambda r: (typ._km(ll, (float(r[0]), float(r[1]))), str(r[2])))
    km = typ._km(ll, (float(best[0]), float(best[1])))
    city = str(best[2]) if km <= LOCAL_KM else None
    region = str(best[3]) if best[3] else None
    return Place(city, region, round(km, 1))


def _levels(place: Place) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if place.city:
        out.append(("local", f"city:{place.city}"))
    if place.region:
        out.append(("region", f"region:{place.region}"))
    out.append(("global", "all"))
    return out


@dataclass(frozen=True)
class Gradient:
    """A measured height profile around one kind of feature (see the module doc)."""

    kind: str
    level: str
    group: str
    mids: tuple[float, ...]
    ratios: tuple[float | None, ...]
    ref_mid: float
    n_places: int
    n_buildings: int
    places: tuple[str, ...]
    step: float | None
    q0: tuple[float | None, float | None]

    def factor(self, d: float) -> float:
        """Height at ``d`` metres from the feature over the height far from it (piecewise linear
        between band middles; 1 from the reference band on)."""
        pts = [(m, r) for m, r in zip(self.mids, self.ratios, strict=True) if r is not None]
        pts.append((self.ref_mid, 1.0))
        if d <= pts[0][0]:
            return float(pts[0][1])
        for (m0, r0), (m1, r1) in itertools.pairwise(pts):
            if d <= m1:
                t = (d - m0) / max(m1 - m0, 1e-9)
                return float(r0 + (r1 - r0) * t)
        return 1.0

    @property
    def flat(self) -> bool:
        return all(r is None or abs(r - 1.0) < FLAT for r in self.ratios)

    @property
    def consistent(self) -> bool:
        """The places agree on the direction next to the feature (the interquartile range of
        their ratios within 25 m stays on one side of 1)."""
        lo, hi = self.q0
        if lo is None or hi is None:
            return True
        return not (float(lo) <= 1.0 <= float(hi))

    @property
    def active(self) -> bool:
        return not self.flat and self.consistent

    def where(self) -> str:
        name = self.group.split(":", 1)[-1]
        if self.level == "local":
            return f"in {name}"
        if self.level == "region":
            return f"in {name.replace('_', ' ').title()}"
        return "across all measured places"

    def text(self) -> str:
        near = next((r for r in self.ratios if r is not None), None)
        n = f"{self.n_places} place{'s' if self.n_places != 1 else ''}"
        basis = f"median of {n} {self.where()}, {self.n_buildings:,} official measured buildings"
        if near is None:
            return f"Near {KIND_LABEL[self.kind]}: no measured band ({basis})."
        if self.flat:
            return (
                f"Near {KIND_LABEL[self.kind]}: no measured step (heights within 25 m are "
                f"{near:.2f}x those 150-250 m away; {basis})."
            )
        if not self.consistent:
            lo, hi = self.q0
            return (
                f"Near {KIND_LABEL[self.kind]}: not applied, the places disagree (heights within "
                f"25 m are {near:.2f}x those 150-250 m away, interquartile range "
                f"{float(lo or 0):.2f}-{float(hi or 0):.2f}; {basis})."
            )
        step = (
            f", stepping {'up' if self.step > 0 else 'down'} {abs(self.step):.1f} floors per 50 m "
            "away from it"
            if self.step is not None and abs(self.step) >= 0.05
            else ""
        )
        return (
            f"Near {KIND_LABEL[self.kind]}: heights within 25 m are {near:.2f}x those 150-250 m "
            f"away{step} ({basis})."
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "level": self.level,
            "group": self.group,
            "ratios": [None if r is None else round(r, 3) for r in self.ratios],
            "n_places": self.n_places,
            "n_buildings": self.n_buildings,
            "places": list(self.places),
            "step_floors_per_50m": None if self.step is None else round(self.step, 2),
            "ratio_iqr_near": [None if x is None else round(float(x), 3) for x in self.q0],
            "applied": self.active,
        }


def gradient(kind: str, place: Place) -> Gradient | None:
    """The measured profile for ``kind`` at the first level with enough places, or None."""
    spec = (snapshot().get("features") or {}).get(kind) or {}
    groups = spec.get("groups") or {}
    bands = spec.get("bands_m") or []
    ref = int(spec.get("reference_band", len(bands) - 1)) if bands else 0
    if not bands:
        return None
    mids = tuple((float(a) + float(b)) / 2 for a, b in bands)
    for level, key in _levels(place):
        g = groups.get(key)
        if not g or int(g.get("n_places", 0)) < MIN_PLACES[level]:
            continue
        ratios = list(g.get("ratio") or [])
        q25 = (g.get("ratio_q25") or [None])[0]
        q75 = (g.get("ratio_q75") or [None])[0]
        return Gradient(
            kind,
            level,
            key,
            mids[:ref],
            tuple(None if r is None else float(r) for r in ratios[:ref]),
            mids[ref],
            int(g.get("n_places", 0)),
            int(g.get("n_buildings", 0)),
            tuple(str(p) for p in g.get("places") or []),
            None if g.get("step_floors_per_50m") is None else float(g["step_floors_per_50m"]),
            (q25, q75),
        )
    return None


@dataclass(frozen=True)
class Envelope:
    """Street-wall envelope ratio (height over face-to-face width) for one street class."""

    ratio: float
    source: str  # data | user | brief
    group: str
    cls: str
    n: int
    q: tuple[float, float, float] | None
    note: str


def _street_group(
    typology: str | None, place: Place, cls: str, generic: bool = True
) -> tuple[str, str, dict[str, Any]] | None:
    """The measured H/W group for a plot: its typology in its region, its typology, then (only
    when ``generic``: typologies whose buildings line the street) its city, region, all."""
    groups = ((snapshot().get("street") or {}).get("groups")) or {}
    keys: list[str] = []
    if typology and place.region:
        keys.append(f"typology:{typology}|region:{place.region}")
    if typology:
        keys.append(f"typology:{typology}")
    if generic:
        if place.city:
            keys.append(f"city:{place.city}")
        if place.region:
            keys.append(f"region:{place.region}")
        keys.append("all")
    for key in keys:
        g = groups.get(key) or {}
        for c in (cls, "all"):
            e = g.get(c)
            if e and int(e.get("n", 0)) >= MIN_STREET_N and e.get("q"):
                return key, c, e
    return None


#: typologies whose buildings stand back in large lots (towers, slabs, point blocks): the street
#: envelope applies only where the typology itself has measured street ratios
LARGE_LOTS = frozenset(t for t, spec in typ.SPECS.items() if spec.lots == "large")


def envelope(ctx: Ctx, typology: str | None, cls: str, place: Place) -> Envelope | None:
    """The street envelope ratio for a plot of ``typology`` on a ``cls`` street (see module).
    None: not considered (no measured ratio for this typology)."""
    node = (ctx.intent.get("street_edge") or {}).get("hw_ratio")
    prov = (node or {}).get("provenance") or {}
    value = pval(node, None)
    src = str(prov.get("source") or "")
    if value is not None and (src in ("user", "brief") or (node or {}).get("locked")):
        return Envelope(
            float(value),
            "user",
            "intent",
            cls,
            0,
            None,
            f"the brief's street height-to-width ratio {float(value):.2f}",
        )
    found = _street_group(typology, place, cls, generic=typology not in LARGE_LOTS)
    if found is None:
        return None
    key, c, e = found
    q = tuple(float(x) for x in e["q"])
    q25, med, q75 = q[0], q[1], q[2]
    n = int(e.get("n", 0))
    group = key if c == "all" else f"{key} ({c} streets)"
    if value is not None and src == "data" and med > 0:
        ratio = float(value) * q75 / med
        note = (
            f"the precedents' street height-to-width {float(value):.2f} scaled to its measured "
            f"upper quartile ({q75:.2f} / median {med:.2f}, {n:,} fronting buildings, {group})"
        )
    else:
        ratio = q75
        note = f"the measured upper quartile {q75:.2f} ({n:,} fronting buildings, {group})"
    return Envelope(round(ratio, 3), "data", key, c, n, (q25, med, q75), note)


# ------------------------------------------------------------------------------ site features


def explicit_height(ctx: Ctx) -> bool:
    """The brief or the user set the maximum height: model suggestions do not cap it."""
    node = ctx.intent["massing"].get("height_max") or {}
    src = (node.get("provenance") or {}).get("source")
    return bool(node.get("locked")) or src in ("user", "brief")


def site_features(ctx: Ctx) -> dict[str, BaseGeometry]:
    """Feature geometry per measured kind the site has (see the module doc)."""
    out: dict[str, list[BaseGeometry]] = {k: [] for k in KINDS}
    for f in (ctx.site.get("context") or {}).get("features") or []:
        kind = f.get("kind")
        if kind in ("water", "park"):
            try:
                g = shape(f["geometry"])
            except (KeyError, ValueError, TypeError):
                continue
            if not g.is_empty:
                out[kind].append(g if g.is_valid else g.buffer(0))
    for s in ctx.state.get("open_spaces", []):
        if getattr(s, "court", False):
            continue
        if s.kind == "water":
            out["water"].append(s.geom)
        elif s.kind == "green" and s.geom.area >= PARK_MIN_M2:
            out["park"].append(s.geom)
        elif s.kind in ("plaza", "square") and s.geom.area >= SQUARE_MIN_M2:
            out["square"].append(s.geom)
    for a in ctx.state.get("attractors", []):
        kind = ATTRACTOR_KIND.get(a.type)
        if kind in ("square", "transit"):
            out[kind].append(Point(a.position.x, a.position.y))
    return {k: union_all(v) for k, v in out.items() if v}


def unmeasured_attractors(ctx: Ctx) -> list[str]:
    return sorted({a.type for a in ctx.state.get("attractors", []) if a.type not in ATTRACTOR_KIND})


# ------------------------------------------------------------------------------ the policy


@dataclass
class PlotPolicy:
    """One plot's model-suggested heights (m) and why."""

    factor: float = 1.0
    #: model-suggested cap (m) from the context profiles; inf = none
    cap_m: float = math.inf
    distances: dict[str, float] = field(default_factory=dict)
    #: (street width, class rank, envelope, street corridor) of the streets the plot fronts
    envelopes: list[tuple[float, int, Envelope, BaseGeometry]] = field(default_factory=list)


@dataclass
class Policy:
    place: Place
    explicit: bool
    gradients: dict[str, Gradient]
    features: dict[str, BaseGeometry]
    missing: list[str]
    plots: dict[str, PlotPolicy] = field(default_factory=dict)
    envelope_binding: int = 0

    def applied(self) -> list[Gradient]:
        return [g for k, g in sorted(self.gradients.items()) if k in self.features and g.active]

    def plot(self, parcel_id: str) -> PlotPolicy:
        return self.plots.get(parcel_id) or PlotPolicy()

    def envelope_cap(self, parcel_id: str, footprint: BaseGeometry, front: float) -> float:
        """Highest height (m) the street envelope allows a building on ``footprint`` (inf when
        no envelope applies): ``ratio x (street width + the front set-back across the street +
        the footprint's distance from the street)``."""
        if self.explicit:
            return math.inf
        best = math.inf
        for width, _rank, env, corridor in self.plot(parcel_id).envelopes:
            d = float(footprint.distance(corridor))
            best = min(best, env.ratio * (width + front + d))
        return best


def build(ctx: Ctx, plans: list[Any]) -> Policy:
    """The height policy for these plot plans (``plan.parcel``, ``plan.base``, ``plan.design``,
    ``plan.front``); stored in ``ctx.state["height_policy"]``."""
    place = site_place(ctx)
    features = site_features(ctx)
    gradients: dict[str, Gradient] = {}
    missing: list[str] = []
    for kind in KINDS:
        g = gradient(kind, place)
        if g is not None:
            gradients[kind] = g
        elif kind in features:
            missing.append(kind)
    from pingala_kernel import stated

    # a stated height or a stated FSI: the model's suggestions shape heights but cap nothing
    pol = Policy(
        place, explicit_height(ctx) or stated.fsi_stated(ctx), gradients, features, missing
    )
    active = pol.applied()
    edges = ctx.state.get("edges", [])
    for plan in plans:
        pp = PlotPolicy()
        base = plan.base
        for g in active:
            d = float(base.distance(features[g.kind]))
            pp.distances[g.kind] = round(d, 1)
            pp.factor *= g.factor(d)
        design = plan.design
        t = design.typology if design is not None else None
        for e in edges:
            if plan.parcel.geom.distance(e.geom) - e.row_width / 2 >= 1.5:
                continue
            env = envelope(ctx, t, e.cls, place)
            if env is None:
                continue
            corridor = e.geom.buffer(e.row_width / 2)
            pp.envelopes.append((float(e.row_width), STREET_CLASSES.index(e.cls), env, corridor))
        pp.envelopes.sort(key=lambda x: (x[0], x[1], x[3].centroid.x, x[3].centroid.y))
        pol.plots[plan.parcel.id] = pp
    ctx.state["height_policy"] = pol
    return pol


def apply_caps(ctx: Ctx, plans: list[Any], pol: Policy) -> dict[str, int]:
    """Lower each plan's floor cap to the context profile's cap (unless the brief or user set the
    height); a tall typology keeps its least floors. Returns plots capped per kind."""
    capped: dict[str, int] = {}
    if pol.explicit:
        return capped
    for plan in plans:
        pp = pol.plot(plan.parcel.id)
        if pp.factor >= 1.0 - 1e-9:
            continue
        top = plan.cap_floors * FLOOR_HEIGHT_M
        pp.cap_m = top * pp.factor
        floors = max(plan.min_floors, math.floor(pp.cap_m / FLOOR_HEIGHT_M + 1e-9))
        if floors < plan.cap_floors:
            plan.cap_floors = floors
            for k in pp.distances:
                capped[k] = capped.get(k, 0) + 1
    return capped


def suggested_height(ctx: Ctx, plan: Any, hmean: float, noise: float, pol: Policy) -> float:
    """The as-designed height (m) the policy suggests for a plot: the intent's mean height (from
    the precedents) times the context factor, plus the seeded variation."""
    return hmean * pol.plot(plan.parcel.id).factor + noise


def summary(ctx: Ctx, pol: Policy) -> dict[str, Any]:
    """``metrics.block_metrics.height_policy``: where every number came from."""
    applied = pol.applied()
    factors = [p.factor for p in pol.plots.values()]
    envs = sorted(
        {
            (e.group, e.cls, e.ratio, e.source)
            for p in pol.plots.values()
            for _, _, e, _ in p.envelopes
        }
    )
    out: dict[str, Any] = {
        "basis": "model-suggested (not statutory)",
        "explicit_height": pol.explicit,
        "place": {"city": pol.place.city, "region": pol.place.region, "km": pol.place.km},
        "gradients": [
            g.to_json() for _, g in sorted(pol.gradients.items()) if g.kind in pol.features
        ],
        "features_without_data": pol.missing,
        "unmeasured_attractors": unmeasured_attractors(ctx),
        "factor_range": [round(min(factors), 3), round(max(factors), 3)] if factors else None,
        "envelopes": [{"group": g, "class": c, "ratio": r, "source": s} for g, c, r, s in envs],
        "envelope_binding_plots": pol.envelope_binding,
        "terrain": TERRAIN_NOTE,
        "data": provenance_note(),
    }
    if not applied:
        out["gradient_note"] = (
            "No context gradient applied: "
            + (
                "the site has no water, park, square or transit stop"
                if not pol.features
                else "the measured profiles show no step here"
            )
            + "."
        )
    return out


def statement(ctx: Ctx, pol: Policy) -> tuple[str, str]:
    """(R-MAS-HEIGHT-POLICY statement, rationale) for the "Why?" drawer."""
    applied = pol.applied()
    parts: list[str] = []
    for g in applied:
        parts.append(g.text())
    for kind in sorted(pol.features):
        other = pol.gradients.get(kind)
        if other is not None and not other.active:
            parts.append(other.text())
    for kind in pol.missing:
        parts.append(f"Near {KIND_LABEL[kind]}: not considered, no measured profile.")
    envs = sorted(
        {(e.cls, e.ratio, e.note) for p in pol.plots.values() for _, _, e, _ in p.envelopes}
    )
    if envs:
        by_cls: dict[str, tuple[float, str]] = {}
        for cls, ratio, note in envs:
            by_cls.setdefault(cls, (ratio, note))
        first = next(iter(sorted(by_cls.items())))
        parts.append(
            "Daylight to the street: buildings stay under "
            + ", ".join(
                f"{r:.2f} x the street's face-to-face width on {c} streets"
                for c, (r, _) in sorted(by_cls.items())
            )
            + f" ({first[1][1]})."
        )
    else:
        parts.append("Daylight to the street: not considered, no measured street envelope.")
    missing_attr = unmeasured_attractors(ctx)
    if missing_attr:
        parts.append(
            f"Pull of {', '.join(a.replace('_', ' ') for a in missing_attr)}: not considered, "
            "no measured height profile."
        )
    parts.append(TERRAIN_NOTE)
    if pol.explicit:
        parts.append(
            "The brief sets the maximum height, so these suggestions shape heights within it but "
            "do not cap it."
            if explicit_height(ctx)
            else "You stated the FSI, so these suggestions shape heights but do not cap them: "
            "only the safety floors, your own limits and, in Comply mode, the code do."
        )
    if applied:
        phrases = []
        for g in applied:
            f0 = g.factor(0.0)
            if f0 < 1.0:
                phrases.append(
                    f"lower next to {KIND_LABEL[g.kind]} ({f0:.2f}x within 25 m), stepping up "
                    "behind so rear buildings keep their views"
                )
            else:
                phrases.append(
                    f"slightly taller next to {KIND_LABEL[g.kind]} ({f0:.2f}x within 25 m), as "
                    "the measured places build up along it (no step-down is measured)"
                )
        head = "Heights follow measured places: " + "; ".join(phrases) + "."
    else:
        head = "Heights stay about even across the site: no measured context step applies here."
    return head, " ".join(parts)
