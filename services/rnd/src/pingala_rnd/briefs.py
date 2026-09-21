"""Brief grammar: typology x density / height / cars / green asks x language (deterministic).

Every generated brief comes with its **ground-truth asks** (what the author meant), so the judge
can score brief fidelity against the intent of the brief, not against what a reader happened to
understand: an ask the reader missed and the design silently ignores is a *silent gap*.

Languages: English (most briefs, several phrasings per ask, some the rule reader is known to
miss), and a few Hindi and Marathi briefs (Devanagari; code-switched "FSI" as Indian briefs
often write it). Some briefs are contradictory (e.g. three storeys at FSI 4) or over-ambitious
(asks beyond what the code or generic limits allow); both are tagged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

TYPOLOGIES: tuple[str, ...] = (
    "medieval_organic",
    "grid",
    "perimeter_block",
    "towers",
    "courtyard",
    "garden_city",
    "tod",
    "waterfront",
    "informal_upgrade",
    "mixed_use",
)

#: Typology -> kernel/builder archetype it should resemble (``pingala_intent.builder.ARCHETYPES``)
ARCHETYPE_OF: dict[str, str] = {
    "medieval_organic": "organic",
    "grid": "perimeter_grid",
    "perimeter_block": "perimeter_grid",
    "towers": "dense_mixed",
    "courtyard": "courtyard_cluster",
    "garden_city": "garden_city",
    "tod": "dense_mixed",
    "waterfront": "dense_mixed",
    "informal_upgrade": "organic",
    "mixed_use": "dense_mixed",
}

#: Typical asks per typology: height level, density level, typical storeys range, FSI range,
#: likely car stance, likely green stance.
PROFILE: dict[str, dict[str, Any]] = {
    "medieval_organic": {"h": "low", "d": "high", "st": (3, 5), "fsi": (1.5, 2.4), "car": "none"},
    "grid": {"h": "mid", "d": "medium", "st": (5, 8), "fsi": (2.0, 3.2), "car": "full"},
    "perimeter_block": {"h": "mid", "d": "high", "st": (5, 8), "fsi": (2.2, 3.5), "car": "limited"},
    "towers": {"h": "high", "d": "high", "st": (15, 40), "fsi": (3.0, 5.0), "car": "full"},
    "courtyard": {"h": "low", "d": "medium", "st": (2, 4), "fsi": (1.2, 2.0), "car": "limited"},
    "garden_city": {"h": "low", "d": "low", "st": (2, 4), "fsi": (0.6, 1.2), "car": "full"},
    "tod": {"h": "high", "d": "high", "st": (8, 20), "fsi": (2.5, 4.0), "car": "limited"},
    "waterfront": {"h": "mid", "d": "medium", "st": (5, 10), "fsi": (1.8, 3.0), "car": "limited"},
    "informal_upgrade": {"h": "low", "d": "high", "st": (3, 6), "fsi": (2.0, 3.0), "car": "none"},
    "mixed_use": {"h": "mid", "d": "high", "st": (5, 9), "fsi": (2.0, 3.5), "car": "limited"},
}

EN_TYPOLOGY: dict[str, tuple[str, ...]] = {
    "medieval_organic": (
        "a medieval old town quarter with narrow winding lanes and small squares",
        "an organic, irregular street pattern like a historic core, with laneways and a piazza",
        "a fine-grain old-town fabric of alleys that open onto little plazas",
    ),
    "grid": (
        "a regular street grid with clear blocks",
        "a strict grid of orthogonal streets",
        "a checkerboard layout of streets and blocks",
    ),
    "perimeter_block": (
        "perimeter blocks with inner courtyards, like Barcelona",
        "Haussmann-style perimeter blocks with continuous street walls",
        "closed urban blocks around shared courtyards",
    ),
    "towers": (
        "a cluster of high-rise towers",
        "tall residential towers with views",
        "a skyscraper district with slender towers",
    ),
    "courtyard": (
        "courtyard houses along shaded lanes, like a pol or wada",
        "clusters of low courtyard homes around small community squares",
        "inward-looking courtyard houses in a haveli tradition",
    ),
    "garden_city": (
        "a garden city with generous green superblocks",
        "a leafy garden suburb with detached homes",
        "a spacious garden-city neighbourhood with parks between homes",
    ),
    "tod": (
        "a transit-oriented district around a new metro station",
        "a dense TOD neighbourhood next to the railway station",
        "compact development within walking distance of a transit hub",
    ),
    "waterfront": (
        "a waterfront district with a riverfront promenade",
        "a new neighbourhood along the seafront with public access to the water",
        "a lake-side quarter that opens towards the waterfront",
    ),
    "informal_upgrade": (
        "an in-situ upgrade of an informal settlement that keeps the fine grain and the lanes",
        "incremental housing that improves an existing informal neighbourhood without clearing it",
        "an upgrade of a dense self-built area: better lanes, same community",
    ),
    "mixed_use": (
        "a busy mixed-use neighbourhood with shops at street level",
        "a lively mixed-use district with a market street and arcades",
        "mixed-use blocks with offices, homes and retail on every street",
    ),
}

EN_USES = (
    "homes",
    "housing and some shops",
    "apartments, offices and retail",
    "housing with a school and a library",
)

HI_TYPOLOGY: dict[str, str] = {
    "medieval_organic": "पुराने शहर जैसी घुमावदार तंग गलियाँ और छोटे चौक",
    "grid": "सीधी ग्रिड वाली सड़कें और साफ़ ब्लॉक",
    "perimeter_block": "बीच में आँगन वाले बंद ब्लॉक",
    "towers": "ऊँची इमारतों (टावर) का समूह",
    "courtyard": "आँगन वाले घर और छायादार गलियाँ",
    "garden_city": "हरियाली से भरा गार्डन सिटी मोहल्ला",
    "tod": "मेट्रो स्टेशन के आसपास घना विकास",
    "waterfront": "नदी किनारे का नया इलाका",
    "informal_upgrade": "बस्ती का उसी जगह पुनर्विकास, गलियाँ बनी रहें",
    "mixed_use": "मिश्रित उपयोग वाला मोहल्ला, नीचे दुकानें",
}
MR_TYPOLOGY: dict[str, str] = {
    "medieval_organic": "जुन्या शहरासारख्या वळणदार अरुंद गल्ल्या आणि लहान चौक",
    "grid": "सरळ ग्रिड रस्ते आणि स्पष्ट ब्लॉक",
    "perimeter_block": "मधोमध चौक असलेले बंद ब्लॉक",
    "towers": "उंच इमारतींचा (टॉवर) समूह",
    "courtyard": "चौक असलेली वाड्यासारखी घरे आणि सावलीच्या गल्ल्या",
    "garden_city": "हिरवाईने भरलेले गार्डन सिटी",
    "tod": "मेट्रो स्थानकाभोवती दाट विकास",
    "waterfront": "समुद्रकिनारी नवीन परिसर",
    "informal_upgrade": "झोपडपट्टीचा त्याच जागी पुनर्विकास, गल्ल्या तशाच",
    "mixed_use": "मिश्र वापराचा परिसर, तळमजल्यावर दुकाने",
}


@dataclass(frozen=True)
class Brief:
    text: str
    language: str
    typology: str
    asks: dict[str, Any]
    tags: tuple[str, ...] = field(default_factory=tuple)

    def to_json(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "language": self.language,
            "typology": self.typology,
            "asks": self.asks,
            "tags": list(self.tags),
        }


def _pick(rng: np.random.Generator, options: tuple[Any, ...] | list[Any]) -> Any:
    return options[int(rng.integers(len(options)))]


def draw_asks(
    rng: np.random.Generator, typology: str, *, contradictory: bool, over_ambitious: bool
) -> dict[str, Any]:
    """Ground-truth asks for one brief (each topic present only when the brief states it)."""
    prof = PROFILE[typology]
    asks: dict[str, Any] = {"typology": typology}
    # height: level, explicit storeys, or unsaid
    r = rng.random()
    if r < 0.45:
        lo, hi = prof["st"]
        asks["height"] = {"kind": "storeys", "value": int(rng.integers(lo, hi + 1))}
    elif r < 0.8:
        asks["height"] = {"kind": "level", "value": prof["h"]}
    # density
    r = rng.random()
    if r < 0.35:
        lo, hi = prof["fsi"]
        asks["density"] = {"kind": "fsi", "value": round(float(rng.uniform(lo, hi)), 1)}
    elif r < 0.7:
        asks["density"] = {"kind": "level", "value": prof["d"]}
    # cars
    r = rng.random()
    if r < 0.6:
        other = _pick(rng, ("none", "limited", "full"))
        asks["cars"] = prof["car"] if rng.random() < 0.7 else other
    # green / open space
    r = rng.random()
    if typology == "garden_city" or r < 0.25:
        asks["open_space"] = {"kind": "share", "value": round(float(rng.uniform(0.2, 0.45)), 2)}
    elif r < 0.45:
        asks["open_space"] = {"kind": "green"}
    elif r < 0.58:
        asks["open_space"] = {"kind": "central_park"}
    if rng.random() < 0.3:
        asks["trees"] = True
    asks["uses"] = int(rng.integers(len(EN_USES)))
    if contradictory:
        kind = _pick(rng, ("low_dense", "carfree_traffic", "green_dense", "organic_grid"))
        asks["contradiction"] = kind
        if kind == "low_dense":
            asks["height"] = {"kind": "storeys", "value": int(rng.integers(2, 4))}
            asks["density"] = {"kind": "fsi", "value": round(float(rng.uniform(3.5, 4.5)), 1)}
        elif kind == "carfree_traffic":
            asks["cars"] = "none"
            asks["through_traffic"] = True
        elif kind == "green_dense":
            asks["open_space"] = {"kind": "share", "value": 0.5}
            asks["density"] = {"kind": "fsi", "value": 3.5}
            asks["height"] = {"kind": "storeys", "value": 4}
        else:
            asks["also_grid"] = True
    if over_ambitious:
        if rng.random() < 0.5:
            asks["density"] = {"kind": "fsi", "value": round(float(rng.uniform(6.0, 8.0)), 1)}
        else:
            asks["height"] = {"kind": "storeys", "value": int(rng.integers(40, 61))}
    return asks


# ------------------------------------------------------------------------------ English


def _en_height(rng: np.random.Generator, ask: dict[str, Any]) -> str:
    if ask["kind"] == "storeys":
        n = ask["value"]
        return _pick(
            rng,
            (
                f"Buildings of up to {n} storeys.",
                f"Keep it to {n} floors at most.",
                f"A height limit of {n} storeys.",
                f"No building taller than {n * 3} metres, about {n} levels.",
            ),
        )
    return {
        "low": _pick(rng, ("Low-rise buildings only.", "Keep everything low, village-like.")),
        "mid": _pick(rng, ("Mid-rise buildings.", "Medium-height buildings, not towers.")),
        "high": _pick(rng, ("Tall buildings are welcome.", "Go high-rise where it makes sense.")),
    }[ask["value"]]


def _en_density(rng: np.random.Generator, ask: dict[str, Any]) -> str:
    if ask["kind"] == "fsi":
        x = ask["value"]
        return _pick(rng, (f"Target an FSI of {x}.", f"We need FSI {x} on the site.", f"FAR {x}."))
    return {
        "high": _pick(rng, ("It should be dense and compact.", "High-density, please.")),
        "medium": _pick(rng, ("Moderate density.", "A balanced density.")),
        "low": _pick(rng, ("Low-density and spacious.", "Keep it sparse and airy.")),
    }[ask["value"]]


def _en_cars(rng: np.random.Generator, value: str) -> str:
    return {
        "none": _pick(
            rng,
            (
                "Car-free streets inside.",
                "No cars: pedestrian only.",
                "Keep vehicles out of the neighbourhood entirely.",  # rule reader misses this
            ),
        ),
        "limited": _pick(
            rng, ("Fewer cars and calmed traffic.", "Limited cars, walkable streets.")
        ),
        "full": _pick(
            rng,
            ("The streets must support car traffic.", "Cars should be able to reach every block."),
        ),
    }[value]


def _en_open(rng: np.random.Generator, ask: dict[str, Any]) -> str:
    if ask["kind"] == "share":
        p = round(ask["value"] * 100)
        return _pick(
            rng,
            (
                f"At least {p}% green open space.",
                f"{p}% open space for parks.",
                f"About {p} percent of the land as parks.",  # "percent" in words: missed
            ),
        )
    if ask["kind"] == "central_park":
        return _pick(rng, ("A big central park.", "A large park at the heart of the site."))
    return _pick(rng, ("Plenty of green space and gardens.", "Lots of parks."))


def english(rng: np.random.Generator, asks: dict[str, Any]) -> str:
    typology = asks["typology"]
    uses = EN_USES[asks["uses"]]
    opener = _pick(
        rng,
        (
            f"Design {_pick(rng, EN_TYPOLOGY[typology])} with {uses}.",
            f"We want {_pick(rng, EN_TYPOLOGY[typology])}, for {uses}.",
            f"Brief: {_pick(rng, EN_TYPOLOGY[typology])} ({uses}).",
        ),
    )
    parts = [opener]
    if "height" in asks:
        parts.append(_en_height(rng, asks["height"]))
    if "density" in asks:
        parts.append(_en_density(rng, asks["density"]))
    if "cars" in asks:
        parts.append(_en_cars(rng, asks["cars"]))
    if asks.get("through_traffic"):
        parts.append("But every plot must be reachable by car and the streets carry car traffic.")
    if "open_space" in asks:
        parts.append(_en_open(rng, asks["open_space"]))
    if asks.get("trees"):
        parts.append(_pick(rng, ("Tree-lined streets.", "Lots of trees and shade.")))
    if asks.get("also_grid"):
        parts.append("Lay it out on a strict grid.")
    return " ".join(parts)


# ------------------------------------------------------------------------------ Hindi / Marathi

_DEV_DIGITS = str.maketrans("0123456789", "०१२३४५६७८९")


def _num(rng: np.random.Generator, n: float) -> str:
    text = f"{n:g}"
    return text.translate(_DEV_DIGITS) if rng.random() < 0.5 else text


def indic(rng: np.random.Generator, asks: dict[str, Any], language: str) -> str:
    hi = language == "hi"
    parts = [(HI_TYPOLOGY if hi else MR_TYPOLOGY)[asks["typology"]] + "।"]
    h = asks.get("height")
    if h:
        if h["kind"] == "storeys":
            n = _num(rng, h["value"])
            parts.append(f"अधिकतम {n} मंज़िल।" if hi else f"जास्तीत जास्त {n} मजले।")
        else:
            parts.append(
                {
                    "low": "कम ऊँचाई की इमारतें।" if hi else "कमी उंचीच्या इमारती।",
                    "mid": "मध्यम ऊँचाई।" if hi else "मध्यम उंची।",
                    "high": "ऊँची इमारतें।" if hi else "उंच इमारती।",
                }[h["value"]]
            )
    d = asks.get("density")
    if d:
        if d["kind"] == "fsi":
            parts.append(f"FSI {d['value']:g} चाहिए।" if hi else f"FSI {d['value']:g} हवा।")
        else:
            parts.append(
                {
                    "high": "घनी बसावट।" if hi else "दाट वस्ती।",
                    "medium": "मध्यम घनत्व।" if hi else "मध्यम घनता।",
                    "low": "कम घनत्व।" if hi else "कमी घनता।",
                }[d["value"]]
            )
    c = asks.get("cars")
    if c:
        parts.append(
            {
                "none": "कार-मुक्त गलियाँ।" if hi else "वाहनमुक्त रस्ते।",
                "limited": "कम गाड़ियाँ।" if hi else "कमी वाहने।",
                "full": "गाड़ियों की पूरी पहुँच।" if hi else "वाहनांसाठी पूर्ण प्रवेश।",
            }[c]
        )
    if asks.get("through_traffic"):
        parts.append("हर प्लॉट तक गाड़ी पहुँचे।" if hi else "प्रत्येक भूखंडापर्यंत गाडी पोहोचावी।")
    o = asks.get("open_space")
    if o:
        if o["kind"] == "share":
            p = _num(rng, round(o["value"] * 100))
            parts.append(f"{p}% हरित क्षेत्र।" if hi else f"{p}% हरित जागा।")
        elif o["kind"] == "central_park":
            parts.append("बीच में एक बड़ा पार्क।" if hi else "मध्यभागी मोठे उद्यान।")
        else:
            parts.append("खूब हरियाली।" if hi else "भरपूर हिरवळ।")
    if asks.get("trees"):
        parts.append("छायादार पेड़ों वाली सड़कें।" if hi else "झाडांनी सावली असलेले रस्ते।")
    if asks.get("also_grid"):
        parts.append("सीधी ग्रिड पर।" if hi else "सरळ ग्रिडवर।")
    return " ".join(parts)


def make_brief(
    rng: np.random.Generator,
    typology: str,
    *,
    language: str = "en",
    contradictory: bool = False,
    over_ambitious: bool = False,
) -> Brief:
    asks = draw_asks(rng, typology, contradictory=contradictory, over_ambitious=over_ambitious)
    text = english(rng, asks) if language == "en" else indic(rng, asks, language)
    tags = [f"typology:{typology}", f"lang:{language}"]
    if contradictory:
        tags.append("contradictory")
    if over_ambitious:
        tags.append("over_ambitious")
    return Brief(text, language, typology, asks, tuple(tags))


__all__ = ["ARCHETYPE_OF", "PROFILE", "TYPOLOGIES", "Brief", "draw_asks", "make_brief"]
