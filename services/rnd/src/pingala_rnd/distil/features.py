"""Brief reading + site summary -> a named numeric vector.

The feature list is explicit and ordered (:func:`feature_names`), so a saved model always knows what
each column meant and a stale model is caught rather than silently mis-fed.

Two rules make this honest:

1. **Only what the engine knows at prediction time.** The features come from a brief *reading*
   (a UPS ``BriefSignals``, which in the product is produced by the rule reader or the brief-reader
   student) and from the numeric site summary. Nothing here reads the brief grammar's ground truth,
   so a student trained on these features works on a real brief exactly as it does on a synthetic
   one.
2. **A missing value stays missing.** An absent number is ``nan``, never zero and never a guessed
   default; the trees bucket ``nan`` into its own bin, so "the brief did not say" is a value the
   model can learn from instead of a fiction.

Named places are one-hot over the vocabulary the training corpus actually contains
(:data:`PLACE_SLUGS`, from the conformance grammar) plus an ``other`` bucket, so a place nobody has
measured still lands somewhere sensible rather than looking like no place at all.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

FEATURES_VERSION = "distil-features/1.0.0"

LEVELS = {"low": -1.0, "medium": 0.0, "high": 1.0}
CAR_ACCESS = ("none", "limited", "full")
QUANTITY_KINDS = ("population", "homes", "dwellings_per_ha", "persons_per_ha",
                  "built_up_area_m2", "revenue")
DIMENSIONS = ("height", "grain", "spacing", "open_space", "green", "pedestrian_share",
              "street_width", "intensity", "street_pattern")
USES = ("residential", "commercial", "civic", "mixed", "industrial")
PATTERNS = ("grid", "mixed", "organic", "unknown")
#: the named places the corpus contains; anything else counts as ``place_other``
PLACE_SLUGS = ("ahmedabad_pol", "amsterdam_canal_ring", "barcelona_eixample",
               "barcelona_superblocks", "brooklyn", "copenhagen", "hong_kong", "jaipur",
               "london_georgian", "manhattan", "mumbai_fort", "paris_haussmann", "siena",
               "singapore", "tokyo", "venice")
#: display name -> slug, so a reading that names a place in words lands on the same feature
PLACE_ALIASES = {
    "eixample": "barcelona_eixample", "cerda": "barcelona_eixample",
    "superblock": "barcelona_superblocks", "superilles": "barcelona_superblocks",
    "haussmann": "paris_haussmann", "paris": "paris_haussmann",
    "manhattan": "manhattan", "midtown": "manhattan",
    "amsterdam": "amsterdam_canal_ring", "grachtengordel": "amsterdam_canal_ring",
    "siena": "siena", "copenhagen": "copenhagen", "tokyo": "tokyo",
    "mumbai fort": "mumbai_fort", "fort": "mumbai_fort",
    "pol": "ahmedabad_pol", "ahmedabad": "ahmedabad_pol",
    "singapore": "singapore", "venice": "venice", "venetian": "venice",
    "georgian": "london_georgian", "london": "london_georgian",
    "hong kong": "hong_kong", "jaipur": "jaipur",
    "brownstone": "brooklyn", "brooklyn": "brooklyn",
    "barcelona": "barcelona_eixample",
}

_FSI_IN_CODE = re.compile(r"permissible FSI about ([\d.]+)")
_HEIGHT_IN_CODE = re.compile(r"height limited to about ([\d.]+) m")


def place_slug(name: str) -> str:
    """The corpus slug a named place belongs to, or ``other``."""
    low = " ".join(str(name).lower().replace("-", " ").replace("_", " ").split())
    if low.replace(" ", "_") in PLACE_SLUGS:
        return low.replace(" ", "_")
    for needle, slug in PLACE_ALIASES.items():
        if needle in low:
            return slug
    return "other"


def feature_names() -> list[str]:
    """Every column, in order. Changing this list is changing the model's input contract."""
    names = [
        "brief_empty",
        "fsi_target", "has_fsi",
        "height_max_m", "has_height_m",
        "storeys_max", "has_storeys",
        "open_space_share", "has_open_space",
        "density_level", "height_level",
        "n_quantities", "n_feel", "n_places", "n_style_keywords", "n_notes",
        "car_access_said",
    ]
    names += [f"car_{v}" for v in CAR_ACCESS]
    names += [f"qty_{k}" for k in QUANTITY_KINDS]
    names += [f"qty_log_{k}" for k in QUANTITY_KINDS]
    names += [f"feel_{d}" for d in DIMENSIONS]
    names += [f"use_{u}" for u in USES]
    names += ["through_traffic", "pedestrian_priority", "cycling", "transit", "green",
              "courtyards", "arcades", "modern_twist"]
    names += [f"place_{p}" for p in (*PLACE_SLUGS, "other")]
    names += [
        "site_area_ha", "site_area_log", "site_long_m", "site_short_m", "site_elongation",
        "adjacent_roads", "widest_road_m",
        "ctx_buildings", "ctx_mean_height_m", "ctx_tallest_m", "ctx_coverage",
        "ctx_implied_floors",
    ]
    names += [f"ctx_pattern_{p}" for p in PATTERNS]
    names += ["mode_comply", "has_code_pack", "code_fsi", "code_height_m"]
    return names


N_FEATURES = len(feature_names())
_INDEX = {name: i for i, name in enumerate(feature_names())}


def _tri(value: Any) -> float:
    """A three-state flag: said yes = 1, said no = -1, not said = nan."""
    if value is None:
        return math.nan
    return 1.0 if bool(value) else -1.0


def _num(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return math.nan
    return float(value)


def row(signals: Mapping[str, Any], site: Mapping[str, Any] | None = None) -> np.ndarray:
    """One feature row from a brief reading and (optionally) a numeric site summary."""
    out = np.full(N_FEATURES, math.nan, dtype=np.float64)

    def put(name: str, value: float) -> None:
        out[_INDEX[name]] = value

    site = dict(site or {})
    put("brief_empty", 1.0 if not signals else 0.0)

    for name, key in (("fsi_target", "fsi_target"), ("height_max_m", "height_max_m"),
                      ("storeys_max", "storeys_max"), ("open_space_share", "open_space_share")):
        value = _num(signals.get(key))
        put(name, value)
    for flag, key in (("has_fsi", "fsi_target"), ("has_height_m", "height_max_m"),
                      ("has_storeys", "storeys_max"), ("has_open_space", "open_space_share")):
        put(flag, 1.0 if _num(signals.get(key)) == _num(signals.get(key)) else 0.0)

    for name, key in (("density_level", "density"), ("height_level", "height")):
        level = signals.get(key)
        put(name, LEVELS.get(str(level), math.nan) if level is not None else math.nan)

    quantities = list(signals.get("quantities") or [])
    places = list(signals.get("precedent_places") or [])
    feel = list(signals.get("feel") or [])
    put("n_quantities", float(len(quantities)))
    put("n_feel", float(len(feel)))
    put("n_places", float(len(places)))
    put("n_style_keywords", float(len(signals.get("style_keywords") or [])))
    put("n_notes", float(len(signals.get("notes") or [])))

    car = signals.get("car_access")
    put("car_access_said", 1.0 if car else 0.0)
    for value in CAR_ACCESS:
        put(f"car_{value}", 1.0 if str(car) == value else 0.0)

    for kind in QUANTITY_KINDS:
        got = [_num(q.get("value")) for q in quantities
               if isinstance(q, Mapping) and str(q.get("kind")) == kind]
        total = sum(v for v in got if v == v)
        put(f"qty_{kind}", total if got else math.nan)
        put(f"qty_log_{kind}", math.log10(total) if total > 0 else math.nan)

    for dim in DIMENSIONS:
        moves = [1.0 if str(f.get("direction")) == "up" else -1.0 for f in feel
                 if isinstance(f, Mapping) and str(f.get("dimension")) == dim]
        put(f"feel_{dim}", float(sum(moves)) if moves else math.nan)

    uses = {str(u) for u in (signals.get("uses") or [])}
    for use in USES:
        put(f"use_{use}", 1.0 if use in uses else 0.0)

    for flag in ("through_traffic", "pedestrian_priority", "cycling", "transit", "green",
                 "courtyards", "arcades", "modern_twist"):
        put(flag, _tri(signals.get(flag)))

    slugs = {place_slug(str(p)) for p in places}
    for slug in (*PLACE_SLUGS, "other"):
        put(f"place_{slug}", 1.0 if slug in slugs else 0.0)

    _site_features(site, put)
    return out


def _site_features(site: Mapping[str, Any], put: Any) -> None:
    area = _num(site.get("area_ha"))
    put("site_area_ha", area)
    put("site_area_log", math.log10(area) if area == area and area > 0 else math.nan)
    long_m, short_m = _dimensions(str(site.get("dimensions") or ""))
    put("site_long_m", long_m)
    put("site_short_m", short_m)
    put("site_elongation", long_m / short_m if short_m == short_m and short_m > 0 else math.nan)
    put("adjacent_roads", _num(site.get("adjacent_roads")))
    put("widest_road_m", _num(site.get("widest_adjacent_road_m")))

    ctx = dict(site.get("surroundings") or {})
    put("ctx_buildings", _num(ctx.get("buildings")))
    mean_h = _num(ctx.get("mean_height_m"))
    put("ctx_mean_height_m", mean_h)
    put("ctx_tallest_m", _num(ctx.get("tallest_m")))
    coverage = _num(ctx.get("coverage"))
    put("ctx_coverage", coverage)
    # what the surroundings imply about how much is built: coverage x typical floors (the context
    # tier of the density hierarchy, RFC-0018), at 3.2 m per floor
    floors = mean_h / 3.2 if mean_h == mean_h and mean_h > 0 else math.nan
    put("ctx_implied_floors", floors)
    pattern = str(ctx.get("street_pattern") or "unknown")
    for name in PATTERNS:
        put(f"ctx_pattern_{name}", 1.0 if pattern == name else 0.0)

    mode = str(site.get("mode") or "")
    put("mode_comply", 1.0 if mode == "comply" else 0.0)
    code = str(site.get("code") or "")
    put("has_code_pack", 0.0 if "no local code pack" in code else (1.0 if code else math.nan))
    fsi = _FSI_IN_CODE.search(code)
    height = _HEIGHT_IN_CODE.search(code)
    put("code_fsi", float(fsi.group(1)) if fsi else math.nan)
    put("code_height_m", float(height.group(1)) if height else math.nan)


def _dimensions(text: str) -> tuple[float, float]:
    """``"about 130 m x 225 m"`` -> (225.0, 130.0); anything else -> (nan, nan)."""
    found = [float(x) for x in re.findall(r"([\d.]+) m", text)]
    if len(found) < 2:
        return math.nan, math.nan
    return max(found), min(found)


def matrix(rows: Sequence[tuple[Mapping[str, Any], Mapping[str, Any] | None]]) -> np.ndarray:
    """A feature matrix for many (reading, site) pairs."""
    if not rows:
        return np.zeros((0, N_FEATURES), dtype=np.float64)
    return np.vstack([row(signals, site) for signals, site in rows])


__all__ = [
    "CAR_ACCESS",
    "DIMENSIONS",
    "FEATURES_VERSION",
    "N_FEATURES",
    "PATTERNS",
    "PLACE_SLUGS",
    "QUANTITY_KINDS",
    "USES",
    "feature_names",
    "matrix",
    "place_slug",
    "row",
]
