"""Block typologies: which one each block gets, and the buildable area it implies (kernel 0.6.0).

The plot is not the building. A block typology decides how buildings sit on their plots: set-backs
per side, the gap between buildings, ground coverage, building depth, courtyards and how
continuous the street wall is (CEPT lesson 1, ``docs/research/cept-block-typologies.md``). Values
come from the unified urban block typology dataset (``libs/typology``): median and IQR per
typology x climate group, committed as a snapshot in ``data/typology_profiles.json`` (exported
with ``pingala typology export-kernel``; the kernel reads nothing else from disk).

**Selection** (per block, deterministic, every choice carries its reasons):

1. an explicit preference in the intent wins (``blocks.typology``, or a weighted
   ``blocks.typology_mix``; UPS 1.5.0, RFC-0013), unless a block can't host it (then its
   fallback, with the reason);
2. otherwise each typology is scored from the evidence (:data:`WEIGHTS`): brief words (style
   keywords, the summary, precedent names and places), the height / courtyard signals of the brief
   reading, how well the intent's precedent-derived parameters (coverage, wall continuity, mean
   height, courtyards, FSI, plot frontage) fit the typology's profile, how common the typology is
   in the site's climate, and the typology of the surrounding buildings
   (``SiteContext.context.neighbours``, classified with ``pingala_typology.classify`` when that
   package is installed). Typologies the height limit rules out are dropped;
3. when the runner-up scores within :data:`MIX_MARGIN` of the best, the district is mixed: blocks
   on main streets take the denser typology, inner blocks the other;
4. a block too small for its typology (towers need room around them) takes the typology's
   fallback.

**Design values** per block (:class:`Design`): the profile of the site's climate group (the
``all`` group when the climate group has fewer than :data:`MIN_PLOTS` plots or the metric is
missing); set-backs, gaps and courtyards are drawn from the IQR by a triangular draw around the
median, seeded per block (``SeedSequence([seed, 31, block index])``); coverage, building depth and
plot frontage / depth start from the intent's value clamped into the IQR and move halfway to a
seeded draw (a value the designer set or locked is kept as is). Practical floors per typology
(:class:`Spec`) keep the result buildable. Light and air (:data:`GAP_TO_HEIGHT`): where the
typology breathes outward, side gaps and rear yards grow with height so the gap between buildings
is at least ``k x height`` (``k`` by climate); where it breathes inward (courtyard houses, informal
fine grain) courts and light wells do the work, and shortfalls are measured and reported
(:mod:`pingala_kernel.breathing`), never hidden.

With a code pack (Comply mode) the code's marginal open spaces are hard minimums: massing uses
``max(code, typology)`` side by side (:mod:`pingala_kernel.stages.s4_massing`).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cache
from importlib import resources
from typing import Any, Final

import numpy as np
from shapely.geometry import Polygon, shape

from pingala_kernel.core import FLOOR_HEIGHT_M, Ctx, pval

#: randomness stream of the per-block design draws (independent of the stage streams)
DESIGN_STREAM: Final = 31
#: a climate profile is used when it has at least this many plots (else the ``all`` profile)
MIN_PLOTS: Final = 30
#: runner-up within this share of the best score -> a mixed district
MIX_MARGIN: Final = 0.12
#: a runner-up the brief names (or the surrounding fabric) mixes in from this share of the best
MIX_SUPPORTED_SHARE: Final = 0.5
#: a mixed district split by main streets needs each typology on at least this area share, else
#: the blocks are shared by score
MIX_MIN_SHARE: Final = 0.15
#: evidence weights of the selection score
WEIGHTS: Final[dict[str, float]] = {
    "brief_words": 3.0,
    "brief_signals": 1.0,
    "intent_fit": 2.0,
    "climate": 0.6,
    "context": 1.25,
    # the measured street pattern (winding vs grid), W2a
    "form": 1.0,
}
#: a tall typology needs buildings of at least this height (m) to be itself
TALL_M: Final = 30.0
#: surrounding buildings needed before their typology counts as evidence
MIN_NEIGHBOURS: Final = 8
#: surrounding buildings are read within this band (the site service's neighbour radius)
CONTEXT_BAND_M: Final = 120.0

TYPOLOGIES: Final = (
    "closed_perimeter_block",
    "open_perimeter_block",
    "terrace_row",
    "semi_detached",
    "detached_pavilion",
    "courtyard_house",
    "tower_in_park",
    "slab",
    "point_block_on_podium",
    "informal_organic",
)
LABELS: Final[dict[str, str]] = {
    "closed_perimeter_block": "closed perimeter blocks",
    "open_perimeter_block": "open perimeter blocks",
    "terrace_row": "terraces",
    "semi_detached": "semi-detached pairs",
    "detached_pavilion": "detached buildings",
    "courtyard_house": "courtyard houses",
    "tower_in_park": "towers in a park",
    "slab": "slabs",
    "point_block_on_podium": "point blocks on podiums",
    "informal_organic": "fine-grain organic fabric",
}
#: UPS ``blocks.typology`` values (RFC-0013): ``auto`` = the kernel chooses; ``off`` = no
#: typology (buildings fill their plots to the intent's coverage and depth, kernel <= 0.5.0);
#: ``mixed`` = the two best-scoring typologies side by side
PREFERENCES: Final = ("auto", "off", "mixed", *TYPOLOGIES)


@dataclass(frozen=True)
class Spec:
    """How a typology sits on its plots (design rules; the numbers come from the profiles).

    ``party_walls``: 2 = built to both side plot lines (rows), 1 = buildings joined in runs of
    ``run`` with gaps between runs, 0 = free-standing. ``courtyard``: ``block`` (the block's middle
    stays an open court), ``house`` (a chowk in every plot, CEPT 3-6 m), ``none``. ``lots``:
    ``rows`` (plots along the street) or ``large`` (few big lots per block). ``floors_max``: the
    typology's character height (``None`` = the intent's maximum). ``gh_side`` / ``gh_rear``:
    side gaps / rear yards grow with height (gap >= k x height). ``min_block_m2``: smallest block
    the typology makes sense on, else ``fallback``. ``plate_m``: tower plate (``large`` lots).
    """

    party_walls: int
    run: int
    courtyard: str
    lots: str
    floors_max: int | None
    gh_side: bool
    gh_rear: bool
    min_block_m2: float
    fallback: str | None
    front_min_m: float = 0.0
    side_min_m: float = 0.0
    rear_min_m: float = 0.0
    plate_m: float | None = None
    min_floors: int = 1
    irregularity_min: float = 0.0
    podium: bool = False


SPECS: Final[dict[str, Spec]] = {
    "closed_perimeter_block": Spec(2, 0, "block", "rows", 8, False, True, 1200.0,
                                   "terrace_row", rear_min_m=1.5),
    "open_perimeter_block": Spec(1, 3, "block", "rows", 8, True, True, 1500.0,
                                 "detached_pavilion", side_min_m=2.0, rear_min_m=1.5),
    "terrace_row": Spec(2, 0, "none", "rows", 5, False, True, 0.0, None, rear_min_m=1.5),
    "semi_detached": Spec(1, 2, "none", "rows", 4, True, True, 0.0, None,
                          front_min_m=1.5, side_min_m=1.5, rear_min_m=1.5),
    "detached_pavilion": Spec(0, 1, "none", "rows", 6, True, True, 0.0, None,
                              front_min_m=1.5, side_min_m=1.5, rear_min_m=1.5),
    "courtyard_house": Spec(2, 0, "house", "rows", 4, False, False, 0.0, "terrace_row"),
    "tower_in_park": Spec(0, 1, "block", "large", None, True, True, 3000.0, "slab",
                          front_min_m=3.0, side_min_m=4.0, rear_min_m=4.0, plate_m=24.0,
                          min_floors=8),
    "slab": Spec(0, 1, "none", "large", 12, True, True, 2000.0, "open_perimeter_block",
                 front_min_m=3.0, side_min_m=4.0, rear_min_m=4.0),
    "point_block_on_podium": Spec(0, 1, "none", "large", None, True, True, 1500.0,
                                  "detached_pavilion", front_min_m=1.5, side_min_m=3.0,
                                  rear_min_m=3.0, plate_m=22.0, min_floors=8, podium=True),
    "informal_organic": Spec(2, 0, "none", "rows", 4, False, False, 0.0, None,
                             rear_min_m=0.75, irregularity_min=0.5),
}

#: least gap between buildings as a share of the taller one's height, by climate group. Humid
#: climates need air movement and cold / oceanic ones sun, so gaps are wider; hot-dry fabric
#: shades itself and stays compact (0.3). ``unknown`` takes the middle value.
GAP_TO_HEIGHT: Final[dict[str, float]] = {
    "hot_humid": 0.5,
    "subtropical_humid": 0.45,
    "temperate_oceanic": 0.45,
    "cold": 0.5,
    "mediterranean": 0.35,
    "hot_dry": 0.3,
    "unknown": 0.4,
}
#: slabs face each other along their length: spacing >= SLAB_FACTOR x k x height
SLAB_FACTOR: Final = 1.5
#: a building attached on its sides and deeper than this (m) from the street, or covering more
#: than FULLY_BUILT of its plot, needs a light well (CEPT: old-city infill at FSI 4+ with light
#: wells of 1-5% of the plot is a known failure)
DEEP_M: Final = 15.0
FULLY_BUILT: Final = 0.85
#: light well / chowk: least share of the footprint and side (m); courtyard-house chowks 3-6 m
LIGHT_WELL_SHARE: Final = 0.08
COURT_SIDE_M: Final = (3.0, 6.0)

#: words that name a typology (mirrors ``pingala_typology.classify.TYPOLOGY_WORDS``, plus style
#: words briefs use for them); matched as whole words / phrases in lower case
WORDS: Final[dict[str, tuple[str, ...]]] = {
    "closed_perimeter_block": (
        "perimeter", "perimeter block", "perimeter blocks", "closed block", "eixample",
        "courtyard block", "courtyard blocks", "street wall", "street walls", "mansion block",
        "european block",
    ),
    "open_perimeter_block": ("open block", "open blocks", "open perimeter", "open perimeter block"),
    "terrace_row": (
        "terrace", "terraces", "terraced", "row house", "row houses", "rowhouse", "rowhouses",
        "townhouse", "townhouses", "brownstone", "brownstones", "shophouse", "shophouses", "chawl",
        "chawls",
    ),
    "detached_pavilion": (
        "detached", "villa", "villas", "bungalow", "bungalows", "pavilion", "pavilions", "plotted",
        "suburban", "garden city",
    ),
    "semi_detached": ("semi detached", "semi-detached", "duplex", "duplexes", "twin house"),
    "courtyard_house": (
        "courtyard house", "courtyard houses", "haveli", "havelis", "hutong", "hutongs",
        "siheyuan", "riad", "riads", "pol", "pols", "wada", "wadas", "chowk", "chowks",
        "courtyard", "courtyards",
    ),
    "tower_in_park": (
        "tower", "towers", "tower in park", "towers in a park", "high rise", "high-rise",
        "skyscraper", "skyscrapers",
    ),
    "slab": ("slab", "slabs", "zeilenbau", "housing estate", "superquadra", "bar block"),
    "point_block_on_podium": ("podium", "point block", "point blocks", "podium tower"),
    "informal_organic": (
        "informal", "organic", "slum", "basti", "kampung", "gali", "galis", "medina",
        "fine grain", "fine-grain", "medieval", "winding", "old town", "old city", "mohalla",
        "kasbah", "village", "narrow lanes",
    ),
}
#: brief words that describe streets rather than buildings, and how much they count as
#: evidence of a building typology
STREET_WORDS: Final = frozenset({"narrow lanes", "winding", "gali", "galis"})
STREET_WORD_FACTOR: Final = 0.5
#: precedent places whose fabric is one typology (matched in precedent names and places)
PLACES: Final[dict[str, str]] = {
    "barcelona": "closed_perimeter_block",
    "eixample": "closed_perimeter_block",
    "siena": "informal_organic",
    "fes": "informal_organic",
    "cairo": "informal_organic",
    "varanasi": "informal_organic",
    "dharavi": "informal_organic",
    "jodhpur": "courtyard_house",
    "jaipur": "courtyard_house",
    "ahmedabad pol": "courtyard_house",
    "beijing": "courtyard_house",
    "marrakech": "courtyard_house",
    "yazd": "courtyard_house",
    "london": "terrace_row",
    "amsterdam": "terrace_row",
    "jordaan": "terrace_row",
    "greenwich village": "terrace_row",
    "chinatown": "terrace_row",
    "yanaka": "detached_pavilion",
    "toa payoh": "point_block_on_podium",
    "punggol": "point_block_on_podium",
    "brasilia": "slab",
    "alexandra road": "slab",
}
#: brief height / courtyard signals -> typologies they support
TALL_TYPOLOGIES: Final = ("tower_in_park", "point_block_on_podium", "slab")
LOW_TYPOLOGIES: Final = (
    "courtyard_house", "terrace_row", "detached_pavilion", "semi_detached", "informal_organic",
)
#: intent parameter -> (profile metric, weight, least spread) for the intent-fit evidence
FIT: Final[dict[str, tuple[str, float, float]]] = {
    "ground_coverage": ("coverage", 1.0, 0.08),
    "wall_continuity": ("frontage_continuity", 1.5, 0.1),
    "height_mean": ("height_m", 1.0, 3.0),
    "courtyard_presence": ("courtyard_block_share", 0.75, 0.15),
    "fsi_target": ("far", 0.75, 0.4),
    "parcel_frontage": ("frontage_m", 0.75, 3.0),
}
MAIN_STREETS: Final = ("arterial", "collector")


# ------------------------------------------------------------------------------ profiles


@cache
def snapshot() -> dict[str, Any]:
    """The committed profile snapshot (``data/typology_profiles.json``)."""
    text = resources.files("pingala_kernel").joinpath("data/typology_profiles.json").read_text(
        encoding="utf-8"
    )
    data: dict[str, Any] = json.loads(text)
    return data


def provenance_note() -> str:
    s = snapshot()
    status = ", ".join(f"{v} {k}" for k, v in sorted((s.get("data_status") or {}).items()))
    return (
        f"Block typology profiles: {s.get('dataset')} {s.get('extraction_version')} built "
        f"{str(s.get('built_at') or '')[:10]} ({status} blocks); licences: "
        f"{', '.join(s.get('licence_refs') or [])}."
    )


@dataclass(frozen=True)
class Profile:
    """One typology's numbers for one climate group (metric -> (q25, median, q75))."""

    typology: str
    group: str
    values: dict[str, tuple[float, float, float]]
    n_plots: int
    n_blocks: int

    def get(self, metric: str) -> tuple[float, float, float] | None:
        return self.values.get(metric)

    def median(self, metric: str, default: float) -> float:
        v = self.values.get(metric)
        return v[1] if v else default


@cache
def profile(typology: str, climate: str) -> Profile:
    """The climate group's profile when it has at least :data:`MIN_PLOTS` plots, else ``all``;
    a metric missing from the climate group comes from ``all``."""
    groups = snapshot()["profiles"].get(typology, {})
    base = groups.get("all", {})
    local = groups.get(climate, {})
    use_local = local and int(local.get("n_plots", 0)) >= MIN_PLOTS
    chosen = local if use_local else base
    values: dict[str, tuple[float, float, float]] = {}
    for src in (base, chosen):
        for k, v in src.items():
            if isinstance(v, list) and len(v) == 3:
                values[k] = (float(v[0]), float(v[1]), float(v[2]))
    for k in ("courtyard_block_share",):
        x = chosen.get(k, base.get(k))
        if isinstance(x, int | float):
            values[k] = (float(x), float(x), float(x))
    return Profile(
        typology,
        climate if use_local else "all",
        values,
        int(chosen.get("n_plots", 0)),
        int(chosen.get("n_blocks", 0)),
    )


def climate_prior(climate: str) -> dict[str, float]:
    """How common each typology's blocks are in the climate group (0-1, most common = 1)."""
    counts = {
        t: float((snapshot()["profiles"].get(t, {}).get(climate) or {}).get("n_blocks", 0))
        for t in TYPOLOGIES
    }
    top = max(counts.values(), default=0.0)
    return {t: (c / top if top > 0 else 0.0) for t, c in counts.items()}


# ------------------------------------------------------------------------------ climate

#: city -> (lon, lat, Koppen): the dataset's cities and the Indian cities the code packs cover
CITIES: Final[dict[str, tuple[float, float, str]]] = {
    "Mumbai": (72.88, 19.08, "Am"), "Pune": (73.86, 18.52, "Aw"), "Surat": (72.83, 21.17, "Aw"),
    "Ahmedabad": (72.57, 23.02, "BSh"), "Jaipur": (75.79, 26.91, "BSh"),
    "Jodhpur": (73.02, 26.24, "BWh"), "Delhi": (77.21, 28.61, "Cwa"),
    "Chandigarh": (76.78, 30.73, "Cwa"), "Varanasi": (83.0, 25.32, "Cwa"),
    "Kolkata": (88.36, 22.57, "Aw"), "Chennai": (80.27, 13.08, "As"),
    "Bengaluru": (77.59, 12.97, "Aw"), "Hyderabad": (78.49, 17.39, "BSh"),
    "Nagpur": (79.09, 21.15, "Aw"), "Kochi": (76.27, 9.93, "Am"), "Dhaka": (90.41, 23.81, "Aw"),
    "Karachi": (67.0, 24.86, "BWh"), "Lalitpur": (85.32, 27.67, "Cwb"),
    "Singapore": (103.82, 1.35, "Af"), "Jakarta": (106.85, -6.21, "Am"),
    "Kuala Lumpur": (101.69, 3.14, "Af"), "Bangkok": (100.5, 13.76, "Aw"),
    "Manila": (120.98, 14.6, "Aw"), "Hanoi": (105.85, 21.03, "Cwa"),
    "Shanghai": (121.47, 31.23, "Cfa"), "Beijing": (116.4, 39.9, "Dwa"),
    "Tokyo": (139.69, 35.69, "Cfa"), "Kyoto": (135.77, 35.01, "Cfa"),
    "Osaka": (135.5, 34.69, "Cfa"), "Istanbul": (28.98, 41.01, "Csa"),
    "Yazd": (54.37, 31.9, "BWh"), "Cairo": (31.24, 30.04, "BWh"),
    "Alexandria": (29.92, 31.2, "BWh"), "Marrakech": (-7.99, 31.63, "BSh"),
    "Abidjan": (-4.01, 5.35, "Am"), "Addis Ababa": (38.76, 9.03, "Cwb"),
    "Dar es Salaam": (39.28, -6.79, "Aw"), "Zanzibar City": (39.19, -6.16, "Aw"),
    "Lamu": (40.9, -2.27, "As"), "Johannesburg": (28.05, -26.2, "Cwb"),
    "Athens": (23.73, 37.98, "Csa"), "Barcelona": (2.17, 41.39, "Csa"),
    "Siena": (11.33, 43.32, "Csa"), "Paris": (2.35, 48.86, "Cfb"),
    "London": (-0.13, 51.51, "Cfb"), "Amsterdam": (4.9, 52.37, "Cfb"),
    "Rotterdam": (4.48, 51.92, "Cfb"), "Berlin": (13.4, 52.52, "Cfb"),
    "Copenhagen": (12.57, 55.68, "Cfb"), "Stockholm": (18.07, 59.33, "Dfb"),
    "Helsinki": (24.94, 60.17, "Dfb"), "Zurich": (8.54, 47.37, "Cfb"),
    "New York": (-74.0, 40.71, "Cfa"), "Savannah": (-81.1, 32.08, "Cfa"),
    "Havana": (-82.37, 23.11, "Aw"), "Caracas": (-66.9, 10.48, "Aw"),
    "Cartagena": (-75.51, 10.39, "Aw"), "Bogota": (-74.07, 4.71, "Cfb"),
    "Lima": (-77.04, -12.05, "BWh"), "Belo Horizonte": (-43.94, -19.92, "Cwa"),
    "Sao Paulo": (-46.63, -23.55, "Cfa"), "Porto Alegre": (-51.23, -30.03, "Cfa"),
    "Buenos Aires": (-58.38, -34.6, "Cfa"), "Oaxaca": (-96.73, 17.07, "Cwb"),
    "Adelaide": (138.6, -34.93, "Csa"), "Melbourne": (144.96, -37.81, "Cfb"),
    "Auckland": (174.76, -36.85, "Cfb"),
}
#: a site takes the climate of the nearest listed city within this distance
CLIMATE_RADIUS_KM: Final = 600.0


def climate_group(koppen: str | None) -> str:
    """Koppen class -> broad group (same rule as ``pingala_typology.places.climate_group``)."""
    k = (koppen or "").strip()
    if not k:
        return "unknown"
    if k[0] == "A":
        return "hot_humid"
    if k[0] == "B":
        return "hot_dry" if k.endswith("h") else "cold"
    if k[0] in "DE":
        return "cold"
    if k[0] == "C":
        if k.startswith("Cs"):
            return "mediterranean"
        if k in ("Cfb", "Cfc"):
            return "temperate_oceanic"
        return "subtropical_humid"
    return "unknown"


def utm_to_lonlat(x: float, y: float, zone: int, south: bool) -> tuple[float, float]:
    """WGS 84 / UTM -> (lon, lat) in degrees (Snyder's inverse series; ~1 m, ample here)."""
    a, f, k0 = 6378137.0, 1 / 298.257223563, 0.9996
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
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
        + (1097 * e1**4 / 512) * math.sin(8 * mu)
    )
    s, c, t = math.sin(phi1), math.cos(phi1), math.tan(phi1)
    n1 = a / math.sqrt(1 - e2 * s * s)
    t1 = t * t
    c1 = ep2 * c * c
    r1 = a * (1 - e2) / (1 - e2 * s * s) ** 1.5
    d = x / (n1 * k0)
    lat = phi1 - (n1 * t / r1) * (
        d**2 / 2
        - (5 + 3 * t1 + 10 * c1 - 4 * c1**2 - 9 * ep2) * d**4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1**2 - 252 * ep2 - 3 * c1**2) * d**6 / 720
    )
    lon0 = math.radians((zone - 1) * 6 - 180 + 3)
    lon = lon0 + (
        d
        - (1 + 2 * t1 + c1) * d**3 / 6
        + (5 - 2 * c1 + 28 * t1 - 3 * c1**2 + 8 * ep2 + 24 * t1**2) * d**5 / 120
    ) / c
    return math.degrees(lon), math.degrees(lat)


def site_lonlat(site: Mapping[str, Any]) -> tuple[float, float] | None:
    """The site's centre in degrees, from its UTM (EPSG:326zz / 327zz) or WGS 84 boundary."""
    crs = str(site.get("crs") or "")
    m = re.fullmatch(r"EPSG:32([67])(\d{2})", crs)
    try:
        c = shape(site["boundary"]).centroid
    except (KeyError, ValueError, TypeError):
        return None
    if m:
        return utm_to_lonlat(c.x, c.y, int(m.group(2)), m.group(1) == "7")
    if crs in ("EPSG:4326", "OGC:CRS84"):
        return c.x, c.y
    return None


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371.0 * math.asin(math.sqrt(min(1.0, h)))


@dataclass(frozen=True)
class Climate:
    group: str
    koppen: str | None = None
    city: str | None = None
    km: float | None = None

    def text(self) -> str:
        if self.city is None:
            return "climate unknown (no listed city within 600 km)"
        return f"{self.group.replace('_', '-')} climate ({self.koppen}, near {self.city})"


def site_climate(site: Mapping[str, Any]) -> Climate:
    """Climate group of the nearest listed city within :data:`CLIMATE_RADIUS_KM`."""
    ll = site_lonlat(site)
    if ll is None:
        return Climate("unknown")
    best = min(CITIES.items(), key=lambda kv: (_km(ll, kv[1][:2]), kv[0]))
    km = _km(ll, best[1][:2])
    if km > CLIMATE_RADIUS_KM:
        return Climate("unknown")
    return Climate(climate_group(best[1][2]), best[1][2], best[0], round(km, 1))


# ------------------------------------------------------------------------------ evidence


def _norm(text: str) -> str:
    return re.sub(r"[-_]+", " ", text.lower())


def _phrase(text: str, phrase: str) -> bool:
    """Whole-word match; hyphens and underscores read as spaces ("high-rise" = "high rise")."""
    return re.search(rf"(?<![a-z]){re.escape(_norm(phrase))}(?![a-z])", _norm(text)) is not None


def brief_texts(intent: Mapping[str, Any]) -> dict[str, str]:
    """Lower-case texts the brief evidence is read from (never sent anywhere)."""
    signals = (intent.get("brief_reading") or {}).get("signals") or {}
    keywords = " ; ".join(str(k) for k in signals.get("style_keywords") or [])
    places = " ; ".join(
        [str(p) for p in signals.get("precedent_places") or []]
        + [str(p.get("name", "")) for p in intent.get("precedents") or []]
    )
    return {
        "keywords": keywords.lower(),
        "summary": str(intent.get("summary") or "").lower(),
        "places": places.lower(),
    }


def word_evidence(intent: Mapping[str, Any]) -> dict[str, tuple[float, list[str]]]:
    """typology -> (0-1 strength, words found). Style keywords count fully, the summary 0.7,
    precedent places 0.6; strength saturates at 1."""
    texts = brief_texts(intent)
    out: dict[str, tuple[float, list[str]]] = {}
    for typ in TYPOLOGIES:
        found: list[str] = []
        strength = 0.0
        for source, factor in (("keywords", 1.0), ("summary", 0.7)):
            hits = [w for w in WORDS[typ] if _phrase(texts[source], w)]
            # a longer phrase already counts its words: keep the most specific hits
            hits = [w for w in hits if not any(w != o and w in o for o in hits)]
            if hits:
                # words that only describe the streets (the network stage draws those whatever
                # the buildings are) say less about the buildings than words naming them
                street_only = all(w in STREET_WORDS for w in hits)
                strength += (
                    factor
                    * min(1.0, 0.7 + 0.3 * len(hits))
                    * (STREET_WORD_FACTOR if street_only else 1.0)
                )
                found += hits
        places = [p for p, t in PLACES.items() if t == typ and _phrase(texts["places"], p)]
        if places:
            strength += 0.6
            found += places
        if intent_typology(intent) == typ:
            # RFC-0021: the type the intent read off the blocks of the place the brief names. It is
            # measured, and about this place rather than about the word list, so it counts in full.
            strength += 1.0
            found.append("the named place's measured blocks")
        if found:
            out[typ] = (min(1.0, strength), sorted(set(found)))
    return out


def intent_typology(intent: Mapping[str, Any]) -> str | None:
    """``blocks.typology``: the building type the design reproduces, read off the blocks of the
    place the brief names (RFC-0021). None when no place was named or its blocks are mixed."""
    node = (intent.get("blocks") or {}).get("typology")
    value = node.get("value") if isinstance(node, Mapping) else None
    return str(value) if value in TYPOLOGIES else None


def named_in_brief(intent: Mapping[str, Any]) -> dict[str, list[str]]:
    """Typologies the brief itself names (its style keywords or text, not only a precedent
    place): the designer asked for them explicitly, so a code never silently takes them away."""
    texts = brief_texts(intent)
    named = intent_typology(intent)
    out: dict[str, list[str]] = {}
    for typ in TYPOLOGIES:
        hits = sorted(
            {w for src in ("keywords", "summary") for w in WORDS[typ] if _phrase(texts[src], w)}
        )
        # words that only describe the streets ("winding lanes") don't name the buildings
        if hits and not all(w in STREET_WORDS for w in hits):
            out[typ] = hits
        if typ == named:
            # RFC-0021: the type of the named place's measured blocks is as explicit an ask as a
            # word, so a code never silently takes it away either (it is adapted and explained)
            out[typ] = sorted({*out.get(typ, []), "the named place's measured blocks"})
    return out


def signal_evidence(intent: Mapping[str, Any]) -> dict[str, tuple[float, str]]:
    """Height and courtyard signals of the brief reading -> typologies they support. A typology
    that fits both the height and the courtyard ask counts both (up to 2)."""
    s = (intent.get("brief_reading") or {}).get("signals") or {}
    out: dict[str, tuple[float, str]] = {}
    storeys = s.get("storeys_max")
    metres = s.get("height_max_m")
    if isinstance(metres, int | float) and metres > 0:  # RFC-0020: a height stated in metres
        from_m = max(1, round(float(metres) / FLOOR_HEIGHT_M))
        storeys = min(storeys, from_m) if isinstance(storeys, int) else from_m
    level = s.get("height")
    if isinstance(storeys, int):  # a number of storeys says more than a word
        level = "high" if storeys >= 12 else ("low" if storeys <= 4 else "mid")
    if level == "high":
        for t in TALL_TYPOLOGIES:
            out[t] = (1.0, "the brief asks for tall buildings")
    elif level == "low":
        for t in LOW_TYPOLOGIES:
            out[t] = (1.0, "the brief asks for low buildings")
    if s.get("density") == "high" and level != "high":
        # CEPT lesson 5: dense low-rise is real; try rows and courts before towers
        for t in ("closed_perimeter_block", "courtyard_house", "terrace_row"):
            v, why = out.get(t, (0.0, ""))
            out[t] = (min(1.0, v + 0.5), (why + "; " if why else "") + "dense but not tall")
    if s.get("courtyards"):
        for t, v in (("courtyard_house", 1.0), ("closed_perimeter_block", 0.5)):
            w, why = out.get(t, (0.0, ""))
            lead = why + "; " if why else ""
            out[t] = (min(2.0, w + v), lead + "the brief asks for courtyards")
    return out


def _intent_node(intent: Mapping[str, Any], name: str) -> dict[str, Any] | None:
    for group in ("massing", "street_edge", "blocks", "network"):
        node = (intent.get(group) or {}).get(name)
        if isinstance(node, dict) and isinstance(node.get("value"), int | float):
            return node
    return None


def _intent_value(intent: Mapping[str, Any], name: str) -> float | None:
    node = _intent_node(intent, name)
    return float(node["value"]) if node is not None else None


def evidence_weight(intent: Mapping[str, Any], name: str) -> float:
    """How much an intent value counts as evidence of the fabric's form (0-1).

    - A value the brief or the designer set counts fully (``user``); so does a measured value.
    - A value from data counts by the share of it that was measured (``data_ref.measured_share``):
      heights of most places are modelled, not measured, so they must not outweigh the form that
      was measured (street pattern, block size, coverage).
    - A value read from a typology profile only echoes the typology the intent builder expected
      (plot frontage, wall continuity, depth ... of that typology): no new evidence (0).
    """
    node = _intent_node(intent, name)
    if node is None:
        return 0.0
    prov = node.get("provenance") or {}
    ref = prov.get("data_ref") or {}
    kinds = {str(d.get("kind")) for d in ref.get("datasets") or []}
    if prov.get("source") == "data" and kinds and kinds <= {"typology_profile"}:
        return 0.0
    share = ref.get("measured_share")
    if prov.get("source") in ("data", "precedent") and isinstance(share, int | float):
        return max(0.0, min(1.0, float(share)))
    return 1.0


def _block_size(intent: Mapping[str, Any]) -> tuple[float, float] | None:
    """The intent's typical block area (geometric mean of its smaller and larger blocks, m2)
    and its evidence weight."""
    lo, hi = _intent_value(intent, "size_min"), _intent_value(intent, "size_max")
    if lo is None or hi is None or lo <= 0 or hi <= 0:
        return None
    w = min(evidence_weight(intent, "size_min"), evidence_weight(intent, "size_max"))
    return math.sqrt(lo * hi), w


#: block size is compared on a log scale; least half-spread (log units)
BLOCK_LOG_SPREAD: Final = 0.25


def intent_fit(intent: Mapping[str, Any], climate: str) -> dict[str, float]:
    """typology -> 0-1: how well the intent's data-derived form sits in its profile
    (``exp(-mean z^2 / 2)``, ``z`` = distance to the median over the half IQR, floored).

    Every term is weighted by :func:`evidence_weight`: measured form (coverage, block size, wall,
    courts) dominates, modelled heights count only by their measured share, and values that only
    echo an expected typology count nothing. Block size (measured on the precedents' blocks)
    is compared on a log scale with the typology's measured block areas."""
    size = _block_size(intent)
    out: dict[str, float] = {}
    for typ in TYPOLOGIES:
        prof = profile(typ, climate)
        total = weight = 0.0
        for name, (metric, w, spread) in FIT.items():
            x = _intent_value(intent, name)
            q = prof.get(metric)
            ew = evidence_weight(intent, name)
            if x is None or q is None or ew <= 0:
                continue
            half = max((q[2] - q[0]) / 2, spread)
            z = (x - q[1]) / half
            total += w * ew * z * z
            weight += w * ew
        q = prof.get("block_area_m2")
        if size is not None and q is not None and size[1] > 0 and min(q) > 0:
            half = max((math.log(q[2]) - math.log(q[0])) / 2, BLOCK_LOG_SPREAD)
            z = (math.log(size[0]) - math.log(q[1])) / half
            total += BLOCK_FIT_WEIGHT * size[1] * z * z
            weight += BLOCK_FIT_WEIGHT * size[1]
        out[typ] = math.exp(-(total / weight) / 2) if weight else 0.0
    return out


#: block size weight in the intent fit (as strong as wall continuity: both are measured form)
BLOCK_FIT_WEIGHT: Final = 1.5


def organic_evidence(intent: Mapping[str, Any]) -> dict[str, float]:
    """The measured street pattern (``network.organicness``: 0 grid .. 1 winding, from the
    precedents' orientation entropy) as evidence: winding streets carry fine irregular fabric (the
    typologies whose plots are irregular, ``Spec.irregularity_min``), not the regular large lots
    towers and slabs need. typology -> 0-1, weighted by the value's evidence weight."""
    o = _intent_value(intent, "organicness")
    if o is None:
        return {}
    w = evidence_weight(intent, "organicness")
    o = max(0.0, min(1.0, o))
    out: dict[str, float] = {}
    for t, spec in SPECS.items():
        if spec.irregularity_min > 0:
            out[t] = w * o
        elif spec.lots == "large":
            out[t] = w * (1 - o)
    return out


@dataclass(frozen=True)
class ContextReading:
    typology: str | None
    confidence: float
    buildings: int
    reason: str


def context_typology(site: Mapping[str, Any], boundary: Polygon) -> ContextReading:
    """The surrounding buildings' typology (``context.neighbours``), classified with the typology
    dataset's rules (``pingala_typology.classify.classify_block``) on features measured here."""
    neighbours = (site.get("context") or {}).get("neighbours") or []
    if len(neighbours) < MIN_NEIGHBOURS:
        return ContextReading(None, 0.0, len(neighbours), "too few surrounding buildings known")
    try:
        from pingala_typology.classify import classify_block
    except ImportError:  # optional: the kernel runs without the typology package
        return ContextReading(None, 0.0, len(neighbours), "typology classifier not installed")
    row = context_features(neighbours, boundary, (site.get("context") or {}).get("streets") or [])
    label = classify_block(row)
    typ = label.typology if label.typology in TYPOLOGIES else None
    if label.typology == "mixed" and label.secondary in TYPOLOGIES:
        typ = label.secondary
    conf = label.confidence * (0.5 if label.typology == "mixed" else 1.0)
    return ContextReading(typ, round(conf, 3), len(neighbours), label.reasons[:160])


def context_features(
    neighbours: Sequence[Mapping[str, Any]],
    boundary: Polygon,
    streets: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Block-row features of the surrounding buildings (the ones ``classify_block`` reads that
    can be measured without their blocks; frontage continuity is left unknown). Coverage is over
    the 120 m band around the site less its streets (``context.streets``, when known)."""
    from shapely import STRtree, union_all

    polys: list[Polygon] = []
    heights: list[float] = []
    measured = 0
    for nb in neighbours:
        g = shape(nb["footprint"])
        if not isinstance(g, Polygon) or g.is_empty or not g.is_valid:
            continue
        polys.append(g)
        if nb.get("height_m") is not None:
            heights.append(float(nb["height_m"]))
            measured += 0 if nb.get("height_estimated", True) else 1
    if not polys:
        return {"building_count": 0, "coverage": 0.0}
    tree = STRtree(polys)
    touching: list[int] = []
    gaps: list[float] = []
    for i, p in enumerate(polys):
        near = [j for j in tree.query(p.buffer(30.0)) if j != i]
        d = sorted(p.distance(polys[j]) for j in near)
        touching.append(sum(1 for x in d if x <= 0.3))
        free = [x for x in d if x > 0.3]
        if free:
            gaps.append(free[0])
    # the site service lists the nearest buildings first (at most 300): the band reaches as far
    # as the farthest one listed, so coverage isn't diluted by land whose buildings were cut off
    reach = min(CONTEXT_BAND_M, max(max(boundary.distance(p) for p in polys), 10.0))
    band = boundary.buffer(reach).difference(boundary)
    if streets:
        corridors = union_all(
            [shape(s["geometry"]).buffer(float(s.get("width_m", 8.0)) / 2) for s in streets]
        )
        band = band.difference(corridors)
    area = sum(p.area for p in polys)
    hull_area = max(band.area, 1.0)
    areas = sorted(p.area for p in polys)
    n = len(polys)

    def elong(p: Polygon) -> tuple[float, float]:
        r = p.minimum_rotated_rectangle
        if not isinstance(r, Polygon):
            return 1.0, 0.0
        xs = list(r.exterior.coords)
        a, b = math.dist(xs[0], xs[1]), math.dist(xs[1], xs[2])
        return max(a, b) / max(min(a, b), 0.1), max(a, b)

    slabs = sum(1 for p in polys if (lambda e: e[0] >= 3.0 and e[1] >= 40.0)(elong(p)))
    return {
        "building_count": n,
        "coverage": min(1.0, area / hull_area),
        "footprint_median_m2": float(np.median(areas)),
        "height_median_m": float(np.median(heights)) if heights else None,
        "height_measured_share": measured / n,
        "gap_median_m": float(np.median(gaps)) if gaps else 0.0,
        "party_wall_share": sum(1 for t in touching if t > 0) / n,
        "party_wall_1_share": sum(1 for t in touching if t == 1) / n,
        "party_wall_2_share": sum(1 for t in touching if t >= 2) / n,
        "courtyards_per_ha": sum(len(p.interiors) for p in polys) / (hull_area / 10_000),
        "building_density_per_ha": n / (hull_area / 10_000),
        "slab_share": slabs / n,
        "tall_share": (sum(1 for h in heights if h >= TALL_M) / len(heights)) if heights else 0.0,
        "podium_tower": 0.0,
    }


# ------------------------------------------------------------------------------ selection


@dataclass(frozen=True)
class Assignment:
    typology: str
    source: str  # "intent" | "mix" | "auto" | "fallback"
    reason: str


@dataclass
class Selection:
    """The district's typology choice with its evidence, and each block's typology."""

    climate: Climate
    preference: str
    district: str
    runner_up: str | None
    mixed: bool
    scores: dict[str, float]
    evidence: dict[str, list[str]]
    context: ContextReading | None
    blocks: dict[str, Assignment] = field(default_factory=dict)
    excluded: dict[str, str] = field(default_factory=dict)
    #: typologies whose party walls the code pack rules out, with the clause
    code: dict[str, str] = field(default_factory=dict)
    #: brief-named typologies built in the code's form (free-standing), with the explanation
    adapted: dict[str, str] = field(default_factory=dict)

    def mix(self, areas: Mapping[str, float]) -> dict[str, float]:
        """typology -> share of the buildable block area."""
        total = sum(areas.get(b, 0.0) for b in self.blocks) or 1.0
        out: dict[str, float] = {}
        for bid, a in sorted(self.blocks.items()):
            out[a.typology] = out.get(a.typology, 0.0) + areas.get(bid, 0.0) / total
        return {k: round(v, 3) for k, v in sorted(out.items())}

    def summary(self) -> str:
        lead = f"{LABELS[self.district]}"
        if self.mixed and self.runner_up:
            lead += f" mixed with {LABELS[self.runner_up]}"
        why = "; ".join(self.evidence.get(self.district, [])[:4])
        return f"{lead} ({why})" if why else lead


def preference(intent: Mapping[str, Any]) -> str:
    return str(pval((intent.get("blocks") or {}).get("typology"), "auto"))


def typology_mix(intent: Mapping[str, Any]) -> dict[str, float]:
    mix = (intent.get("blocks") or {}).get("typology_mix") or {}
    items = mix.get("weights") if isinstance(mix, dict) else None
    out: dict[str, float] = {}
    for it in items or []:
        if it.get("typology") in TYPOLOGIES and float(it.get("weight", 0)) > 0:
            out[it["typology"]] = out.get(it["typology"], 0.0) + float(it["weight"])
    total = sum(out.values())
    return {k: v / total for k, v in sorted(out.items())} if total > 0 else {}


def height_cap_m(ctx: Ctx) -> float:
    """The height cap: the stated or the code's maximum height; the data's upper height unless
    the user stated the FSI (:mod:`pingala_kernel.stated`)."""
    from pingala_kernel import stated

    return stated.height_cap_m(ctx)


def excluded_typologies(ctx: Ctx) -> dict[str, str]:
    """Typologies the heights rule out: the height limit is below a tall typology's least
    height (a tower lower than 8 floors is not one), or the intent's least height is above a
    low typology's character height (a courtyard house is not 60 m tall)."""
    cap = height_cap_m(ctx)
    hmin = float(pval(ctx.intent["massing"].get("height_min"), 6.0))
    out = {}
    for t, spec in SPECS.items():
        if spec.min_floors * FLOOR_HEIGHT_M > cap + 1e-9:
            out[t] = (
                f"{LABELS[t]} need at least {spec.min_floors} floors "
                f"({spec.min_floors * FLOOR_HEIGHT_M:.0f} m); heights here stop at {cap:.0f} m"
            )
        elif spec.floors_max is not None and hmin > spec.floors_max * FLOOR_HEIGHT_M + 1e-9:
            out[t] = (
                f"{LABELS[t]} stay within {spec.floors_max} floors; the intent asks for "
                f"buildings of at least {hmin:.0f} m"
            )
    return out


#: typologies built on party walls score this share where the code asks for side open spaces
CODE_PARTY_FACTOR: Final = 0.5
#: party-wall typologies whose character survives standing free (the court is inside each
#: house; the grain is in the small irregular plots): when the brief names them, a code that
#: rules party walls out gets them in its form instead of setting them aside. Perimeter blocks
#: and terraces are their continuous street wall, which such a code rules out: they still score
#: less (:data:`CODE_PARTY_FACTOR`)
CODE_ADAPTABLE: Final = frozenset({"courtyard_house", "informal_organic"})
#: a typology whose character height is well below the intent's mean height scores this share
TOO_LOW_FACTOR: Final = 0.6
#: a stated FSI: a typology the brief does not name scores STATED_FACTOR x when it would need more
#: than STATED_STRETCH x its character floors to hold the FSI (owner's rule, ``stated``)
STATED_STRETCH: Final = 1.5
STATED_FACTOR: Final = 0.2
#: brief words that describe a character rather than name a building type: a stated FSI outranks
#: them ("a medieval city" + "make it FSI 7"), a named type ("perimeter blocks") it does not
CHARACTER_WORDS: Final = frozenset(
    {
        "medieval", "winding", "old town", "old city", "village", "organic", "fine grain",
        "fine-grain", "narrow lanes", "gali", "galis", "suburban", "garden city", "european block",
        "housing estate",
    }
)


def code_party_walls(ctx: Ctx, climate: str) -> dict[str, str]:
    """Typologies whose party walls the site's code pack rules out (Comply mode): the pack asks for
    side open space at the typology's typical height and plot (e.g. DCPR Reg. 41 Table A)."""
    from pingala_kernel import codecheck  # imported late: codecheck -> stages -> typology

    code = codecheck.for_ctx(ctx)
    if code is None:
        return {}
    out: dict[str, str] = {}
    for t, spec in SPECS.items():
        if spec.party_walls == 0:
            continue
        prof = profile(t, climate)
        height = min(height_cap_m(ctx), prof.median("height_m", 9.6))
        rules = code.nominal_rules(
            height, prof.median("plot_area_m2", 200.0), prof.median("frontage_m", 10.0)
        )
        if rules.side > 0:
            clause = next(r.clause for r in rules.requirements if r.kind == "setback_side")
            out[t] = (
                f"{code.pack.upper()} {clause} asks for {rules.side:g} m of side open space at "
                f"{height:.0f} m, so {LABELS[t]} can't share walls here"
            )
    return out


@dataclass
class Evidence:
    """The typology evidence of an intent (the single source both the kernel and the intent
    builder read): scores, the reasons behind each, and the typologies a code's open spaces
    adapt rather than set aside (typology -> plain explanation)."""

    scores: dict[str, float]
    reasons: dict[str, list[str]]
    adapted: dict[str, str] = field(default_factory=dict)
    named: dict[str, list[str]] = field(default_factory=dict)


def evidence_scores(
    intent: Mapping[str, Any],
    climate: str,
    *,
    context: ContextReading | None = None,
    code_notes: Mapping[str, str] | None = None,
    pack: str | None = None,
    typologies: Sequence[str] = TYPOLOGIES,
) -> Evidence:
    """Score each typology from the evidence (:data:`WEIGHTS`, module doc).

    - brief words and places; brief height / courtyard signals;
    - the fit of the intent's measured form to each typology's profile (:func:`intent_fit`) and
      the measured street pattern (:func:`organic_evidence`), both weighted by how much of the
      evidence was measured;
    - how common the typology is in the climate; the surrounding buildings' typology (kernel);
    - heights: a typology whose character is well below the intent's mean height scores less,
      and a tower typology gains where the mean height is a tower's, both only by the measured
      share of that height (modelled heights must not decide the fabric);
    - a code that rules out party walls (``code_notes``) halves a party-wall typology, unless the
      brief names it: then it is built in the code's form (free-standing, the code's marginal open
      spaces on every side, courts kept) and the adaptation is explained (``Evidence.adapted``).
    """
    from pingala_kernel import stated

    words = word_evidence(intent)
    named = named_in_brief(intent)
    signals = signal_evidence(intent)
    fsi_goal = _intent_value(intent, "fsi_target") if stated.fsi_stated_in(intent) else None
    fit = intent_fit(intent, climate)
    organic = organic_evidence(intent)
    prior = climate_prior(climate) if climate != "unknown" else {}
    hmean = _intent_value(intent, "height_mean")
    hweight = evidence_weight(intent, "height_mean")
    code_notes = code_notes or {}
    scores: dict[str, float] = {}
    evidence: dict[str, list[str]] = {}
    adapted: dict[str, str] = {}
    for t in typologies:
        s = 0.0
        why: list[str] = []
        if t in words:
            s += WEIGHTS["brief_words"] * words[t][0]
            why.append("brief: " + ", ".join(f"'{w}'" for w in words[t][1][:3]))
        if t in signals:
            s += WEIGHTS["brief_signals"] * signals[t][0]
            why.append(signals[t][1])
        s += WEIGHTS["intent_fit"] * fit[t]
        if fit[t] >= 0.5:
            why.append(f"the measured form (coverage, blocks) fits its profile ({fit[t]:.2f})")
        if t in organic:
            s += WEIGHTS["form"] * organic[t]
            if organic[t] >= 0.6 and SPECS[t].irregularity_min > 0:
                why.append("the measured streets wind")
        if prior:
            s += WEIGHTS["climate"] * prior.get(t, 0.0)
            if prior.get(t, 0.0) >= 0.5:
                why.append(f"common in the {climate.replace('_', '-')} climate")
        if context is not None and context.typology == t:
            s += WEIGHTS["context"] * context.confidence
            why.append(f"the surrounding buildings are {LABELS[t]}")
        if t in code_notes:
            if t in named and t in CODE_ADAPTABLE:
                adapted[t] = code_adaptation(t, pack, code_notes[t])
                why.append(adapted[t])
            else:
                s *= CODE_PARTY_FACTOR
                why.append(code_notes[t])
        top = SPECS[t].floors_max
        if top is not None and hmean is not None and hmean > top * FLOOR_HEIGHT_M * 1.1:
            far = hmean > top * FLOOR_HEIGHT_M * 1.5
            factor = TOO_LOW_FACTOR / (2 if far else 1)
            s *= 1 - hweight * (1 - factor)
            why.append(
                f"the intent's mean height ({hmean:.0f} m, {round(hweight * 100)}% measured) is "
                f"above its {top} floors"
            )
        elif top is None and hmean is not None and hmean >= TALL_M * 0.8:
            s += WEIGHTS["brief_signals"] * 1.5 * hweight
            why.append(f"the intent's mean height ({hmean:.0f} m) is a tower's")
        stated_type = any(w not in CHARACTER_WORDS for w in named.get(t, []))
        if fsi_goal is not None and top is not None and not stated_type:
            # a stated FSI (owner's rule): a typology the data suggests yields when it could only
            # hold the FSI far above its character height; one the brief names never does
            cov = max(0.1, profile(t, climate).median("coverage", 0.5))
            need = fsi_goal / (stated.BLOCK_SHARE_FALLBACK * cov)
            if need > STATED_STRETCH * top:
                s *= STATED_FACTOR * STATED_STRETCH * top / need  # the further, the less
                why.append(
                    f"it could hold the stated FSI {fsi_goal:g} only at about {need:.0f} floors, "
                    f"over {STATED_STRETCH:g}x its character ({top} floors)"
                )
        scores[t] = round(s, 4)
        evidence[t] = why
    return Evidence(scores, evidence, adapted, named)


def code_adaptation(t: str, pack: str | None, note: str) -> str:
    """Plain explanation of a brief-named typology built in the code's form."""
    code = (pack or "the code").upper() if pack else "the code"
    court = " with the court kept inside each building" if SPECS[t].courtyard == "house" else ""
    return (
        f"{LABELS[t].capitalize()} adapted to {code} open spaces: free-standing, with the "
        f"code's marginal open space on every side{court} ({note})"
    )


def score_typologies(
    ctx: Ctx, climate: Climate, context: ContextReading | None
) -> tuple[dict[str, float], dict[str, list[str]]]:
    ev = site_evidence(ctx, climate, context)
    return ev.scores, ev.reasons


def site_evidence(ctx: Ctx, climate: Climate, context: ContextReading | None) -> Evidence:
    from pingala_kernel import codecheck  # imported late: codecheck -> stages -> typology

    code = codecheck.for_ctx(ctx)
    return evidence_scores(
        ctx.intent,
        climate.group,
        context=context,
        code_notes=code_party_walls(ctx, climate.group),
        pack=code.pack if code is not None else None,
    )


def _block_is_main(ctx: Ctx, geom: Polygon) -> bool:
    for e in ctx.state.get("edges", []):
        if e.cls in MAIN_STREETS and geom.distance(e.geom) - e.row_width / 2 < 1.5:
            return True
    return False


def _density_rank(t: str) -> float:
    spec = SPECS[t]
    floors = spec.floors_max or 20
    cov = profile(t, "unknown").median("coverage", 0.5)
    return floors * cov


def _fits(t: str, area: float) -> bool:
    return area >= SPECS[t].min_block_m2


def _fallback(t: str, area: float, excluded: Mapping[str, str]) -> tuple[str, list[str]]:
    chain: list[str] = []
    cur = t
    while (not _fits(cur, area) or cur in excluded) and SPECS[cur].fallback is not None:
        nxt = SPECS[cur].fallback
        assert nxt is not None
        chain.append(cur)
        cur = nxt
        if cur in chain:
            break
    return cur, chain


def select(ctx: Ctx, blocks: Sequence[tuple[str, Polygon]]) -> Selection:
    """Choose each buildable block's typology (``blocks`` = (id, geometry), sorted by id)."""
    climate = site_climate(ctx.site)
    pref = preference(ctx.intent)
    context = context_typology(ctx.site, ctx.boundary)
    ev = site_evidence(ctx, climate, context)
    scores, evidence = ev.scores, ev.reasons
    excluded = excluded_typologies(ctx)
    ranked = sorted(
        (t for t in TYPOLOGIES if t not in excluded), key=lambda t: (-scores[t], t)
    )
    best = ranked[0] if ranked else "detached_pavilion"
    second = ranked[1] if len(ranked) > 1 else None
    mix = typology_mix(ctx.intent)
    mixed = False
    source = "auto"
    if pref in TYPOLOGIES:
        best, source = pref, "intent"
        second = None
        evidence[best] = ["the intent asks for it", *evidence.get(best, [])]
    elif pref == "mixed":
        mixed = second is not None
    elif second is not None and scores[second] >= (1 - MIX_MARGIN) * scores[best]:
        mixed = True
    elif (
        second is not None
        and (second in ev.named or (context is not None and context.typology == second))
        and scores[second] >= MIX_SUPPORTED_SHARE * scores[best]
    ):
        # the runner-up is named by the brief or is the surrounding fabric: both belong here
        mixed = True
        evidence[second] = [
            "the brief names it too" if second in ev.named else "the surrounding fabric",
            *evidence.get(second, []),
        ]
    sel = Selection(
        climate,
        pref,
        best,
        second,
        mixed,
        scores,
        evidence,
        context,
        excluded=excluded,
        code=code_party_walls(ctx, climate.group),
        adapted=ev.adapted,
    )
    areas = {bid: float(g.area) for bid, g in blocks}

    wanted: dict[str, str] = {}
    by_score = False
    if mix:
        # largest blocks first, each to the typology furthest below its share
        got = dict.fromkeys(mix, 0.0)
        total = sum(areas.values()) or 1.0
        for bid, _ in sorted(blocks, key=lambda b: (-areas[b[0]], b[0])):
            t = max(mix, key=lambda t: (mix[t] - got[t] / total, t))
            wanted[bid] = t
            got[t] += areas[bid]
        source = "mix"
    elif mixed and second is not None:
        dense, other = sorted((best, second), key=lambda t: (-_density_rank(t), t))
        for bid, geom in blocks:
            wanted[bid] = dense if _block_is_main(ctx, geom) else other
        total = sum(areas.values()) or 1.0
        got = {
            t: sum(areas[b] for b, w in wanted.items() if w == t) / total for t in (best, second)
        }
        if min(got.values()) < MIX_MIN_SHARE:
            # too few (or too many) main-street blocks to split the district that way (e.g. a
            # pedestrian brief): share the blocks by score, largest blocks first, best first
            share = {best: scores[best], second: scores[second]}
            norm = sum(share.values()) or 1.0
            share = {t: v / norm for t, v in share.items()}
            acc = dict.fromkeys(share, 0.0)
            by_score = True
            for bid, _ in sorted(blocks, key=lambda b: (-areas[b[0]], b[0])):
                t = max(share, key=lambda t: (share[t] - acc[t] / total, t == best, t))
                wanted[bid] = t
                acc[t] += areas[bid]
    else:
        wanted = {bid: best for bid, _ in blocks}

    for bid, _geom in blocks:
        t = wanted[bid]
        chosen, chain = _fallback(t, areas[bid], excluded)
        if chain:
            why = (
                f"{LABELS[t]} need a block of at least {SPECS[t].min_block_m2:.0f} m2 "
                f"(this one is {areas[bid]:.0f} m2)"
                if not _fits(t, areas[bid])
                else excluded.get(t, "")
            )
            sel.blocks[bid] = Assignment(chosen, "fallback", why)
        else:
            reason = {
                "intent": "the intent asks for it",
                "mix": "the intent's typology mix",
                "auto": "; ".join(evidence.get(t, [])[:3]) or "best overall fit",
            }[source]
            if mixed and source == "auto" and by_score:
                reason = f"a mixed district shared by the evidence; {reason}"
            elif mixed and source == "auto":
                reason = (
                    "main-street block: the denser typology"
                    if _block_is_main(ctx, _geom)
                    else "inner block"
                ) + f" of a mixed district; {reason}"
            sel.blocks[bid] = Assignment(t, source, reason)
    return sel


# ------------------------------------------------------------------------------ design values


def _tri(q: tuple[float, float, float], u: float) -> float:
    """Triangular draw over [q25, q75] with its mode at the median (inverse CDF of ``u``)."""
    lo, mode, hi = q
    if hi - lo < 1e-9:
        return mode
    mode = min(max(mode, lo), hi)
    cut = (mode - lo) / (hi - lo)
    if u < cut:
        return lo + math.sqrt(u * (hi - lo) * (mode - lo))
    return hi - math.sqrt((1 - u) * (hi - lo) * (hi - mode))


def _user_set(node: Any) -> bool:
    if not isinstance(node, dict):
        return False
    return bool(node.get("locked")) or (node.get("provenance") or {}).get("source") == "user"


@dataclass(frozen=True)
class Design:
    """One block's buildable-area rules (metres, shares) and where they came from."""

    typology: str
    spec: Spec
    profile_group: str
    climate: str
    front_m: float
    side_m: float
    rear_m: float
    gap_m: float
    coverage: float
    depth_m: float
    frontage_m: float
    plot_depth_m: float
    court_share: float
    continuity: float
    plate_m: float | None
    gap_to_height: float
    #: character height (floors): the typology's, raised to what the data measures (W2b)
    floors_max: int | None = None
    floors_basis: str = ""
    #: courtyard block (code form, W2b): ring depth and block coverage from the typology data
    ring_depth_m: float | None = None
    ring_coverage: float | None = None
    ring_court_share: float = 0.0
    #: slabs facing each other keep SLAB_FACTOR x k x H; a stated FSI keeps the safety floor only
    slab_factor: float = SLAB_FACTOR
    #: the gap-to-height is the safety floor, not the climate preference (a stated FSI)
    safety_gaps: bool = False

    def floors_cap(self, cap: int) -> int:
        top = self.floors_max if self.floors_max is not None else self.spec.floors_max
        return cap if top is None else max(1, min(cap, top))

    def side_at(self, height: float) -> float:
        """Side open space at ``height`` for a free side (party walls take none)."""
        need = self.gap_to_height * height / 2 if self.spec.gh_side else 0.0
        return max(self.side_m, self.gap_m / 2, need)

    def rear_at(self, height: float) -> float:
        k = self.gap_to_height * (self.slab_factor if self.typology == "slab" else 1.0)
        need = k * height / 2 if self.spec.gh_rear else 0.0
        return max(self.rear_m, need)

    def to_json(self) -> dict[str, Any]:
        def r(x: float) -> float:
            return round(float(x), 2)

        return {
            "typology": self.typology,
            "profile": f"{self.typology}:{self.profile_group}",
            "front_m": r(self.front_m),
            "side_m": r(self.side_m),
            "rear_m": r(self.rear_m),
            "gap_m": r(self.gap_m),
            "coverage": r(self.coverage),
            "depth_m": r(self.depth_m),
            "gap_to_height": self.gap_to_height,
        }


#: least usable floor plate across (m) a plot is sized for
MIN_PLATE_M = 8.0


def expected_height(ctx: Ctx, spec: Spec) -> float:
    """The height a typology's buildings are expected to reach here: the intent's mean height,
    at least the typology's least floors, within its character and the height limit."""
    hmean = float(pval(ctx.intent["massing"].get("height_mean"), 12.0))
    h = max(hmean, spec.min_floors * FLOOR_HEIGHT_M)
    if spec.floors_max is not None:
        h = min(h, spec.floors_max * FLOOR_HEIGHT_M)
    return min(h, height_cap_m(ctx))


def code_form(spec: Spec) -> Spec:
    """A party-wall typology in the form a code that asks for side open space allows: free-
    standing (the code's marginal open spaces on every side), keeping its courts, grain and
    heights."""
    return replace(spec, party_walls=0, run=1, gh_side=True)


def spec_for(ctx: Ctx, typology: str) -> Spec:
    """The typology's rules on this site: its code form when the brief named it and the code
    rules its party walls out (:attr:`Selection.adapted`)."""
    sel = ctx.state.get("typology")
    if sel is not None and typology in getattr(sel, "adapted", {}):
        return code_form(SPECS[typology])
    return SPECS[typology]


def _code_open_space(ctx: Ctx, height: float, prof: Profile) -> tuple[float, float]:
    """(side, rear) open space the site's code asks for at ``height`` on a typical plot of the
    typology (0 without a code pack)."""
    from pingala_kernel import codecheck  # imported late: codecheck -> stages -> typology

    code = codecheck.for_ctx(ctx)
    if code is None:
        return 0.0, 0.0
    rules = code.nominal_rules(
        height, prof.median("plot_area_m2", 200.0), prof.median("frontage_m", 10.0)
    )
    return rules.side, rules.rear


#: rooms around a courtyard house's chowk are at least this deep (m)
COURT_ROOMS_M: Final = 2.5


def design_for(ctx: Ctx, typology: str, index: int, climate: str) -> Design:
    """Seeded design values for block ``index`` (see the module doc)."""
    spec = spec_for(ctx, typology)
    adapted = spec is not SPECS[typology]
    prof = profile(typology, climate)
    rng = np.random.default_rng(
        np.random.SeedSequence([ctx.seed & 0xFFFFFFFFFFFFFFFF, DESIGN_STREAM, index])
    )
    u = [float(x) for x in rng.random(12)]
    intent = ctx.intent
    m, edge, blk = intent["massing"], intent["street_edge"], intent["blocks"]

    def draw(metric: str, k: int, default: float) -> float:
        q = prof.get(metric)
        return _tri(q, u[k]) if q else default

    def steer(node: Any, metric: str, k: int, default: float) -> float:
        value = pval(node, None)
        q = prof.get(metric)
        if value is not None and _user_set(node):
            return float(value)
        if q is None:
            return float(value) if value is not None else default
        if value is None:
            return _tri(q, u[k])
        return (min(max(float(value), q[0]), q[2]) + _tri(q, u[k])) / 2

    party = spec.party_walls == 2
    front = max(
        draw("setback_front_m", 0, 0.0), spec.front_min_m, float(pval(edge.get("setback"), 0.0))
    )
    side = 0.0 if party else max(draw("setback_side_m", 1, 0.0), spec.side_min_m)
    rear = max(draw("setback_rear_m", 2, 0.0), spec.rear_min_m)
    gap = 0.0 if party else max(draw("gap_m", 3, 0.0), 2 * side)
    coverage = min(
        steer(m.get("ground_coverage"), "coverage", 4, 0.5), ctx.limits.coverage_max
    )
    depth = min(40.0, max(6.0, steer(m.get("building_depth"), "building_depth_m", 5, 15.0)))
    frontage = max(4.5, steer(blk.get("parcel_frontage"), "frontage_m", 6, 12.0))
    plot_depth = max(6.0, steer(blk.get("parcel_depth"), "plot_depth_m", 7, 25.0))
    court = draw("courtyard_share", 8, 0.0)
    continuity = draw("frontage_continuity", 9, 0.5)
    from pingala_kernel import stated

    k = GAP_TO_HEIGHT.get(climate, GAP_TO_HEIGHT["unknown"])
    slab_factor = SLAB_FACTOR
    # plots are sized for the height they will carry: the open space a building of the expected
    # height needs on each side (gap >= k x height where the typology breathes outward) plus a
    # usable floor plate, so a tall brief never gets plots too small to build on
    expected = expected_height(ctx, spec)
    need = stated.needed_height_m(ctx, coverage)
    safety = need is not None
    if need is not None:
        # a stated FSI (owner's rule, :mod:`stated`): the climate's gap-to-height is a preference
        # that yields to it; only the safety floor binds, and plots are sized for the height the
        # built-up area needs (never above the height cap)
        k = min(k, stated.SAFETY_GAP_TO_HEIGHT)
        slab_factor = 1.0
        expected = min(stated.height_cap_m(ctx), max(expected, need))
        # taller than the typology's character: the safety floor between buildings grows with
        # height behind every row and beside every free side, so the plots keep room for it
        spec = replace(spec, gh_rear=True, gh_side=spec.gh_side or spec.party_walls < 2)
    side_need = 0.0 if party else max(side, gap / 2, k * expected / 2 if spec.gh_side else 0.0)
    rear_need = max(rear, k * expected / 2 if spec.gh_rear else 0.0)
    if typology == "slab":
        rear_need = max(rear_need, slab_factor * k * expected / 2)
    if adapted:
        # the code form: plots sized for the code's marginal open spaces on every side
        code_side, code_rear = _code_open_space(ctx, expected, prof)
        side_need = max(side_need, code_side)
        rear_need = max(rear_need, code_rear)
        if spec.courtyard == "house":  # a house around its chowk, free on both sides
            inner = COURT_SIDE_M[0] + 2 * COURT_ROOMS_M
            frontage = max(frontage, inner + 2 * side_need)
            plot_depth = max(plot_depth, front + inner + rear_need)
    plate = None
    if spec.plate_m is not None:
        plate = min(32.0, max(16.0, draw("building_depth_m", 10, spec.plate_m)))
        # a tower lot holds the plate and its open space on every side
        frontage = max(frontage, plate + 2 * side_need)
        plot_depth = max(plot_depth, plate + front + rear_need)
    elif spec.party_walls < 2:
        joined = 1 if spec.party_walls == 1 else 2  # free sides of a pair / a detached plot
        frontage = max(frontage, MIN_PLATE_M + joined * side_need)
        plot_depth = max(plot_depth, front + MIN_PLATE_M + rear_need)
    if safety and spec.party_walls == 2 and spec.courtyard != "house":
        # rows: deep enough for the building and its rear safety gap at the needed height
        plot_depth = max(plot_depth, front + max(depth, MIN_PLATE_M) + rear_need)
    if safety and spec.party_walls == 0:
        # a stated FSI: free-standing lots sized so they hold it (``stated.lot_side_m``); fewer,
        # larger lots, and the plates grow to the buildable region where the volume needs them
        side_lot = stated.lot_side_m(ctx, max(frontage, plot_depth - front))
        frontage = max(frontage, side_lot)
        plot_depth = max(plot_depth, side_lot + front)
    if typology == "slab":
        depth = min(max(depth, 10.0), 16.0)  # CEPT: slab depth ~10-15 m
    if typology == "courtyard_house":
        plot_depth = max(plot_depth, 15.0)  # CEPT: pol / haveli plots 15-25 m deep
    if spec.courtyard == "house":
        court = max(court, LIGHT_WELL_SHARE)
    floors_max, basis = character_floors(ctx, spec, prof)
    ring_depth = ring_cov = None
    ring_court = 0.0
    if adapted:
        # a courtyard block in the code's form (one building around a shared court on the
        # amalgamated block): the typology's measured upper building depth and block coverage
        q = prof.get("building_depth_m")
        ring_depth = min(RING_DEPTH_MAX_M, max(depth, q[2] if q else depth))
        qc = prof.get("block_coverage")
        ring_cov = min(ctx.limits.coverage_max, max(coverage, qc[2] if qc else coverage))
        # the court keeps at least the typology's measured interior open share of the block
        ring_court = max(court, prof.median("interior_open_share", court))
    return Design(
        typology, spec, prof.group, climate, front, side, rear, gap, coverage, depth, frontage,
        plot_depth, court, continuity, plate, k, floors_max, basis, ring_depth, ring_cov,
        ring_court, slab_factor, safety,
    )


#: a courtyard block's ring is at most this deep (m): rooms lit from the street and the court
RING_DEPTH_MAX_M: Final = 24.0
#: an intent height counts as measured evidence for the character height from this share
MEASURED_HEIGHT_SHARE: Final = 0.25


def character_floors(ctx: Ctx, spec: Spec, prof: Profile) -> tuple[int | None, str]:
    """The typology's character height (floors), raised to what the data measures (W2b):

    - the profile's upper quartile of floors, when the profile's floors vary (measured; a
      profile whose floors are one constant value is modelled and says nothing);
    - the intent's mean height when it comes from data with at least
      :data:`MEASURED_HEIGHT_SHARE` of its heights measured (e.g. the medieval precedents' 21 m).

    ``None`` = no character cap (towers). Never above the intent's or the code's cap (applied by
    :meth:`Design.floors_cap`)."""
    top = spec.floors_max
    if top is None:
        return None, ""
    basis = f"the typology's character ({top} floors)"
    q = prof.get("floors")
    if q is not None and q[2] > q[0] + 1e-9 and math.floor(q[2] + 1e-9) > top:
        top = math.floor(q[2] + 1e-9)
        basis = f"the typology's measured upper quartile ({top} floors, {prof.n_plots} plots)"
    node = ctx.intent["massing"].get("height_mean")
    prov = (node or {}).get("provenance") or {}
    ref = prov.get("data_ref") or {}
    share = ref.get("measured_share")
    if prov.get("source") == "data" and share is not None and share >= MEASURED_HEIGHT_SHARE:
        floors = math.floor(float(pval(node, 0.0)) / FLOOR_HEIGHT_M + 1e-9)
        if floors > top:
            top = floors
            basis = (
                f"the precedents' measured mean height ({float(pval(node, 0.0)):.0f} m, "
                f"{round(share * 100)}% of heights measured)"
            )
    return top, basis


__all__ = [
    "GAP_TO_HEIGHT",
    "LABELS",
    "PREFERENCES",
    "SPECS",
    "TYPOLOGIES",
    "Assignment",
    "Climate",
    "Design",
    "Profile",
    "Selection",
    "Spec",
    "design_for",
    "profile",
    "select",
    "site_climate",
    "snapshot",
]
