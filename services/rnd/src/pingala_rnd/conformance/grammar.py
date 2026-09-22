"""Brief and edit grammar for the conformance scenarios (deterministic given an ``rng``).

Every brief carries its ground truth: the values it *states* (``stated``), the named place, the
feel words and the contradiction it contains. Stated values are what the hard checks test; the
named place and feel words are what the Claude oracle is asked to interpret.

Tiers (the owner's four, 2026-09-22):

1. ``numbers``: explicit numbers (FSI up to 8, homes, people, built-up area, max height up to
   250 m or storeys, open space %, car-free);
2. ``place``: a named place (Barcelona Eixample, superblocks, Haussmann Paris, Manhattan, ...);
3. ``feel``: feel words (cozy, luxury, walkable, green, dense, quiet, ...);
4. ``site_only``: no design words at all; plus ``mix`` (tiers combined) and ``contradiction``
   (e.g. "FSI 6, max 3 storeys").
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

TIERS: tuple[str, ...] = ("numbers", "place", "feel", "site_only", "mix", "contradiction")
#: scenarios per tier (sum 500)
TIER_COUNTS: dict[str, int] = {
    "numbers": 150,
    "place": 110,
    "feel": 80,
    "site_only": 40,
    "mix": 75,
    "contradiction": 45,
}
FLOOR_M = 3.2
#: plausibility: the fewest floors an FSI needs (about 30% of the site under buildings)
MIN_COVER_FOR_FSI = 0.30

#: named places: key -> (display name, brief phrasings)
PLACES: dict[str, tuple[str, tuple[str, ...]]] = {
    "barcelona_eixample": (
        "Barcelona Eixample",
        (
            "like Barcelona's Eixample",
            "Eixample-style chamfered blocks around courtyards, as in Barcelona",
            "a Cerda grid like the Eixample in Barcelona",
        ),
    ),
    "barcelona_superblocks": (
        "Barcelona superblocks",
        (
            "Barcelona superblocks (superilles) with calm inner streets",
            "superblocks like Barcelona's, traffic kept to the outside",
        ),
    ),
    "paris_haussmann": (
        "Paris Haussmann",
        (
            "Haussmann Paris: boulevards and uniform six-storey blocks",
            "like Haussmannian Paris",
            "Parisian Haussmann-style blocks",
        ),
    ),
    "manhattan": (
        "Manhattan",
        ("like Manhattan", "a Manhattan-style grid with towers", "Midtown Manhattan density"),
    ),
    "amsterdam_canal_ring": (
        "Amsterdam canal ring",
        ("like Amsterdam's canal ring", "narrow canal houses as in the Amsterdam Grachtengordel"),
    ),
    "siena": ("Siena", ("like Siena", "a medieval hill town like Siena with a Campo")),
    "copenhagen": (
        "Copenhagen",
        ("like Copenhagen", "Copenhagen-style perimeter blocks, bikes everywhere"),
    ),
    "tokyo": (
        "Tokyo",
        ("like Tokyo's fine-grain neighbourhoods", "a Tokyo backstreet neighbourhood feel"),
    ),
    "mumbai_fort": (
        "Mumbai Fort",
        ("like Mumbai's Fort precinct", "arcaded streets like Fort in Mumbai"),
    ),
    "ahmedabad_pol": (
        "Ahmedabad pol",
        ("like an Ahmedabad pol", "a pol cluster as in old Ahmedabad, with khadki gates"),
    ),
    "singapore": (
        "Singapore",
        ("like Singapore's HDB new towns", "Singapore-style high-rise housing in greenery"),
    ),
    "venice": ("Venice", ("like Venice without the canals", "a car-free web of lanes like Venice")),
    "london_georgian": (
        "London Georgian squares",
        ("like Georgian London with garden squares", "Bloomsbury-style terraces and squares"),
    ),
    "hong_kong": ("Hong Kong", ("like Hong Kong", "Hong Kong-style slender towers on podiums")),
    "jaipur": ("Jaipur walled city", ("like Jaipur's walled city grid with bazaars",)),
    "brooklyn": ("Brooklyn brownstones", ("like Brooklyn brownstone streets",)),
}

#: feel words -> phrasings (the word itself is recorded)
FEEL: dict[str, tuple[str, ...]] = {
    "cozy": ("cozy", "cosy and intimate", "a cozy"),
    "luxury": ("luxury", "luxurious, high-end", "upscale and exclusive"),
    "walkable": ("walkable", "very walkable", "easy to walk everywhere"),
    "green": ("green", "leafy and green", "full of greenery"),
    "dense": ("dense", "dense and compact", "high-density"),
    "quiet": ("quiet", "calm and quiet", "peaceful"),
    "lively": ("lively", "vibrant and lively"),
    "airy": ("airy", "spacious and airy"),
}

USES = ("homes", "homes and shops", "homes, offices and shops", "mixed-use")

CONTRADICTIONS: tuple[str, ...] = (
    "fsi_vs_storeys",
    "fsi_vs_height",
    "carfree_vs_access",
    "green_vs_density",
    "place_vs_height",
)

SITE_ONLY_TEXTS: tuple[str, ...] = (
    "",
    "Design this site.",
    "What should go here?",
    "Propose a new neighbourhood for this site.",
    "A new district on this land.",
    "Show me options for this site.",
)


@dataclass
class Brief:
    tier: str
    text: str
    stated: dict[str, Any] = field(default_factory=dict)
    place: str | None = None
    feel: list[str] = field(default_factory=list)
    contradiction: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "tier": self.tier,
            "text": self.text,
            "stated": self.stated,
            "place": self.place,
            "place_name": PLACES[self.place][0] if self.place else None,
            "feel": self.feel,
            "contradiction": self.contradiction,
        }


def _pick(rng: np.random.Generator, options: tuple[Any, ...] | list[Any]) -> Any:
    return options[int(rng.integers(len(options)))]


def min_floors_for(fsi: float) -> int:
    return max(2, math.ceil(fsi / MIN_COVER_FOR_FSI))


# ------------------------------------------------------------------------------ numbers


def draw_numbers(rng: np.random.Generator, site_ha: float, k: int | None = None) -> dict[str, Any]:
    """1-3 consistent stated values (never an FSI together with homes/people/area amounts)."""
    k = k or int(rng.choice([1, 2, 2, 3]))
    stated: dict[str, Any] = {}
    density = _pick(rng, ("fsi", "fsi", "fsi", "units", "population", "bua", None))
    if density == "fsi":
        stated["fsi"] = round(float(rng.uniform(0.8, 8.0)), 1)
    elif density == "units":
        stated["units"] = int(round(float(rng.uniform(40, 400)) * site_ha, -1)) or 10
    elif density == "population":
        stated["population"] = int(round(float(rng.uniform(150, 1200)) * site_ha / 50) * 50) or 50
    elif density == "bua":
        stated["bua_m2"] = int(round(float(rng.uniform(0.8, 6.0)) * site_ha * 10_000, -3))
    extras = ["height", "storeys", "open_space", "car_free"]
    rng.shuffle(extras)
    for extra in extras:
        if len(stated) >= k:
            break
        if extra == "height" and "storeys_max" not in stated:
            lo = FLOOR_M * min_floors_for(stated["fsi"]) if "fsi" in stated else 12.0
            stated["height_max_m"] = int(round(float(rng.uniform(max(12.0, lo), 250.0)) / 2) * 2)
        elif extra == "storeys" and "height_max_m" not in stated:
            lo = min_floors_for(stated["fsi"]) if "fsi" in stated else 2
            stated["storeys_max"] = int(rng.integers(lo, max(lo, 60) + 1))
        elif extra == "open_space":
            stated["open_space_min"] = round(float(rng.integers(2, 11)) * 0.05, 2)
        elif extra == "car_free":
            stated["car_free"] = True
    if not stated:
        stated["fsi"] = round(float(rng.uniform(0.8, 8.0)), 1)
    return stated


def _fmt_int(n: int) -> str:
    return f"{n:,}"


def number_phrases(rng: np.random.Generator, stated: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if "fsi" in stated:
        x = stated["fsi"]
        out.append(_pick(rng, (f"FSI {x:g}.", f"Target an FSI of {x:g}.", f"We need FSI {x:g}.",
                               f"FAR {x:g} overall.")))
    if "units" in stated:
        n = _fmt_int(stated["units"])
        out.append(_pick(rng, (f"{n} homes.", f"Room for {n} apartments.", f"{n} housing units.")))
    if "population" in stated:
        n = _fmt_int(stated["population"])
        out.append(_pick(rng, (f"Housing for {n} people.", f"Homes for {n} residents.")))
    if "bua_m2" in stated:
        n = _fmt_int(stated["bua_m2"])
        out.append(_pick(rng, (f"{n} m2 of built-up area.", f"Built-up area of {n} m2.")))
    if "height_max_m" in stated:
        h = stated["height_max_m"]
        out.append(_pick(rng, (f"Max height {h} m.", f"No building above {h} m.",
                               f"Maximum building height {h} metres.")))
    if "storeys_max" in stated:
        n = stated["storeys_max"]
        out.append(_pick(rng, (f"Max {n} storeys.", f"Up to {n} floors.",
                               f"No more than {n} storeys.")))
    if "open_space_min" in stated:
        p = round(stated["open_space_min"] * 100)
        out.append(_pick(rng, (f"{p}% open space.", f"At least {p}% green open space.",
                               f"Keep {p}% of the site as parks.")))
    if stated.get("car_free"):
        out.append(_pick(rng, ("Car-free.", "No cars inside the site.",
                               "Pedestrian only, car-free.")))
    return out


# ------------------------------------------------------------------------------ tiers


def brief_numbers(rng: np.random.Generator, site_ha: float) -> Brief:
    stated = draw_numbers(rng, site_ha)
    opener = _pick(rng, (f"A new neighbourhood with {_pick(rng, USES)}.", "Design the site.",
                         f"New {_pick(rng, USES)}."))
    return Brief("numbers", " ".join([opener, *number_phrases(rng, stated)]), stated)


def brief_place(rng: np.random.Generator) -> Brief:
    place = _pick(rng, sorted(PLACES))
    return Brief("place", place_sentence(rng, _pick(rng, PLACES[place][1])), {}, place=place)


def place_sentence(rng: np.random.Generator, phrase: str) -> str:
    if phrase.startswith("like "):
        return _pick(rng, (f"Make it {phrase}.", f"Something {phrase}, with {_pick(rng, USES)}.",
                           f"I want it {phrase}."))
    return _pick(rng, (f"Design {phrase}.", f"Design {phrase}, with {_pick(rng, USES)}.",
                       f"I want {phrase}."))


def brief_feel(rng: np.random.Generator) -> Brief:
    words = list(rng.choice(sorted(FEEL), size=int(rng.choice([1, 2, 2])), replace=False))
    phrases = [_pick(rng, FEEL[w]) for w in words]
    joined = " and ".join(phrases)
    text = _pick(rng, (f"Something {joined}.", f"A {joined} neighbourhood.",
                       f"Make it feel {joined}, with {_pick(rng, USES)}."))
    return Brief("feel", text, {}, feel=[str(w) for w in words])


def brief_site_only(rng: np.random.Generator) -> Brief:
    return Brief("site_only", _pick(rng, SITE_ONLY_TEXTS), {})


def brief_mix(rng: np.random.Generator, site_ha: float) -> Brief:
    kind = _pick(rng, ("place+numbers", "feel+numbers", "place+feel", "place+feel+numbers"))
    parts: list[str] = []
    stated: dict[str, Any] = {}
    place = None
    feel: list[str] = []
    if "place" in kind:
        place = _pick(rng, sorted(PLACES))
        parts.append(place_sentence(rng, _pick(rng, PLACES[place][1])))
    if "feel" in kind:
        w = str(_pick(rng, sorted(FEEL)))
        feel = [w]
        parts.append(f"It should feel {_pick(rng, FEEL[w])}.")
    if "numbers" in kind:
        stated = draw_numbers(rng, site_ha, k=int(rng.choice([1, 2])))
        parts += number_phrases(rng, stated)
    return Brief("mix", " ".join(parts), stated, place=place, feel=feel)


def brief_contradiction(rng: np.random.Generator) -> Brief:
    kind = _pick(rng, CONTRADICTIONS)
    if kind == "fsi_vs_storeys":
        fsi = round(float(rng.uniform(4.0, 8.0)), 1)
        n = int(rng.integers(2, 5))
        stated = {"fsi": fsi, "storeys_max": n}
        text = f"FSI {fsi:g}, max {n} storeys."
    elif kind == "fsi_vs_height":
        fsi = round(float(rng.uniform(4.0, 8.0)), 1)
        h = int(rng.integers(8, 16))
        stated = {"fsi": fsi, "height_max_m": h}
        text = f"We need FSI {fsi:g} but nothing taller than {h} m."
    elif kind == "carfree_vs_access":
        stated = {"car_free": True}
        text = "Car-free streets, but every plot must be reachable by car for deliveries."
    elif kind == "green_vs_density":
        fsi = round(float(rng.uniform(4.0, 6.0)), 1)
        stated = {"fsi": fsi, "open_space_min": 0.6, "storeys_max": 4}
        text = f"60% of the site as park, FSI {fsi:g}, and no more than 4 storeys."
    else:
        n = int(rng.integers(2, 4))
        stated = {"storeys_max": n}
        text = f"Manhattan density, but max {n} floors."
        return Brief("contradiction", text, stated, place="manhattan", contradiction=kind)
    return Brief("contradiction", text, stated, contradiction=kind)


def make_brief(tier: str, rng: np.random.Generator, site_ha: float) -> Brief:
    if tier == "numbers":
        return brief_numbers(rng, site_ha)
    if tier == "place":
        return brief_place(rng)
    if tier == "feel":
        return brief_feel(rng)
    if tier == "site_only":
        return brief_site_only(rng)
    if tier == "mix":
        return brief_mix(rng, site_ha)
    if tier == "contradiction":
        return brief_contradiction(rng)
    raise ValueError(f"unknown tier {tier}")


# ------------------------------------------------------------------------------ edits

EDIT_TYPES: dict[str, float] = {
    "set_fsi": 0.15,
    "set_height": 0.12,
    "set_storeys": 0.10,
    "more_green": 0.10,
    "car_free": 0.08,
    "place": 0.12,
    "smaller_blocks": 0.08,
    "denser": 0.07,
    "less_dense": 0.05,
    "taller": 0.05,
    "lower": 0.04,
    "set_open_space": 0.04,
}

EDIT_PLACES: dict[str, tuple[str, ...]] = {
    "barcelona_superblocks": (
        "give me Barcelona superblocks", "turn it into Barcelona superblocks"
    ),
    "paris_haussmann": ("make it like Paris Haussmann blocks",),
    "manhattan": ("turn it into a Manhattan grid with towers",),
    "siena": ("make it feel like Siena, with winding lanes",),
    "amsterdam_canal_ring": ("make it like Amsterdam's canal ring",),
    "ahmedabad_pol": ("make it like an Ahmedabad pol",),
    "tokyo": ("make it fine-grained like Tokyo",),
    "copenhagen": ("Copenhagen-style perimeter blocks please",),
    "singapore": ("make it like a Singapore HDB estate",),
}


@dataclass
class Edit:
    type: str
    text: str
    params: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {"type": self.type, "text": self.text, "params": self.params}


def make_edit(rng: np.random.Generator, brief: Brief) -> Edit:
    """One edit per scenario, never a no-op on the brief's own statement."""
    stated = brief.stated
    names = list(EDIT_TYPES)
    weights = np.array([EDIT_TYPES[n] for n in names], dtype=float)
    for _ in range(20):
        kind = names[int(rng.choice(len(names), p=weights / weights.sum()))]
        if kind == "car_free" and stated.get("car_free"):
            continue
        if kind == "place" and brief.place == "barcelona_superblocks":
            continue
        break
    if kind == "set_fsi":
        old = stated.get("fsi")
        x = round(float(rng.uniform(1.5, 7.5)), 1)
        if old is not None and abs(x - old) < 1.0:
            x = round(min(8.0, old + 1.5) if old < 5 else max(1.0, old - 2.0), 1)
        text = _pick(rng, (f"make it FSI {x:g}", f"change the FSI to {x:g}", f"FSI {x:g} please"))
        return Edit(kind, text, {"fsi": x})
    if kind == "set_height":
        h = int(rng.choice([18, 24, 30, 45, 60, 90, 120, 150, 200]))
        text = _pick(rng, (f"max height {h} m", f"cap the buildings at {h} metres",
                           f"tallest building {h} m"))
        return Edit(kind, text, {"height_max_m": h})
    if kind == "set_storeys":
        n = int(rng.integers(3, 21))
        text = _pick(rng, (f"lower the towers to {n} floors", f"keep everything to {n} storeys",
                           f"max {n} floors"))
        return Edit(kind, text, {"storeys_max": n})
    if kind == "more_green":
        return Edit(kind, _pick(rng, ("more green", "add more parks", "make it greener")))
    if kind == "car_free":
        return Edit(kind, _pick(rng, ("remove cars", "make it car-free", "no cars inside")))
    if kind == "place":
        options = [p for p in sorted(EDIT_PLACES) if p != brief.place]
        place = _pick(rng, options)
        return Edit(kind, _pick(rng, EDIT_PLACES[place]), {"place": place,
                                                           "place_name": PLACES[place][0]})
    if kind == "smaller_blocks":
        return Edit(kind, _pick(rng, ("make blocks smaller", "smaller blocks, more junctions")))
    if kind == "denser":
        return Edit(kind, _pick(rng, ("make it denser", "more density")))
    if kind == "less_dense":
        return Edit(kind, _pick(rng, ("less dense", "make it less dense")))
    if kind == "taller":
        return Edit(kind, _pick(rng, ("make it taller", "taller buildings")))
    if kind == "lower":
        return Edit(kind, _pick(rng, ("make the buildings lower", "lower buildings")))
    p = int(rng.choice([20, 25, 30, 35, 40, 50]))
    return Edit("set_open_space", _pick(rng, (f"{p}% open space", f"make {p}% of it parks")),
                {"open_space_min": p / 100})


__all__ = [
    "CONTRADICTIONS",
    "EDIT_TYPES",
    "FEEL",
    "PLACES",
    "TIERS",
    "TIER_COUNTS",
    "Brief",
    "Edit",
    "draw_numbers",
    "make_brief",
    "make_edit",
    "min_floors_for",
    "number_phrases",
]
